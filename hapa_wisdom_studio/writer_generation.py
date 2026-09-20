from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol, Sequence

from .artifact_store import ContentArtifactStore
from .branch_diff import (
    BranchDiffError,
    BranchDiffStore,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .patch_preview import PatchPreviewError, PatchPreviewStore
from .separation_of_duty import (
    SeparationOfDutyError,
    require_human_acceptance_actor,
    validate_separation_of_duty_chain,
)


STORE_VERSION = "hapa-writer-generation-store/1.0.0"
COMMAND_VERSION = "hapa.writer-generation-command.v1"
REQUEST_VERSION = "hapa.writer-generation-request.v1"
PROVIDER_RESULT_VERSION = "hapa.writer-generation-provider-result.v1"
INVOCATION_VERSION = "hapa.writer-generation-provider-invocation.v1"
RUN_VERSION = "hapa.writer-generation-run.v1"
VARIANT_VERSION = "hapa.writer-generation-variant.v1"
COMPLETION_VERSION = "hapa.writer-generation-completion.v1"
REPLAY_VERSION = "hapa.writer-generation-replay.v1"
RECOVERY_VERSION = "hapa.writer-generation-recovery.v1"
TEMPLATE_VERSION = "hapa.writer-generation-template.v1"
GENERATOR_ID = "hapa-bounded-writer-generator"
GENERATOR_VERSION = "1.0.0"
CAPABILITY = {"id": "wisdom.writer.generate-bounded-variants", "version": GENERATOR_VERSION}
PROMPT_ID = "wisdom-bounded-writer-generation"
PROMPT_VERSION = "1.0.1"
PROMPT_TEXT = (
    "Generate distinct prose alternatives only for the numbered editable span slots. Use the accepted "
    "Wisdom Card transaction and its sealed Card guidance. Return exactly the requested number of variants "
    "and exactly one replacement for every slot. Preserve every protected invariant and intentional ambiguity; "
    "cite one supplied verbatim guard anchor for each preservation claim. Do not output offsets, stable artifact "
    "identities, manuscript text outside a slot, state changes, canon claims, acceptance claims, Avatar claims, "
    "or tool calls. Use every field in RESULT_SCHEMA exactly as named: do not abbreviate a span edit as slot or "
    "replacement, and do not omit the title, summary, rationale, invariantAssessments, or ambiguityAssessments. "
    "The trusted host reconstructs and verifies each candidate. Return only the closed JSON result."
)
TRUTH_BOUNDARY = (
    "A current, separately verified provider-model proposed prose inside exact human-reviewed span permissions. "
    "Trusted reconstruction proves scope and verbatim guard preservation only. Literary quality, semantic "
    "invariant preservation, ambiguity preservation, continuity, acceptance, and canon remain unverified; no "
    "Avatar participated unless a separate executor-proof record says so."
)
AUTHORITY = {
    "outputDisposition": "inert-peer-branch-variants",
    "proposalOnly": True,
    "mergeAllowed": False,
    "applyAllowed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanDecisionRequired": True,
    "independentEvaluationRequired": True,
    "avatarParticipation": "not-invoked",
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_MODEL_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_SPANS = 512
_MAX_VARIANTS = 3
_MAX_GUARDS = 128
_MAX_ANCHORS_PER_GUARD = 16
_MAX_REPLACEMENT_CHARS = 500_000
_MAX_TOTAL_REPLACEMENT_CHARS = 1_000_000
_MAX_CONTEXT_CHARS = 2_000


class WriterGenerationError(ValueError):
    """A bounded writer-generation contract failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.details = _copy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": _copy(self.details),
        }


class WriterGenerationProvider(Protocol):
    def writer_generation_provenance(
        self,
        *,
        invocation_id: str,
        requested_at: str,
        allow_test: bool = False,
    ) -> Mapping[str, Any]: ...

    def invoke_writer_generation(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> Mapping[str, Any]: ...


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    material = value if isinstance(value, str) else json_dump(value)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any], field: str = "recordDigest") -> str:
    return _digest({key: _copy(item) for key, item in value.items() if key != field})


def _closed(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise WriterGenerationError("writer_generation_contract_invalid", f"{path} must be an object", status=400)
    item = dict(value)
    missing = sorted(fields - set(item))
    extra = sorted(set(item) - fields)
    if missing or extra:
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if extra:
            detail.append("unsupported " + ", ".join(extra))
        raise WriterGenerationError(
            "writer_generation_contract_invalid",
            f"{path} does not match its closed contract ({'; '.join(detail)})",
            status=400,
        )
    return item


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must be a bounded identifier", status=400,
        )
    return value


def _model_identifier(value: Any, path: str) -> str:
    """Accept opaque provider model names without accepting filesystem paths."""

    if (
        not isinstance(value, str)
        or not _MODEL_IDENTIFIER_RE.fullmatch(value)
        or value.startswith("/")
        or value.endswith("/")
        or "//" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise WriterGenerationError(
            "writer_generation_contract_invalid",
            f"{path} must be a bounded provider model identifier",
            status=400,
        )
    return value


def _text(
    value: Any,
    path: str,
    *,
    maximum: int = 20_000,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()) or len(value) > maximum:
        qualifier = "text" if allow_empty else "non-empty text"
        raise WriterGenerationError(
            "writer_generation_contract_invalid",
            f"{path} must be bounded {qualifier}",
            status=400,
        )
    return value


def _digest_value(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must be a SHA-256 digest", status=400,
        )
    return value


def _timestamp(value: Any, path: str) -> str:
    result = _text(value, path, maximum=100)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must be an ISO-8601 timestamp", status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must include a timezone", status=400,
        )
    return result


def _integer(value: Any, path: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise WriterGenerationError(
            "writer_generation_contract_invalid",
            f"{path} must be an integer from {minimum} through {maximum}",
            status=400,
        )
    return value


def _string_array(value: Any, path: str, *, maximum: int = 128) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must be a bounded text array", status=400,
        )
    result = [_text(item, f"{path}[{index}]", maximum=4_000) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise WriterGenerationError(
            "writer_generation_contract_invalid", f"{path} must not contain duplicates", status=400,
        )
    return result


def writer_generation_prompt_template() -> dict[str, str]:
    return {"id": PROMPT_ID, "version": PROMPT_VERSION, "digest": digest_text(PROMPT_TEXT)}


def writer_generation_model_result_schema(
    request: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Closed raw provider shape. Trusted IDs, offsets, and digests are host-owned."""

    checked = validate_writer_generation_request(request) if request is not None else None
    variant_count = checked["constraints"]["variantCount"] if checked else None
    span_count = len(checked["allowedSpans"]) if checked else None
    invariant_count = len(checked["constraints"]["invariants"]) if checked else None
    ambiguity_count = len(checked["constraints"]["intentionalAmbiguities"]) if checked else None

    def assessment_array(exact_count: int | None) -> dict[str, Any]:
        value: dict[str, Any] = {
            "type": "array",
            "maxItems": _MAX_GUARDS if exact_count is None else exact_count,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["guardOrdinal", "status", "evidenceQuote"],
                "properties": {
                    "guardOrdinal": {"type": "integer", "minimum": 1, "maximum": _MAX_GUARDS},
                    "status": {"const": "claimed-preserved"},
                    "evidenceQuote": {"type": "string", "minLength": 1, "maxLength": 20_000},
                },
            },
        }
        if exact_count is not None:
            value["minItems"] = exact_count
        return value

    span_edits: dict[str, Any] = {
        "type": "array",
        "minItems": 1,
        "maxItems": _MAX_SPANS if span_count is None else span_count,
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["spanOrdinal", "replacementText", "rationale"],
            "properties": {
                "spanOrdinal": {"type": "integer", "minimum": 1, "maximum": _MAX_SPANS},
                "replacementText": {"type": "string", "maxLength": _MAX_REPLACEMENT_CHARS},
                "rationale": {"type": "string", "minLength": 1, "maxLength": 4_000},
            },
        },
    }
    if span_count is not None:
        span_edits["minItems"] = span_count

    variants: dict[str, Any] = {
        "type": "array",
        "minItems": 1 if variant_count is None else variant_count,
        "maxItems": _MAX_VARIANTS if variant_count is None else variant_count,
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "variantKey", "title", "summary", "spanEdits",
                "invariantAssessments", "ambiguityAssessments",
            ],
            "properties": {
                "variantKey": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 240,
                    "pattern": r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$",
                },
                "title": {"type": "string", "minLength": 1, "maxLength": 500},
                "summary": {"type": "string", "minLength": 1, "maxLength": 4_000},
                "spanEdits": span_edits,
                "invariantAssessments": assessment_array(invariant_count),
                "ambiguityAssessments": assessment_array(ambiguity_count),
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schemaVersion", "requestId", "variants"],
        "properties": {
            "schemaVersion": {"const": PROVIDER_RESULT_VERSION},
            "requestId": {"const": checked["requestId"]} if checked else {"type": "string"},
            "variants": variants,
        },
    }


def writer_generation_model_prompt(request: Mapping[str, Any]) -> str:
    checked = validate_writer_generation_request(request)
    return PROMPT_TEXT + "\n\nBOUNDED REQUEST JSON:\n" + json.dumps(
        checked, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ) + "\n\nRESULT_SCHEMA:\n" + json.dumps(
        writer_generation_model_result_schema(checked),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _request_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy(value) for key, value in request.items() if key != "requestDigest"}


def _validate_execution(value: Any, path: str = "execution") -> dict[str, Any]:
    item = _closed(
        value,
        {
            "invocationId", "providerId", "providerVersion", "adapterId", "adapterVersion",
            "modelId", "modelVersion", "promptTemplate", "requestedAt",
        },
        path,
    )
    prompt = _closed(item["promptTemplate"], {"id", "version", "digest"}, f"{path}.promptTemplate")
    expected_prompt = writer_generation_prompt_template()
    if prompt != expected_prompt:
        raise WriterGenerationError(
            "writer_generation_verification_mismatch",
            f"{path}.promptTemplate does not match the writer-generation template",
            status=409,
        )
    for field in (
        "invocationId", "providerId", "providerVersion", "adapterId", "adapterVersion", "modelVersion",
    ):
        _identifier(item[field], f"{path}.{field}")
    _model_identifier(item["modelId"], f"{path}.modelId")
    _timestamp(item["requestedAt"], f"{path}.requestedAt")
    return _copy(item)


