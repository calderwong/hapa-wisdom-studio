from __future__ import annotations

import copy
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now


COMMAND_VERSION = "hapa.dialogue-analysis-batch-command.v1"
BATCH_VERSION = "hapa.dialogue-analysis-batch.v1"
REVISION_VERSION = "hapa.dialogue-analysis-revision.v1"
PROJECTION_VERSION = "hapa.dialogue-analysis-projection.v1"
REPLAY_VERSION = "hapa.dialogue-analysis-replay.v1"

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
WORD_RE = re.compile(r"\b[\w’']+\b", re.UNICODE)
SPAN_ROLES = {"utterance", "speaker-attribution", "subtext-signal", "status-signal"}

AUTHORITY = {
    "layer": "dialogue-analysis-projection",
    "sourceTruthPreserved": True,
    "speakerIdentityGuessed": False,
    "uncertaintyVisible": True,
    "storyObjectsMutated": False,
    "manuscriptHeadMutated": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
    "reversibleByAppend": True,
}

TRUTH_BOUNDARY = (
    "Dialogue, speaker candidates, subtext, status moves, and voice views are derived projections over exact "
    "manuscript spans. Only a human decision may confirm or exclude a speaker identity. Provider and deterministic "
    "speaker candidates remain visible hypotheses and never enter a Character voice view. No record mutates source "
    "text, Story Objects, the manuscript head, or canon."
)


