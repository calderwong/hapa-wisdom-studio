from __future__ import annotations

import copy
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping

from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now


BATCH_SCHEMA_VERSION = "hapa.semantic-output-batch.v1"
REVISION_SCHEMA_VERSION = "hapa.semantic-assertion-revision.v1"
CONTRACT_VERSION = "hapa.avatar-provider-contract.v1"
PROVIDER_RESPONSE_VERSION = "hapa.avatar-provider-response.v1"
ASSERTION_TYPES = {"claim", "relationship", "card-answer"}
TRUTH_STATUSES = {"source-derived", "provider-inference", "human-asserted", "canon-fact", "hypothesis"}
CARD_ANSWER_STATUSES = {"supported", "conflicting", "insufficient-evidence", "not-applicable"}
SUBJECT_KINDS = {"project", "manuscript-version", "chunk", "story-object"}
PLACEHOLDER_VERSIONS = {"unknown", "latest", "unversioned", "n/a", "none"}
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
SEMANTIC_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,199}$")


class SemanticContractError(ValueError):
    def __init__(self, message: str, code: str = "semantic_contract_invalid"):
        super().__init__(message)
        self.code = code


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticContractError(f"{path} must be an object")
    return value


def _exact(value: Any, path: str, required: set[str]) -> dict[str, Any]:
    item = _object(value, path)
    missing = sorted(required - set(item))
    extra = sorted(set(item) - required)
    if missing:
        raise SemanticContractError(f"{path} is missing required fields: {', '.join(missing)}")
    if extra:
        raise SemanticContractError(f"{path} has unsupported fields: {', '.join(extra)}")
    return item


def _text(value: Any, path: str, *, maximum: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SemanticContractError(f"{path} must be a non-empty string")
    if maximum is not None and len(value) > maximum:
        raise SemanticContractError(f"{path} exceeds {maximum} characters")
    return value


def _nullable_text(value: Any, path: str) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum=200)


def _digest(value: Any, path: str) -> str:
    result = _text(value, path)
    if not HEX_64.fullmatch(result):
        raise SemanticContractError(f"{path} must be a lowercase SHA-256 digest")
    return result


def _version(value: Any, path: str) -> str:
    result = _text(value, path)
    if result.strip().lower() in PLACEHOLDER_VERSIONS:
        raise SemanticContractError(f"{path} must be a concrete version")
    return result


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise SemanticContractError(f"{path} must be a number between 0 and 1")
    return float(value)