def validate_writer_generation_command(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "generationId", "requestId", "idempotencyKey",
            "revisionTransactionId", "acceptedProposalId", "patchPreviewProposalId",
            "patchPreviewRevisionId", "expectedPatchPreviewRecordDigest",
            "expectedHeadVersionId", "expectedHeadDigest", "generationOperation",
            "variantCount", "intent", "invariantBindings", "intentionalAmbiguities",
        },
        "command",
    )
    if item["schemaVersion"] != COMMAND_VERSION:
        raise WriterGenerationError("writer_generation_contract_invalid", "command.schemaVersion is unsupported", status=400)
    for field in (
        "generationId", "requestId", "idempotencyKey", "revisionTransactionId", "acceptedProposalId",
        "patchPreviewProposalId", "patchPreviewRevisionId", "expectedHeadVersionId",
    ):
        _identifier(item[field], f"command.{field}")
    for field in ("expectedPatchPreviewRecordDigest", "expectedHeadDigest"):
        _digest_value(item[field], f"command.{field}")
    if item["generationOperation"] != "modular-patch":
        raise WriterGenerationError(
            "writer_generation_operation_forbidden", "generationOperation must be modular-patch", status=403,
        )
    _integer(item["variantCount"], "command.variantCount", 1, _MAX_VARIANTS)
    _text(item["intent"], "command.intent", maximum=8_000)
    for field, descriptor in (("invariantBindings", "statement"), ("intentionalAmbiguities", "description")):
        guards = item[field]
        if not isinstance(guards, list) or len(guards) > _MAX_GUARDS:
            raise WriterGenerationError(
                "writer_generation_contract_invalid", f"command.{field} must be a bounded array", status=400,
            )
        identifiers: set[str] = set()
        for index, raw in enumerate(guards):
            guard_fields = {"guardId", descriptor, "anchors"}
            guard = _closed(raw, guard_fields, f"command.{field}[{index}]")
            guard_id = _identifier(guard["guardId"], f"command.{field}[{index}].guardId")
            if guard_id in identifiers:
                raise WriterGenerationError(
                    "writer_generation_contract_invalid", f"command.{field} repeats a guardId", status=400,
                )
            identifiers.add(guard_id)
            _text(guard[descriptor], f"command.{field}[{index}].{descriptor}", maximum=8_000)
            anchors = guard["anchors"]
            if not isinstance(anchors, list) or not 1 <= len(anchors) <= _MAX_ANCHORS_PER_GUARD:
                raise WriterGenerationError(
                    "writer_generation_contract_invalid",
                    f"command.{field}[{index}].anchors must contain bounded exact anchors",
                    status=400,
                )
            for anchor_index, raw_anchor in enumerate(anchors):
                anchor = _closed(
                    raw_anchor,
                    {"startOffset", "endOffset", "exactText", "textDigest"},
                    f"command.{field}[{index}].anchors[{anchor_index}]",
                )
                _integer(anchor["startOffset"], "anchor.startOffset", 0, 100_000_000)
                _integer(anchor["endOffset"], "anchor.endOffset", 1, 100_000_000)
                if anchor["endOffset"] <= anchor["startOffset"]:
                    raise WriterGenerationError(
                        "writer_generation_contract_invalid", "guard anchor offsets must be non-empty", status=400,
                    )
                exact_text = _text(anchor["exactText"], "anchor.exactText", maximum=100_000)
                if digest_text(exact_text) != _digest_value(anchor["textDigest"], "anchor.textDigest"):
                    raise WriterGenerationError(
                        "writer_generation_guard_invalid", "guard anchor digest does not match exactText", status=400,
                    )
    return _copy(item)


def validate_writer_generation_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "generator", "requestId", "requestDigest", "generationId", "project",
            "transaction", "patchPreview", "cardGuidance", "allowedSpans", "constraints", "execution", "authority",
        },
        "request",
    )
    if request["schemaVersion"] != REQUEST_VERSION:
        raise WriterGenerationError("writer_generation_contract_invalid", "request.schemaVersion is unsupported", status=400)
    if request["generator"] != {"id": GENERATOR_ID, "version": GENERATOR_VERSION}:
        raise WriterGenerationError("writer_generation_contract_invalid", "request.generator is unsupported", status=400)
    _identifier(request["requestId"], "request.requestId")
    _identifier(request["generationId"], "request.generationId")
    project = _closed(
        request["project"],
        {"projectId", "manuscriptVersionId", "manuscriptDigest", "snapshotReferenceId"},
        "request.project",
    )
    for field in ("projectId", "manuscriptVersionId", "snapshotReferenceId"):
        _identifier(project[field], f"request.project.{field}")
    _digest_value(project["manuscriptDigest"], "request.project.manuscriptDigest")
    transaction = _closed(
        request["transaction"],
        {
            "transactionId", "transactionDigest", "acceptedProposalId", "decisionActor",
            "decisionRationaleDigest", "decidedAt", "dutyChainId", "dutyChainDigest",
            "boundedAction", "rootCauseHypothesis", "allowedOperations", "selectedCards",
        },
        "request.transaction",
    )
    for field in ("transactionId", "acceptedProposalId", "decisionActor", "dutyChainId"):
        _identifier(transaction[field], f"request.transaction.{field}")
    for field in ("transactionDigest", "decisionRationaleDigest", "dutyChainDigest"):
        _digest_value(transaction[field], f"request.transaction.{field}")
    _timestamp(transaction["decidedAt"], "request.transaction.decidedAt")
    _text(transaction["boundedAction"], "request.transaction.boundedAction", maximum=20_000)
    _text(transaction["rootCauseHypothesis"], "request.transaction.rootCauseHypothesis", maximum=20_000)
    _string_array(transaction["allowedOperations"], "request.transaction.allowedOperations", maximum=32)
    if not isinstance(transaction["selectedCards"], list) or not 1 <= len(transaction["selectedCards"]) <= 3:
        raise WriterGenerationError(
            "writer_generation_card_lineage_invalid", "request.transaction.selectedCards must contain one to three Cards", status=400,
        )
    preview = _closed(
        request["patchPreview"],
        {
            "proposalId", "revisionId", "revisionRecordDigest", "sourceDiffId",
            "sourceDiffRecordDigest", "sourceTargetDigest",
        },
        "request.patchPreview",
    )
    for field in ("proposalId", "revisionId", "sourceDiffId"):
        _identifier(preview[field], f"request.patchPreview.{field}")
    for field in ("revisionRecordDigest", "sourceDiffRecordDigest", "sourceTargetDigest"):
        _digest_value(preview[field], f"request.patchPreview.{field}")
    guidance = request["cardGuidance"]
    if not isinstance(guidance, list) or len(guidance) != len(transaction["selectedCards"]):
        raise WriterGenerationError(
            "writer_generation_card_lineage_invalid", "request.cardGuidance must cover every selected Card", status=400,
        )
    for index, raw in enumerate(guidance):
        card = _closed(
            raw,
            {
                "cardId", "cardRevisionId", "role", "protocolRunId", "recordDigest", "diagnosis",
                "oneBoundedAction", "successTest", "evidence", "counterevidence", "regressionRisks",
                "truthStatus", "participantType", "providerId", "modelId", "avatarParticipation",
            },
            f"request.cardGuidance[{index}]",
        )
        for field in ("cardId", "cardRevisionId", "role", "protocolRunId", "truthStatus", "participantType"):
            _identifier(card[field], f"request.cardGuidance[{index}].{field}")
        _digest_value(card["recordDigest"], f"request.cardGuidance[{index}].recordDigest")
        for field in ("diagnosis", "oneBoundedAction", "successTest"):
            _text(card[field], f"request.cardGuidance[{index}].{field}", maximum=20_000)
        for field in ("evidence", "counterevidence", "regressionRisks"):
            if not isinstance(card[field], list):
                raise WriterGenerationError(
                    "writer_generation_card_lineage_invalid", f"cardGuidance.{field} must be an array", status=400,
                )
        for field in ("providerId", "modelId"):
            if card[field] is not None:
                _identifier(card[field], f"request.cardGuidance[{index}].{field}")
        if card["avatarParticipation"] != "not-invoked":
            raise WriterGenerationError(
                "writer_generation_actor_truth_invalid", "Card guidance cannot invent Avatar participation", status=400,
            )
    spans = request["allowedSpans"]
    if not isinstance(spans, list) or not 1 <= len(spans) <= _MAX_SPANS:
        raise WriterGenerationError(
            "writer_generation_scope_invalid", "request.allowedSpans must contain bounded editable slots", status=400,
        )
    previous_end = -1
    ordinals: list[int] = []
    for index, raw in enumerate(spans):
        span = _closed(
            raw,
            {
                "spanOrdinal", "operationId", "sourceSpanId", "sourceOperation", "baseStartOffset",
                "baseEndOffset", "baseText", "baseTextDigest", "referenceText", "referenceTextDigest",
                "scopeIds", "boundaryContext",
            },
            f"request.allowedSpans[{index}]",
        )
        ordinal = _integer(span["spanOrdinal"], "span.spanOrdinal", 1, _MAX_SPANS)
        ordinals.append(ordinal)
        for field in ("operationId", "sourceSpanId", "sourceOperation"):
            _identifier(span[field], f"request.allowedSpans[{index}].{field}")
        start = _integer(span["baseStartOffset"], "span.baseStartOffset", 0, 100_000_000)
        end = _integer(span["baseEndOffset"], "span.baseEndOffset", 0, 100_000_000)
        if end < start or start < previous_end:
            raise WriterGenerationError(
                "writer_generation_scope_invalid", "editable spans must be sorted and non-overlapping", status=400,
            )
        previous_end = end
        base_text = _text(span["baseText"], "span.baseText", maximum=_MAX_REPLACEMENT_CHARS, allow_empty=True)
        reference_text = _text(
            span["referenceText"], "span.referenceText", maximum=_MAX_REPLACEMENT_CHARS, allow_empty=True,
        )
        if end - start != len(base_text) or digest_text(base_text) != span["baseTextDigest"]:
            raise WriterGenerationError(
                "writer_generation_scope_invalid", "editable span offsets or digest do not match baseText", status=400,
            )
        if digest_text(reference_text) != span["referenceTextDigest"]:
            raise WriterGenerationError(
                "writer_generation_scope_invalid", "editable span reference digest does not match referenceText", status=400,
            )
        _string_array(span["scopeIds"], "span.scopeIds", maximum=32)
        context = _closed(span["boundaryContext"], {"before", "after"}, "span.boundaryContext")
        _text(context["before"], "span.boundaryContext.before", maximum=_MAX_CONTEXT_CHARS, allow_empty=True)
        _text(context["after"], "span.boundaryContext.after", maximum=_MAX_CONTEXT_CHARS, allow_empty=True)
    if ordinals != list(range(1, len(spans) + 1)):
        raise WriterGenerationError(
            "writer_generation_scope_invalid", "editable span ordinals must be contiguous and ordered", status=400,
        )
    constraints = _closed(
        request["constraints"],
        {"variantCount", "intent", "invariants", "intentionalAmbiguities"},
        "request.constraints",
    )
    _integer(constraints["variantCount"], "request.constraints.variantCount", 1, _MAX_VARIANTS)
    _text(constraints["intent"], "request.constraints.intent", maximum=8_000)
    for field in ("invariants", "intentionalAmbiguities"):
        if not isinstance(constraints[field], list) or len(constraints[field]) > _MAX_GUARDS:
            raise WriterGenerationError(
                "writer_generation_guard_invalid", f"request.constraints.{field} must be bounded", status=400,
            )
        for index, raw in enumerate(constraints[field], start=1):
            guard = _closed(raw, {"guardOrdinal", "guardId", "description", "anchors"}, f"constraints.{field}[{index - 1}]")
            if guard["guardOrdinal"] != index:
                raise WriterGenerationError(
                    "writer_generation_guard_invalid", f"constraints.{field} ordinals must be contiguous", status=400,
                )
            _identifier(guard["guardId"], "guard.guardId")
            _text(guard["description"], "guard.description", maximum=8_000)
            if not isinstance(guard["anchors"], list) or not guard["anchors"]:
                raise WriterGenerationError(
                    "writer_generation_guard_invalid", "each guard requires exact anchors", status=400,
                )
    _validate_execution(request["execution"])
    if request["authority"] != AUTHORITY:
        raise WriterGenerationError(
            "writer_generation_authority_invalid", "request authority exceeds proposal-only generation", status=403,
        )
    expected = _digest(_request_material(request))
    if request["requestDigest"] != expected:
        raise WriterGenerationError(
            "writer_generation_digest_mismatch", "requestDigest does not replay", status=400,
        )
    return _copy(request)