class DialogueAnalysisError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _exact(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must match its closed contract", status=400)
    return _copy(dict(value))


def _id(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be a portable identifier", status=400)
    return value


def _sha(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not DIGEST_RE.fullmatch(value):
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be a lowercase SHA-256 digest", status=400)
    return value


def _text(value: Any, path: str, maximum: int, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be bounded non-empty text", status=400)
    return value


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be between zero and one", status=400)
    return float(value)


def _timestamp(value: Any, path: str) -> str:
    text = str(_text(value, path, 100))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be an ISO date-time", status=400) from error
    if parsed.tzinfo is None:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must include a timezone", status=400)
    return text


def _id_list(value: Any, path: str, *, minimum: int = 0, maximum: int = 128) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be a bounded identifier array", status=400)
    result = [str(_id(item, f"{path}[]")) for item in value]
    if result != sorted(set(result)):
        raise DialogueAnalysisError("dialogue_contract_invalid", f"{path} must be unique and canonically ordered", status=400)
    return result


def _validate_provenance(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        {"actorId", "actorType", "executionId", "runId", "providerId", "modelId", "invocationId", "method", "methodVersion", "truthStatus"},
        path,
    )
    _id(item["actorId"], f"{path}.actorId")
    for key in ("executionId", "runId", "providerId", "modelId", "invocationId"):
        _id(item[key], f"{path}.{key}", nullable=True)
    _id(item["method"], f"{path}.method")
    _id(item["methodVersion"], f"{path}.methodVersion")
    if item["actorType"] == "human":
        if (
            not item["actorId"].startswith("human:")
            or any(item[key] is not None for key in ("providerId", "modelId", "invocationId"))
            or item["truthStatus"] != "human-decision"
        ):
            raise DialogueAnalysisError("dialogue_provenance_invalid", "human provenance cannot claim provider execution", status=400)
    elif item["actorType"] == "provider-model":
        if (
            any(item[key] is None for key in ("executionId", "runId", "providerId", "modelId", "invocationId"))
            or item["truthStatus"] != "provider-hypothesis"
        ):
            raise DialogueAnalysisError("dialogue_provenance_invalid", "provider provenance must identify its full invocation", status=400)
    elif item["actorType"] == "deterministic-extractor":
        if (
            not item["actorId"].startswith("system:")
            or item["executionId"] is None
            or any(item[key] is not None for key in ("providerId", "modelId", "invocationId"))
            or item["truthStatus"] != "deterministic-candidate"
        ):
            raise DialogueAnalysisError("dialogue_provenance_invalid", "deterministic provenance must remain a system candidate", status=400)
    else:
        raise DialogueAnalysisError("dialogue_provenance_invalid", "unsupported actor type", status=400)
    return item


def _validate_span(value: Any, path: str) -> dict[str, Any]:
    span = _exact(
        value,
        {
            "spanId", "role", "projectId", "sourceDocumentId", "sourceDocumentDigest",
            "manuscriptVersionId", "manuscriptDigest", "chunkId", "chunkDigest",
            "startOffset", "endOffset", "quote", "quoteDigest", "truthStatus", "recordDigest",
        },
        path,
    )
    for key in ("spanId", "projectId", "sourceDocumentId", "manuscriptVersionId", "chunkId"):
        _id(span[key], f"{path}.{key}")
    if span["role"] not in SPAN_ROLES or span["truthStatus"] != "source-text":
        raise DialogueAnalysisError("dialogue_evidence_invalid", "dialogue evidence must be role-labeled source text", status=400)
    for key in ("sourceDocumentDigest", "manuscriptDigest", "chunkDigest", "quoteDigest", "recordDigest"):
        _sha(span[key], f"{path}.{key}")
    for key in ("startOffset", "endOffset"):
        if isinstance(span[key], bool) or not isinstance(span[key], int) or span[key] < 0:
            raise DialogueAnalysisError("dialogue_evidence_invalid", "span offsets must be non-negative Unicode offsets", status=400)
    if span["startOffset"] >= span["endOffset"]:
        raise DialogueAnalysisError("dialogue_evidence_invalid", "dialogue evidence spans must be non-empty", status=400)
    _text(span["quote"], f"{path}.quote", 8_000)
    if span["quoteDigest"] != digest_text(span["quote"]):
        raise DialogueAnalysisError("dialogue_evidence_digest_mismatch", "dialogue quote digest mismatch", status=400)
    if span["recordDigest"] != _digest({key: item for key, item in span.items() if key != "recordDigest"}):
        raise DialogueAnalysisError("dialogue_evidence_digest_mismatch", "dialogue evidence record digest mismatch", status=400)
    return span


def _anchor_key(span: Mapping[str, Any]) -> str:
    return _digest({
        "projectId": span["projectId"],
        "sourceDocumentId": span["sourceDocumentId"],
        "sourceDocumentDigest": span["sourceDocumentDigest"],
        "manuscriptVersionId": span["manuscriptVersionId"],
        "manuscriptDigest": span["manuscriptDigest"],
        "chunkId": span["chunkId"],
        "chunkDigest": span["chunkDigest"],
        "startOffset": span["startOffset"],
        "endOffset": span["endOffset"],
        "quoteDigest": span["quoteDigest"],
    })


def _validate_identity(value: Any, path: str) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _exact(
        value,
        {
            "characterObjectId", "aliasId", "aliasDigest", "coreferenceHeadResolutionId",
            "coreferenceHeadRecordDigest", "coreferenceProjectionDigest", "bindingDigest",
        },
        path,
    )
    _id(item["characterObjectId"], f"{path}.characterObjectId", nullable=True)
    _id(item["aliasId"], f"{path}.aliasId", nullable=True)
    _sha(item["aliasDigest"], f"{path}.aliasDigest", nullable=True)
    _id(item["coreferenceHeadResolutionId"], f"{path}.coreferenceHeadResolutionId", nullable=True)
    _sha(item["coreferenceHeadRecordDigest"], f"{path}.coreferenceHeadRecordDigest", nullable=True)
    _sha(item["coreferenceProjectionDigest"], f"{path}.coreferenceProjectionDigest", nullable=True)
    _sha(item["bindingDigest"], f"{path}.bindingDigest")
    if item["characterObjectId"] is None and item["aliasId"] is None:
        raise DialogueAnalysisError("dialogue_identity_invalid", "an identity binding needs a Character object or coreference alias", status=400)
    coref = ("aliasDigest", "coreferenceHeadResolutionId", "coreferenceHeadRecordDigest", "coreferenceProjectionDigest")
    if item["aliasId"] is None:
        if any(item[key] is not None for key in coref):
            raise DialogueAnalysisError("dialogue_identity_invalid", "coreference provenance requires an alias", status=400)
    elif any(item[key] is None for key in coref):
        raise DialogueAnalysisError("dialogue_identity_invalid", "alias bindings require complete coreference head provenance", status=400)
    expected = _digest({key: val for key, val in item.items() if key != "bindingDigest"})
    if item["bindingDigest"] != expected:
        raise DialogueAnalysisError("dialogue_identity_digest_mismatch", "identity binding digest mismatch", status=400)
    return item


def _validate_candidate(value: Any, path: str, span_ids: set[str]) -> dict[str, Any]:
    item = _exact(
        value,
        {"candidateId", "speakerLabel", "status", "confidence", "basis", "identityBinding", "evidenceSpanIds", "truthStatus", "provenance", "recordDigest"},
        path,
    )
    _id(item["candidateId"], f"{path}.candidateId")
    _text(item["speakerLabel"], f"{path}.speakerLabel", 240)
    if item["status"] not in {"possible", "excluded", "confirmed"}:
        raise DialogueAnalysisError("dialogue_speaker_candidate_invalid", "unsupported speaker candidate status", status=400)
    _confidence(item["confidence"], f"{path}.confidence")
    if item["basis"] not in {"unknown", "dialogue-tag", "turn-taking", "name-address", "stage-direction", "human-reading"}:
        raise DialogueAnalysisError("dialogue_speaker_candidate_invalid", "unsupported candidate basis", status=400)
    identity = _validate_identity(item["identityBinding"], f"{path}.identityBinding")
    evidence_ids = _id_list(item["evidenceSpanIds"], f"{path}.evidenceSpanIds", minimum=1)
    if not set(evidence_ids).issubset(span_ids):
        raise DialogueAnalysisError("dialogue_evidence_reference_invalid", "speaker candidate cites unknown evidence", status=400)
    provenance = _validate_provenance(item["provenance"], f"{path}.provenance")
    expected_truth = {
        ("human", "possible"): "human-hypothesis",
        ("human", "excluded"): "human-excluded",
        ("human", "confirmed"): "human-confirmed",
        ("provider-model", "possible"): "provider-hypothesis",
        ("deterministic-extractor", "possible"): "deterministic-candidate",
    }.get((provenance["actorType"], item["status"]))
    if expected_truth is None or item["truthStatus"] != expected_truth:
        raise DialogueAnalysisError(
            "dialogue_speaker_authority_invalid",
            "only human evidence may confirm or exclude a speaker; machine attribution remains possible",
            status=409,
        )
    if item["status"] == "confirmed" and identity is None:
        raise DialogueAnalysisError("dialogue_speaker_identity_missing", "confirmed speakers require an identity binding", status=409)
    if item["recordDigest"] != _digest({key: val for key, val in item.items() if key != "recordDigest"}):
        raise DialogueAnalysisError("dialogue_candidate_digest_mismatch", "speaker candidate digest mismatch", status=400)
    return item


def _validate_claim(value: Any, path: str, span_ids: set[str], kind: str, candidate_ids: set[str]) -> dict[str, Any]:
    fields = {"claimId", "statement", "confidence", "evidenceSpanIds", "truthStatus", "provenance", "recordDigest"}
    if kind == "status":
        fields |= {"actorCandidateId", "targetCandidateId", "dimension", "direction"}
    item = _exact(value, fields, path)
    _id(item["claimId"], f"{path}.claimId")
    _text(item["statement"], f"{path}.statement", 2_000)
    _confidence(item["confidence"], f"{path}.confidence")
    evidence_ids = _id_list(item["evidenceSpanIds"], f"{path}.evidenceSpanIds", minimum=1)
    if not set(evidence_ids).issubset(span_ids):
        raise DialogueAnalysisError("dialogue_evidence_reference_invalid", f"{kind} claim cites unknown evidence", status=400)
    provenance = _validate_provenance(item["provenance"], f"{path}.provenance")
    expected_truth = {
        "human": "human-interpretation",
        "provider-model": "provider-inference",
        "deterministic-extractor": "deterministic-signal",
    }[provenance["actorType"]]
    if item["truthStatus"] != expected_truth:
        raise DialogueAnalysisError("dialogue_claim_truth_invalid", f"{kind} claim truth label conflicts with provenance", status=400)
    if kind == "status":
        for key in ("actorCandidateId", "targetCandidateId"):
            _id(item[key], f"{path}.{key}", nullable=True)
            if item[key] is not None and item[key] not in candidate_ids:
                raise DialogueAnalysisError("dialogue_status_candidate_invalid", "status move cites an unknown speaker candidate", status=400)
        _text(item["dimension"], f"{path}.dimension", 120)
        if item["direction"] not in {"gain", "loss", "challenge", "yield", "equalize", "unclear"}:
            raise DialogueAnalysisError("dialogue_status_direction_invalid", "unsupported status-move direction", status=400)
    if item["recordDigest"] != _digest({key: val for key, val in item.items() if key != "recordDigest"}):
        raise DialogueAnalysisError("dialogue_claim_digest_mismatch", f"{kind} claim digest mismatch", status=400)
    return item


def _validate_entry(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        {
            "revisionId", "dialogueId", "expectedParentRevisionId", "expectedParentRecordDigest",
            "operation", "utteranceSpanId", "evidenceSpans", "speakerCandidates",
            "subtextClaims", "statusMoves", "rationale", "provenance",
        },
        path,
    )
    for key in ("revisionId", "dialogueId", "utteranceSpanId"):
        _id(item[key], f"{path}.{key}")
    _id(item["expectedParentRevisionId"], f"{path}.expectedParentRevisionId", nullable=True)
    _sha(item["expectedParentRecordDigest"], f"{path}.expectedParentRecordDigest", nullable=True)
    if (item["expectedParentRevisionId"] is None) is not (item["expectedParentRecordDigest"] is None):
        raise DialogueAnalysisError("dialogue_parent_invalid", "dialogue revision parent ID and digest must be paired", status=400)
    if item["operation"] not in {"extract", "reanalyze"}:
        raise DialogueAnalysisError("dialogue_operation_invalid", "unsupported dialogue revision operation", status=400)
    if (item["operation"] == "extract") != (item["expectedParentRevisionId"] is None):
        raise DialogueAnalysisError("dialogue_parent_invalid", "extract starts a dialogue; reanalyze requires its current parent", status=400)
    if not isinstance(item["evidenceSpans"], list) or not 1 <= len(item["evidenceSpans"]) <= 128:
        raise DialogueAnalysisError("dialogue_evidence_invalid", "dialogue revisions need bounded exact evidence spans", status=400)
    spans = [_validate_span(raw, f"{path}.evidenceSpans[{index}]") for index, raw in enumerate(item["evidenceSpans"])]
    span_ids = [span["spanId"] for span in spans]
    if span_ids != sorted(set(span_ids)):
        raise DialogueAnalysisError("dialogue_evidence_invalid", "evidence span IDs must be unique and ordered", status=400)
    utterance = [span for span in spans if span["spanId"] == item["utteranceSpanId"] and span["role"] == "utterance"]
    if len(utterance) != 1:
        raise DialogueAnalysisError("dialogue_utterance_anchor_invalid", "utteranceSpanId must identify one exact utterance span", status=400)
    if not isinstance(item["speakerCandidates"], list) or not 1 <= len(item["speakerCandidates"]) <= 32:
        raise DialogueAnalysisError("dialogue_speaker_candidate_invalid", "at least one visible speaker candidate is required", status=400)
    candidates = [
        _validate_candidate(raw, f"{path}.speakerCandidates[{index}]", set(span_ids))
        for index, raw in enumerate(item["speakerCandidates"])
    ]
    candidate_ids = [candidate["candidateId"] for candidate in candidates]
    if candidate_ids != sorted(set(candidate_ids)):
        raise DialogueAnalysisError("dialogue_speaker_candidate_invalid", "speaker candidate IDs must be unique and ordered", status=400)
    confirmed = [candidate for candidate in candidates if candidate["status"] == "confirmed"]
    if len(confirmed) > 1 or (confirmed and any(candidate["status"] != "excluded" for candidate in candidates if candidate not in confirmed)):
        raise DialogueAnalysisError("dialogue_speaker_ambiguity_hidden", "one confirmed speaker requires every alternative to remain visibly excluded", status=409)
    for field, kind in (("subtextClaims", "subtext"), ("statusMoves", "status")):
        if not isinstance(item[field], list) or len(item[field]) > 64:
            raise DialogueAnalysisError("dialogue_claim_invalid", f"{field} must be a bounded array", status=400)
        claims = [
            _validate_claim(raw, f"{path}.{field}[{index}]", set(span_ids), kind, set(candidate_ids))
            for index, raw in enumerate(item[field])
        ]
        ids = [claim["claimId"] for claim in claims]
        if ids != sorted(set(ids)):
            raise DialogueAnalysisError("dialogue_claim_invalid", f"{field} IDs must be unique and ordered", status=400)
    _text(item["rationale"], f"{path}.rationale", 2_000)
    _validate_provenance(item["provenance"], f"{path}.provenance")
    return item


def validate_dialogue_batch_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _exact(
        value,
        {"schemaVersion", "batchId", "expectedParentBatchId", "expectedParentRecordDigest", "expectedParentProjectionDigest", "entries", "rationale", "provenance"},
        "dialogueBatchCommand",
    )
    if command["schemaVersion"] != COMMAND_VERSION:
        raise DialogueAnalysisError("dialogue_contract_invalid", "unsupported dialogue command version", status=400)
    _id(command["batchId"], "dialogueBatchCommand.batchId")
    _id(command["expectedParentBatchId"], "dialogueBatchCommand.expectedParentBatchId", nullable=True)
    _sha(command["expectedParentRecordDigest"], "dialogueBatchCommand.expectedParentRecordDigest", nullable=True)
    _sha(command["expectedParentProjectionDigest"], "dialogueBatchCommand.expectedParentProjectionDigest", nullable=True)
    nulls = [command[key] is None for key in ("expectedParentBatchId", "expectedParentRecordDigest", "expectedParentProjectionDigest")]
    if any(nulls) and not all(nulls):
        raise DialogueAnalysisError("dialogue_parent_invalid", "batch parent ID, record digest, and projection digest must be supplied together", status=400)
    if not isinstance(command["entries"], list) or not 1 <= len(command["entries"]) <= 1_000:
        raise DialogueAnalysisError("dialogue_batch_invalid", "a dialogue batch needs one to one thousand entries", status=400)
    entries = [_validate_entry(raw, f"dialogueBatchCommand.entries[{index}]") for index, raw in enumerate(command["entries"])]
    revision_ids = [entry["revisionId"] for entry in entries]
    dialogue_ids = [entry["dialogueId"] for entry in entries]
    if revision_ids != sorted(set(revision_ids)) or len(dialogue_ids) != len(set(dialogue_ids)):
        raise DialogueAnalysisError("dialogue_batch_invalid", "batch revision IDs must be ordered and each dialogue may appear once", status=400)
    _text(command["rationale"], "dialogueBatchCommand.rationale", 2_000)
    _validate_provenance(command["provenance"], "dialogueBatchCommand.provenance")
    serialized = json_dump(command)
    if "/Users/" in serialized or "file://" in serialized:
        raise DialogueAnalysisError("dialogue_private_path_rejected", "dialogue contracts cannot expose private custody paths", status=400)
    return command


def _validate_revision(value: Mapping[str, Any]) -> dict[str, Any]:
    revision = _exact(
        value,
        {
            "schemaVersion", "revisionId", "dialogueId", "projectId", "batchId", "revisionNumber",
            "parentRevisionId", "parentRecordDigest", "operation", "sourceAnchorKey", "utteranceSpanId",
            "evidenceSpans", "speakerCandidates", "subtextClaims", "statusMoves", "rationale", "provenance",
            "authority", "truthBoundary", "createdAt", "recordDigest",
        },
        "dialogueRevision",
    )
    if revision["schemaVersion"] != REVISION_VERSION:
        raise DialogueAnalysisError("dialogue_contract_invalid", "unsupported dialogue revision version", status=400)
    for key in ("revisionId", "dialogueId", "projectId", "batchId"):
        _id(revision[key], f"dialogueRevision.{key}")
    if isinstance(revision["revisionNumber"], bool) or not isinstance(revision["revisionNumber"], int) or revision["revisionNumber"] < 1:
        raise DialogueAnalysisError("dialogue_contract_invalid", "dialogue revision number must be positive", status=400)
    entry = {
        "revisionId": revision["revisionId"],
        "dialogueId": revision["dialogueId"],
        "expectedParentRevisionId": revision["parentRevisionId"],
        "expectedParentRecordDigest": revision["parentRecordDigest"],
        "operation": revision["operation"],
        "utteranceSpanId": revision["utteranceSpanId"],
        "evidenceSpans": revision["evidenceSpans"],
        "speakerCandidates": revision["speakerCandidates"],
        "subtextClaims": revision["subtextClaims"],
        "statusMoves": revision["statusMoves"],
        "rationale": revision["rationale"],
        "provenance": revision["provenance"],
    }
    _validate_entry(entry, "dialogueRevision")
    utterance = next(span for span in revision["evidenceSpans"] if span["spanId"] == revision["utteranceSpanId"])
    _sha(revision["sourceAnchorKey"], "dialogueRevision.sourceAnchorKey")
    if revision["sourceAnchorKey"] != _anchor_key(utterance):
        raise DialogueAnalysisError("dialogue_anchor_digest_mismatch", "dialogue source anchor key mismatch", status=400)
    if revision["authority"] != AUTHORITY or revision["truthBoundary"] != TRUTH_BOUNDARY:
        raise DialogueAnalysisError("dialogue_authority_invalid", "dialogue authority boundary cannot be widened", status=400)
    _timestamp(revision["createdAt"], "dialogueRevision.createdAt")
    _sha(revision["recordDigest"], "dialogueRevision.recordDigest")
    if revision["recordDigest"] != _digest({key: val for key, val in revision.items() if key != "recordDigest"}):
        raise DialogueAnalysisError("dialogue_revision_digest_mismatch", "dialogue revision digest mismatch", status=400)
    return revision


def _validate_delta(value: Any) -> dict[str, Any]:
    delta = _exact(value, {"addedDialogueIds", "revisedDialogueIds", "updatedVoiceKeys"}, "dialogueBatch.delta")
    for key in delta:
        _id_list(delta[key], f"dialogueBatch.delta.{key}", maximum=2_000)
    return delta


def _validate_batch(value: Mapping[str, Any]) -> dict[str, Any]:
    batch = _exact(
        value,
        {
            "schemaVersion", "batchId", "projectId", "batchNumber", "parentBatchId", "parentRecordDigest",
            "parentProjectionDigest", "commandDigest", "revisionIds", "revisionRecordDigests", "rationale",
            "provenance", "delta", "authority", "truthBoundary", "createdAt", "recordDigest",
        },
        "dialogueBatch",
    )
    if batch["schemaVersion"] != BATCH_VERSION:
        raise DialogueAnalysisError("dialogue_contract_invalid", "unsupported dialogue batch version", status=400)
    for key in ("batchId", "projectId"):
        _id(batch[key], f"dialogueBatch.{key}")
    if isinstance(batch["batchNumber"], bool) or not isinstance(batch["batchNumber"], int) or batch["batchNumber"] < 1:
        raise DialogueAnalysisError("dialogue_contract_invalid", "dialogue batch number must be positive", status=400)
    _id(batch["parentBatchId"], "dialogueBatch.parentBatchId", nullable=True)
    for key in ("parentRecordDigest", "parentProjectionDigest"):
        _sha(batch[key], f"dialogueBatch.{key}", nullable=True)
    nulls = [batch[key] is None for key in ("parentBatchId", "parentRecordDigest", "parentProjectionDigest")]
    if any(nulls) and not all(nulls):
        raise DialogueAnalysisError("dialogue_parent_invalid", "stored batch parent provenance must be complete", status=400)
    _sha(batch["commandDigest"], "dialogueBatch.commandDigest")
    revision_ids = _id_list(batch["revisionIds"], "dialogueBatch.revisionIds", minimum=1, maximum=1_000)
    if not isinstance(batch["revisionRecordDigests"], list) or len(batch["revisionRecordDigests"]) != len(revision_ids):
        raise DialogueAnalysisError("dialogue_batch_invalid", "revision IDs and digests must align", status=400)
    for digest in batch["revisionRecordDigests"]:
        _sha(digest, "dialogueBatch.revisionRecordDigests[]")
    _text(batch["rationale"], "dialogueBatch.rationale", 2_000)
    _validate_provenance(batch["provenance"], "dialogueBatch.provenance")
    _validate_delta(batch["delta"])
    if batch["authority"] != AUTHORITY or batch["truthBoundary"] != TRUTH_BOUNDARY:
        raise DialogueAnalysisError("dialogue_authority_invalid", "dialogue authority boundary cannot be widened", status=400)
    _timestamp(batch["createdAt"], "dialogueBatch.createdAt")
    _sha(batch["recordDigest"], "dialogueBatch.recordDigest")
    if batch["recordDigest"] != _digest({key: val for key, val in batch.items() if key != "recordDigest"}):
        raise DialogueAnalysisError("dialogue_batch_digest_mismatch", "dialogue batch digest mismatch", status=400)
    return batch


def _confirmed(revision: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next((item for item in revision["speakerCandidates"] if item["status"] == "confirmed"), None)


def _voice_key(candidate: Mapping[str, Any] | None) -> str | None:
    if candidate is None:
        return None
    binding = candidate["identityBinding"]
    if binding["aliasId"] is not None:
        return f"alias:{binding['aliasId']}"
    return f"character:{binding['characterObjectId']}"


def _history_state(batches: Sequence[Mapping[str, Any]], revisions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_batch = {batch["batchId"]: batch for batch in batches}
    current: dict[str, Mapping[str, Any]] = {}
    by_revision: dict[str, Mapping[str, Any]] = {}
    anchor_to_dialogue: dict[str, str] = {}
    voice_versions: dict[str, int] = {}
    voice_last_batch: dict[str, str] = {}
    ordered = sorted(revisions, key=lambda item: (by_batch[item["batchId"]]["batchNumber"], item["revisionId"]))
    for revision in ordered:
        if revision["revisionId"] in by_revision:
            raise DialogueAnalysisError("dialogue_history_invalid", "dialogue revision IDs must be unique")
        prior = current.get(revision["dialogueId"])
        if prior is None:
            if revision["operation"] != "extract" or revision["revisionNumber"] != 1 or revision["parentRevisionId"] is not None:
                raise DialogueAnalysisError("dialogue_history_invalid", "dialogue history must begin with extract revision one")
            collision = anchor_to_dialogue.get(revision["sourceAnchorKey"])
            if collision is not None and collision != revision["dialogueId"]:
                raise DialogueAnalysisError("dialogue_anchor_duplicate", "one exact utterance span cannot create two dialogue identities")
            anchor_to_dialogue[revision["sourceAnchorKey"]] = revision["dialogueId"]
        else:
            if (
                revision["operation"] != "reanalyze"
                or revision["revisionNumber"] != prior["revisionNumber"] + 1
                or revision["parentRevisionId"] != prior["revisionId"]
                or revision["parentRecordDigest"] != prior["recordDigest"]
                or revision["sourceAnchorKey"] != prior["sourceAnchorKey"]
            ):
                raise DialogueAnalysisError("dialogue_history_invalid", "dialogue reanalysis must extend the current immutable anchor chain")
            old_span = next(span for span in prior["evidenceSpans"] if span["spanId"] == prior["utteranceSpanId"])
            new_span = next(span for span in revision["evidenceSpans"] if span["spanId"] == revision["utteranceSpanId"])
            if {key: val for key, val in old_span.items() if key not in {"spanId", "recordDigest"}} != {
                key: val for key, val in new_span.items() if key not in {"spanId", "recordDigest"}
            }:
                raise DialogueAnalysisError("dialogue_anchor_mutation", "reanalysis cannot change the observed utterance source span")
        old_key = _voice_key(_confirmed(prior)) if prior else None
        new_key = _voice_key(_confirmed(revision))
        if old_key != new_key:
            for key in {old_key, new_key} - {None}:
                voice_versions[str(key)] = voice_versions.get(str(key), 0) + 1
                voice_last_batch[str(key)] = revision["batchId"]
        elif new_key is not None:
            voice_versions[new_key] = voice_versions.get(new_key, 0) + 1
            voice_last_batch[new_key] = revision["batchId"]
        current[revision["dialogueId"]] = revision
        by_revision[revision["revisionId"]] = revision
    return {
        "current": current,
        "byRevision": by_revision,
        "anchorToDialogue": anchor_to_dialogue,
        "voiceVersions": voice_versions,
        "voiceLastBatch": voice_last_batch,
        "ordered": ordered,
    }


def _build_projection(project_id: str, batches: Sequence[Mapping[str, Any]], revisions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    state = _history_state(batches, revisions)
    current = [state["current"][key] for key in sorted(state["current"])]
    memberships: dict[str, list[Mapping[str, Any]]] = {}
    for revision in current:
        key = _voice_key(_confirmed(revision))
        if key is not None:
            memberships.setdefault(key, []).append(revision)
    voice_views = []
    for key in sorted(memberships):
        members = memberships[key]
        candidate = _confirmed(members[-1])
        binding = candidate["identityBinding"]
        utterances = [next(span for span in item["evidenceSpans"] if span["spanId"] == item["utteranceSpanId"]) for item in members]
        words = [word for span in utterances for word in WORD_RE.findall(span["quote"])]
        coref_bindings = sorted({
            (
                item["identityBinding"]["aliasId"],
                item["identityBinding"]["aliasDigest"],
                item["identityBinding"]["coreferenceHeadResolutionId"],
                item["identityBinding"]["coreferenceHeadRecordDigest"],
                item["identityBinding"]["coreferenceProjectionDigest"],
            )
            for revision in members
            for item in [_confirmed(revision)]
            if item["identityBinding"]["aliasId"] is not None
        })
        view = {
            "voiceKey": key,
            "aliasId": binding["aliasId"],
            "characterObjectId": binding["characterObjectId"],
            "viewVersion": state["voiceVersions"].get(key, 1),
            "lastUpdatedBatchId": state["voiceLastBatch"].get(key, members[-1]["batchId"]),
            "dialogueIds": sorted(item["dialogueId"] for item in members),
            "revisionIds": sorted(item["revisionId"] for item in members),
            "sourceAnchorKeys": sorted(item["sourceAnchorKey"] for item in members),
            "coreferenceBindings": [
                {
                    "aliasId": values[0],
                    "aliasDigest": values[1],
                    "headResolutionId": values[2],
                    "headRecordDigest": values[3],
                    "projectionDigest": values[4],
                }
                for values in coref_bindings
            ],
            "metrics": {
                "utteranceCount": len(utterances),
                "wordCount": len(words),
                "averageWordsPerUtterance": round(len(words) / len(utterances), 6),
                "questionCount": sum(span["quote"].count("?") for span in utterances),
                "exclamationCount": sum(span["quote"].count("!") for span in utterances),
            },
            "truthStatus": "source-derived-human-confirmed-attribution-not-canon",
        }
        view["viewDigest"] = _digest(view)
        voice_views.append(view)
    head = batches[-1] if batches else None
    projection = {
        "schemaVersion": PROJECTION_VERSION,
        "projectId": project_id,
        "headBatchId": head["batchId"] if head else None,
        "headRecordDigest": head["recordDigest"] if head else None,
        "batchCount": len(batches),
        "dialogueCount": len(current),
        "revisionCount": len(revisions),
        "dialogues": current,
        "unresolvedSpeakerDialogueIds": sorted(
            item["dialogueId"] for item in current if _confirmed(item) is None
        ),
        "voiceViews": voice_views,
        "authority": _copy(AUTHORITY),
        "truthBoundary": TRUTH_BOUNDARY,
    }
    projection["projectionDigest"] = _digest(projection)
    return validate_dialogue_projection(projection)


def validate_dialogue_projection(value: Mapping[str, Any]) -> dict[str, Any]:
    projection = _exact(
        value,
        {"schemaVersion", "projectId", "headBatchId", "headRecordDigest", "batchCount", "dialogueCount", "revisionCount", "dialogues", "unresolvedSpeakerDialogueIds", "voiceViews", "authority", "truthBoundary", "projectionDigest"},
        "dialogueProjection",
    )
    if projection["schemaVersion"] != PROJECTION_VERSION:
        raise DialogueAnalysisError("dialogue_projection_invalid", "unsupported dialogue projection version", status=400)
    _id(projection["projectId"], "dialogueProjection.projectId")
    _id(projection["headBatchId"], "dialogueProjection.headBatchId", nullable=True)
    _sha(projection["headRecordDigest"], "dialogueProjection.headRecordDigest", nullable=True)
    if (projection["headBatchId"] is None) is not (projection["headRecordDigest"] is None):
        raise DialogueAnalysisError("dialogue_projection_invalid", "projection head ID and digest must be paired", status=400)
    for key in ("batchCount", "dialogueCount", "revisionCount"):
        if isinstance(projection[key], bool) or not isinstance(projection[key], int) or projection[key] < 0:
            raise DialogueAnalysisError("dialogue_projection_invalid", f"{key} must be non-negative", status=400)
    if not isinstance(projection["dialogues"], list):
        raise DialogueAnalysisError("dialogue_projection_invalid", "dialogues must be an array", status=400)
    dialogues = [_validate_revision(item) for item in projection["dialogues"]]
    dialogue_ids = [item["dialogueId"] for item in dialogues]
    if dialogue_ids != sorted(set(dialogue_ids)) or projection["dialogueCount"] != len(dialogues):
        raise DialogueAnalysisError("dialogue_projection_invalid", "current dialogues must be unique and ordered", status=400)
    unresolved = _id_list(projection["unresolvedSpeakerDialogueIds"], "dialogueProjection.unresolvedSpeakerDialogueIds", maximum=100_000)
    expected_unresolved = sorted(item["dialogueId"] for item in dialogues if _confirmed(item) is None)
    if unresolved != expected_unresolved:
        raise DialogueAnalysisError("dialogue_projection_invalid", "unresolved speaker queue differs from current dialogue state", status=400)
    if not isinstance(projection["voiceViews"], list):
        raise DialogueAnalysisError("dialogue_projection_invalid", "voice views must be an array", status=400)
    voice_keys = []
    for index, raw in enumerate(projection["voiceViews"]):
        view = _exact(
            raw,
            {"voiceKey", "aliasId", "characterObjectId", "viewVersion", "lastUpdatedBatchId", "dialogueIds", "revisionIds", "sourceAnchorKeys", "coreferenceBindings", "metrics", "truthStatus", "viewDigest"},
            f"dialogueProjection.voiceViews[{index}]",
        )
        voice_keys.append(str(_id(view["voiceKey"], f"dialogueProjection.voiceViews[{index}].voiceKey")))
        _id(view["aliasId"], f"dialogueProjection.voiceViews[{index}].aliasId", nullable=True)
        _id(view["characterObjectId"], f"dialogueProjection.voiceViews[{index}].characterObjectId", nullable=True)
        if isinstance(view["viewVersion"], bool) or not isinstance(view["viewVersion"], int) or view["viewVersion"] < 1:
            raise DialogueAnalysisError("dialogue_projection_invalid", "voice view version must be positive", status=400)
        _id(view["lastUpdatedBatchId"], f"dialogueProjection.voiceViews[{index}].lastUpdatedBatchId")
        for key in ("dialogueIds", "revisionIds"):
            _id_list(view[key], f"dialogueProjection.voiceViews[{index}].{key}", minimum=1, maximum=100_000)
        if not isinstance(view["sourceAnchorKeys"], list) or not view["sourceAnchorKeys"]:
            raise DialogueAnalysisError("dialogue_projection_invalid", "voice source anchors are required", status=400)
        for digest in view["sourceAnchorKeys"]:
            _sha(digest, "dialogueProjection.voiceView.sourceAnchorKeys[]")
        if not isinstance(view["coreferenceBindings"], list):
            raise DialogueAnalysisError("dialogue_projection_invalid", "coreference bindings must be an array", status=400)
        for raw_binding in view["coreferenceBindings"]:
            binding = _exact(raw_binding, {"aliasId", "aliasDigest", "headResolutionId", "headRecordDigest", "projectionDigest"}, "dialogueProjection.voiceView.coreferenceBinding")
            _id(binding["aliasId"], "dialogueProjection.voiceView.coreferenceBinding.aliasId")
            _sha(binding["aliasDigest"], "dialogueProjection.voiceView.coreferenceBinding.aliasDigest")
            _id(binding["headResolutionId"], "dialogueProjection.voiceView.coreferenceBinding.headResolutionId")
            _sha(binding["headRecordDigest"], "dialogueProjection.voiceView.coreferenceBinding.headRecordDigest")
            _sha(binding["projectionDigest"], "dialogueProjection.voiceView.coreferenceBinding.projectionDigest")
        metrics = _exact(view["metrics"], {"utteranceCount", "wordCount", "averageWordsPerUtterance", "questionCount", "exclamationCount"}, "dialogueProjection.voiceView.metrics")
        for key in ("utteranceCount", "wordCount", "questionCount", "exclamationCount"):
            if isinstance(metrics[key], bool) or not isinstance(metrics[key], int) or metrics[key] < 0:
                raise DialogueAnalysisError("dialogue_projection_invalid", "voice metrics must be non-negative", status=400)
        if isinstance(metrics["averageWordsPerUtterance"], bool) or not isinstance(metrics["averageWordsPerUtterance"], (int, float)) or metrics["averageWordsPerUtterance"] < 0:
            raise DialogueAnalysisError("dialogue_projection_invalid", "voice average must be non-negative", status=400)
        if view["truthStatus"] != "source-derived-human-confirmed-attribution-not-canon":
            raise DialogueAnalysisError("dialogue_projection_invalid", "voice view truth status is invalid", status=400)
        _sha(view["viewDigest"], "dialogueProjection.voiceView.viewDigest")
        if view["viewDigest"] != _digest({key: val for key, val in view.items() if key != "viewDigest"}):
            raise DialogueAnalysisError("dialogue_projection_invalid", "voice view digest mismatch", status=400)
    if voice_keys != sorted(set(voice_keys)):
        raise DialogueAnalysisError("dialogue_projection_invalid", "voice views must be unique and ordered", status=400)
    if projection["authority"] != AUTHORITY or projection["truthBoundary"] != TRUTH_BOUNDARY:
        raise DialogueAnalysisError("dialogue_authority_invalid", "dialogue projection authority cannot be widened", status=400)
    _sha(projection["projectionDigest"], "dialogueProjection.projectionDigest")
    if projection["projectionDigest"] != _digest({key: val for key, val in projection.items() if key != "projectionDigest"}):
        raise DialogueAnalysisError("dialogue_projection_digest_mismatch", "dialogue projection digest mismatch", status=400)
    return projection


def validate_dialogue_replay(value: Mapping[str, Any]) -> dict[str, Any]:
    replay = _exact(value, {"schemaVersion", "projectId", "healthy", "batchCount", "revisionCount", "projection", "observations", "authority", "truthBoundary", "replayDigest"}, "dialogueReplay")
    if replay["schemaVersion"] != REPLAY_VERSION:
        raise DialogueAnalysisError("dialogue_replay_invalid", "unsupported dialogue replay version", status=400)
    _id(replay["projectId"], "dialogueReplay.projectId")
    if not isinstance(replay["healthy"], bool):
        raise DialogueAnalysisError("dialogue_replay_invalid", "replay health must be boolean", status=400)
    for key in ("batchCount", "revisionCount"):
        if isinstance(replay[key], bool) or not isinstance(replay[key], int) or replay[key] < 0:
            raise DialogueAnalysisError("dialogue_replay_invalid", "replay counts must be non-negative", status=400)
    if replay["projection"] is not None:
        validate_dialogue_projection(replay["projection"])
    if not isinstance(replay["observations"], list) or not replay["observations"]:
        raise DialogueAnalysisError("dialogue_replay_invalid", "replay observations are required", status=400)
    for raw in replay["observations"]:
        item = _exact(raw, {"code", "passed", "detail"}, "dialogueReplay.observation")
        _id(item["code"], "dialogueReplay.observation.code")
        if not isinstance(item["passed"], bool):
            raise DialogueAnalysisError("dialogue_replay_invalid", "observation result must be boolean", status=400)
        _text(item["detail"], "dialogueReplay.observation.detail", 1_000)
    if replay["healthy"] and (replay["projection"] is None or any(not item["passed"] for item in replay["observations"])):
        raise DialogueAnalysisError("dialogue_replay_invalid", "healthy replay requires a projection and passing observations", status=400)
    if replay["authority"] != AUTHORITY or replay["truthBoundary"] != TRUTH_BOUNDARY:
        raise DialogueAnalysisError("dialogue_authority_invalid", "dialogue replay authority cannot be widened", status=400)
    _sha(replay["replayDigest"], "dialogueReplay.replayDigest")
    if replay["replayDigest"] != _digest({key: val for key, val in replay.items() if key != "replayDigest"}):
        raise DialogueAnalysisError("dialogue_replay_digest_mismatch", "dialogue replay digest mismatch", status=400)
    return replay


class DialogueAnalysisStore:
    def __init__(self, db: Database, coreference_store: Any | None = None):
        self.db = db
        self.coreference_store = coreference_store
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS dialogue_analysis_batches (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              batch_number INTEGER NOT NULL CHECK(batch_number > 0),
              parent_batch_id TEXT REFERENCES dialogue_analysis_batches(id),
              parent_record_digest TEXT,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,batch_number),
              UNIQUE(parent_batch_id)
            );
            CREATE TABLE IF NOT EXISTS dialogue_analysis_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              dialogue_id TEXT NOT NULL,
              project_id TEXT NOT NULL REFERENCES projects(id),
              batch_id TEXT NOT NULL REFERENCES dialogue_analysis_batches(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES dialogue_analysis_revisions(id),
              source_anchor_key TEXT NOT NULL CHECK(length(source_anchor_key)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,dialogue_id,revision_number),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_dialogue_revisions_project
              ON dialogue_analysis_revisions(project_id,dialogue_id,revision_number);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dialogue_first_anchor
              ON dialogue_analysis_revisions(project_id,source_anchor_key)
              WHERE revision_number=1;
            CREATE TABLE IF NOT EXISTS dialogue_analysis_streams (
              project_id TEXT PRIMARY KEY REFERENCES projects(id),
              head_batch_id TEXT REFERENCES dialogue_analysis_batches(id),
              head_record_digest TEXT,
              head_projection_digest TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS dialogue_batches_no_update BEFORE UPDATE ON dialogue_analysis_batches
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS dialogue_batches_no_delete BEFORE DELETE ON dialogue_analysis_batches
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS dialogue_revisions_no_update BEFORE UPDATE ON dialogue_analysis_revisions
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS dialogue_revisions_no_delete BEFORE DELETE ON dialogue_analysis_revisions
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS dialogue_stream_identity_immutable BEFORE UPDATE ON dialogue_analysis_streams
              WHEN OLD.project_id IS NOT NEW.project_id OR OLD.created_at IS NOT NEW.created_at
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis stream identity is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS dialogue_streams_no_delete BEFORE DELETE ON dialogue_analysis_streams
              BEGIN SELECT RAISE(ABORT,'Dialogue analysis streams are durable projections'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = cx.execute(query, params).fetchone()
        return dict(row) if row else None

    def _assert_project(self, cx: sqlite3.Connection, project_id: str) -> None:
        _id(project_id, "projectId")
        if self._one(cx, "SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise DialogueAnalysisError("dialogue_project_unknown", "dialogue project does not exist", status=404)

    def _validate_source(self, cx: sqlite3.Connection, project_id: str, spans: Sequence[Mapping[str, Any]]) -> None:
        for span in spans:
            if span["projectId"] != project_id:
                raise DialogueAnalysisError("dialogue_evidence_project_mismatch", "dialogue evidence cannot cross projects", status=400)
            version = self._one(
                cx,
                """SELECT m.*,d.id AS document_id,d.content_digest AS document_digest,d.project_id AS document_project
                   FROM manuscript_versions m JOIN source_documents d ON d.id=m.source_document_id
                   WHERE m.id=? AND m.project_id=?""",
                (span["manuscriptVersionId"], project_id),
            )
            if version is None:
                raise DialogueAnalysisError("dialogue_evidence_version_unknown", "dialogue manuscript version is unknown", status=404)
            content = str(version["content"])
            if (
                version["content_digest"] != span["manuscriptDigest"]
                or digest_text(content) != span["manuscriptDigest"]
                or version["document_id"] != span["sourceDocumentId"]
                or version["document_digest"] != span["sourceDocumentDigest"]
                or span["sourceDocumentDigest"] != span["manuscriptDigest"]
                or version["document_project"] != project_id
            ):
                raise DialogueAnalysisError("dialogue_evidence_source_drift", "dialogue source binding failed digest replay")
            chunk = self._one(
                cx,
                "SELECT * FROM chunks WHERE id=? AND project_id=? AND manuscript_version_id=?",
                (span["chunkId"], project_id, span["manuscriptVersionId"]),
            )
            if chunk is None:
                raise DialogueAnalysisError("dialogue_evidence_chunk_unknown", "dialogue evidence chunk is unknown", status=404)
            if (
                chunk["content_digest"] != span["chunkDigest"]
                or digest_text(str(chunk["content"])) != span["chunkDigest"]
                or content[int(chunk["start_offset"]):int(chunk["end_offset"])] != str(chunk["content"])
            ):
                raise DialogueAnalysisError("dialogue_evidence_chunk_drift", "dialogue chunk failed source replay")
            start, end = span["startOffset"], span["endOffset"]
            if start < int(chunk["start_offset"]) or end > int(chunk["end_offset"]):
                raise DialogueAnalysisError("dialogue_evidence_scope_invalid", "dialogue span falls outside its chunk", status=400)
            if content[start:end] != span["quote"]:
                raise DialogueAnalysisError("dialogue_evidence_quote_mismatch", "dialogue quote differs from exact source offsets", status=400)

    def _validate_identity_binding(self, cx: sqlite3.Connection, project_id: str, binding: Mapping[str, Any], *, current: bool) -> None:
        character_id = binding["characterObjectId"]
        if character_id is not None and self._one(
            cx,
            "SELECT id FROM story_objects WHERE id=? AND project_id=? AND object_type='character'",
            (character_id, project_id),
        ) is None:
            raise DialogueAnalysisError("dialogue_character_binding_invalid", "speaker Character binding is not in this project", status=404)
        if binding["aliasId"] is None:
            return
        if self.coreference_store is None:
            raise DialogueAnalysisError("dialogue_coreference_unavailable", "coreference alias binding requires the coreference store", status=409)
        history = self.coreference_store.history(project_id)
        head_index = next(
            (index for index, item in enumerate(history) if item["resolutionId"] == binding["coreferenceHeadResolutionId"]),
            None,
        )
        if head_index is None or history[head_index]["recordDigest"] != binding["coreferenceHeadRecordDigest"]:
            raise DialogueAnalysisError("dialogue_coreference_binding_invalid", "coreference head provenance does not replay", status=409)
        alias = next(
            (
                alias
                for resolution in history[:head_index + 1]
                for alias in resolution["aliases"]
                if alias["aliasId"] == binding["aliasId"]
            ),
            None,
        )
        if alias is None or _digest(alias) != binding["aliasDigest"] or alias["characterObjectId"] != character_id:
            raise DialogueAnalysisError("dialogue_coreference_binding_invalid", "coreference alias identity differs from its sealed binding", status=409)
        if current:
            projection = self.coreference_store.projection(project_id)
            if (
                projection["headResolutionId"] != binding["coreferenceHeadResolutionId"]
                or projection["headRecordDigest"] != binding["coreferenceHeadRecordDigest"]
                or projection["projectionDigest"] != binding["coreferenceProjectionDigest"]
            ):
                raise DialogueAnalysisError("dialogue_coreference_parent_stale", "speaker binding must cite the current coreference projection", status=409)

    def _load(self, project_id: str, cx: sqlite3.Connection | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        connection = cx or self.db.connection
        batch_rows = [dict(row) for row in connection.execute(
            "SELECT * FROM dialogue_analysis_batches WHERE project_id=? ORDER BY batch_number", (project_id,)
        ).fetchall()]
        batches = []
        parent_id = parent_digest = None
        for number, row in enumerate(batch_rows, start=1):
            batch = _validate_batch(json_load(row["record_json"], {}))
            if (
                batch["projectId"] != project_id or batch["batchId"] != row["id"]
                or batch["batchNumber"] != number or batch["batchNumber"] != row["batch_number"]
                or batch["parentBatchId"] != parent_id or batch["parentRecordDigest"] != parent_digest
                or batch["recordDigest"] != row["record_digest"] or batch["commandDigest"] != row["command_digest"]
            ):
                raise DialogueAnalysisError("dialogue_history_invalid", "stored dialogue batch differs from its sealed chain")
            batches.append(batch)
            parent_id, parent_digest = batch["batchId"], batch["recordDigest"]
        revision_rows = [dict(row) for row in connection.execute(
            "SELECT * FROM dialogue_analysis_revisions WHERE project_id=? ORDER BY sequence", (project_id,)
        ).fetchall()]
        revisions = []
        rows_by_batch: dict[str, list[dict[str, Any]]] = {}
        for row in revision_rows:
            revision = _validate_revision(json_load(row["record_json"], {}))
            if (
                revision["projectId"] != project_id or revision["revisionId"] != row["id"]
                or revision["dialogueId"] != row["dialogue_id"] or revision["batchId"] != row["batch_id"]
                or revision["revisionNumber"] != row["revision_number"]
                or revision["recordDigest"] != row["record_digest"] or revision["sourceAnchorKey"] != row["source_anchor_key"]
            ):
                raise DialogueAnalysisError("dialogue_history_invalid", "stored dialogue revision differs from its sealed row")
            self._validate_source(connection, project_id, revision["evidenceSpans"])
            for candidate in revision["speakerCandidates"]:
                if candidate["identityBinding"] is not None:
                    self._validate_identity_binding(connection, project_id, candidate["identityBinding"], current=False)
            revisions.append(revision)
            rows_by_batch.setdefault(revision["batchId"], []).append(revision)
        for batch in batches:
            items = sorted(rows_by_batch.get(batch["batchId"], []), key=lambda item: item["revisionId"])
            if batch["revisionIds"] != [item["revisionId"] for item in items] or batch["revisionRecordDigests"] != [item["recordDigest"] for item in items]:
                raise DialogueAnalysisError("dialogue_history_invalid", "batch revision manifest differs from stored revisions")
        _history_state(batches, revisions)
        return batches, revisions

    @staticmethod
    def _delta(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
        before_dialogues = {item["dialogueId"]: item for item in before["dialogues"]}
        after_dialogues = {item["dialogueId"]: item for item in after["dialogues"]}
        before_views = {item["voiceKey"]: item["viewDigest"] for item in before["voiceViews"]}
        after_views = {item["voiceKey"]: item["viewDigest"] for item in after["voiceViews"]}
        return {
            "addedDialogueIds": sorted(set(after_dialogues) - set(before_dialogues)),
            "revisedDialogueIds": sorted(
                key for key in set(before_dialogues).intersection(after_dialogues)
                if before_dialogues[key]["recordDigest"] != after_dialogues[key]["recordDigest"]
            ),
            "updatedVoiceKeys": sorted(
                key for key in set(before_views).union(after_views) if before_views.get(key) != after_views.get(key)
            ),
        }

    def append_batch(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        project_id = str(_id(project_id, "projectId"))
        checked = validate_dialogue_batch_command(command)
        command_digest = _digest(checked)
        existing = self.db.one("SELECT project_id,command_digest,record_json FROM dialogue_analysis_batches WHERE id=?", (checked["batchId"],))
        if existing is not None:
            if existing["project_id"] != project_id or existing["command_digest"] != command_digest:
                raise DialogueAnalysisError("dialogue_idempotency_conflict", "dialogue batch ID is bound to a different command")
            batch = _validate_batch(json_load(existing["record_json"], {}))
            return {"batch": batch, "projection": self.projection(project_id), "idempotent": True}
        with self.db.transaction() as cx:
            self._assert_project(cx, project_id)
            batches, revisions = self._load(project_id, cx)
            before = _build_projection(project_id, batches, revisions)
            stream = self._one(cx, "SELECT * FROM dialogue_analysis_streams WHERE project_id=?", (project_id,))
            head = batches[-1] if batches else None
            expected = (
                head["batchId"] if head else None,
                head["recordDigest"] if head else None,
                before["projectionDigest"] if head else None,
            )
            supplied = (
                checked["expectedParentBatchId"], checked["expectedParentRecordDigest"], checked["expectedParentProjectionDigest"]
            )
            if supplied != expected:
                raise DialogueAnalysisError("dialogue_parent_conflict", "dialogue batch expected parent is stale")
            if (stream is None and batches) or (stream is not None and (
                stream["head_batch_id"] != expected[0] or stream["head_record_digest"] != expected[1]
                or stream["head_projection_digest"] != before["projectionDigest"]
            )):
                raise DialogueAnalysisError("dialogue_projection_head_drift", "dialogue stream head differs from immutable history")
            state = _history_state(batches, revisions)
            now = utc_now()
            sealed_revisions = []
            for entry in checked["entries"]:
                prior = state["current"].get(entry["dialogueId"])
                if entry["operation"] == "extract":
                    if prior is not None:
                        raise DialogueAnalysisError("dialogue_identity_exists", "extract cannot replace an existing dialogue identity")
                    revision_number = 1
                else:
                    if prior is None or (
                        entry["expectedParentRevisionId"] != prior["revisionId"]
                        or entry["expectedParentRecordDigest"] != prior["recordDigest"]
                    ):
                        raise DialogueAnalysisError("dialogue_revision_parent_conflict", "dialogue reanalysis expected parent is stale")
                    revision_number = prior["revisionNumber"] + 1
                    old_confirmed = _confirmed(prior)
                    new_confirmed = next((item for item in entry["speakerCandidates"] if item["status"] == "confirmed"), None)
                    if entry["provenance"]["actorType"] != "human" and (
                        (old_confirmed or {}).get("recordDigest") != (new_confirmed or {}).get("recordDigest")
                    ):
                        raise DialogueAnalysisError("dialogue_speaker_authority_invalid", "only a human revision may change confirmed speaker identity")
                self._validate_source(cx, project_id, entry["evidenceSpans"])
                for candidate in entry["speakerCandidates"]:
                    if candidate["identityBinding"] is not None:
                        self._validate_identity_binding(cx, project_id, candidate["identityBinding"], current=True)
                utterance = next(span for span in entry["evidenceSpans"] if span["spanId"] == entry["utteranceSpanId"])
                revision = {
                    "schemaVersion": REVISION_VERSION,
                    "revisionId": entry["revisionId"],
                    "dialogueId": entry["dialogueId"],
                    "projectId": project_id,
                    "batchId": checked["batchId"],
                    "revisionNumber": revision_number,
                    "parentRevisionId": entry["expectedParentRevisionId"],
                    "parentRecordDigest": entry["expectedParentRecordDigest"],
                    "operation": entry["operation"],
                    "sourceAnchorKey": _anchor_key(utterance),
                    "utteranceSpanId": entry["utteranceSpanId"],
                    "evidenceSpans": _copy(entry["evidenceSpans"]),
                    "speakerCandidates": _copy(entry["speakerCandidates"]),
                    "subtextClaims": _copy(entry["subtextClaims"]),
                    "statusMoves": _copy(entry["statusMoves"]),
                    "rationale": entry["rationale"],
                    "provenance": _copy(entry["provenance"]),
                    "authority": _copy(AUTHORITY),
                    "truthBoundary": TRUTH_BOUNDARY,
                    "createdAt": now,
                }
                revision["recordDigest"] = _digest(revision)
                sealed_revisions.append(_validate_revision(revision))
            candidate_revisions = [*revisions, *sealed_revisions]
            provisional_batch = {
                "schemaVersion": BATCH_VERSION,
                "batchId": checked["batchId"],
                "projectId": project_id,
                "batchNumber": len(batches) + 1,
                "parentBatchId": expected[0],
                "parentRecordDigest": expected[1],
                "parentProjectionDigest": expected[2],
                "commandDigest": command_digest,
                "revisionIds": sorted(item["revisionId"] for item in sealed_revisions),
                "revisionRecordDigests": [item["recordDigest"] for item in sorted(sealed_revisions, key=lambda item: item["revisionId"])],
                "rationale": checked["rationale"],
                "provenance": _copy(checked["provenance"]),
                "delta": {"addedDialogueIds": [], "revisedDialogueIds": [], "updatedVoiceKeys": []},
                "authority": _copy(AUTHORITY),
                "truthBoundary": TRUTH_BOUNDARY,
                "createdAt": now,
            }
            # Delta does not depend on batch digest, so a temporary sealed head is sufficient.
            provisional_batch["recordDigest"] = _digest(provisional_batch)
            temporary_after = _build_projection(project_id, [*batches, provisional_batch], candidate_revisions)
            provisional_batch["delta"] = self._delta(before, temporary_after)
            provisional_batch["recordDigest"] = _digest({key: val for key, val in provisional_batch.items() if key != "recordDigest"})
            batch = _validate_batch(provisional_batch)
            after = _build_projection(project_id, [*batches, batch], candidate_revisions)
            # Batch digest changes the projection head only; membership delta must remain stable.
            if batch["delta"] != self._delta(before, after):
                raise DialogueAnalysisError("dialogue_delta_invalid", "dialogue incremental projection delta failed replay")
            cx.execute(
                """INSERT INTO dialogue_analysis_batches(
                   id,project_id,batch_number,parent_batch_id,parent_record_digest,command_digest,
                   record_json,record_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (batch["batchId"], project_id, batch["batchNumber"], batch["parentBatchId"], batch["parentRecordDigest"], batch["commandDigest"], json_dump(batch), batch["recordDigest"], batch["provenance"]["actorId"], now),
            )
            for revision in sealed_revisions:
                cx.execute(
                    """INSERT INTO dialogue_analysis_revisions(
                       id,dialogue_id,project_id,batch_id,revision_number,parent_revision_id,source_anchor_key,
                       record_json,record_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (revision["revisionId"], revision["dialogueId"], project_id, batch["batchId"], revision["revisionNumber"], revision["parentRevisionId"], revision["sourceAnchorKey"], json_dump(revision), revision["recordDigest"], now),
                )
            if stream is None:
                cx.execute(
                    "INSERT INTO dialogue_analysis_streams(project_id,head_batch_id,head_record_digest,head_projection_digest,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (project_id, batch["batchId"], batch["recordDigest"], after["projectionDigest"], now, now),
                )
            else:
                cx.execute(
                    "UPDATE dialogue_analysis_streams SET head_batch_id=?,head_record_digest=?,head_projection_digest=?,updated_at=? WHERE project_id=?",
                    (batch["batchId"], batch["recordDigest"], after["projectionDigest"], now, project_id),
                )
            self.db.append_event(
                "dialogue-analysis.batch-appended",
                "dialogue-analysis",
                project_id,
                {
                    "batchId": batch["batchId"], "batchNumber": batch["batchNumber"],
                    "revisionIds": batch["revisionIds"], "revisionRecordDigests": batch["revisionRecordDigests"],
                    "delta": batch["delta"], "projectionDigest": after["projectionDigest"], "authority": _copy(AUTHORITY),
                },
                actor_id=batch["provenance"]["actorId"], correlation_id=project_id, connection=cx,
            )
        return {"batch": batch, "revisions": sealed_revisions, "projection": after, "idempotent": False}

    def history(self, project_id: str) -> dict[str, Any]:
        self._assert_project(self.db.connection, project_id)
        batches, revisions = self._load(project_id)
        return {"batches": batches, "revisions": revisions}

    def projection(self, project_id: str) -> dict[str, Any]:
        self._assert_project(self.db.connection, project_id)
        batches, revisions = self._load(project_id)
        projection = _build_projection(project_id, batches, revisions)
        stream = self.db.one("SELECT * FROM dialogue_analysis_streams WHERE project_id=?", (project_id,))
        if batches:
            if stream is None or (
                stream["head_batch_id"] != projection["headBatchId"]
                or stream["head_record_digest"] != projection["headRecordDigest"]
                or stream["head_projection_digest"] != projection["projectionDigest"]
            ):
                raise DialogueAnalysisError("dialogue_projection_head_drift", "dialogue stream head differs from replayed projection")
        elif stream is not None:
            raise DialogueAnalysisError("dialogue_projection_head_drift", "empty dialogue history cannot have a stream head")
        return projection

    def replay(self, project_id: str) -> dict[str, Any]:
        project_id = str(_id(project_id, "projectId"))
        batch_count = int((self.db.one("SELECT COUNT(*) AS n FROM dialogue_analysis_batches WHERE project_id=?", (project_id,)) or {}).get("n", 0))
        revision_count = int((self.db.one("SELECT COUNT(*) AS n FROM dialogue_analysis_revisions WHERE project_id=?", (project_id,)) or {}).get("n", 0))
        projection = None
        observations = []
        healthy = True
        try:
            self._assert_project(self.db.connection, project_id)
            batches, revisions = self._load(project_id)
            projection = _build_projection(project_id, batches, revisions)
            observations.extend([
                {"code": "linear-version-history", "passed": True, "detail": "Every batch and dialogue revision replayed through immutable parent digests."},
                {"code": "exact-source-spans", "passed": True, "detail": "Every dialogue and analysis evidence span replayed against manuscript and chunk digests."},
                {"code": "speaker-authority", "passed": True, "detail": "Only human-confirmed identities contributed to Character voice views."},
            ])
            stream = self.db.one("SELECT * FROM dialogue_analysis_streams WHERE project_id=?", (project_id,))
            matches = (
                (not batches and stream is None)
                or (
                    batches and stream is not None
                    and stream["head_batch_id"] == projection["headBatchId"]
                    and stream["head_record_digest"] == projection["headRecordDigest"]
                    and stream["head_projection_digest"] == projection["projectionDigest"]
                )
            )
            observations.append({"code": "projection-head", "passed": bool(matches), "detail": "The mutable projection head matches immutable history." if matches else "The mutable projection head drifted from immutable history."})
            healthy = bool(matches)
        except DialogueAnalysisError as error:
            healthy = False
            observations.append({"code": error.code, "passed": False, "detail": str(error)})
        replay = {
            "schemaVersion": REPLAY_VERSION, "projectId": project_id, "healthy": healthy,
            "batchCount": batch_count, "revisionCount": revision_count, "projection": projection,
            "observations": observations, "authority": _copy(AUTHORITY), "truthBoundary": TRUTH_BOUNDARY,
        }
        replay["replayDigest"] = _digest(replay)
        return validate_dialogue_replay(replay)


__all__ = [
    "AUTHORITY", "BATCH_VERSION", "COMMAND_VERSION", "DialogueAnalysisError", "DialogueAnalysisStore",
    "PROJECTION_VERSION", "REPLAY_VERSION", "REVISION_VERSION", "TRUTH_BOUNDARY",
    "validate_dialogue_batch_command", "validate_dialogue_projection", "validate_dialogue_replay",
]