def _timestamp(value: Any, path: str) -> datetime:
    text = _text(value, path)
    try:
        result = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SemanticContractError(f"{path} must be an ISO-8601 timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise SemanticContractError(f"{path} must include a timezone offset")
    return result


def _versioned_digest(value: Any, path: str) -> None:
    item = _exact(value, path, {"id", "version", "digest"})
    _text(item["id"], f"{path}.id", maximum=200)
    _version(item["version"], f"{path}.version")
    _digest(item["digest"], f"{path}.digest")


def _validate_registry_binding(value: Any, path: str) -> None:
    item = _exact(value, path, {"nodeId", "eventSequence", "recordDigest", "capability"})
    _text(item["nodeId"], f"{path}.nodeId", maximum=200)
    sequence = item["eventSequence"]
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
        raise SemanticContractError(f"{path}.eventSequence must be a non-negative integer")
    _digest(item["recordDigest"], f"{path}.recordDigest")
    capability = _exact(item["capability"], f"{path}.capability", {"id", "version"})
    _text(capability["id"], f"{path}.capability.id", maximum=200)
    _version(capability["version"], f"{path}.capability.version")


def _validate_provenance(value: Any, path: str) -> None:
    item = _exact(
        value,
        path,
        {"contractVersion", "responseSchemaVersion", "invocationId", "identity", "baseState", "executionProvenance"},
    )
    if item["contractVersion"] != CONTRACT_VERSION:
        raise SemanticContractError(f"{path}.contractVersion must be {CONTRACT_VERSION}")
    if item["responseSchemaVersion"] != PROVIDER_RESPONSE_VERSION:
        raise SemanticContractError(f"{path}.responseSchemaVersion must be {PROVIDER_RESPONSE_VERSION}")
    _text(item["invocationId"], f"{path}.invocationId", maximum=200)
    identity = _exact(
        item["identity"],
        f"{path}.identity",
        {"registryAgentId", "registryBinding", "role", "executorProfileId", "executorSessionId"},
    )
    registry_id = _text(identity["registryAgentId"], f"{path}.identity.registryAgentId", maximum=200)
    if registry_id.startswith("role-template:"):
        raise SemanticContractError(f"{path}.identity.registryAgentId must be a resolved identity")
    _validate_registry_binding(identity["registryBinding"], f"{path}.identity.registryBinding")
    for key in ("role", "executorProfileId", "executorSessionId"):
        _text(identity[key], f"{path}.identity.{key}", maximum=200)
    base = _exact(
        item["baseState"],
        f"{path}.baseState",
        {"projectId", "baseVersionId", "acceptedHeadDigest", "evaluationUnitDigest"},
    )
    _text(base["projectId"], f"{path}.baseState.projectId", maximum=200)
    _text(base["baseVersionId"], f"{path}.baseState.baseVersionId", maximum=200)
    _digest(base["acceptedHeadDigest"], f"{path}.baseState.acceptedHeadDigest")
    _digest(base["evaluationUnitDigest"], f"{path}.baseState.evaluationUnitDigest")
    execution = _exact(
        item["executionProvenance"],
        f"{path}.executionProvenance",
        {
            "providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion",
            "promptTemplate", "toolPolicy", "tools", "startedAt", "completedAt",
        },
    )
    for key in ("providerId", "adapterId", "modelId"):
        _text(execution[key], f"{path}.executionProvenance.{key}", maximum=200)
    for key in ("providerVersion", "adapterVersion", "modelVersion"):
        _version(execution[key], f"{path}.executionProvenance.{key}")
    _versioned_digest(execution["promptTemplate"], f"{path}.executionProvenance.promptTemplate")
    _versioned_digest(execution["toolPolicy"], f"{path}.executionProvenance.toolPolicy")
    if not isinstance(execution["tools"], list):
        raise SemanticContractError(f"{path}.executionProvenance.tools must be an array")
    seen_tools: set[tuple[str, str]] = set()
    for index, value in enumerate(execution["tools"]):
        tool_path = f"{path}.executionProvenance.tools[{index}]"
        tool = _exact(value, tool_path, {"id", "version", "invocations", "sideEffects"})
        tool_id = _text(tool["id"], f"{tool_path}.id", maximum=200)
        tool_version = _version(tool["version"], f"{tool_path}.version")
        invocations = tool["invocations"]
        if isinstance(invocations, bool) or not isinstance(invocations, int) or invocations < 0:
            raise SemanticContractError(f"{tool_path}.invocations must be a non-negative integer")
        if tool["sideEffects"] != "none":
            raise SemanticContractError(f"{tool_path}.sideEffects must be none")
        if (tool_id, tool_version) in seen_tools:
            raise SemanticContractError(f"{path}.executionProvenance.tools contains a duplicate version")
        seen_tools.add((tool_id, tool_version))
    started = _timestamp(execution["startedAt"], f"{path}.executionProvenance.startedAt")
    completed = _timestamp(execution["completedAt"], f"{path}.executionProvenance.completedAt")
    if completed < started:
        raise SemanticContractError(f"{path}.executionProvenance.completedAt precedes startedAt")


def _validate_anchor(value: Any, path: str) -> None:
    item = _exact(
        value,
        path,
        {
            "projectId", "manuscriptVersionId", "manuscriptDigest", "chunkId", "chunkDigest", "offsetBasis",
            "startOffset", "endOffset", "quote", "quoteDigest", "truthStatus",
        },
    )
    for key in ("projectId", "manuscriptVersionId", "chunkId"):
        _text(item[key], f"{path}.{key}", maximum=200)
    for key in ("manuscriptDigest", "chunkDigest", "quoteDigest"):
        _digest(item[key], f"{path}.{key}")
    if item["offsetBasis"] != "manuscript-content":
        raise SemanticContractError(f"{path}.offsetBasis must be manuscript-content")
    start, end = item["startOffset"], item["endOffset"]
    if any(isinstance(offset, bool) or not isinstance(offset, int) for offset in (start, end)) or start < 0 or end <= start:
        raise SemanticContractError(f"{path} offsets must be ordered non-negative integers")
    quote = _text(item["quote"], f"{path}.quote")
    if digest_text(quote) != item["quoteDigest"]:
        raise SemanticContractError(f"{path}.quoteDigest does not match quote", "fabricated_anchor")
    if item["truthStatus"] != "source-text":
        raise SemanticContractError(f"{path}.truthStatus must be source-text")


def _validate_assertion(value: Any, path: str) -> None:
    item = _exact(
        value,
        path,
        {
            "semanticId", "assertionType", "parentRevisionId", "subject", "predicate", "statement", "details",
            "truthStatus", "confidence", "alternatives", "evidence", "counterevidence", "providerProvenance",
        },
    )
    semantic_id = _text(item["semanticId"], f"{path}.semanticId", maximum=200)
    if not SEMANTIC_ID.fullmatch(semantic_id):
        raise SemanticContractError(f"{path}.semanticId has an invalid stable identity format")
    if item["assertionType"] not in ASSERTION_TYPES:
        raise SemanticContractError(f"{path}.assertionType is unsupported")
    _nullable_text(item["parentRevisionId"], f"{path}.parentRevisionId")
    subject = _exact(item["subject"], f"{path}.subject", {"kind", "id"})
    if subject["kind"] not in SUBJECT_KINDS:
        raise SemanticContractError(f"{path}.subject.kind is unsupported")
    _text(subject["id"], f"{path}.subject.id", maximum=200)
    _text(item["predicate"], f"{path}.predicate", maximum=200)
    _text(item["statement"], f"{path}.statement")
    if item["truthStatus"] not in TRUTH_STATUSES:
        raise SemanticContractError(f"{path}.truthStatus is unsupported")
    _confidence(item["confidence"], f"{path}.confidence")
    if not isinstance(item["alternatives"], list):
        raise SemanticContractError(f"{path}.alternatives must be an array")
    for index, value in enumerate(item["alternatives"]):
        alt_path = f"{path}.alternatives[{index}]"
        alternative = _exact(value, alt_path, {"statement", "confidence", "truthStatus"})
        _text(alternative["statement"], f"{alt_path}.statement")
        _confidence(alternative["confidence"], f"{alt_path}.confidence")
        if alternative["truthStatus"] not in TRUTH_STATUSES:
            raise SemanticContractError(f"{alt_path}.truthStatus is unsupported")
    for field in ("evidence", "counterevidence"):
        if not isinstance(item[field], list):
            raise SemanticContractError(f"{path}.{field} must be an array")
        for index, anchor in enumerate(item[field]):
            _validate_anchor(anchor, f"{path}.{field}[{index}]")
    _validate_provenance(item["providerProvenance"], f"{path}.providerProvenance")

    assertion_type = item["assertionType"]
    if assertion_type == "claim":
        details = _exact(item["details"], f"{path}.details", {"kind", "claimType"})
        if details["kind"] != "claim":
            raise SemanticContractError(f"{path}.details.kind must match assertionType")
        _text(details["claimType"], f"{path}.details.claimType", maximum=200)
        if not item["evidence"]:
            raise SemanticContractError(f"{path}.evidence must ground a claim")
    elif assertion_type == "relationship":
        details = _exact(
            item["details"], f"{path}.details",
            {"kind", "sourceObjectId", "relationship", "targetObjectId", "direction"},
        )
        if details["kind"] != "relationship":
            raise SemanticContractError(f"{path}.details.kind must match assertionType")
        for key in ("sourceObjectId", "relationship", "targetObjectId"):
            _text(details[key], f"{path}.details.{key}", maximum=200)
        if details["direction"] not in {"directed", "undirected"}:
            raise SemanticContractError(f"{path}.details.direction is unsupported")
        if not item["evidence"]:
            raise SemanticContractError(f"{path}.evidence must ground a relationship")
    else:
        details_path = f"{path}.details"
        details = _object(item["details"], details_path)
        required_details = {
            "kind", "cardId", "cardRevisionId", "status", "answer", "evidenceGap", "applicabilityRationale",
        }
        audit_details = {"answerOrigin", "evidenceValidation"}
        missing = sorted(required_details - set(details))
        extra = sorted(set(details) - required_details - audit_details)
        if missing or extra or bool(set(details) & audit_details) != (audit_details <= set(details)):
            raise SemanticContractError(f"{details_path} does not match the Card-answer contract")
        if details["kind"] != "card-answer":
            raise SemanticContractError(f"{path}.details.kind must match assertionType")
        for key in ("cardId", "cardRevisionId", "answer"):
            _text(details[key], f"{path}.details.{key}")
        _nullable_text(details["evidenceGap"], f"{path}.details.evidenceGap")
        _nullable_text(details["applicabilityRationale"], f"{path}.details.applicabilityRationale")
        status = details["status"]
        if status not in CARD_ANSWER_STATUSES:
            raise SemanticContractError(f"{path}.details.status is unsupported")
        if status == "supported" and not item["evidence"]:
            raise SemanticContractError(f"{path}.evidence is required for a supported Card answer")
        if status == "conflicting" and (not item["evidence"] or not item["counterevidence"]):
            raise SemanticContractError(f"{path} conflicting Card answers require evidence and counterevidence")
        if status == "insufficient-evidence":
            if not details["evidenceGap"] or item["counterevidence"]:
                raise SemanticContractError(f"{path} insufficient-evidence requires an evidenceGap and no counterevidence")
        if status == "not-applicable":
            if not details["applicabilityRationale"] or item["evidence"] or item["counterevidence"]:
                raise SemanticContractError(f"{path} not-applicable requires a rationale and no evidence anchors")
        if "evidenceValidation" in details:
            origin = details["answerOrigin"]
            if origin not in {"provider-output", "trusted-evidence-quarantine"}:
                raise SemanticContractError(f"{details_path}.answerOrigin is unsupported")
            validation = _exact(
                details["evidenceValidation"],
                f"{details_path}.evidenceValidation",
                {
                    "disposition", "providerAnswerDigest", "answerAuditDigest", "rejectedEvidenceCount",
                    "reasonCodes", "rejectionReasonCounts",
                },
            )
            if validation["disposition"] not in {"accepted", "quarantined"}:
                raise SemanticContractError(f"{details_path}.evidenceValidation.disposition is unsupported")
            _digest(validation["providerAnswerDigest"], f"{details_path}.evidenceValidation.providerAnswerDigest")
            _digest(validation["answerAuditDigest"], f"{details_path}.evidenceValidation.answerAuditDigest")
            rejected = validation["rejectedEvidenceCount"]
            if isinstance(rejected, bool) or not isinstance(rejected, int) or rejected < 0:
                raise SemanticContractError(
                    f"{details_path}.evidenceValidation.rejectedEvidenceCount must be a non-negative integer"
                )
            if not isinstance(validation["reasonCodes"], list):
                raise SemanticContractError(f"{details_path}.evidenceValidation.reasonCodes must be an array")
            reasons: list[str] = []
            for index, reason in enumerate(validation["reasonCodes"]):
                reasons.append(_text(
                    reason,
                    f"{details_path}.evidenceValidation.reasonCodes[{index}]",
                    maximum=200,
                ))
            if reasons != sorted(set(reasons)):
                raise SemanticContractError(f"{details_path}.evidenceValidation.reasonCodes must be sorted and unique")
            reason_counts = validation["rejectionReasonCounts"]
            if not isinstance(reason_counts, dict):
                raise SemanticContractError(
                    f"{details_path}.evidenceValidation.rejectionReasonCounts must be an object"
                )
            counted = 0
            for reason, count in reason_counts.items():
                _text(reason, f"{details_path}.evidenceValidation.rejectionReasonCounts key", maximum=200)
                if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                    raise SemanticContractError(
                        f"{details_path}.evidenceValidation rejection counts must be positive integers"
                    )
                counted += count
            if sorted(reason_counts) != reasons or counted != rejected:
                raise SemanticContractError(f"{details_path}.evidenceValidation rejection accounting is invalid")
            if validation["disposition"] == "accepted":
                if origin != "provider-output" or rejected != 0 or reasons:
                    raise SemanticContractError(f"{details_path} accepted evidence validation is inconsistent")
            elif (
                origin != "trusted-evidence-quarantine"
                or rejected < 1
                or not reasons
                or status != "insufficient-evidence"
                or item["evidence"]
                or item["counterevidence"]
            ):
                raise SemanticContractError(f"{details_path} quarantined evidence validation is inconsistent")


def validate_semantic_batch(value: Mapping[str, Any]) -> dict[str, Any]:
    batch = _copy(value)
    item = _exact(batch, "batch", {"schemaVersion", "batchId", "projectId", "manuscriptVersionId", "runId", "assertions"})
    if item["schemaVersion"] != BATCH_SCHEMA_VERSION:
        raise SemanticContractError(f"batch.schemaVersion must be {BATCH_SCHEMA_VERSION}")
    for key in ("batchId", "projectId", "manuscriptVersionId"):
        _text(item[key], f"batch.{key}", maximum=200)
    _nullable_text(item["runId"], "batch.runId")
    if not isinstance(item["assertions"], list) or not item["assertions"]:
        raise SemanticContractError("batch.assertions must contain at least one assertion")
    seen: set[str] = set()
    for index, assertion in enumerate(item["assertions"]):
        _validate_assertion(assertion, f"batch.assertions[{index}]")
        semantic_id = assertion["semanticId"]
        if semantic_id in seen:
            raise SemanticContractError(f"batch.assertions contains duplicate semanticId {semantic_id}")
        seen.add(semantic_id)
    return batch


def _identity_signature(assertion: Mapping[str, Any]) -> dict[str, Any]:
    """Fields that define the enduring assertion rather than one revision."""
    details = assertion["details"]
    signature: dict[str, Any] = {
        "assertionType": assertion["assertionType"],
        "subject": assertion["subject"],
        "predicate": assertion["predicate"],
    }
    if assertion["assertionType"] == "claim":
        signature["claimType"] = details["claimType"]
    elif assertion["assertionType"] == "relationship":
        signature["relationship"] = {
            key: details[key]
            for key in ("sourceObjectId", "relationship", "targetObjectId", "direction")
        }
    else:
        signature["cardId"] = details["cardId"]
    return signature


class SemanticStore:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...]) -> sqlite3.Row | None:
        return cx.execute(query, params).fetchone()

    def _validate_anchor_in_database(
        self,
        cx: sqlite3.Connection,
        anchor: Mapping[str, Any],
        project_id: str,
        version: sqlite3.Row,
    ) -> None:
        if anchor["projectId"] != project_id:
            raise SemanticContractError("evidence anchor crosses project boundary", "cross_project_anchor")
        if anchor["manuscriptVersionId"] != version["id"]:
            raise SemanticContractError("evidence anchor references the wrong manuscript version", "wrong_version_anchor")
        if anchor["manuscriptDigest"] != version["content_digest"]:
            raise SemanticContractError("evidence anchor manuscript digest is stale or fabricated", "fabricated_anchor")
        chunk = self._one(cx, "SELECT * FROM chunks WHERE id=?", (anchor["chunkId"],))
        if not chunk:
            raise SemanticContractError("evidence anchor references an unknown chunk", "fabricated_anchor")
        if chunk["project_id"] != project_id:
            raise SemanticContractError("evidence chunk crosses project boundary", "cross_project_anchor")
        if chunk["manuscript_version_id"] != version["id"]:
            raise SemanticContractError("evidence chunk belongs to the wrong manuscript version", "wrong_version_anchor")
        if anchor["chunkDigest"] != chunk["content_digest"]:
            raise SemanticContractError("evidence anchor chunk digest is stale or fabricated", "fabricated_anchor")
        start, end, quote = anchor["startOffset"], anchor["endOffset"], anchor["quote"]
        local_start, local_end = start - chunk["start_offset"], end - chunk["start_offset"]
        if start < chunk["start_offset"] or end > chunk["end_offset"]:
            raise SemanticContractError("evidence offsets fall outside the declared chunk", "fabricated_anchor")
        if end > len(version["content"]) or version["content"][start:end] != quote:
            raise SemanticContractError("evidence quote does not match manuscript offsets", "fabricated_anchor")
        if local_start < 0 or local_end > len(chunk["content"]) or chunk["content"][local_start:local_end] != quote:
            raise SemanticContractError("evidence quote does not match chunk offsets", "fabricated_anchor")

    def _validate_subject(self, cx: sqlite3.Connection, subject: Mapping[str, Any], project_id: str, version_id: str) -> None:
        kind, subject_id = subject["kind"], subject["id"]
        if kind == "project":
            valid = subject_id == project_id
        elif kind == "manuscript-version":
            valid = subject_id == version_id
        elif kind == "chunk":
            row = self._one(cx, "SELECT project_id,manuscript_version_id FROM chunks WHERE id=?", (subject_id,))
            valid = bool(row and row["project_id"] == project_id and row["manuscript_version_id"] == version_id)
        else:
            row = self._one(cx, "SELECT project_id FROM story_objects WHERE id=?", (subject_id,))
            valid = bool(row and row["project_id"] == project_id)
        if not valid:
            raise SemanticContractError("assertion subject crosses project or manuscript boundary", "cross_project_subject")

    def _validate_database_contract(self, cx: sqlite3.Connection, batch: Mapping[str, Any]) -> sqlite3.Row:
        project = self._one(cx, "SELECT * FROM projects WHERE id=?", (batch["projectId"],))
        if not project:
            raise SemanticContractError("batch.projectId does not exist", "unknown_project")
        version = self._one(cx, "SELECT * FROM manuscript_versions WHERE id=?", (batch["manuscriptVersionId"],))
        if not version or version["project_id"] != batch["projectId"]:
            raise SemanticContractError("batch manuscript version does not belong to the project", "wrong_version_anchor")
        if self._one(cx, "SELECT id FROM semantic_batches WHERE id=?", (batch["batchId"],)):
            raise SemanticContractError("batchId has already been appended", "duplicate_batch")
        if batch["runId"] is not None:
            run = self._one(cx, "SELECT project_id FROM analysis_runs WHERE id=?", (batch["runId"],))
            if not run or run["project_id"] != batch["projectId"]:
                raise SemanticContractError("runId does not belong to the project", "cross_project_run")
        head = self._one(cx, "SELECT content_digest FROM manuscript_versions WHERE id=?", (project["current_manuscript_version_id"],))
        if not head:
            raise SemanticContractError("project has no accepted manuscript head", "missing_accepted_head")
        version_chunks = cx.execute(
            "SELECT content_digest FROM chunks WHERE manuscript_version_id=?", (version["id"],)
        ).fetchall()
        allowed_evaluation_digests = {version["content_digest"], *(row["content_digest"] for row in version_chunks)}
        for assertion in batch["assertions"]:
            provenance = assertion["providerProvenance"]
            base = provenance["baseState"]
            if base["projectId"] != batch["projectId"]:
                raise SemanticContractError("provider base state crosses project boundary", "cross_project_anchor")
            if base["baseVersionId"] != version["id"]:
                raise SemanticContractError("provider base state references the wrong manuscript version", "wrong_version_anchor")
            if base["acceptedHeadDigest"] != head["content_digest"]:
                raise SemanticContractError("provider base state is stale relative to the accepted head", "stale_base_state")
            if base["evaluationUnitDigest"] not in allowed_evaluation_digests:
                raise SemanticContractError("provider evaluation unit is not an exact manuscript or chunk digest", "fabricated_anchor")
            self._validate_subject(cx, assertion["subject"], batch["projectId"], version["id"])
            for field in ("evidence", "counterevidence"):
                for anchor in assertion[field]:
                    self._validate_anchor_in_database(cx, anchor, batch["projectId"], version)
            details = assertion["details"]
            if assertion["assertionType"] == "relationship":
                for key in ("sourceObjectId", "targetObjectId"):
                    obj = self._one(cx, "SELECT project_id FROM story_objects WHERE id=?", (details[key],))
                    if not obj or obj["project_id"] != batch["projectId"]:
                        raise SemanticContractError("relationship endpoint crosses project boundary", "cross_project_subject")
                if assertion["subject"] != {"kind": "story-object", "id": details["sourceObjectId"]}:
                    raise SemanticContractError("relationship subject must equal its sourceObjectId")
            elif assertion["assertionType"] == "card-answer":
                card = self._one(cx, "SELECT id FROM cards WHERE id=?", (details["cardId"],))
                revision = self._one(cx, "SELECT card_id FROM card_revisions WHERE id=?", (details["cardRevisionId"],))
                if not card or not revision or revision["card_id"] != details["cardId"]:
                    raise SemanticContractError("Card answer references an unknown or mismatched Card revision", "wrong_card_revision")
            current = self._one(cx, "SELECT * FROM semantic_assertions WHERE id=?", (assertion["semanticId"],))
            supplied_parent = assertion["parentRevisionId"]
            if current:
                if current["project_id"] != batch["projectId"]:
                    raise SemanticContractError("semantic identity belongs to another project", "cross_project_identity")
                if current["assertion_type"] != assertion["assertionType"]:
                    raise SemanticContractError("semantic identity cannot change assertion type", "identity_type_conflict")
                if supplied_parent != current["current_revision_id"]:
                    raise SemanticContractError("parentRevisionId is stale; semantic revisions must be linear", "stale_parent")
                prior = self._one(
                    cx,
                    "SELECT payload_json FROM semantic_assertion_revisions WHERE id=?",
                    (current["current_revision_id"],),
                )
                if not prior or _identity_signature(json_load(prior["payload_json"], {})) != _identity_signature(assertion):
                    raise SemanticContractError(
                        "semantic identity fields cannot change across revisions",
                        "identity_signature_conflict",
                    )
            elif supplied_parent is not None:
                raise SemanticContractError("a new semantic identity must have parentRevisionId null", "stale_parent")
        return version

    def validate_batch(self, value: Mapping[str, Any]) -> dict[str, Any]:
        """Run structural and database-bound validation without durable writes."""
        batch = validate_semantic_batch(value)
        payload_digest = digest_text(json_dump(batch))
        existing = self.db.one(
            "SELECT payload_digest FROM semantic_batches WHERE id=?",
            (batch["batchId"],),
        )
        if existing is not None:
            if existing["payload_digest"] != payload_digest:
                raise SemanticContractError(
                    "semantic batch identity has conflicting payload",
                    "identity_signature_conflict",
                )
            return {
                "schemaVersion": "hapa.semantic-output-validation.v1",
                "valid": True,
                "batchId": batch["batchId"],
                "projectId": batch["projectId"],
                "manuscriptVersionId": batch["manuscriptVersionId"],
                "assertionCount": len(batch["assertions"]),
                "payloadDigest": payload_digest,
                "writePerformed": False,
            }
        with self.db.transaction() as cx:
            self._validate_database_contract(cx, batch)
        return {
            "schemaVersion": "hapa.semantic-output-validation.v1",
            "valid": True,
            "batchId": batch["batchId"],
            "projectId": batch["projectId"],
            "manuscriptVersionId": batch["manuscriptVersionId"],
            "assertionCount": len(batch["assertions"]),
            "payloadDigest": payload_digest,
            "writePerformed": False,
        }

    def append_batch(self, value: Mapping[str, Any], actor_id: str = "system:semantic-distiller") -> dict[str, Any]:
        batch = validate_semantic_batch(value)
        actor_id = _text(actor_id, "actorId", maximum=200)
        payload_digest = digest_text(json_dump(batch))
        existing = self.db.one(
            "SELECT payload_digest FROM semantic_batches WHERE id=?",
            (batch["batchId"],),
        )
        if existing is not None:
            if existing["payload_digest"] != payload_digest:
                raise SemanticContractError(
                    "semantic batch identity has conflicting payload",
                    "identity_signature_conflict",
                )
            replay = self.append_result(batch["batchId"])
            if replay["revisionCount"] != len(batch["assertions"]):
                raise SemanticContractError(
                    "stored semantic batch has incomplete revision materialization",
                    "semantic_store_incomplete",
                )
            return replay
        revision_results: list[dict[str, Any]] = []
        event_ids: list[str] = []
        with self.db.transaction() as cx:
            version = self._validate_database_contract(cx, batch)
            now = utc_now()
            cx.execute(
                """INSERT INTO semantic_batches(
                   id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (
                    batch["batchId"], batch["projectId"], batch["manuscriptVersionId"], batch["runId"],
                    payload_digest, actor_id, now,
                ),
            )
            for assertion in batch["assertions"]:
                current = self._one(cx, "SELECT * FROM semantic_assertions WHERE id=?", (assertion["semanticId"],))
                if current:
                    previous = self._one(cx, "SELECT revision_number FROM semantic_assertion_revisions WHERE id=?", (current["current_revision_id"],))
                    revision_number = int(previous["revision_number"]) + 1
                    event_type = "semantic-assertion.revised"
                else:
                    revision_number = 1
                    event_type = "semantic-assertion.created"
                    cx.execute(
                        """INSERT INTO semantic_assertions(
                           id,project_id,assertion_type,current_revision_id,created_at,updated_at)
                           VALUES(?,?,?,?,?,?)""",
                        (assertion["semanticId"], batch["projectId"], assertion["assertionType"], None, now, now),
                    )
                revision_id = new_id("semrev")
                payload_json = json_dump(assertion)
                payload_digest = digest_text(payload_json)
                cx.execute(
                    """INSERT INTO semantic_assertion_revisions(
                       id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,payload_json,
                       payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        revision_id, assertion["semanticId"], revision_number, assertion["parentRevisionId"],
                        batch["batchId"], version["id"], payload_json, payload_digest, assertion["truthStatus"],
                        assertion["confidence"], assertion["providerProvenance"]["invocationId"], actor_id, now,
                    ),
                )
                cx.execute(
                    "UPDATE semantic_assertions SET current_revision_id=?,updated_at=? WHERE id=?",
                    (revision_id, now, assertion["semanticId"]),
                )
                event_payload = {
                    "revisionId": revision_id,
                    "revisionNumber": revision_number,
                    "parentRevisionId": assertion["parentRevisionId"],
                    "batchId": batch["batchId"],
                    "manuscriptVersionId": version["id"],
                    "assertionType": assertion["assertionType"],
                    "truthStatus": assertion["truthStatus"],
                    "payloadDigest": payload_digest,
                    "providerInvocationId": assertion["providerProvenance"]["invocationId"],
                }
                if assertion["assertionType"] == "card-answer" and "evidenceValidation" in assertion["details"]:
                    event_payload["cardId"] = assertion["details"]["cardId"]
                    event_payload["cardRevisionId"] = assertion["details"]["cardRevisionId"]
                    event_payload["answerOrigin"] = assertion["details"]["answerOrigin"]
                    event_payload["evidenceValidation"] = _copy(assertion["details"]["evidenceValidation"])
                event_id = self.db.append_event(
                    event_type,
                    "semantic-assertion",
                    assertion["semanticId"],
                    event_payload,
                    actor_id=actor_id,
                    causation_id=batch["runId"],
                    correlation_id=batch["batchId"],
                    connection=cx,
                )
                event_ids.append(event_id)
                revision_results.append(
                    self._revision_document(assertion, {
                        "id": revision_id,
                        "revision_number": revision_number,
                        "batch_id": batch["batchId"],
                        "manuscript_version_id": version["id"],
                        "payload_digest": payload_digest,
                        "actor_id": actor_id,
                        "created_at": now,
                    })
                )
        return {
            "schemaVersion": "hapa.semantic-output-append-result.v1",
            "batchId": batch["batchId"],
            "projectId": batch["projectId"],
            "manuscriptVersionId": batch["manuscriptVersionId"],
            "revisionCount": len(revision_results),
            "revisions": revision_results,
            "eventIds": event_ids,
        }

    def append_result(self, batch_id: str) -> dict[str, Any]:
        """Reconstruct the immutable append result for an already stored batch."""

        batch_id = _text(batch_id, "batchId", maximum=300)
        batch = self.db.one(
            "SELECT project_id,manuscript_version_id FROM semantic_batches WHERE id=?",
            (batch_id,),
        )
        if batch is None:
            raise SemanticContractError("semantic batch does not exist", "semantic_batch_missing")
        revision_rows = self.db.all(
            """SELECT * FROM semantic_assertion_revisions
               WHERE batch_id=? ORDER BY rowid""",
            (batch_id,),
        )
        return {
            "schemaVersion": "hapa.semantic-output-append-result.v1",
            "batchId": batch_id,
            "projectId": batch["project_id"],
            "manuscriptVersionId": batch["manuscript_version_id"],
            "revisionCount": len(revision_rows),
            "revisions": [self._row_document(row) for row in revision_rows],
            "eventIds": [
                row["id"]
                for row in self.db.all(
                    "SELECT id FROM events WHERE correlation_id=? ORDER BY sequence",
                    (batch_id,),
                )
            ],
        }

    @staticmethod
    def _revision_document(payload: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": REVISION_SCHEMA_VERSION,
            **_copy(payload),
            "revisionId": row["id"],
            "revisionNumber": int(row["revision_number"]),
            "batchId": row["batch_id"],
            "manuscriptVersionId": row["manuscript_version_id"],
            "payloadDigest": row["payload_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def _row_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return self._revision_document(json_load(row["payload_json"], {}), row)

    def get(
        self,
        semantic_id: str,
        revision_id: str | None = None,
        *,
        project_id: str | None = None,
    ) -> dict[str, Any] | None:
        project_clause = " AND a.project_id=?" if project_id else ""
        params: tuple[Any, ...]
        if revision_id is None:
            params = (semantic_id, project_id) if project_id else (semantic_id,)
            row = self.db.one(
                """SELECT r.* FROM semantic_assertions a
                   JOIN semantic_assertion_revisions r ON r.id=a.current_revision_id WHERE a.id=?""" + project_clause,
                params,
            )
        else:
            params = (semantic_id, revision_id, project_id) if project_id else (semantic_id, revision_id)
            row = self.db.one(
                """SELECT r.* FROM semantic_assertion_revisions r
                   JOIN semantic_assertions a ON a.id=r.semantic_id
                   WHERE r.semantic_id=? AND r.id=?""" + project_clause,
                params,
            )
        return self._row_document(row) if row else None

    def history(self, semantic_id: str, *, project_id: str | None = None) -> list[dict[str, Any]]:
        project_clause = " AND a.project_id=?" if project_id else ""
        params = (semantic_id, project_id) if project_id else (semantic_id,)
        return [
            self._row_document(row)
            for row in self.db.all(
                """SELECT r.* FROM semantic_assertion_revisions r
                   JOIN semantic_assertions a ON a.id=r.semantic_id
                   WHERE r.semantic_id=?""" + project_clause + " ORDER BY r.revision_number",
                params,
            )
        ]

    def list(
        self,
        project_id: str,
        assertion_type: str | None = None,
        *,
        current_only: bool = True,
    ) -> list[dict[str, Any]]:
        if assertion_type is not None and assertion_type not in ASSERTION_TYPES:
            raise SemanticContractError("assertion_type is unsupported")
        params: list[Any] = [project_id]
        type_clause = ""
        if assertion_type:
            type_clause = " AND a.assertion_type=?"
            params.append(assertion_type)
        if current_only:
            query = (
                "SELECT r.* FROM semantic_assertions a JOIN semantic_assertion_revisions r "
                "ON r.id=a.current_revision_id WHERE a.project_id=?" + type_clause + " ORDER BY a.assertion_type,a.id"
            )
        else:
            query = (
                "SELECT r.* FROM semantic_assertions a JOIN semantic_assertion_revisions r "
                "ON r.semantic_id=a.id WHERE a.project_id=?" + type_clause + " ORDER BY a.assertion_type,a.id,r.revision_number"
            )
        return [self._row_document(row) for row in self.db.all(query, tuple(params))]