def validate_writer_generation_provider_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
) -> dict[str, Any]:
    checked_request = validate_writer_generation_request(request)
    result = _closed(value, {"schemaVersion", "requestId", "variants"}, "providerResult")
    if result["schemaVersion"] != PROVIDER_RESULT_VERSION or result["requestId"] != checked_request["requestId"]:
        raise WriterGenerationError(
            "writer_generation_provider_result_invalid", "provider result does not bind the exact request", status=502,
        )
    variants = result["variants"]
    expected_count = checked_request["constraints"]["variantCount"]
    if not isinstance(variants, list) or len(variants) != expected_count:
        raise WriterGenerationError(
            "writer_generation_provider_result_invalid",
            "provider result must contain exactly the requested number of variants",
            status=502,
        )
    span_ordinals = list(range(1, len(checked_request["allowedSpans"]) + 1))
    invariant_ordinals = list(range(1, len(checked_request["constraints"]["invariants"]) + 1))
    ambiguity_ordinals = list(range(1, len(checked_request["constraints"]["intentionalAmbiguities"]) + 1))
    keys: set[str] = set()
    total_replacement_chars = 0
    for index, raw in enumerate(variants):
        variant = _closed(
            raw,
            {"variantKey", "title", "summary", "spanEdits", "invariantAssessments", "ambiguityAssessments"},
            f"providerResult.variants[{index}]",
        )
        key = _identifier(variant["variantKey"], f"providerResult.variants[{index}].variantKey")
        if key in keys:
            raise WriterGenerationError(
                "writer_generation_provider_result_invalid", "provider variant keys must be unique", status=502,
            )
        keys.add(key)
        _text(variant["title"], f"providerResult.variants[{index}].title", maximum=500)
        _text(variant["summary"], f"providerResult.variants[{index}].summary", maximum=4_000)
        edits = variant["spanEdits"]
        if not isinstance(edits, list) or len(edits) != len(span_ordinals):
            raise WriterGenerationError(
                "writer_generation_provider_result_invalid", "each variant must cover every editable span once", status=502,
            )
        observed: list[int] = []
        for edit_index, raw_edit in enumerate(edits):
            edit = _closed(raw_edit, {"spanOrdinal", "replacementText", "rationale"}, f"variant.spanEdits[{edit_index}]")
            observed.append(_integer(edit["spanOrdinal"], "spanEdit.spanOrdinal", 1, _MAX_SPANS))
            replacement = _text(
                edit["replacementText"], "spanEdit.replacementText", maximum=_MAX_REPLACEMENT_CHARS, allow_empty=True,
            )
            total_replacement_chars += len(replacement)
            _text(edit["rationale"], "spanEdit.rationale", maximum=4_000)
        if observed != span_ordinals:
            raise WriterGenerationError(
                "writer_generation_provider_result_invalid", "span edits must use ordered contiguous ordinals", status=502,
            )
        for field, expected_ordinals in (
            ("invariantAssessments", invariant_ordinals),
            ("ambiguityAssessments", ambiguity_ordinals),
        ):
            assessments = variant[field]
            if not isinstance(assessments, list) or len(assessments) != len(expected_ordinals):
                raise WriterGenerationError(
                    "writer_generation_provider_result_invalid", f"{field} must cover every guard once", status=502,
                )
            observed_guards = []
            for assessment_index, raw_assessment in enumerate(assessments):
                assessment = _closed(
                    raw_assessment, {"guardOrdinal", "status", "evidenceQuote"}, f"variant.{field}[{assessment_index}]",
                )
                observed_guards.append(_integer(assessment["guardOrdinal"], "assessment.guardOrdinal", 1, _MAX_GUARDS))
                if assessment["status"] != "claimed-preserved":
                    raise WriterGenerationError(
                        "writer_generation_provider_result_invalid", "provider guard status must remain a preservation claim", status=502,
                    )
                _text(assessment["evidenceQuote"], "assessment.evidenceQuote", maximum=20_000)
            if observed_guards != expected_ordinals:
                raise WriterGenerationError(
                    "writer_generation_provider_result_invalid", f"{field} ordinals must be ordered and complete", status=502,
                )
    if total_replacement_chars > _MAX_TOTAL_REPLACEMENT_CHARS:
        raise WriterGenerationError(
            "writer_generation_provider_result_too_large", "combined provider replacements exceed the bounded limit", status=413,
        )
    return _copy(result)


def validate_writer_generation_invocation(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    allow_test: bool = False,
    require_current: bool = True,
) -> dict[str, Any]:
    checked_request = validate_writer_generation_request(request)
    invocation = _closed(
        value,
        {"schemaVersion", "providerResult", "providerResultDigest", "executionProvenance", "verification", "authority"},
        "invocation",
    )
    if invocation["schemaVersion"] != INVOCATION_VERSION:
        raise WriterGenerationError(
            "writer_generation_invocation_invalid", "invocation.schemaVersion is unsupported", status=502,
        )
    provider_result = validate_writer_generation_provider_result(invocation["providerResult"], checked_request)
    if _digest(provider_result) != _digest_value(invocation["providerResultDigest"], "invocation.providerResultDigest"):
        raise WriterGenerationError(
            "writer_generation_digest_mismatch", "provider result digest does not replay", status=502,
        )
    provenance = _closed(
        invocation["executionProvenance"],
        {
            "invocationId", "providerId", "providerVersion", "adapterId", "adapterVersion",
            "modelId", "modelVersion", "promptTemplate", "tools", "startedAt", "completedAt",
        },
        "invocation.executionProvenance",
    )
    expected_execution = checked_request["execution"]
    for field in (
        "invocationId", "providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion", "promptTemplate",
    ):
        if provenance[field] != expected_execution[field]:
            raise WriterGenerationError(
                "writer_generation_verification_mismatch", "runtime execution drifted from the exact verified provider artifact", status=409,
            )
    if provenance["tools"] != []:
        raise WriterGenerationError(
            "writer_generation_authority_invalid", "writer generation may not invoke tools", status=403,
        )
    started = _timestamp(provenance["startedAt"], "invocation.executionProvenance.startedAt")
    completed = _timestamp(provenance["completedAt"], "invocation.executionProvenance.completedAt")
    if datetime.fromisoformat(completed.replace("Z", "+00:00")) < datetime.fromisoformat(started.replace("Z", "+00:00")):
        raise WriterGenerationError(
            "writer_generation_invocation_invalid", "provider completion precedes its start", status=502,
        )
    verification = _closed(
        invocation["verification"],
        {
            "verified", "probeId", "providerId", "providerVersion", "adapterId", "adapterVersion",
            "modelId", "modelVersion", "capability", "verifiedAt", "expiresAt", "verificationDigest",
            "testOnly", "productionEligible",
        },
        "invocation.verification",
    )
    if verification["verified"] is not True or verification["capability"] != CAPABILITY:
        raise WriterGenerationError(
            "writer_generation_verification_required", "writer-generation capability was not independently verified", status=409,
        )
    for field in ("providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion"):
        if verification[field] != expected_execution[field]:
            raise WriterGenerationError(
                "writer_generation_verification_mismatch", "verification does not match the exact execution artifact", status=409,
            )
    _identifier(verification["probeId"], "invocation.verification.probeId")
    _digest_value(verification["verificationDigest"], "invocation.verification.verificationDigest")
    _timestamp(verification["verifiedAt"], "invocation.verification.verifiedAt")
    expires_at = _timestamp(verification["expiresAt"], "invocation.verification.expiresAt")
    expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    if expires <= datetime.fromisoformat(completed.replace("Z", "+00:00")):
        raise WriterGenerationError(
            "writer_generation_verification_required", "writer-generation verification expired before completion", status=409,
        )
    if require_current and expires <= datetime.now(timezone.utc):
        raise WriterGenerationError(
            "writer_generation_verification_required", "writer-generation verification is no longer current", status=409,
        )
    if verification["testOnly"] is not False and not allow_test:
        raise WriterGenerationError(
            "writer_generation_provider_not_eligible", "test-only provider output is not production eligible", status=409,
        )
    if verification["productionEligible"] is not True and not allow_test:
        raise WriterGenerationError(
            "writer_generation_provider_not_eligible", "provider is not production eligible", status=409,
        )
    expected_authority = {
        "outputDisposition": "bounded-prose-proposal",
        "acceptedHeadMutationPerformed": False,
        "canonMutationPerformed": False,
        "externalMutationPerformed": False,
        "avatarParticipation": "not-invoked",
    }
    if invocation["authority"] != expected_authority:
        raise WriterGenerationError(
            "writer_generation_authority_invalid", "provider invocation exceeded proposal-only authority", status=403,
        )
    return _copy(invocation)


class WriterGenerationStore:
    """Append-only custody for verified provider runs and inert peer variants."""

    def __init__(
        self,
        db: Database,
        provider: WriterGenerationProvider,
        *,
        artifact_store: ContentArtifactStore | None = None,
        branch_store: BranchDiffStore | None = None,
        preview_store: PatchPreviewStore | None = None,
    ):
        self.db = db
        self.provider = provider
        self.artifacts = artifact_store or ContentArtifactStore(db)
        self.branches = branch_store or BranchDiffStore(db, self.artifacts)
        self.previews = preview_store or PatchPreviewStore(db, self.branches)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS writer_generation_runs (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              generation_id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_transaction_id TEXT NOT NULL REFERENCES revision_transactions(id),
              accepted_proposal_id TEXT NOT NULL REFERENCES proposals(id),
              patch_preview_proposal_id TEXT NOT NULL REFERENCES patch_preview_proposals(id),
              patch_preview_revision_id TEXT NOT NULL REFERENCES patch_preview_revisions(revision_id),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              invocation_json TEXT NOT NULL,
              invocation_digest TEXT NOT NULL CHECK(length(invocation_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key),
              UNIQUE(project_id,request_id)
            );
            CREATE INDEX IF NOT EXISTS idx_writer_generation_runs_project
              ON writer_generation_runs(project_id,sequence);

            CREATE TABLE IF NOT EXISTS writer_generation_variants (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              variant_id TEXT NOT NULL UNIQUE,
              generation_id TEXT NOT NULL REFERENCES writer_generation_runs(generation_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              variant_key TEXT NOT NULL,
              branch_id TEXT NOT NULL REFERENCES revision_branches(id),
              diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(generation_id,variant_key)
            );
            CREATE INDEX IF NOT EXISTS idx_writer_generation_variants_generation
              ON writer_generation_variants(generation_id,sequence);

            CREATE TABLE IF NOT EXISTS writer_generation_completions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              completion_id TEXT NOT NULL UNIQUE,
              generation_id TEXT NOT NULL UNIQUE REFERENCES writer_generation_runs(generation_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              created_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS writer_generation_runs_no_update
            BEFORE UPDATE ON writer_generation_runs
            BEGIN SELECT RAISE(ABORT, 'writer generation runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS writer_generation_runs_no_delete
            BEFORE DELETE ON writer_generation_runs
            BEGIN SELECT RAISE(ABORT, 'writer generation runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS writer_generation_variants_no_update
            BEFORE UPDATE ON writer_generation_variants
            BEGIN SELECT RAISE(ABORT, 'writer generation variants are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS writer_generation_variants_no_delete
            BEFORE DELETE ON writer_generation_variants
            BEGIN SELECT RAISE(ABORT, 'writer generation variants are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS writer_generation_completions_no_update
            BEFORE UPDATE ON writer_generation_completions
            BEGIN SELECT RAISE(ABORT, 'writer generation completions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS writer_generation_completions_no_delete
            BEFORE DELETE ON writer_generation_completions
            BEGIN SELECT RAISE(ABORT, 'writer generation completions are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _project_head(self, project_id: str) -> dict[str, str]:
        project_id = _identifier(project_id, "projectId")
        row = self.db.one(
            """SELECT p.current_manuscript_version_id AS manuscript_version_id,m.content_digest
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id AND m.project_id=p.id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise WriterGenerationError("writer_generation_project_unknown", "project was not found", status=404)
        if not row.get("manuscript_version_id") or not row.get("content_digest"):
            raise WriterGenerationError(
                "writer_generation_manuscript_required", "project has no accepted manuscript head", status=409,
            )
        return {
            "manuscriptVersionId": str(row["manuscript_version_id"]),
            "manuscriptDigest": str(row["content_digest"]),
        }

    def _transaction_state(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        transaction_row = self.db.one(
            "SELECT * FROM revision_transactions WHERE id=? AND project_id=?",
            (command["revisionTransactionId"], project_id),
        )
        if transaction_row is None:
            raise WriterGenerationError(
                "writer_generation_transaction_unknown", "accepted revision transaction was not found", status=404,
            )
        if transaction_row["status"] != "accepted":
            raise WriterGenerationError(
                "writer_generation_transaction_not_accepted",
                "writer generation requires an explicitly accepted revision transaction",
                status=409,
            )
        transaction = json_load(transaction_row["payload_json"], {})
        if not isinstance(transaction, dict) or transaction.get("transactionId") != transaction_row["id"]:
            raise WriterGenerationError(
                "writer_generation_transaction_invalid", "stored revision transaction failed identity replay", status=409,
            )
        if transaction.get("projectId") != project_id or transaction.get("baseVersionId") != transaction_row["base_version_id"]:
            raise WriterGenerationError(
                "writer_generation_transaction_invalid", "revision transaction project/base binding is inconsistent", status=409,
            )
        allowed = transaction.get("allowedOperations")
        if not isinstance(allowed, list) or command["generationOperation"] not in allowed or "branch" not in allowed:
            raise WriterGenerationError(
                "writer_generation_operation_forbidden",
                "accepted transaction does not authorize this bounded branch operation",
                status=403,
            )
        dissent = transaction.get("dissentResolution")
        if isinstance(dissent, Mapping) and (
            dissent.get("state") == "unresolved" or dissent.get("preferredActionSelected") is not True
        ):
            raise WriterGenerationError(
                "writer_generation_dissent_unresolved",
                "accepted transaction still preserves co-equal dissent and has no selected prose action",
                status=409,
            )
        proposal = self.db.one(
            "SELECT * FROM proposals WHERE id=? AND transaction_id=?",
            (command["acceptedProposalId"], transaction_row["id"]),
        )
        if proposal is None:
            raise WriterGenerationError(
                "writer_generation_acceptance_unknown", "accepted proposal does not belong to the transaction", status=404,
            )
        if proposal["status"] != "accepted" or not proposal.get("decision_actor") or not proposal.get("decided_at"):
            raise WriterGenerationError(
                "writer_generation_acceptance_required", "proposal lacks a complete human acceptance decision", status=409,
            )
        rationale = proposal.get("decision_rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise WriterGenerationError(
                "writer_generation_acceptance_required", "accepted proposal requires a recorded rationale", status=409,
            )
        run = self.db.one("SELECT output_json FROM analysis_runs WHERE id=?", (transaction_row["run_id"],))
        output = json_load(run["output_json"], {}) if run else {}
        duty = output.get("separationOfDuty") if isinstance(output, Mapping) else None
        if not isinstance(duty, Mapping):
            raise WriterGenerationError(
                "writer_generation_duty_chain_required", "accepted transaction has no sealed separation-of-duty chain", status=409,
            )
        try:
            checked_duty = validate_separation_of_duty_chain(duty)
            human_authority = require_human_acceptance_actor(
                checked_duty,
                actor_identity_id=str(proposal["decision_actor"]),
                decision="accept",
            )
        except SeparationOfDutyError as error:
            raise WriterGenerationError(error.code, str(error), status=error.status) from error
        selected_cards = transaction.get("selectedCards")
        if not isinstance(selected_cards, list) or not 1 <= len(selected_cards) <= 3:
            raise WriterGenerationError(
                "writer_generation_card_lineage_invalid", "accepted transaction has no bounded selected-Card lineage", status=409,
            )
        return {
            "row": transaction_row,
            "transaction": transaction,
            "transactionDigest": _digest(transaction),
            "proposal": proposal,
            "duty": checked_duty,
            "humanAuthority": human_authority,
            "analysisOutput": output,
        }

    def _card_guidance(self, transaction_state: Mapping[str, Any]) -> list[dict[str, Any]]:
        transaction = transaction_state["transaction"]
        rows = self.db.all(
            "SELECT id,card_id,card_revision_id,role,record_json FROM card_run_records WHERE run_id=? ORDER BY rowid",
            (transaction_state["row"]["run_id"],),
        )
        by_key = {
            (row["card_id"], row["card_revision_id"], row["role"]): row
            for row in rows
        }
        result: list[dict[str, Any]] = []
        for selected in transaction["selectedCards"]:
            if not isinstance(selected, Mapping):
                raise WriterGenerationError(
                    "writer_generation_card_lineage_invalid", "selected Card binding is malformed", status=409,
                )
            key = (selected.get("cardId"), selected.get("cardRevisionId"), selected.get("role"))
            row = by_key.get(key)
            if row is None:
                raise WriterGenerationError(
                    "writer_generation_card_lineage_invalid", "selected Card has no immutable run record", status=409,
                )
            record = json_load(row["record_json"], {})
            if not isinstance(record, dict):
                raise WriterGenerationError(
                    "writer_generation_card_lineage_invalid", "Card run record is invalid", status=409,
                )
            avatar = record.get("avatarParticipation", "not-invoked")
            if avatar != "not-invoked":
                raise WriterGenerationError(
                    "writer_generation_actor_truth_invalid",
                    "Card run claims Avatar participation without an executor-proof path supported here",
                    status=409,
                )
            record_digest = record.get("recordDigest")
            if not isinstance(record_digest, str) or not _DIGEST_RE.fullmatch(record_digest):
                record_digest = _digest(record)
            result.append({
                "cardId": str(row["card_id"]),
                "cardRevisionId": str(row["card_revision_id"]),
                "role": str(row["role"]),
                "protocolRunId": str(record.get("protocolRunId") or row["id"]),
                "recordDigest": record_digest,
                "diagnosis": str(record.get("diagnosis") or "No stronger literary diagnosis was sealed."),
                "oneBoundedAction": str(record.get("oneBoundedAction") or transaction["boundedAction"]),
                "successTest": str(record.get("successTest") or "Independent evaluation is required."),
                "evidence": _copy(record.get("evidence") if isinstance(record.get("evidence"), list) else []),
                "counterevidence": _copy(
                    record.get("counterevidence") if isinstance(record.get("counterevidence"), list) else []
                ),
                "regressionRisks": _copy(
                    record.get("regressionRisks") if isinstance(record.get("regressionRisks"), list) else []
                ),
                "truthStatus": str(record.get("truthStatus") or "deterministic-candidate"),
                "participantType": str(record.get("participantType") or "deterministic-engine"),
                "providerId": record.get("providerId"),
                "modelId": record.get("modelId"),
                "avatarParticipation": "not-invoked",
            })
        return result

    @staticmethod
    def _span_overlaps_anchor(span: Mapping[str, Any], start: int, end: int) -> bool:
        left = int(span["baseStartOffset"])
        right = int(span["baseEndOffset"])
        if left == right:
            return start < left < end
        return start < right and left < end

    def _guard_constraints(
        self,
        command: Mapping[str, Any],
        transaction: Mapping[str, Any],
        base_content: str,
        allowed_spans: Sequence[Mapping[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        protected = transaction.get("protectedInvariants")
        if not isinstance(protected, list) or any(not isinstance(item, str) or not item.strip() for item in protected):
            raise WriterGenerationError(
                "writer_generation_guard_invalid", "transaction protectedInvariants are invalid", status=409,
            )
        if len(protected) != len(set(protected)):
            raise WriterGenerationError(
                "writer_generation_guard_invalid", "transaction protectedInvariants contain duplicates", status=409,
            )
        bindings = command["invariantBindings"]
        statements = [item["statement"] for item in bindings]
        if statements != protected:
            raise WriterGenerationError(
                "writer_generation_guard_coverage_incomplete",
                "invariantBindings must cover every transaction protected invariant once and in order",
                status=409,
                details={"requiredInvariantCount": len(protected), "providedBindingCount": len(bindings)},
            )

        def prepare(raw_guards: Sequence[Mapping[str, Any]], descriptor: str) -> list[dict[str, Any]]:
            prepared: list[dict[str, Any]] = []
            for ordinal, raw in enumerate(raw_guards, start=1):
                anchors: list[dict[str, Any]] = []
                for raw_anchor in raw["anchors"]:
                    start = int(raw_anchor["startOffset"])
                    end = int(raw_anchor["endOffset"])
                    exact = str(raw_anchor["exactText"])
                    if end > len(base_content) or end - start != len(exact) or base_content[start:end] != exact:
                        raise WriterGenerationError(
                            "writer_generation_guard_anchor_mismatch",
                            "guard anchor does not replay against the exact accepted manuscript",
                            status=409,
                            details={"guardId": raw["guardId"], "startOffset": start, "endOffset": end},
                        )
                    if any(self._span_overlaps_anchor(span, start, end) for span in allowed_spans):
                        raise WriterGenerationError(
                            "writer_generation_guard_inside_editable_span",
                            "verbatim guard anchors must remain outside editable span interiors",
                            status=409,
                            details={"guardId": raw["guardId"], "startOffset": start, "endOffset": end},
                        )
                    anchors.append({
                        "startOffset": start,
                        "endOffset": end,
                        "exactText": exact,
                        "textDigest": str(raw_anchor["textDigest"]),
                    })
                prepared.append({
                    "guardOrdinal": ordinal,
                    "guardId": raw["guardId"],
                    "description": raw[descriptor],
                    "anchors": anchors,
                })
            return prepared

        return (
            prepare(bindings, "statement"),
            prepare(command["intentionalAmbiguities"], "description"),
        )

    def _source_state(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        head = self._project_head(project_id)
        if head != {
            "manuscriptVersionId": command["expectedHeadVersionId"],
            "manuscriptDigest": command["expectedHeadDigest"],
        }:
            raise WriterGenerationError(
                "writer_generation_accepted_head_stale", "accepted manuscript head moved", status=409,
            )
        transaction_state = self._transaction_state(project_id, command)
        if transaction_state["row"]["base_version_id"] != head["manuscriptVersionId"]:
            raise WriterGenerationError(
                "writer_generation_transaction_stale", "accepted transaction is not based on the current accepted head", status=409,
            )
        try:
            preview = self.previews.preview(
                project_id,
                command["patchPreviewProposalId"],
                revision_id=command["patchPreviewRevisionId"],
            )
        except PatchPreviewError as error:
            raise WriterGenerationError(error.code, str(error), status=error.status, details=error.details) from error
        revision = preview["revision"]
        if revision["recordDigest"] != command["expectedPatchPreviewRecordDigest"]:
            raise WriterGenerationError(
                "writer_generation_patch_preview_mismatch", "Patch Preview revision digest does not match", status=409,
            )
        tail = self.db.one(
            "SELECT revision_id FROM patch_preview_revisions WHERE proposal_id=? ORDER BY sequence DESC LIMIT 1",
            (command["patchPreviewProposalId"],),
        )
        if tail is None or tail["revision_id"] != command["patchPreviewRevisionId"]:
            raise WriterGenerationError(
                "writer_generation_patch_preview_stale", "a newer Patch Preview revision exists", status=409,
            )
        if preview["staleHead"] or preview["storyStateStale"]:
            raise WriterGenerationError(
                "writer_generation_patch_preview_stale", "Patch Preview no longer binds current source/state", status=409,
            )
        if any(item["operation"]["selected"] for item in preview["storyStateOperations"]):
            raise WriterGenerationError(
                "writer_generation_story_state_forbidden",
                "writer generation cannot silently implement selected story-state operations",
                status=403,
            )
        selected_spans = [item for item in preview["exactDiff"]["changedSpans"] if item["selected"]]
        if not selected_spans:
            raise WriterGenerationError(
                "writer_generation_scope_invalid", "Patch Preview selects no prose spans", status=409,
            )
        diff_binding = revision.get("diffBinding") if isinstance(revision.get("diffBinding"), Mapping) else {}
        diff = self.branches.get_diff(project_id, str(diff_binding.get("diffId") or "missing"))
        if diff is None or diff["recordDigest"] != diff_binding.get("diffRecordDigest"):
            raise WriterGenerationError(
                "writer_generation_patch_preview_mismatch", "Patch Preview source BranchDiff failed replay", status=409,
            )
        base_reference, base_content = self.branches._snapshot_reference(
            project_id, preview["exactDiff"]["baselineSnapshotReferenceId"]
        )
        if digest_text(base_content) != head["manuscriptDigest"]:
            raise WriterGenerationError(
                "writer_generation_source_mismatch", "Patch Preview baseline is not the accepted manuscript", status=409,
            )
        allowed_spans = []
        for ordinal, span in enumerate(sorted(selected_spans, key=lambda item: (item["baseStartOffset"], item["baseEndOffset"])), start=1):
            start = int(span["baseStartOffset"])
            end = int(span["baseEndOffset"])
            before_context = base_content[max(0, start - 800):start]
            after_context = base_content[end:min(len(base_content), end + 800)]
            allowed_spans.append({
                "spanOrdinal": ordinal,
                "operationId": span["operationId"],
                "sourceSpanId": span["spanId"],
                "sourceOperation": span["operation"],
                "baseStartOffset": start,
                "baseEndOffset": end,
                "baseText": span["beforeText"],
                "baseTextDigest": span["beforeDigest"],
                "referenceText": span["afterText"],
                "referenceTextDigest": span["afterDigest"],
                "scopeIds": _copy(span["scopeIds"]),
                "boundaryContext": {"before": before_context, "after": after_context},
            })
        invariants, ambiguities = self._guard_constraints(
            command, transaction_state["transaction"], base_content, allowed_spans
        )
        return {
            "head": head,
            "transaction": transaction_state,
            "preview": preview,
            "diff": diff,
            "baseReference": base_reference,
            "baseContent": base_content,
            "allowedSpans": allowed_spans,
            "invariants": invariants,
            "ambiguities": ambiguities,
            "cardGuidance": self._card_guidance(transaction_state),
        }

    def _build_request(
        self,
        project_id: str,
        command: Mapping[str, Any],
        state: Mapping[str, Any],
        *,
        allow_test: bool,
    ) -> dict[str, Any]:
        requested_at = utc_now()
        execution = _validate_execution(self.provider.writer_generation_provenance(
            invocation_id=f"{command['generationId']}:provider",
            requested_at=requested_at,
            allow_test=allow_test,
        ))
        transaction = state["transaction"]["transaction"]
        proposal = state["transaction"]["proposal"]
        duty = state["transaction"]["duty"]
        request = {
            "schemaVersion": REQUEST_VERSION,
            "generator": {"id": GENERATOR_ID, "version": GENERATOR_VERSION},
            "requestId": command["requestId"],
            "requestDigest": "",
            "generationId": command["generationId"],
            "project": {
                "projectId": project_id,
                "manuscriptVersionId": state["head"]["manuscriptVersionId"],
                "manuscriptDigest": state["head"]["manuscriptDigest"],
                "snapshotReferenceId": state["baseReference"]["referenceId"],
            },
            "transaction": {
                "transactionId": transaction["transactionId"],
                "transactionDigest": state["transaction"]["transactionDigest"],
                "acceptedProposalId": proposal["id"],
                "decisionActor": proposal["decision_actor"],
                "decisionRationaleDigest": digest_text(proposal["decision_rationale"]),
                "decidedAt": proposal["decided_at"],
                "dutyChainId": duty["chainId"],
                "dutyChainDigest": duty["recordDigest"],
                "boundedAction": transaction["boundedAction"],
                "rootCauseHypothesis": transaction["rootCauseHypothesis"],
                "allowedOperations": _copy(transaction["allowedOperations"]),
                "selectedCards": _copy(transaction["selectedCards"]),
            },
            "patchPreview": {
                "proposalId": command["patchPreviewProposalId"],
                "revisionId": command["patchPreviewRevisionId"],
                "revisionRecordDigest": command["expectedPatchPreviewRecordDigest"],
                "sourceDiffId": state["diff"]["diffId"],
                "sourceDiffRecordDigest": state["diff"]["recordDigest"],
                "sourceTargetDigest": state["diff"]["target"]["snapshotDigest"],
            },
            "cardGuidance": _copy(state["cardGuidance"]),
            "allowedSpans": _copy(state["allowedSpans"]),
            "constraints": {
                "variantCount": command["variantCount"],
                "intent": command["intent"],
                "invariants": _copy(state["invariants"]),
                "intentionalAmbiguities": _copy(state["ambiguities"]),
            },
            "execution": execution,
            "authority": _copy(AUTHORITY),
        }
        request["requestDigest"] = _digest(_request_material(request))
        return validate_writer_generation_request(request)

    @staticmethod
    def _apply_variant(
        base_content: str,
        spans: Sequence[Mapping[str, Any]],
        edits: Sequence[Mapping[str, Any]],
    ) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
        chunks: list[str] = []
        edit_records: list[dict[str, Any]] = []
        unchanged: list[dict[str, Any]] = []
        base_cursor = 0
        target_cursor = 0
        for span, edit in zip(spans, edits):
            start = int(span["baseStartOffset"])
            end = int(span["baseEndOffset"])
            untouched = base_content[base_cursor:start]
            if untouched:
                chunks.append(untouched)
                unchanged.append({
                    "baseStartOffset": base_cursor,
                    "baseEndOffset": start,
                    "targetStartOffset": target_cursor,
                    "targetEndOffset": target_cursor + len(untouched),
                    "textDigest": digest_text(untouched),
                })
                target_cursor += len(untouched)
            replacement = edit["replacementText"]
            if replacement == span["baseText"]:
                raise WriterGenerationError(
                    "writer_generation_no_change",
                    "every selected span must receive a real variant change",
                    status=502,
                    details={"spanOrdinal": span["spanOrdinal"]},
                )
            chunks.append(replacement)
            edit_records.append({
                "spanOrdinal": span["spanOrdinal"],
                "operationId": span["operationId"],
                "sourceSpanId": span["sourceSpanId"],
                "permission": {
                    "baseStartOffset": start,
                    "baseEndOffset": end,
                    "beforeDigest": span["baseTextDigest"],
                    "scopeIds": _copy(span["scopeIds"]),
                },
                "result": {
                    "targetStartOffset": target_cursor,
                    "targetEndOffset": target_cursor + len(replacement),
                    "afterDigest": digest_text(replacement),
                },
                "rationale": edit["rationale"],
            })
            target_cursor += len(replacement)
            base_cursor = end
        tail = base_content[base_cursor:]
        if tail:
            chunks.append(tail)
            unchanged.append({
                "baseStartOffset": base_cursor,
                "baseEndOffset": len(base_content),
                "targetStartOffset": target_cursor,
                "targetEndOffset": target_cursor + len(tail),
                "textDigest": digest_text(tail),
            })
        candidate = "".join(chunks)
        for region in unchanged:
            before = base_content[region["baseStartOffset"]:region["baseEndOffset"]]
            after = candidate[region["targetStartOffset"]:region["targetEndOffset"]]
            if before != after or digest_text(after) != region["textDigest"]:
                raise WriterGenerationError(
                    "writer_generation_scope_escape", "untouched manuscript region changed during reconstruction", status=502,
                )
        return candidate, edit_records, unchanged

    @staticmethod
    def _seal_guard_set(
        candidate: str,
        guards: Sequence[Mapping[str, Any]],
        assessments: Sequence[Mapping[str, Any]],
        edit_records: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for guard, assessment in zip(guards, assessments):
            allowed_quotes = {anchor["exactText"] for anchor in guard["anchors"]}
            if assessment["evidenceQuote"] not in allowed_quotes:
                raise WriterGenerationError(
                    "writer_generation_guard_evidence_invalid",
                    "provider preservation evidence must equal one supplied exact guard anchor",
                    status=502,
                    details={"guardId": guard["guardId"]},
                )
            sealed_anchors: list[dict[str, Any]] = []
            for anchor in guard["anchors"]:
                source_start = int(anchor["startOffset"])
                shift = sum(
                    (record["result"]["targetEndOffset"] - record["result"]["targetStartOffset"])
                    - (record["permission"]["baseEndOffset"] - record["permission"]["baseStartOffset"])
                    for record in edit_records
                    if record["permission"]["baseEndOffset"] <= source_start
                )
                target_start = source_start + shift
                target_end = target_start + len(anchor["exactText"])
                if candidate[target_start:target_end] != anchor["exactText"]:
                    raise WriterGenerationError(
                        "writer_generation_guard_broken",
                        "candidate failed trusted verbatim guard replay",
                        status=502,
                        details={"guardId": guard["guardId"]},
                    )
                sealed_anchors.append({
                    "sourceStartOffset": source_start,
                    "sourceEndOffset": anchor["endOffset"],
                    "targetStartOffset": target_start,
                    "targetEndOffset": target_end,
                    "textDigest": anchor["textDigest"],
                    "verbatimPreserved": True,
                })
            result.append({
                "guardOrdinal": guard["guardOrdinal"],
                "guardId": guard["guardId"],
                "description": guard["description"],
                "anchors": sealed_anchors,
                "providerAssessment": {
                    "status": assessment["status"],
                    "evidenceQuoteDigest": digest_text(assessment["evidenceQuote"]),
                    "truthStatus": "provider-model-claim",
                },
                "trustedFinding": "verbatim-anchors-preserved",
                "semanticFinding": "pending-independent-evaluation",
            })
        return result

    def _seal_variants(
        self,
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        state: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        base_content = state["baseContent"]
        spans = request["allowedSpans"]
        invariants = request["constraints"]["invariants"]
        ambiguities = request["constraints"]["intentionalAmbiguities"]
        sealed: list[dict[str, Any]] = []
        candidate_digests: set[str] = set()
        for raw_variant in invocation["providerResult"]["variants"]:
            candidate, edit_records, unchanged = self._apply_variant(
                base_content, spans, raw_variant["spanEdits"]
            )
            candidate_digest = digest_text(candidate)
            if candidate_digest == request["project"]["manuscriptDigest"]:
                raise WriterGenerationError(
                    "writer_generation_no_change", "provider variant is identical to the accepted manuscript", status=502,
                )
            if candidate_digest in candidate_digests:
                raise WriterGenerationError(
                    "writer_generation_duplicate_variant", "provider returned duplicate prose alternatives", status=502,
                )
            candidate_digests.add(candidate_digest)
            invariant_guards = self._seal_guard_set(
                candidate, invariants, raw_variant["invariantAssessments"], edit_records
            )
            ambiguity_guards = self._seal_guard_set(
                candidate, ambiguities, raw_variant["ambiguityAssessments"], edit_records
            )
            stable = hashlib.sha256(
                f"{request['generationId']}:{raw_variant['variantKey']}".encode("utf-8")
            ).hexdigest()[:24]
            sealed.append({
                "variantId": f"writer-variant-{stable}",
                "variantKey": raw_variant["variantKey"],
                "branchId": f"writer-branch-{stable}",
                "branchKey": f"writer:{stable}",
                "diffId": f"writer-diff-{stable}",
                "targetReferenceId": f"aref-writer-target-{stable}",
                "diffReferenceId": f"aref-writer-diff-{stable}",
                "title": raw_variant["title"],
                "summary": raw_variant["summary"],
                "candidateText": candidate,
                "candidateDigest": candidate_digest,
                "editRecords": edit_records,
                "unchangedRegions": unchanged,
                "invariantGuards": invariant_guards,
                "ambiguityGuards": ambiguity_guards,
            })
        return sealed

    def _existing_run(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any] | None:
        rows = self.db.all(
            """SELECT * FROM writer_generation_runs
               WHERE generation_id=? OR (project_id=? AND idempotency_key=?) OR (project_id=? AND request_id=?)""",
            (
                command["generationId"], project_id, command["idempotencyKey"], project_id, command["requestId"],
            ),
        )
        if not rows:
            return None
        identities = {row["generation_id"] for row in rows}
        if len(identities) != 1 or next(iter(identities)) != command["generationId"]:
            raise WriterGenerationError(
                "writer_generation_idempotency_conflict", "generation identity or idempotency key is already bound", status=409,
            )
        row = rows[0]
        if row["project_id"] != project_id or row["command_digest"] != _digest(command):
            raise WriterGenerationError(
                "writer_generation_idempotency_conflict", "existing generation has different immutable inputs", status=409,
            )
        return row

    def _append_run(
        self,
        project_id: str,
        command: Mapping[str, Any],
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        created_at = utc_now()
        provenance = invocation["executionProvenance"]
        verification = invocation["verification"]
        record = {
            "schemaVersion": RUN_VERSION,
            "generationId": command["generationId"],
            "projectId": project_id,
            "requestId": command["requestId"],
            "idempotencyKey": command["idempotencyKey"],
            "commandDigest": _digest(command),
            "requestDigest": request["requestDigest"],
            "invocationDigest": _digest(invocation),
            "transactionBinding": {
                "transactionId": request["transaction"]["transactionId"],
                "transactionDigest": request["transaction"]["transactionDigest"],
                "acceptedProposalId": request["transaction"]["acceptedProposalId"],
                "decisionActor": request["transaction"]["decisionActor"],
                "decisionRationaleDigest": request["transaction"]["decisionRationaleDigest"],
                "dutyChainId": request["transaction"]["dutyChainId"],
                "dutyChainDigest": request["transaction"]["dutyChainDigest"],
            },
            "patchPreviewBinding": _copy(request["patchPreview"]),
            "requester": {"actorId": actor_id, "participantType": "requester"},
            "implementationParticipant": {
                "participantType": "provider-model",
                "assignedRole": "implement",
                "providerId": provenance["providerId"],
                "providerVersion": provenance["providerVersion"],
                "adapterId": provenance["adapterId"],
                "adapterVersion": provenance["adapterVersion"],
                "modelId": provenance["modelId"],
                "modelVersion": provenance["modelVersion"],
                "invocationId": provenance["invocationId"],
                "verificationProbeId": verification["probeId"],
                "verificationDigest": verification["verificationDigest"],
                "avatarParticipation": "not-invoked",
            },
            "evaluation": {
                "state": "not-invoked",
                "producerSelfCertificationAllowed": False,
                "independentEvaluationRequired": True,
                "acceptedHeadEligible": False,
            },
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        record["recordDigest"] = _sealed(record)
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    """INSERT INTO writer_generation_runs(
                       generation_id,project_id,revision_transaction_id,accepted_proposal_id,
                       patch_preview_proposal_id,patch_preview_revision_id,request_id,idempotency_key,
                       command_json,command_digest,request_json,request_digest,invocation_json,invocation_digest,
                       record_json,record_digest,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        command["generationId"], project_id, command["revisionTransactionId"],
                        command["acceptedProposalId"], command["patchPreviewProposalId"],
                        command["patchPreviewRevisionId"], command["requestId"], command["idempotencyKey"],
                        json_dump(command), record["commandDigest"], json_dump(request), request["requestDigest"],
                        json_dump(invocation), record["invocationDigest"], json_dump(record), record["recordDigest"],
                        actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "writer-generation.provider-result-sealed",
                    "writer-generation",
                    command["generationId"],
                    {
                        "projectId": project_id,
                        "transactionId": command["revisionTransactionId"],
                        "patchPreviewRevisionId": command["patchPreviewRevisionId"],
                        "requestDigest": request["requestDigest"],
                        "invocationDigest": record["invocationDigest"],
                        "recordDigest": record["recordDigest"],
                        "variantCount": len(invocation["providerResult"]["variants"]),
                        "avatarParticipation": "not-invoked",
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=actor_id,
                    correlation_id=command["generationId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            existing = self._existing_run(project_id, command)
            if existing is not None:
                return json_load(existing["record_json"], {})
            raise WriterGenerationError(
                "writer_generation_write_conflict", "generation append conflicted", status=409,
            ) from error
        return record

    def _append_variant(self, record: Mapping[str, Any]) -> bool:
        existing = self.db.one(
            "SELECT * FROM writer_generation_variants WHERE variant_id=?",
            (record["variantId"],),
        )
        if existing is not None:
            stored = json_load(existing["record_json"], {})
            if stored != record or existing["record_digest"] != record["recordDigest"]:
                raise WriterGenerationError(
                    "writer_generation_idempotency_conflict", "variant identity is bound to different content", status=409,
                )
            return False
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO writer_generation_variants(
                   variant_id,generation_id,project_id,variant_key,branch_id,diff_id,
                   record_json,record_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    record["variantId"], record["generationId"], record["projectId"], record["variantKey"],
                    record["branch"]["branchId"], record["branch"]["diffId"], json_dump(record),
                    record["recordDigest"], record["createdAt"],
                ),
            )
            self.db.append_event(
                "writer-generation.variant-materialized",
                "writer-generation-variant",
                record["variantId"],
                {
                    "generationId": record["generationId"],
                    "projectId": record["projectId"],
                    "branchId": record["branch"]["branchId"],
                    "diffId": record["branch"]["diffId"],
                    "targetDigest": record["branch"]["targetDigest"],
                    "recordDigest": record["recordDigest"],
                    "acceptedHeadMutationPerformed": False,
                    "canonMutationPerformed": False,
                },
                actor_id="system:writer-generation-sealer",
                correlation_id=record["generationId"],
                connection=connection,
            )
        return True

    def _materialize_variants(
        self,
        project_id: str,
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        state: Mapping[str, Any],
        sealed_variants: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        producer = {
            "participantType": "provider-model",
            "assignedRole": "implement",
            "providerId": invocation["executionProvenance"]["providerId"],
            "providerVersion": invocation["executionProvenance"]["providerVersion"],
            "adapterId": invocation["executionProvenance"]["adapterId"],
            "adapterVersion": invocation["executionProvenance"]["adapterVersion"],
            "modelId": invocation["executionProvenance"]["modelId"],
            "modelVersion": invocation["executionProvenance"]["modelVersion"],
            "invocationId": invocation["executionProvenance"]["invocationId"],
            "verificationProbeId": invocation["verification"]["probeId"],
            "verificationDigest": invocation["verification"]["verificationDigest"],
            "avatarParticipation": "not-invoked",
        }
        for sealed_variant in sealed_variants:
            target_put = self.artifacts.put_text(
                project_id,
                sealed_variant["candidateText"],
                artifact_kind="manuscript-snapshot",
                media_type="text/markdown",
                owner_type="revision-transaction",
                owner_id=request["transaction"]["transactionId"],
                relation="writer-variant-target",
                reference_id=sealed_variant["targetReferenceId"],
                expected_digest=sealed_variant["candidateDigest"],
                attributes={
                    "label": sealed_variant["title"],
                    "sourceName": f"{sealed_variant['variantId']}.md",
                    "wordCount": len(sealed_variant["candidateText"].split()),
                    "changeSummary": sealed_variant["summary"],
                    "annotations": {
                        "generation-id": request["generationId"],
                        "variant-key": sealed_variant["variantKey"],
                        "authority": "proposal-only",
                    },
                },
                actor_id="system:writer-generation-sealer",
            )
            target_reference = target_put["reference"]
            diff_text = canonical_unified_diff(
                state["baseContent"],
                sealed_variant["candidateText"],
                request["project"]["manuscriptDigest"],
                sealed_variant["candidateDigest"],
            )
            diff_put = self.artifacts.put_text(
                project_id,
                diff_text,
                artifact_kind="manuscript-diff",
                media_type="text/x-diff",
                owner_type="revision-transaction",
                owner_id=request["transaction"]["transactionId"],
                relation="writer-variant-diff",
                reference_id=sealed_variant["diffReferenceId"],
                attributes={
                    "label": sealed_variant["title"],
                    "sourceName": f"{sealed_variant['variantId']}.diff",
                    "changeSummary": sealed_variant["summary"],
                    "baseArtifactDigest": request["project"]["manuscriptDigest"],
                    "targetArtifactDigest": sealed_variant["candidateDigest"],
                    "annotations": {
                        "generation-id": request["generationId"],
                        "variant-key": sealed_variant["variantKey"],
                        "authority": "proposal-only",
                    },
                },
                actor_id="system:writer-generation-sealer",
            )
            branch_result = self.branches.create_branch(
                project_id,
                sealed_variant["branchId"],
                sealed_variant["branchKey"],
                baseline_snapshot_reference_id=request["project"]["snapshotReferenceId"],
                expected_head_version_id=request["project"]["manuscriptVersionId"],
                expected_head_digest=request["project"]["manuscriptDigest"],
                actor_id="system:writer-generation-sealer",
            )
            diff_result = self.branches.propose_diff(
                project_id,
                sealed_variant["branchId"],
                sealed_variant["diffId"],
                target_snapshot_reference_id=target_reference["referenceId"],
                diff_reference_id=diff_put["reference"]["referenceId"],
                expected_head_version_id=request["project"]["manuscriptVersionId"],
                expected_head_digest=request["project"]["manuscriptDigest"],
                expected_parent_diff_id=None,
                scope=_copy(state["diff"]["scope"]),
                affected_story_object_ids=_copy(state["diff"]["affectedStoryObjectIds"]),
                semantic_summary={
                    "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                    "summary": sealed_variant["title"],
                    "intent": request["constraints"]["intent"],
                    "narrativeEffects": [sealed_variant["summary"]],
                    "continuityRisks": [
                        "Semantic invariant, ambiguity, and continuity evaluation remains pending."
                    ],
                },
                actor_id="system:writer-generation-sealer",
            )
            if branch_result["headMutationPerformed"] or diff_result["headMutationPerformed"]:
                raise WriterGenerationError(
                    "writer_generation_authority_invalid", "branch materialization mutated the accepted head", status=500,
                )
            diff_document = diff_result["diff"]
            if diff_document["target"]["snapshotDigest"] != sealed_variant["candidateDigest"]:
                raise WriterGenerationError(
                    "writer_generation_digest_mismatch", "materialized branch target digest drifted", status=500,
                )
            created_at = diff_document["createdAt"]
            record = {
                "schemaVersion": VARIANT_VERSION,
                "variantId": sealed_variant["variantId"],
                "generationId": request["generationId"],
                "projectId": project_id,
                "variantKey": sealed_variant["variantKey"],
                "title": sealed_variant["title"],
                "summary": sealed_variant["summary"],
                "sourceBinding": {
                    "acceptedManuscriptVersionId": request["project"]["manuscriptVersionId"],
                    "acceptedManuscriptDigest": request["project"]["manuscriptDigest"],
                    "revisionTransactionId": request["transaction"]["transactionId"],
                    "transactionDigest": request["transaction"]["transactionDigest"],
                    "acceptedProposalId": request["transaction"]["acceptedProposalId"],
                    "patchPreviewProposalId": request["patchPreview"]["proposalId"],
                    "patchPreviewRevisionId": request["patchPreview"]["revisionId"],
                    "patchPreviewRevisionDigest": request["patchPreview"]["revisionRecordDigest"],
                    "requestId": request["requestId"],
                    "requestDigest": request["requestDigest"],
                    "providerInvocationDigest": _digest(invocation),
                },
                "implementationParticipant": _copy(producer),
                "branch": {
                    "branchId": diff_document["branchId"],
                    "branchRecordDigest": branch_result["branch"]["recordDigest"],
                    "diffId": diff_document["diffId"],
                    "diffRecordDigest": diff_document["recordDigest"],
                    "candidateManuscriptVersionId": diff_document["target"]["manuscriptVersionId"],
                    "targetSnapshotReferenceId": target_reference["referenceId"],
                    "targetDigest": sealed_variant["candidateDigest"],
                    "diffArtifactReferenceId": diff_put["reference"]["referenceId"],
                },
                "allowedChanges": _copy(sealed_variant["editRecords"]),
                "mechanicalValidation": {
                    "state": "passed",
                    "offsetUnit": "unicode-code-point",
                    "allowedSpanCount": len(sealed_variant["editRecords"]),
                    "outsideAllowedSpansUnchanged": True,
                    "unchangedRegions": _copy(sealed_variant["unchangedRegions"]),
                    "protectedInvariants": _copy(sealed_variant["invariantGuards"]),
                    "intentionalAmbiguities": _copy(sealed_variant["ambiguityGuards"]),
                },
                "evaluation": {
                    "state": "pending-independent-evaluation",
                    "semanticInvariantCertification": "not-performed",
                    "ambiguityCertification": "not-performed",
                    "continuityCertification": "not-performed",
                    "producerSelfCertificationAllowed": False,
                },
                "authority": _copy(AUTHORITY),
                "createdAt": created_at,
                "truthBoundary": TRUTH_BOUNDARY,
            }
            record["recordDigest"] = _sealed(record)
            self._append_variant(record)
            output.append(record)
        return output

    def _append_completion(self, generation_id: str, variants: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        existing = self.db.one(
            "SELECT * FROM writer_generation_completions WHERE generation_id=?",
            (generation_id,),
        )
        variant_bindings = [
            {"variantId": item["variantId"], "recordDigest": item["recordDigest"]}
            for item in variants
        ]
        if existing is not None:
            stored = json_load(existing["record_json"], {})
            if stored.get("variants") != variant_bindings or stored.get("recordDigest") != existing["record_digest"]:
                raise WriterGenerationError(
                    "writer_generation_idempotency_conflict", "completion conflicts with materialized variants", status=409,
                )
            return stored
        created_at = utc_now()
        completion_id = f"writer-completion-{hashlib.sha256(generation_id.encode('utf-8')).hexdigest()[:24]}"
        record = {
            "schemaVersion": COMPLETION_VERSION,
            "completionId": completion_id,
            "generationId": generation_id,
            "variants": variant_bindings,
            "state": "complete-inert-variants",
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
        }
        record["recordDigest"] = _sealed(record)
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO writer_generation_completions(
                   completion_id,generation_id,record_json,record_digest,created_at) VALUES(?,?,?,?,?)""",
                (completion_id, generation_id, json_dump(record), record["recordDigest"], created_at),
            )
            self.db.append_event(
                "writer-generation.completed",
                "writer-generation",
                generation_id,
                {
                    "completionId": completion_id,
                    "variantIds": [item["variantId"] for item in variants],
                    "variantRecordDigests": [item["recordDigest"] for item in variants],
                    "recordDigest": record["recordDigest"],
                    "acceptedHeadMutationPerformed": False,
                    "canonMutationPerformed": False,
                },
                actor_id="system:writer-generation-sealer",
                correlation_id=generation_id,
                connection=connection,
            )
        return record

    def generate(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
        allow_test: bool = False,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _identifier(actor_id, "actorId")
        command = validate_writer_generation_command(value)
        existing = self._existing_run(project_id, command)
        if existing is not None:
            completion = self.db.one(
                "SELECT 1 FROM writer_generation_completions WHERE generation_id=?",
                (command["generationId"],),
            )
            if completion is not None:
                result = self.get(project_id, command["generationId"])
                assert result is not None
                return {**result, "idempotentReplay": True, "providerInvoked": False}
            state = self._source_state(project_id, command)
            request = validate_writer_generation_request(json_load(existing["request_json"], {}))
            invocation = validate_writer_generation_invocation(
                json_load(existing["invocation_json"], {}), request, allow_test=True, require_current=False
            )
            provider_invoked = False
        else:
            state = self._source_state(project_id, command)
            request = self._build_request(project_id, command, state, allow_test=allow_test)
            invocation = validate_writer_generation_invocation(
                self.provider.invoke_writer_generation(request, allow_test=allow_test),
                request,
                allow_test=allow_test,
                require_current=True,
            )
            sealed_before_write = self._seal_variants(request, invocation, state)
            self._append_run(project_id, command, request, invocation, actor_id=actor_id)
            provider_invoked = True
            variants = self._materialize_variants(project_id, request, invocation, state, sealed_before_write)
            self._append_completion(command["generationId"], variants)
            result = self.get(project_id, command["generationId"])
            assert result is not None
            return {**result, "idempotentReplay": False, "providerInvoked": provider_invoked}

        sealed = self._seal_variants(request, invocation, state)
        variants = self._materialize_variants(project_id, request, invocation, state, sealed)
        self._append_completion(command["generationId"], variants)
        result = self.get(project_id, command["generationId"])
        assert result is not None
        return {**result, "idempotentReplay": True, "providerInvoked": provider_invoked}

    def get(self, project_id: str, generation_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        generation_id = _identifier(generation_id, "generationId")
        row = self.db.one(
            "SELECT * FROM writer_generation_runs WHERE generation_id=? AND project_id=?",
            (generation_id, project_id),
        )
        if row is None:
            return None
        run = json_load(row["record_json"], {})
        variants = [
            json_load(item["record_json"], {})
            for item in self.db.all(
                "SELECT record_json FROM writer_generation_variants WHERE generation_id=? ORDER BY sequence",
                (generation_id,),
            )
        ]
        completion_row = self.db.one(
            "SELECT record_json FROM writer_generation_completions WHERE generation_id=?",
            (generation_id,),
        )
        completion = json_load(completion_row["record_json"], {}) if completion_row else None
        return {
            "schemaVersion": "hapa.writer-generation.v1",
            "storeVersion": STORE_VERSION,
            "run": run,
            "variants": variants,
            "completion": completion,
            "state": "complete" if completion else "recoverable-incomplete",
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project_head(project_id)
        rows = self.db.all(
            "SELECT generation_id FROM writer_generation_runs WHERE project_id=? ORDER BY sequence DESC",
            (project_id,),
        )
        items = []
        for row in rows:
            item = self.get(project_id, row["generation_id"])
            if item is not None:
                items.append(item)
        return {
            "schemaVersion": "hapa.writer-generation-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "authority": _copy(AUTHORITY),
        }

    def replay(self, project_id: str, generation_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        generation_id = _identifier(generation_id, "generationId")
        row = self.db.one(
            "SELECT * FROM writer_generation_runs WHERE generation_id=? AND project_id=?",
            (generation_id, project_id),
        )
        if row is None:
            raise WriterGenerationError("writer_generation_unknown", "writer generation was not found", status=404)
        failures: list[str] = []
        command = json_load(row["command_json"], {})
        request = json_load(row["request_json"], {})
        invocation = json_load(row["invocation_json"], {})
        run = json_load(row["record_json"], {})
        try:
            validate_writer_generation_command(command)
            checked_request = validate_writer_generation_request(request)
            validate_writer_generation_invocation(
                invocation, checked_request, allow_test=True, require_current=False
            )
        except WriterGenerationError as error:
            failures.append(error.code)
        for field, value, expected in (
            ("commandDigest", command, row["command_digest"]),
            ("requestDigest", _request_material(request), row["request_digest"]),
            ("invocationDigest", invocation, row["invocation_digest"]),
        ):
            if _digest(value) != expected or run.get(field) != expected:
                failures.append(f"{field}-mismatch")
        if not isinstance(run, Mapping) or _sealed(run) != row["record_digest"] or run.get("recordDigest") != row["record_digest"]:
            failures.append("run-record-digest-mismatch")
        variant_rows = self.db.all(
            "SELECT * FROM writer_generation_variants WHERE generation_id=? ORDER BY sequence",
            (generation_id,),
        )
        variant_bindings = []
        for variant_row in variant_rows:
            record = json_load(variant_row["record_json"], {})
            if _sealed(record) != variant_row["record_digest"] or record.get("recordDigest") != variant_row["record_digest"]:
                failures.append(f"variant-record-digest-mismatch:{variant_row['variant_id']}")
                continue
            try:
                branch_replay = self.branches.replay_diff(project_id, record["branch"]["diffId"])
                if branch_replay.get("valid") is False:
                    failures.append(f"branch-replay-failed:{variant_row['variant_id']}")
                target = self.artifacts.read_text(project_id, record["branch"]["targetSnapshotReferenceId"])
                if digest_text(target) != record["branch"]["targetDigest"]:
                    failures.append(f"target-digest-mismatch:{variant_row['variant_id']}")
                for region in record["mechanicalValidation"]["unchangedRegions"]:
                    source_text = self.artifacts.read_text(project_id, request["project"]["snapshotReferenceId"])
                    before = source_text[region["baseStartOffset"]:region["baseEndOffset"]]
                    after = target[region["targetStartOffset"]:region["targetEndOffset"]]
                    if before != after or digest_text(after) != region["textDigest"]:
                        failures.append(f"scope-replay-failed:{variant_row['variant_id']}")
                        break
            except (BranchDiffError, KeyError, ValueError) as error:
                failures.append(f"variant-replay-error:{variant_row['variant_id']}:{type(error).__name__}")
            variant_bindings.append({
                "variantId": record.get("variantId"), "recordDigest": record.get("recordDigest")
            })
        completion_row = self.db.one(
            "SELECT * FROM writer_generation_completions WHERE generation_id=?",
            (generation_id,),
        )
        completion = json_load(completion_row["record_json"], {}) if completion_row else None
        if completion is None:
            failures.append("completion-missing")
        elif (
            _sealed(completion) != completion_row["record_digest"]
            or completion.get("recordDigest") != completion_row["record_digest"]
            or completion.get("variants") != variant_bindings
        ):
            failures.append("completion-replay-failed")
        expected_variant_count = len(invocation.get("providerResult", {}).get("variants", []))
        if len(variant_rows) != expected_variant_count:
            failures.append("variant-count-incomplete")
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "generationId": generation_id,
            "valid": not failures,
            "failures": failures,
            "variantCount": len(variant_rows),
            "expectedVariantCount": expected_variant_count,
            "completionPresent": completion is not None,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project_head(project_id)
        rows = self.db.all(
            "SELECT generation_id FROM writer_generation_runs WHERE project_id=? ORDER BY sequence",
            (project_id,),
        )
        items = []
        for row in rows:
            try:
                replay = self.replay(project_id, row["generation_id"])
            except WriterGenerationError as error:
                replay = {
                    "generationId": row["generation_id"],
                    "valid": False,
                    "failures": [error.code],
                    "completionPresent": False,
                }
            items.append(replay)
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "validCount": sum(item["valid"] for item in items),
            "incompleteOrInvalidCount": sum(not item["valid"] for item in items),
            "mutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }

    def template(
        self,
        project_id: str,
        *,
        revision_transaction_id: str,
        accepted_proposal_id: str,
        patch_preview_proposal_id: str,
        patch_preview_revision_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        preview = self.previews.preview(
            project_id, patch_preview_proposal_id, revision_id=patch_preview_revision_id
        )
        transaction_row = self.db.one(
            "SELECT payload_json,status,base_version_id FROM revision_transactions WHERE id=? AND project_id=?",
            (revision_transaction_id, project_id),
        )
        proposal = self.db.one(
            "SELECT status FROM proposals WHERE id=? AND transaction_id=?",
            (accepted_proposal_id, revision_transaction_id),
        )
        if transaction_row is None or proposal is None:
            raise WriterGenerationError(
                "writer_generation_transaction_unknown", "transaction or accepted proposal was not found", status=404,
            )
        transaction = json_load(transaction_row["payload_json"], {})
        head = self._project_head(project_id)
        return {
            "schemaVersion": TEMPLATE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "eligibility": {
                "transactionAccepted": transaction_row["status"] == "accepted",
                "proposalAccepted": proposal["status"] == "accepted",
                "headCurrent": transaction_row["base_version_id"] == head["manuscriptVersionId"] and not preview["staleHead"],
                "patchPreviewRevisionCurrent": (
                    self.db.one(
                        "SELECT revision_id FROM patch_preview_revisions WHERE proposal_id=? ORDER BY sequence DESC LIMIT 1",
                        (patch_preview_proposal_id,),
                    ) or {}
                ).get("revision_id") == patch_preview_revision_id,
                "selectedStoryStateOperationCount": sum(
                    item["operation"]["selected"] for item in preview["storyStateOperations"]
                ),
            },
            "bindings": {
                "revisionTransactionId": revision_transaction_id,
                "acceptedProposalId": accepted_proposal_id,
                "patchPreviewProposalId": patch_preview_proposal_id,
                "patchPreviewRevisionId": patch_preview_revision_id,
                "expectedPatchPreviewRecordDigest": preview["revision"]["recordDigest"],
                "expectedHeadVersionId": head["manuscriptVersionId"],
                "expectedHeadDigest": head["manuscriptDigest"],
            },
            "selectedProseSpans": [
                {
                    "operationId": span["operationId"],
                    "sourceSpanId": span["spanId"],
                    "baseStartOffset": span["baseStartOffset"],
                    "baseEndOffset": span["baseEndOffset"],
                    "beforeDigest": span["beforeDigest"],
                    "referenceAfterDigest": span["afterDigest"],
                }
                for span in preview["exactDiff"]["changedSpans"] if span["selected"]
            ],
            "protectedInvariants": _copy(transaction.get("protectedInvariants") or []),
            "guardInstruction": (
                "Bind every protected invariant, in order, to one or more exact accepted-manuscript anchors outside "
                "editable span interiors. Declare intentional ambiguities the same way."
            ),
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
