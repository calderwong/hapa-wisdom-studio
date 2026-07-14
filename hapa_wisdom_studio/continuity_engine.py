from __future__ import annotations

import copy
import hashlib
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .character_coreference import CharacterCoreferenceStore
from .db import Database, json_dump, json_load
from .hierarchy import HierarchyStore
from .knowledge_belief_state import KnowledgeBeliefStateStore
from .temporal_model import TemporalModelStore
from .world_systems import WorldSystemsStore


STORE_VERSION = "hapa-continuity-engine-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.continuity-engine-append-request.v1"
REVISION_SCHEMA_VERSION = "hapa.continuity-engine-revision.v1"
BINDING_SCHEMA_VERSION = "hapa.continuity-upstream-binding-bundle.v1"
SEMANTIC_BINDING_SCHEMA_VERSION = "hapa.continuity-semantic-candidate-binding.v1"
SPAN_SCHEMA_VERSION = "hapa.continuity-source-span.v1"
REF_SCHEMA_VERSION = "hapa.continuity-upstream-item-ref.v1"
VALUE_SCHEMA_VERSION = "hapa.continuity-state-value.v1"
ATTESTATION_SCHEMA_VERSION = "hapa.continuity-canon-attestation.v1"
PROVENANCE_SCHEMA_VERSION = "hapa.continuity-provenance.v1"
ASSERTION_SCHEMA_VERSION = "hapa.continuity-state-assertion.v1"
TICKET_SCHEMA_VERSION = "hapa.continuity-defect-ticket.v1"
RESOLUTION_SCHEMA_VERSION = "hapa.continuity-resolution.v1"
REVIEW_REQUEST_SCHEMA_VERSION = "hapa.continuity-ticket-review-request.v1"
REVIEW_SCHEMA_VERSION = "hapa.continuity-ticket-review.v1"
UPDATE_SCHEMA_VERSION = "hapa.continuity-dependent-state-update.v1"
PROJECTION_SCHEMA_VERSION = "hapa.continuity-state-projection.v1"
REPLAY_SCHEMA_VERSION = "hapa.continuity-engine-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.continuity-engine-recovery.v1"

DOMAINS = (
    "inventory", "injury", "ability", "relationship", "knowledge",
    "timeline", "place", "travel", "world-rule",
)
FINDING_CLASSES = ("contradiction", "uncertainty", "intentional-change")
SEVERITIES = ("critical", "high", "medium", "low")
ASSERTION_MODES = (
    "human-canon-reference", "source-observation-not-canon", "upstream-candidate-not-canon",
)
CERTAINTIES = ("certain", "probable", "uncertain", "unknown")
CHANGE_INTENTS = ("continuity", "explicit-intentional-change", "unknown")
VALUE_KINDS = ("text", "number", "boolean", "reference", "reference-set", "range", "status", "unknown")
REF_TYPES = (
    "coreference-alias", "coreference-cluster", "temporal-event", "temporal-occurrence",
    "knowledge-claim", "knowledge-access", "world-object", "world-claim", "world-edge",
    "semantic-candidate", "story-object-revision", "project",
)
REVIEW_DECISIONS = (
    "confirm-defect", "accept-intentional-change", "accept-fix", "mark-uncertain",
    "dismiss", "defer", "reopen",
)
REVIEW_STATUSES = ("open", "acknowledged", "resolved", "uncertain", "dismissed", "deferred")
RESOLUTION_KINDS = (
    "intentional-change", "retain-earlier", "retain-later", "replacement", "mark-uncertain",
)
CHANGE_CLASSES = ("initial", "patch", "minor", "major")

MAX_ITEMS = 50_000
MAX_REFS = 512

AUTHORITY = {
    "layer": "continuity-analysis-and-human-resolution-overlay",
    "canonStatus": "reference-only-no-promotion",
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "coreferenceMutationPerformed": False,
    "temporalMutationPerformed": False,
    "knowledgeStateMutationPerformed": False,
    "worldSystemMutationPerformed": False,
    "semanticCandidateMutationPerformed": False,
    "automaticResolutionAllowed": False,
}
REVIEW_AUTHORITY = {
    "scope": "continuity-ticket-and-dependent-overlay-only",
    "humanDecisionRequired": True,
    "upstreamMutationPerformed": False,
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
}
TRUTH_BOUNDARY = (
    "Continuity findings compare explicit, evidence-bound state assertions. They distinguish contradiction, "
    "uncertainty, and intentional change; they do not establish canon or alter manuscript, accepted head, "
    "character coreference, time, knowledge, world, hierarchy, semantic candidates, or Story Objects. "
    "A human resolution may append only a continuity dependent-state overlay."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class ContinuityEngineError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409, details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self), "details": _copy(self.details)}


class StaleContinuityRevisionError(ContinuityEngineError):
    def __init__(self, message: str = "continuity revision parent is stale"):
        super().__init__("continuity_stale_parent", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    material = _copy(dict(value))
    material.pop(field, None)
    return _digest_document(material)


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be an object", status=400)
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise ContinuityEngineError(
            "continuity_input_invalid", f"{label} must use its closed contract", status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a portable identifier", status=400)
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    return None if value is None else _identifier(value, label)


def _stable_key(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _KEY_RE.fullmatch(value):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a lowercase stable key", status=400)
    return value


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be bounded non-empty text", status=400)
    return value.strip()


def _nullable_text(value: Any, label: str, maximum: int = 500) -> str | None:
    return None if value is None else _text(value, label, maximum)


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a lowercase SHA-256 digest", status=400)
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    return None if value is None else _digest(value, label)


def _timestamp(value: Any, label: str) -> str:
    text = _text(value, label, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be ISO-8601", status=400) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must include a timezone", status=400)
    return text


def _confidence(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= float(value) <= 1:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be between zero and one", status=400)
    return float(value)


def _positive_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a positive integer", status=400)
    return value


def _id_list(value: Any, label: str, *, minimum: int = 0, maximum: int = MAX_REFS) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a bounded identifier array", status=400)
    result = [_identifier(item, f"{label}[]") for item in value]
    if result != sorted(set(result)):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be unique and ordered", status=400)
    return result


def _semver(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be strict X.Y.Z", status=400)
    return value


def _expected_version(prior: str, change_class: str) -> str:
    major, minor, patch = (int(item) for item in prior.split("."))
    if change_class == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    if change_class == "major":
        return f"{major + 1}.0.0"
    raise ContinuityEngineError("continuity_version_invalid", "non-root revision cannot be initial", status=400)


def _seal(item: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = _copy(dict(item))
    result[field] = _digest_document(result)
    return result


def _validate_sealed(value: Mapping[str, Any], field: str, sealer: Any, label: str) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop(field, None), f"{label}.{field}")
    rebuilt = sealer(item)
    if rebuilt[field] != supplied:
        raise ContinuityEngineError("continuity_digest_drift", f"{label} digest drifted")
    return rebuilt


def seal_semantic_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "candidateId", "candidateRevisionId", "candidateDigest", "semanticKind",
            "evidenceStatus", "reviewStatus", "projectId", "manuscriptVersionId", "hierarchyUnitId",
            "unitDigest", "batchId", "requestId", "requestDigest", "providerId", "providerVersion",
            "modelId", "modelVersion", "adapterId", "adapterVersion", "promptId", "promptVersion",
            "actorId", "createdAt",
        },
        "semanticBinding",
    )
    if item["schemaVersion"] != SEMANTIC_BINDING_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "semantic binding schema is unsupported", status=400)
    for field in (
        "candidateId", "candidateRevisionId", "projectId", "manuscriptVersionId", "hierarchyUnitId",
        "batchId", "requestId", "actorId",
    ):
        item[field] = _identifier(item[field], f"semanticBinding.{field}")
    for field in ("candidateDigest", "unitDigest", "requestDigest"):
        item[field] = _digest(item[field], f"semanticBinding.{field}")
    for field in (
        "semanticKind", "evidenceStatus", "reviewStatus", "providerId", "providerVersion", "modelId",
        "modelVersion", "adapterId", "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _text(item[field], f"semanticBinding.{field}", 200)
    item["createdAt"] = _timestamp(item["createdAt"], "semanticBinding.createdAt")
    return _seal(item, "bindingDigest")


def validate_semantic_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "bindingDigest", seal_semantic_binding, "semanticBinding")


def _validate_identity_record(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    item = _closed(value, fields, label)
    for field, raw in list(item.items()):
        if field.endswith("Digest"):
            item[field] = _nullable_digest(raw, f"{label}.{field}")
        elif field.endswith("Id"):
            item[field] = _nullable_identifier(raw, f"{label}.{field}")
        elif field.endswith("Version"):
            item[field] = _text(raw, f"{label}.{field}", 200)
        elif field.endswith("Count"):
            if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
                raise ContinuityEngineError("continuity_input_invalid", f"{label}.{field} must be a nonnegative integer", status=400)
        else:
            item[field] = _text(raw, f"{label}.{field}", 500)
    return item


def seal_binding_bundle(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "project", "acceptedHead", "hierarchy", "coreference", "temporal",
            "knowledge", "world", "storyObjectProjectionDigest", "semanticCandidates",
        },
        "bindingBundle",
    )
    if item["schemaVersion"] != BINDING_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "binding bundle schema is unsupported", status=400)
    item["project"] = _validate_identity_record(
        item["project"], {"projectId", "name", "kind", "status", "constitutionDigest", "projectRecordDigest"},
        "bindingBundle.project",
    )
    item["acceptedHead"] = _validate_identity_record(
        item["acceptedHead"], {"manuscriptVersionId", "manuscriptDigest", "sourceDocumentId", "sourceDocumentDigest"},
        "bindingBundle.acceptedHead",
    )
    item["hierarchy"] = _validate_identity_record(
        item["hierarchy"], {"manifestId", "projectionDigest", "manuscriptVersionId", "manuscriptDigest", "unitCount"},
        "bindingBundle.hierarchy",
    )
    item["coreference"] = _validate_identity_record(
        item["coreference"], {"projectId", "projectionDigest", "headResolutionId", "headRecordDigest", "resolutionCount"},
        "bindingBundle.coreference",
    )
    item["temporal"] = _validate_identity_record(
        item["temporal"], {"modelId", "revisionId", "modelVersion", "recordDigest", "temporalIndexDigest"},
        "bindingBundle.temporal",
    )
    item["knowledge"] = _validate_identity_record(
        item["knowledge"], {"modelId", "revisionId", "modelVersion", "recordDigest", "knowledgeIndexDigest"},
        "bindingBundle.knowledge",
    )
    item["world"] = _validate_identity_record(
        item["world"], {"modelId", "revisionId", "modelVersion", "recordDigest", "systemIndexDigest"},
        "bindingBundle.world",
    )
    item["storyObjectProjectionDigest"] = _digest(
        item["storyObjectProjectionDigest"], "bindingBundle.storyObjectProjectionDigest"
    )
    if not isinstance(item["semanticCandidates"], list) or not 1 <= len(item["semanticCandidates"]) <= MAX_REFS:
        raise ContinuityEngineError("continuity_input_invalid", "binding bundle requires semantic candidates", status=400)
    item["semanticCandidates"] = [validate_semantic_binding(candidate) for candidate in item["semanticCandidates"]]
    ids = [candidate["candidateRevisionId"] for candidate in item["semanticCandidates"]]
    if ids != sorted(set(ids)):
        raise ContinuityEngineError("continuity_input_invalid", "semantic bindings must be unique and ordered", status=400)
    project_id = item["project"]["projectId"]
    version_id = item["acceptedHead"]["manuscriptVersionId"]
    if (
        item["coreference"]["projectId"] != project_id
        or item["hierarchy"]["manuscriptVersionId"] != version_id
        or item["hierarchy"]["manuscriptDigest"] != item["acceptedHead"]["manuscriptDigest"]
        or any(candidate["projectId"] != project_id or candidate["manuscriptVersionId"] != version_id for candidate in item["semanticCandidates"])
    ):
        raise ContinuityEngineError("continuity_cross_project_reference", "upstream bindings must share project and accepted version", status=400)
    return _seal(item, "bindingDigest")


def validate_binding_bundle(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "bindingDigest", seal_binding_bundle, "bindingBundle")


def seal_source_span(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "spanId", "projectId", "sourceDocumentId", "sourceDocumentDigest",
            "manuscriptVersionId", "manuscriptDigest", "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitId", "unitDigest", "unitStartOffset", "unitEndOffset", "spanStartOffset",
            "spanEndOffset", "quote", "quoteDigest", "sourceChunkIds", "sourceChunkDigests", "evidenceRole",
        },
        "sourceSpan",
    )
    if item["schemaVersion"] != SPAN_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "source-span schema is unsupported", status=400)
    for field in ("spanId", "projectId", "sourceDocumentId", "manuscriptVersionId", "hierarchyManifestId", "hierarchyUnitId"):
        item[field] = _identifier(item[field], f"sourceSpan.{field}")
    for field in ("sourceDocumentDigest", "manuscriptDigest", "hierarchyProjectionDigest", "unitDigest", "quoteDigest"):
        item[field] = _digest(item[field], f"sourceSpan.{field}")
    for field in ("unitStartOffset", "unitEndOffset", "spanStartOffset", "spanEndOffset"):
        if isinstance(item[field], bool) or not isinstance(item[field], int) or item[field] < 0:
            raise ContinuityEngineError("continuity_input_invalid", f"sourceSpan.{field} must be nonnegative", status=400)
    if not (
        item["unitStartOffset"] <= item["spanStartOffset"] < item["spanEndOffset"] <= item["unitEndOffset"]
    ):
        raise ContinuityEngineError("continuity_span_invalid", "source span must be inside its hierarchy unit", status=400)
    item["quote"] = _text(item["quote"], "sourceSpan.quote", 20_000)
    item["sourceChunkIds"] = _id_list(item["sourceChunkIds"], "sourceSpan.sourceChunkIds", minimum=1)
    if not isinstance(item["sourceChunkDigests"], list) or len(item["sourceChunkDigests"]) != len(item["sourceChunkIds"]):
        raise ContinuityEngineError("continuity_span_invalid", "source chunk IDs and digests must pair", status=400)
    item["sourceChunkDigests"] = [_digest(value, "sourceSpan.sourceChunkDigests[]") for value in item["sourceChunkDigests"]]
    if item["evidenceRole"] not in ("earlier-state", "later-state", "counterevidence", "context"):
        raise ContinuityEngineError("continuity_input_invalid", "source span evidence role is unsupported", status=400)
    return _seal(item, "spanDigest")


def validate_source_span(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "spanDigest", seal_source_span, "sourceSpan")


def seal_upstream_ref(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "refId", "refType", "itemId", "itemDigest", "bindingDigest", "truthStatus"},
        "upstreamRef",
    )
    if item["schemaVersion"] != REF_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "upstream-ref schema is unsupported", status=400)
    for field in ("refId", "itemId"):
        item[field] = _identifier(item[field], f"upstreamRef.{field}")
    if item["refType"] not in REF_TYPES:
        raise ContinuityEngineError("continuity_input_invalid", "upstream-ref type is unsupported", status=400)
    item["itemDigest"] = _digest(item["itemDigest"], "upstreamRef.itemDigest")
    item["bindingDigest"] = _digest(item["bindingDigest"], "upstreamRef.bindingDigest")
    if item["truthStatus"] not in (
        "exact-upstream-record", "human-reviewed-not-canon", "semantic-candidate-not-canon",
        "human-canon-reference-not-engine-promotion",
    ):
        raise ContinuityEngineError("continuity_input_invalid", "upstream-ref truth status is unsupported", status=400)
    return _seal(item, "refDigest")


def validate_upstream_ref(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "refDigest", seal_upstream_ref, "upstreamRef")


def seal_state_value(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "kind", "textValue", "numberValue", "booleanValue", "referenceIds",
            "minimum", "maximum", "unit",
        },
        "stateValue",
    )
    if item["schemaVersion"] != VALUE_SCHEMA_VERSION or item["kind"] not in VALUE_KINDS:
        raise ContinuityEngineError("continuity_input_invalid", "state-value schema or kind is unsupported", status=400)
    item["textValue"] = _nullable_text(item["textValue"], "stateValue.textValue", 2_000)
    for field in ("numberValue", "minimum", "maximum"):
        raw = item[field]
        if raw is not None and (isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw))):
            raise ContinuityEngineError("continuity_input_invalid", f"stateValue.{field} must be null or finite", status=400)
    if item["booleanValue"] is not None and not isinstance(item["booleanValue"], bool):
        raise ContinuityEngineError("continuity_input_invalid", "stateValue.booleanValue must be null or boolean", status=400)
    item["referenceIds"] = _id_list(item["referenceIds"], "stateValue.referenceIds")
    item["unit"] = _nullable_text(item["unit"], "stateValue.unit", 100)
    active = {
        "text": item["textValue"] is not None,
        "number": item["numberValue"] is not None,
        "boolean": item["booleanValue"] is not None,
        "reference": len(item["referenceIds"]) == 1,
        "reference-set": len(item["referenceIds"]) >= 1,
        "range": item["minimum"] is not None and item["maximum"] is not None and item["unit"] is not None,
        "status": item["textValue"] is not None,
        "unknown": all(item[field] is None for field in ("textValue", "numberValue", "booleanValue", "minimum", "maximum", "unit")) and not item["referenceIds"],
    }
    if not active[item["kind"]]:
        raise ContinuityEngineError("continuity_value_invalid", "state value does not match its declared kind", status=400)
    if item["kind"] == "range" and item["minimum"] > item["maximum"]:
        raise ContinuityEngineError("continuity_value_invalid", "state range minimum exceeds maximum", status=400)
    allowed_fields = {
        "text": {"textValue"}, "status": {"textValue"}, "number": {"numberValue"},
        "boolean": {"booleanValue"}, "reference": {"referenceIds"}, "reference-set": {"referenceIds"},
        "range": {"minimum", "maximum", "unit"}, "unknown": set(),
    }[item["kind"]]
    present = {
        field for field in ("textValue", "numberValue", "booleanValue", "minimum", "maximum", "unit")
        if item[field] is not None
    }
    if item["referenceIds"]:
        present.add("referenceIds")
    if present != allowed_fields:
        raise ContinuityEngineError("continuity_value_invalid", "state value carries fields outside its kind", status=400)
    return _seal(item, "valueDigest")


def validate_state_value(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "valueDigest", seal_state_value, "stateValue")


def seal_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "temporalRevisionId", "temporalRecordDigest", "eventId", "eventDigest",
            "storyOrdinal", "occurrenceId", "occurrenceDigest", "discourseOrdinal", "hierarchyUnitIds",
        },
        "temporalPoint",
    )
    if item["schemaVersion"] != "hapa.continuity-temporal-point.v1":
        raise ContinuityEngineError("continuity_input_invalid", "temporal-point schema is unsupported", status=400)
    for field in ("temporalRevisionId", "eventId"):
        item[field] = _identifier(item[field], f"temporalPoint.{field}")
    for field in ("temporalRecordDigest", "eventDigest"):
        item[field] = _digest(item[field], f"temporalPoint.{field}")
    item["storyOrdinal"] = _positive_integer(item["storyOrdinal"], "temporalPoint.storyOrdinal")
    item["occurrenceId"] = _nullable_identifier(item["occurrenceId"], "temporalPoint.occurrenceId")
    item["occurrenceDigest"] = _nullable_digest(item["occurrenceDigest"], "temporalPoint.occurrenceDigest")
    if item["discourseOrdinal"] is not None:
        item["discourseOrdinal"] = _positive_integer(item["discourseOrdinal"], "temporalPoint.discourseOrdinal")
    triple = (item["occurrenceId"], item["occurrenceDigest"], item["discourseOrdinal"])
    if not (all(value is None for value in triple) or all(value is not None for value in triple)):
        raise ContinuityEngineError("continuity_temporal_invalid", "occurrence identity, digest, and ordinal must appear together", status=400)
    item["hierarchyUnitIds"] = _id_list(item["hierarchyUnitIds"], "temporalPoint.hierarchyUnitIds", minimum=0)
    return _seal(item, "pointDigest")


def validate_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "pointDigest", seal_temporal_point, "temporalPoint")


def seal_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "providerId", "providerVersion",
            "modelId", "modelVersion", "adapterId", "adapterVersion", "promptId", "promptVersion",
            "methodId", "methodVersion", "createdAt", "truthBoundary", "canonPromotionClaimed",
            "upstreamMutationClaimed", "avatarParticipationClaimed",
        },
        "provenance",
    )
    if item["schemaVersion"] != PROVENANCE_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "provenance schema is unsupported", status=400)
    item["actorId"] = _identifier(item["actorId"], "provenance.actorId")
    if item["actorKind"] not in ("human", "system", "agent", "provider-model"):
        raise ContinuityEngineError("continuity_input_invalid", "provenance actor kind is unsupported", status=400)
    item["invocationId"] = _nullable_identifier(item["invocationId"], "provenance.invocationId")
    for field in (
        "providerId", "providerVersion", "modelId", "modelVersion", "adapterId", "adapterVersion",
        "promptId", "promptVersion",
    ):
        item[field] = _nullable_text(item[field], f"provenance.{field}", 200)
    item["methodId"] = _identifier(item["methodId"], "provenance.methodId")
    item["methodVersion"] = _text(item["methodVersion"], "provenance.methodVersion", 100)
    item["createdAt"] = _timestamp(item["createdAt"], "provenance.createdAt")
    if (
        item["truthBoundary"] != "continuity-assertion-or-analysis-not-engine-canon-promotion"
        or item["canonPromotionClaimed"] is not False or item["upstreamMutationClaimed"] is not False
        or item["avatarParticipationClaimed"] is not False
    ):
        raise ContinuityEngineError("continuity_authority_forbidden", "provenance cannot claim canon promotion, upstream writes, or Avatar participation", status=403)
    if item["actorKind"] == "provider-model" and any(
        item[field] is None for field in ("invocationId", "providerId", "providerVersion", "modelId", "modelVersion")
    ):
        raise ContinuityEngineError("continuity_provenance_incomplete", "provider provenance is incomplete", status=400)
    return _seal(item, "provenanceDigest")


def validate_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "provenanceDigest", seal_provenance, "provenance")


def seal_canon_attestation(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "attestationId", "decisionId", "assertionIds", "actorId", "rationale",
            "createdAt", "attestationStatus", "authorityScope",
        },
        "canonAttestation",
    )
    if item["schemaVersion"] != ATTESTATION_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "canon-attestation schema is unsupported", status=400)
    for field in ("attestationId", "decisionId", "actorId"):
        item[field] = _identifier(item[field], f"canonAttestation.{field}")
    if not item["actorId"].startswith("human:"):
        raise ContinuityEngineError("continuity_authority_forbidden", "canon reference attestation requires a human", status=403)
    item["assertionIds"] = _id_list(item["assertionIds"], "canonAttestation.assertionIds", minimum=1, maximum=MAX_ITEMS)
    item["rationale"] = _text(item["rationale"], "canonAttestation.rationale", 4_000)
    item["createdAt"] = _timestamp(item["createdAt"], "canonAttestation.createdAt")
    if (
        item["attestationStatus"] != "human-declared-project-canon-reference"
        or item["authorityScope"] != "continuity-reference-only-no-promotion"
    ):
        raise ContinuityEngineError("continuity_authority_forbidden", "canon attestation cannot promote or mutate canon", status=403)
    return _seal(item, "attestationDigest")


def validate_canon_attestation(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "attestationDigest", seal_canon_attestation, "canonAttestation")


def seal_assertion(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "assertionId", "stableKey", "domain", "subjectRefId", "relatedRefId",
            "predicate", "stateKey", "value", "effectiveAt", "endsAt", "assertionMode", "certainty",
            "changeIntent", "evidenceSpanIds", "upstreamRefIds", "canonAttestationId", "confidence",
            "provenance",
        },
        "assertion",
    )
    if item["schemaVersion"] != ASSERTION_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "assertion schema is unsupported", status=400)
    item["assertionId"] = _identifier(item["assertionId"], "assertion.assertionId")
    item["stableKey"] = _stable_key(item["stableKey"], "assertion.stableKey")
    if item["domain"] not in DOMAINS:
        raise ContinuityEngineError("continuity_input_invalid", "assertion domain is unsupported", status=400)
    item["subjectRefId"] = _identifier(item["subjectRefId"], "assertion.subjectRefId")
    item["relatedRefId"] = _nullable_identifier(item["relatedRefId"], "assertion.relatedRefId")
    item["predicate"] = _stable_key(item["predicate"], "assertion.predicate")
    item["stateKey"] = _stable_key(item["stateKey"], "assertion.stateKey")
    item["value"] = validate_state_value(item["value"])
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    if item["endsAt"] is not None:
        item["endsAt"] = validate_temporal_point(item["endsAt"])
        if item["endsAt"]["storyOrdinal"] < item["effectiveAt"]["storyOrdinal"]:
            raise ContinuityEngineError("continuity_temporal_invalid", "assertion end precedes its start", status=400)
    if item["assertionMode"] not in ASSERTION_MODES or item["certainty"] not in CERTAINTIES or item["changeIntent"] not in CHANGE_INTENTS:
        raise ContinuityEngineError("continuity_input_invalid", "assertion mode, certainty, or intent is unsupported", status=400)
    item["evidenceSpanIds"] = _id_list(item["evidenceSpanIds"], "assertion.evidenceSpanIds", minimum=1)
    item["upstreamRefIds"] = _id_list(item["upstreamRefIds"], "assertion.upstreamRefIds", minimum=1)
    item["canonAttestationId"] = _nullable_identifier(item["canonAttestationId"], "assertion.canonAttestationId")
    item["confidence"] = _confidence(item["confidence"], "assertion.confidence")
    item["provenance"] = validate_provenance(item["provenance"])
    if item["assertionMode"] == "human-canon-reference":
        if item["canonAttestationId"] is None or item["provenance"]["actorKind"] != "human":
            raise ContinuityEngineError("continuity_authority_forbidden", "human canon reference requires human provenance and attestation", status=403)
    elif item["canonAttestationId"] is not None:
        raise ContinuityEngineError("continuity_authority_forbidden", "only a human canon reference may cite an attestation", status=403)
    if item["assertionMode"] == "upstream-candidate-not-canon" and item["certainty"] == "certain":
        raise ContinuityEngineError("continuity_authority_forbidden", "upstream candidate cannot claim certainty", status=403)
    return _seal(item, "assertionDigest")


def validate_assertion(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "assertionDigest", seal_assertion, "assertion")


def _ordered_collection(value: Any, label: str, validator: Any, id_field: str, *, minimum: int = 0) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not minimum <= len(value) <= MAX_ITEMS:
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must be a bounded array", status=400)
    result = [validator(item) for item in value]
    ids = [item[id_field] for item in result]
    if ids != sorted(set(ids)):
        raise ContinuityEngineError("continuity_input_invalid", f"{label} must use unique ordered IDs", status=400)
    return result


def _validate_cross_references(request: Mapping[str, Any]) -> None:
    bundle = request["bindingBundle"]
    spans = {item["spanId"]: item for item in request["sourceSpans"]}
    refs = {item["refId"]: item for item in request["upstreamRefs"]}
    attestations = {item["attestationId"]: item for item in request["canonAttestations"]}
    assertions = {item["assertionId"]: item for item in request["assertions"]}
    for span in spans.values():
        if (
            span["projectId"] != request["projectId"]
            or span["manuscriptVersionId"] != request["manuscriptVersionId"]
            or span["manuscriptDigest"] != request["manuscriptDigest"]
            or span["hierarchyManifestId"] != bundle["hierarchy"]["manifestId"]
            or span["hierarchyProjectionDigest"] != bundle["hierarchy"]["projectionDigest"]
        ):
            raise ContinuityEngineError("continuity_source_stale", "source span does not bind the exact accepted source", status=400)
    if any(item["bindingDigest"] != bundle["bindingDigest"] for item in refs.values()):
        raise ContinuityEngineError("continuity_upstream_stale", "upstream item ref does not bind the exact bundle", status=400)
    human_assertion_ids = {item["assertionId"] for item in assertions.values() if item["assertionMode"] == "human-canon-reference"}
    attested_ids: list[str] = []
    for attestation in attestations.values():
        unknown = set(attestation["assertionIds"]) - human_assertion_ids
        if unknown:
            raise ContinuityEngineError("continuity_attestation_invalid", "attestation cites non-human or unknown assertions", status=400)
        attested_ids.extend(attestation["assertionIds"])
    if sorted(attested_ids) != sorted(human_assertion_ids) or len(attested_ids) != len(set(attested_ids)):
        raise ContinuityEngineError("continuity_attestation_invalid", "every human canon reference must be attested exactly once", status=400)
    semantic_ref_used = False
    for assertion in assertions.values():
        if set(assertion["evidenceSpanIds"]) - set(spans):
            raise ContinuityEngineError("continuity_reference_invalid", "assertion cites an unknown source span", status=400)
        if set(assertion["upstreamRefIds"]) - set(refs):
            raise ContinuityEngineError("continuity_reference_invalid", "assertion cites an unknown upstream ref", status=400)
        if assertion["subjectRefId"] not in refs or (assertion["relatedRefId"] and assertion["relatedRefId"] not in refs):
            raise ContinuityEngineError("continuity_reference_invalid", "assertion subject or relation ref is unknown", status=400)
        if assertion["canonAttestationId"] is not None:
            attestation = attestations.get(assertion["canonAttestationId"])
            if attestation is None or assertion["assertionId"] not in attestation["assertionIds"]:
                raise ContinuityEngineError("continuity_attestation_invalid", "assertion attestation scope is invalid", status=400)
        value_refs = assertion["value"]["referenceIds"]
        if set(value_refs) - set(refs):
            raise ContinuityEngineError("continuity_reference_invalid", "state value cites an unknown upstream ref", status=400)
        assertion_refs = [refs[item] for item in assertion["upstreamRefIds"]]
        types = {item["refType"] for item in assertion_refs}
        semantic_ref_used = semantic_ref_used or "semantic-candidate" in types
        if assertion["domain"] == "knowledge" and not types.intersection({"knowledge-claim", "knowledge-access"}):
            raise ContinuityEngineError("continuity_reference_invalid", "knowledge assertion requires exact knowledge-state evidence", status=400)
        if assertion["domain"] == "world-rule" and not types.intersection({"world-object", "world-claim", "world-edge"}):
            raise ContinuityEngineError("continuity_reference_invalid", "world-rule assertion requires exact world-system evidence", status=400)
        if assertion["domain"] == "timeline" and not types.intersection({"temporal-event", "temporal-occurrence"}):
            raise ContinuityEngineError("continuity_reference_invalid", "timeline assertion requires exact temporal evidence", status=400)
        point = assertion["effectiveAt"]
        if (
            point["temporalRevisionId"] != bundle["temporal"]["revisionId"]
            or point["temporalRecordDigest"] != bundle["temporal"]["recordDigest"]
        ):
            raise ContinuityEngineError("continuity_temporal_stale", "assertion time is outside bound temporal revision", status=400)
        if assertion["endsAt"] and (
            assertion["endsAt"]["temporalRevisionId"] != bundle["temporal"]["revisionId"]
            or assertion["endsAt"]["temporalRecordDigest"] != bundle["temporal"]["recordDigest"]
        ):
            raise ContinuityEngineError("continuity_temporal_stale", "assertion end is outside bound temporal revision", status=400)
    if not semantic_ref_used:
        raise ContinuityEngineError("continuity_reference_invalid", "at least one assertion must preserve exact semantic-candidate lineage", status=400)


def build_append_request(
    *,
    request_id: str,
    idempotency_key: str,
    model_id: str,
    revision_id: str,
    model_version: str,
    change_class: str,
    project_id: str,
    manuscript_version_id: str,
    manuscript_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    binding_bundle: Mapping[str, Any],
    source_spans: Sequence[Mapping[str, Any]],
    upstream_refs: Sequence[Mapping[str, Any]],
    canon_attestations: Sequence[Mapping[str, Any]],
    assertions: Sequence[Mapping[str, Any]],
    compiler_provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
    authority: Mapping[str, Any] = AUTHORITY,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REQUEST_SCHEMA_VERSION, "requestId": request_id, "idempotencyKey": idempotency_key,
        "modelId": model_id, "revisionId": revision_id, "modelVersion": model_version,
        "changeClass": change_class, "projectId": project_id, "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest, "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "bindingBundle": validate_binding_bundle(binding_bundle),
        "sourceSpans": sorted((validate_source_span(item) for item in source_spans), key=lambda item: item["spanId"]),
        "upstreamRefs": sorted((validate_upstream_ref(item) for item in upstream_refs), key=lambda item: item["refId"]),
        "canonAttestations": sorted((validate_canon_attestation(item) for item in canon_attestations), key=lambda item: item["attestationId"]),
        "assertions": sorted((validate_assertion(item) for item in assertions), key=lambda item: item["assertionId"]),
        "compilerProvenance": validate_provenance(compiler_provenance), "authority": _copy(dict(authority)),
        "actorId": actor_id, "createdAt": created_at, "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_append_request(request)


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "requestId", "idempotencyKey", "modelId", "revisionId", "modelVersion",
            "changeClass", "projectId", "manuscriptVersionId", "manuscriptDigest",
            "expectedParentRevisionId", "expectedParentRecordDigest", "bindingBundle", "sourceSpans",
            "upstreamRefs", "canonAttestations", "assertions", "compilerProvenance", "authority",
            "actorId", "createdAt", "requestDigest",
        },
        "appendRequest",
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "append-request schema is unsupported", status=400)
    for field in ("requestId", "idempotencyKey", "modelId", "revisionId", "projectId", "manuscriptVersionId", "actorId"):
        request[field] = _identifier(request[field], f"appendRequest.{field}")
    request["modelVersion"] = _semver(request["modelVersion"], "appendRequest.modelVersion")
    if request["changeClass"] not in CHANGE_CLASSES:
        raise ContinuityEngineError("continuity_input_invalid", "change class is unsupported", status=400)
    request["manuscriptDigest"] = _digest(request["manuscriptDigest"], "appendRequest.manuscriptDigest")
    request["expectedParentRevisionId"] = _nullable_identifier(request["expectedParentRevisionId"], "appendRequest.expectedParentRevisionId")
    request["expectedParentRecordDigest"] = _nullable_digest(request["expectedParentRecordDigest"], "appendRequest.expectedParentRecordDigest")
    if (request["expectedParentRevisionId"] is None) != (request["expectedParentRecordDigest"] is None):
        raise ContinuityEngineError("continuity_input_invalid", "parent ID and digest must appear together", status=400)
    if request["changeClass"] == "initial":
        if request["modelVersion"] != "1.0.0" or request["expectedParentRevisionId"] is not None:
            raise ContinuityEngineError("continuity_version_invalid", "root must be initial 1.0.0 with no parent", status=400)
    elif request["expectedParentRevisionId"] is None:
        raise ContinuityEngineError("continuity_version_invalid", "non-root revision needs an exact parent", status=400)
    request["bindingBundle"] = validate_binding_bundle(request["bindingBundle"])
    if (
        request["bindingBundle"]["project"]["projectId"] != request["projectId"]
        or request["bindingBundle"]["acceptedHead"]["manuscriptVersionId"] != request["manuscriptVersionId"]
        or request["bindingBundle"]["acceptedHead"]["manuscriptDigest"] != request["manuscriptDigest"]
    ):
        raise ContinuityEngineError("continuity_cross_project_reference", "binding bundle must match request source", status=400)
    request["sourceSpans"] = _ordered_collection(request["sourceSpans"], "appendRequest.sourceSpans", validate_source_span, "spanId", minimum=2)
    request["upstreamRefs"] = _ordered_collection(request["upstreamRefs"], "appendRequest.upstreamRefs", validate_upstream_ref, "refId", minimum=1)
    request["canonAttestations"] = _ordered_collection(request["canonAttestations"], "appendRequest.canonAttestations", validate_canon_attestation, "attestationId")
    request["assertions"] = _ordered_collection(request["assertions"], "appendRequest.assertions", validate_assertion, "assertionId", minimum=2)
    request["compilerProvenance"] = validate_provenance(request["compilerProvenance"])
    if request["compilerProvenance"]["actorId"] != request["actorId"]:
        raise ContinuityEngineError("continuity_provenance_mismatch", "compiler actor must match request actor", status=400)
    request["authority"] = _closed(request["authority"], set(AUTHORITY), "appendRequest.authority")
    if request["authority"] != AUTHORITY:
        raise ContinuityEngineError("continuity_authority_forbidden", "continuity append cannot mutate upstream or promote canon", status=403)
    request["createdAt"] = _timestamp(request["createdAt"], "appendRequest.createdAt")
    _validate_cross_references(request)
    supplied = _digest(request["requestDigest"], "appendRequest.requestDigest")
    if supplied != _sealed_digest(request, "requestDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "append request digest drifted")
    return request


_DOMAIN_SEVERITY = {
    "timeline": "critical", "world-rule": "critical", "knowledge": "high", "injury": "high",
    "ability": "high", "inventory": "high", "place": "high", "travel": "high", "relationship": "medium",
}
_DOMAIN_DEPENDENCIES = {
    "inventory": ["action-eligibility", "scene-blocking"],
    "injury": ["ability", "action-eligibility", "inventory"],
    "ability": ["action-eligibility", "scene-blocking"],
    "relationship": ["dialogue", "knowledge", "motivation"],
    "knowledge": ["decision", "dialogue", "dramatic-irony"],
    "timeline": ["all-continuity-domains", "scene-order"],
    "place": ["scene-location", "travel", "timeline"],
    "travel": ["place", "scene-location", "timeline"],
    "world-rule": ["inventory", "plot", "world-system"],
}


def _finding_class(left: Mapping[str, Any], right: Mapping[str, Any]) -> str:
    if "explicit-intentional-change" in (left["changeIntent"], right["changeIntent"]):
        return "intentional-change"
    if (
        left["assertionMode"] == "upstream-candidate-not-canon"
        or right["assertionMode"] == "upstream-candidate-not-canon"
        or left["certainty"] in ("uncertain", "unknown")
        or right["certainty"] in ("uncertain", "unknown")
        or min(left["confidence"], right["confidence"]) < 0.75
    ):
        return "uncertainty"
    return "contradiction"


def _travel_explains(
    left: Mapping[str, Any], right: Mapping[str, Any], assertions: Sequence[Mapping[str, Any]]
) -> bool:
    if left["domain"] != "place":
        return False
    left_refs = set(left["value"]["referenceIds"])
    right_refs = set(right["value"]["referenceIds"])
    if not left_refs or not right_refs:
        return False
    values = {left["value"]["valueDigest"], right["value"]["valueDigest"]}
    for item in assertions:
        if item["domain"] != "travel" or item["subjectRefId"] != left["subjectRefId"]:
            continue
        if not left["effectiveAt"]["storyOrdinal"] <= item["effectiveAt"]["storyOrdinal"] <= right["effectiveAt"]["storyOrdinal"]:
            continue
        travel_refs = set(item["value"]["referenceIds"])
        referenced_value_digests = set()
        for candidate, candidate_refs in ((left, left_refs), (right, right_refs)):
            if candidate_refs.issubset(travel_refs):
                referenced_value_digests.add(candidate["value"]["valueDigest"])
        if referenced_value_digests == values:
            return True
    return False


def _ticket(
    request: Mapping[str, Any], left: Mapping[str, Any], right: Mapping[str, Any], spans: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    finding_class = _finding_class(left, right)
    span_ids = sorted(set(left["evidenceSpanIds"] + right["evidenceSpanIds"]))
    citations = [_copy(spans[span_id]) for span_id in span_ids]
    pairs = [
        {"earlierSpanId": earlier, "laterSpanId": later}
        for earlier in left["evidenceSpanIds"] for later in right["evidenceSpanIds"] if earlier != later
    ]
    if not pairs:
        raise ContinuityEngineError("continuity_evidence_invalid", "a finding requires distinct conflicting source spans", status=400)
    severity = _DOMAIN_SEVERITY[left["domain"]]
    if finding_class == "uncertainty":
        severity = {"critical": "high", "high": "medium", "medium": "low"}[severity]
    identity = {
        "modelId": request["modelId"], "revisionId": request["revisionId"], "findingClass": finding_class,
        "domain": left["domain"], "assertionIds": sorted((left["assertionId"], right["assertionId"])),
    }
    ticket = {
        "schemaVersion": TICKET_SCHEMA_VERSION,
        "ticketId": f"continuity-ticket-{_digest_document(identity)[:24]}",
        "modelId": request["modelId"], "modelRevisionId": request["revisionId"],
        "projectId": request["projectId"], "manuscriptVersionId": request["manuscriptVersionId"],
        "findingClass": finding_class, "defectType": f"{left['domain']}-drift", "domain": left["domain"],
        "severity": severity, "assertionIds": sorted((left["assertionId"], right["assertionId"])),
        "stateKey": left["stateKey"], "conflictingSpanPairs": sorted(pairs, key=lambda item: (item["earlierSpanId"], item["laterSpanId"])),
        "spanCitations": citations,
        "impact": {
            "subjectRefIds": sorted(set((left["subjectRefId"], right["subjectRefId"]))),
            "relatedRefIds": sorted(set(item for item in (left["relatedRefId"], right["relatedRefId"]) if item)),
            "temporalEventIds": sorted(set((left["effectiveAt"]["eventId"], right["effectiveAt"]["eventId"]))),
            "hierarchyUnitIds": sorted(set(left["effectiveAt"]["hierarchyUnitIds"] + right["effectiveAt"]["hierarchyUnitIds"])),
            "dependentStateKeys": sorted(_DOMAIN_DEPENDENCIES[left["domain"]]),
            "summary": f"{finding_class} on {left['stateKey']} may affect {', '.join(_DOMAIN_DEPENDENCIES[left['domain']])}.",
        },
        "statusAtCreation": "open", "reviewRequired": True, "reviewRoute": "human:creative-director",
        "autoResolutionAllowed": False, "authority": _copy(REVIEW_AUTHORITY), "ticketDigest": "",
    }
    ticket["ticketDigest"] = _sealed_digest(ticket, "ticketDigest")
    return validate_ticket(ticket)


def compute_findings(request: Mapping[str, Any]) -> list[dict[str, Any]]:
    spans = {item["spanId"]: item for item in request["sourceSpans"]}
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for assertion in request["assertions"]:
        groups[assertion["stateKey"]].append(assertion)
    tickets: list[dict[str, Any]] = []
    for values in groups.values():
        ordered = sorted(values, key=lambda item: (item["effectiveAt"]["storyOrdinal"], item["assertionId"]))
        for left, right in zip(ordered, ordered[1:]):
            if left["value"]["valueDigest"] == right["value"]["valueDigest"]:
                continue
            if left["domain"] != right["domain"] or left["subjectRefId"] != right["subjectRefId"] or left["predicate"] != right["predicate"]:
                raise ContinuityEngineError("continuity_state_key_collision", "state key combines incompatible assertion axes", status=400)
            if _travel_explains(left, right, request["assertions"]):
                continue
            tickets.append(_ticket(request, left, right, spans))
    return sorted(tickets, key=lambda item: item["ticketId"])


def validate_ticket(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one immutable, self-contained continuity finding."""

    item = _closed(
        value,
        {
            "schemaVersion", "ticketId", "modelId", "modelRevisionId", "projectId",
            "manuscriptVersionId", "findingClass", "defectType", "domain", "severity",
            "assertionIds", "stateKey", "conflictingSpanPairs", "spanCitations", "impact",
            "statusAtCreation", "reviewRequired", "reviewRoute", "autoResolutionAllowed",
            "authority", "ticketDigest",
        },
        "ticket",
    )
    if item["schemaVersion"] != TICKET_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_store_tampered", "ticket schema is unsupported")
    for field in ("ticketId", "modelId", "modelRevisionId", "projectId", "manuscriptVersionId"):
        item[field] = _identifier(item[field], f"ticket.{field}")
    if item["findingClass"] not in FINDING_CLASSES or item["domain"] not in DOMAINS:
        raise ContinuityEngineError("continuity_store_tampered", "ticket classification is invalid")
    if item["defectType"] != f"{item['domain']}-drift" or item["severity"] not in SEVERITIES:
        raise ContinuityEngineError("continuity_store_tampered", "ticket type or severity is invalid")
    item["assertionIds"] = _id_list(item["assertionIds"], "ticket.assertionIds", minimum=2)
    if len(item["assertionIds"]) != 2:
        raise ContinuityEngineError("continuity_store_tampered", "ticket must compare exactly two assertions")
    item["stateKey"] = _stable_key(item["stateKey"], "ticket.stateKey")
    if not isinstance(item["spanCitations"], list) or len(item["spanCitations"]) < 2:
        raise ContinuityEngineError(
            "continuity_evidence_invalid", "every defect must cite at least two conflicting source spans"
        )
    item["spanCitations"] = [validate_source_span(span) for span in item["spanCitations"]]
    span_ids = [span["spanId"] for span in item["spanCitations"]]
    if span_ids != sorted(set(span_ids)):
        raise ContinuityEngineError("continuity_store_tampered", "ticket span citations must be unique and ordered")
    if not isinstance(item["conflictingSpanPairs"], list) or not item["conflictingSpanPairs"]:
        raise ContinuityEngineError("continuity_evidence_invalid", "ticket needs a conflicting span pair")
    pairs: list[dict[str, Any]] = []
    for raw in item["conflictingSpanPairs"]:
        pair = _closed(raw, {"earlierSpanId", "laterSpanId"}, "ticket.conflictingSpanPairs[]")
        pair["earlierSpanId"] = _identifier(pair["earlierSpanId"], "ticket.conflictingSpanPairs[].earlierSpanId")
        pair["laterSpanId"] = _identifier(pair["laterSpanId"], "ticket.conflictingSpanPairs[].laterSpanId")
        if pair["earlierSpanId"] == pair["laterSpanId"] or not {
            pair["earlierSpanId"], pair["laterSpanId"]
        }.issubset(span_ids):
            raise ContinuityEngineError("continuity_evidence_invalid", "conflicting pair must cite two included spans")
        pairs.append(pair)
    if pairs != sorted(pairs, key=lambda pair: (pair["earlierSpanId"], pair["laterSpanId"])):
        raise ContinuityEngineError("continuity_store_tampered", "conflicting span pairs must be ordered")
    item["conflictingSpanPairs"] = pairs
    impact = _closed(
        item["impact"],
        {
            "subjectRefIds", "relatedRefIds", "temporalEventIds", "hierarchyUnitIds",
            "dependentStateKeys", "summary",
        },
        "ticket.impact",
    )
    for field in ("subjectRefIds", "relatedRefIds", "temporalEventIds", "hierarchyUnitIds"):
        impact[field] = _id_list(impact[field], f"ticket.impact.{field}", minimum=1 if field in ("subjectRefIds", "temporalEventIds", "hierarchyUnitIds") else 0)
    impact["dependentStateKeys"] = [
        _stable_key(key, "ticket.impact.dependentStateKeys[]") for key in impact["dependentStateKeys"]
    ]
    if impact["dependentStateKeys"] != sorted(set(impact["dependentStateKeys"])):
        raise ContinuityEngineError("continuity_store_tampered", "ticket dependent keys must be unique and ordered")
    impact["summary"] = _text(impact["summary"], "ticket.impact.summary", 2_000)
    item["impact"] = impact
    if (
        item["statusAtCreation"] != "open" or item["reviewRequired"] is not True
        or item["reviewRoute"] != "human:creative-director"
        or item["autoResolutionAllowed"] is not False or item["authority"] != REVIEW_AUTHORITY
    ):
        raise ContinuityEngineError("continuity_authority_forbidden", "ticket must remain human-review-only", status=403)
    supplied = _digest(item["ticketDigest"], "ticket.ticketDigest")
    if supplied != _sealed_digest(item, "ticketDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "ticket digest drifted")
    return item


def _continuity_index(request: Mapping[str, Any], tickets: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    domain_counts = Counter(item["domain"] for item in request["assertions"])
    class_counts = Counter(item["findingClass"] for item in tickets)
    severity_counts = Counter(item["severity"] for item in tickets)
    result = {
        "schemaVersion": "hapa.continuity-engine-index.v1",
        "assertionCount": len(request["assertions"]),
        "ticketCount": len(tickets),
        "domainCounts": {domain: domain_counts.get(domain, 0) for domain in DOMAINS},
        "findingClassCounts": {kind: class_counts.get(kind, 0) for kind in FINDING_CLASSES},
        "severityCounts": {severity: severity_counts.get(severity, 0) for severity in SEVERITIES},
        "stateKeys": sorted(set(item["stateKey"] for item in request["assertions"])),
        "indexDigest": "",
    }
    result["indexDigest"] = _sealed_digest(result, "indexDigest")
    return result


def _model_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
    tickets = compute_findings(request)
    record = {
        "schemaVersion": REVISION_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "modelId": request["modelId"], "revisionId": request["revisionId"], "sequence": sequence,
        "modelVersion": request["modelVersion"], "changeClass": request["changeClass"],
        "parentRevisionId": request["expectedParentRevisionId"],
        "parentRecordDigest": request["expectedParentRecordDigest"],
        "projectId": request["projectId"], "manuscriptVersionId": request["manuscriptVersionId"],
        "manuscriptDigest": request["manuscriptDigest"],
        "bindingBundle": _copy(request["bindingBundle"]),
        "sourceSpans": _copy(request["sourceSpans"]), "upstreamRefs": _copy(request["upstreamRefs"]),
        "canonAttestations": _copy(request["canonAttestations"]), "assertions": _copy(request["assertions"]),
        "tickets": _copy(tickets), "continuityIndex": _continuity_index(request, tickets),
        "compilerProvenance": _copy(request["compilerProvenance"]), "authority": _copy(AUTHORITY),
        "truthBoundary": TRUTH_BOUNDARY,
        "request": {
            "schemaVersion": request["schemaVersion"], "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"], "requestDigest": request["requestDigest"],
        },
        "actorId": request["actorId"], "createdAt": request["createdAt"], "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_revision(record)


def _request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": record["request"]["schemaVersion"],
        "requestId": record["request"]["requestId"], "idempotencyKey": record["request"]["idempotencyKey"],
        "modelId": record["modelId"], "revisionId": record["revisionId"],
        "modelVersion": record["modelVersion"], "changeClass": record["changeClass"],
        "projectId": record["projectId"], "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "bindingBundle": _copy(record["bindingBundle"]), "sourceSpans": _copy(record["sourceSpans"]),
        "upstreamRefs": _copy(record["upstreamRefs"]), "canonAttestations": _copy(record["canonAttestations"]),
        "assertions": _copy(record["assertions"]), "compilerProvenance": _copy(record["compilerProvenance"]),
        "authority": _copy(record["authority"]), "actorId": record["actorId"],
        "createdAt": record["createdAt"], "requestDigest": record["request"]["requestDigest"],
    }


def validate_revision(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "storeVersion", "modelId", "revisionId", "sequence", "modelVersion",
            "changeClass", "parentRevisionId", "parentRecordDigest", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "bindingBundle", "sourceSpans", "upstreamRefs", "canonAttestations",
            "assertions", "tickets", "continuityIndex", "compilerProvenance", "authority",
            "truthBoundary", "request", "actorId", "createdAt", "recordDigest",
        },
        "revision",
    )
    if item["schemaVersion"] != REVISION_SCHEMA_VERSION or item["storeVersion"] != STORE_VERSION:
        raise ContinuityEngineError("continuity_store_tampered", "revision schema or store version is unsupported")
    for field in ("modelId", "revisionId", "projectId", "manuscriptVersionId", "actorId"):
        item[field] = _identifier(item[field], f"revision.{field}")
    item["sequence"] = _positive_integer(item["sequence"], "revision.sequence")
    item["modelVersion"] = _semver(item["modelVersion"], "revision.modelVersion")
    if item["changeClass"] not in CHANGE_CLASSES:
        raise ContinuityEngineError("continuity_store_tampered", "revision change class is invalid")
    item["parentRevisionId"] = _nullable_identifier(item["parentRevisionId"], "revision.parentRevisionId")
    item["parentRecordDigest"] = _nullable_digest(item["parentRecordDigest"], "revision.parentRecordDigest")
    item["manuscriptDigest"] = _digest(item["manuscriptDigest"], "revision.manuscriptDigest")
    item["bindingBundle"] = validate_binding_bundle(item["bindingBundle"])
    item["sourceSpans"] = _ordered_collection(item["sourceSpans"], "revision.sourceSpans", validate_source_span, "spanId", minimum=2)
    item["upstreamRefs"] = _ordered_collection(item["upstreamRefs"], "revision.upstreamRefs", validate_upstream_ref, "refId", minimum=1)
    item["canonAttestations"] = _ordered_collection(item["canonAttestations"], "revision.canonAttestations", validate_canon_attestation, "attestationId")
    item["assertions"] = _ordered_collection(item["assertions"], "revision.assertions", validate_assertion, "assertionId", minimum=2)
    item["tickets"] = _ordered_collection(item["tickets"], "revision.tickets", validate_ticket, "ticketId")
    index = _closed(
        item["continuityIndex"],
        {"schemaVersion", "assertionCount", "ticketCount", "domainCounts", "findingClassCounts", "severityCounts", "stateKeys", "indexDigest"},
        "revision.continuityIndex",
    )
    if index != _continuity_index({"assertions": item["assertions"]}, item["tickets"]):
        raise ContinuityEngineError("continuity_store_tampered", "continuity index drifted")
    item["continuityIndex"] = index
    item["compilerProvenance"] = validate_provenance(item["compilerProvenance"])
    if item["authority"] != AUTHORITY or item["truthBoundary"] != TRUTH_BOUNDARY:
        raise ContinuityEngineError("continuity_authority_forbidden", "revision authority boundary drifted", status=403)
    request_identity = _closed(item["request"], {"schemaVersion", "requestId", "idempotencyKey", "requestDigest"}, "revision.request")
    if request_identity["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_store_tampered", "revision request schema is unsupported")
    for field in ("requestId", "idempotencyKey"):
        request_identity[field] = _identifier(request_identity[field], f"revision.request.{field}")
    request_identity["requestDigest"] = _digest(request_identity["requestDigest"], "revision.request.requestDigest")
    item["request"] = request_identity
    item["createdAt"] = _timestamp(item["createdAt"], "revision.createdAt")
    supplied = _digest(item["recordDigest"], "revision.recordDigest")
    if supplied != _sealed_digest(item, "recordDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "revision record digest drifted")
    request = validate_append_request(_request_from_record(item))
    expected_tickets = compute_findings(request)
    if item["tickets"] != expected_tickets:
        raise ContinuityEngineError("continuity_store_tampered", "stored findings differ from deterministic replay")
    return item


def seal_resolution(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "resolutionId", "resolutionKind", "sourceAssertionIds", "targetStateKey",
            "value", "effectiveAt", "dependentStateKeys", "evidenceSpanIds", "rationale",
        },
        "resolution",
    )
    if item["schemaVersion"] != RESOLUTION_SCHEMA_VERSION or item["resolutionKind"] not in RESOLUTION_KINDS:
        raise ContinuityEngineError("continuity_input_invalid", "resolution schema or kind is unsupported", status=400)
    item["resolutionId"] = _identifier(item["resolutionId"], "resolution.resolutionId")
    item["sourceAssertionIds"] = _id_list(item["sourceAssertionIds"], "resolution.sourceAssertionIds", minimum=2)
    item["targetStateKey"] = _stable_key(item["targetStateKey"], "resolution.targetStateKey")
    item["value"] = validate_state_value(item["value"])
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    if not isinstance(item["dependentStateKeys"], list) or not item["dependentStateKeys"]:
        raise ContinuityEngineError("continuity_input_invalid", "resolution needs dependent state keys", status=400)
    item["dependentStateKeys"] = [
        _stable_key(key, "resolution.dependentStateKeys[]") for key in item["dependentStateKeys"]
    ]
    if item["dependentStateKeys"] != sorted(set(item["dependentStateKeys"])):
        raise ContinuityEngineError("continuity_input_invalid", "dependent state keys must be unique and ordered", status=400)
    item["evidenceSpanIds"] = _id_list(item["evidenceSpanIds"], "resolution.evidenceSpanIds", minimum=2)
    item["rationale"] = _text(item["rationale"], "resolution.rationale", 4_000)
    return _seal(item, "resolutionDigest")


def validate_resolution(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "resolutionDigest", seal_resolution, "resolution")


def build_ticket_review_request(
    *,
    request_id: str,
    idempotency_key: str,
    review_id: str,
    ticket: Mapping[str, Any],
    expected_parent_review_id: str | None,
    expected_parent_review_digest: str | None,
    decision: str,
    resolution: Mapping[str, Any] | None,
    actor_id: str,
    rationale: str,
    created_at: str,
    authority: Mapping[str, Any] = REVIEW_AUTHORITY,
) -> dict[str, Any]:
    checked_ticket = validate_ticket(ticket)
    request = {
        "schemaVersion": REVIEW_REQUEST_SCHEMA_VERSION,
        "requestId": request_id, "idempotencyKey": idempotency_key, "reviewId": review_id,
        "ticketId": checked_ticket["ticketId"], "ticketDigest": checked_ticket["ticketDigest"],
        "modelId": checked_ticket["modelId"], "modelRevisionId": checked_ticket["modelRevisionId"],
        "expectedParentReviewId": expected_parent_review_id,
        "expectedParentReviewDigest": expected_parent_review_digest,
        "decision": decision, "resolution": validate_resolution(resolution) if resolution is not None else None,
        "actorId": actor_id, "rationale": rationale, "createdAt": created_at,
        "authority": _copy(dict(authority)), "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_ticket_review_request(request)


def validate_ticket_review_request(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "requestId", "idempotencyKey", "reviewId", "ticketId", "ticketDigest",
            "modelId", "modelRevisionId", "expectedParentReviewId", "expectedParentReviewDigest",
            "decision", "resolution", "actorId", "rationale", "createdAt", "authority", "requestDigest",
        },
        "ticketReviewRequest",
    )
    if item["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_input_invalid", "ticket review schema is unsupported", status=400)
    for field in ("requestId", "idempotencyKey", "reviewId", "ticketId", "modelId", "modelRevisionId", "actorId"):
        item[field] = _identifier(item[field], f"ticketReviewRequest.{field}")
    item["ticketDigest"] = _digest(item["ticketDigest"], "ticketReviewRequest.ticketDigest")
    item["expectedParentReviewId"] = _nullable_identifier(item["expectedParentReviewId"], "ticketReviewRequest.expectedParentReviewId")
    item["expectedParentReviewDigest"] = _nullable_digest(item["expectedParentReviewDigest"], "ticketReviewRequest.expectedParentReviewDigest")
    if (item["expectedParentReviewId"] is None) != (item["expectedParentReviewDigest"] is None):
        raise ContinuityEngineError("continuity_input_invalid", "review parent ID and digest must pair", status=400)
    if item["decision"] not in REVIEW_DECISIONS:
        raise ContinuityEngineError("continuity_input_invalid", "review decision is unsupported", status=400)
    item["resolution"] = validate_resolution(item["resolution"]) if item["resolution"] is not None else None
    expected_kind = {
        "accept-intentional-change": {"intentional-change"},
        "accept-fix": {"retain-earlier", "retain-later", "replacement"},
        "mark-uncertain": {"mark-uncertain"},
    }.get(item["decision"])
    if expected_kind is None and item["resolution"] is not None:
        raise ContinuityEngineError("continuity_input_invalid", "this review decision cannot carry a resolution", status=400)
    if expected_kind is not None and (
        item["resolution"] is None or item["resolution"]["resolutionKind"] not in expected_kind
    ):
        raise ContinuityEngineError("continuity_input_invalid", "review decision needs its matching resolution kind", status=400)
    if not item["actorId"].startswith("human:"):
        raise ContinuityEngineError("continuity_authority_forbidden", "ticket resolution requires a human", status=403)
    item["rationale"] = _text(item["rationale"], "ticketReviewRequest.rationale", 4_000)
    item["createdAt"] = _timestamp(item["createdAt"], "ticketReviewRequest.createdAt")
    if item["authority"] != REVIEW_AUTHORITY:
        raise ContinuityEngineError("continuity_authority_forbidden", "review cannot mutate canon or upstream state", status=403)
    supplied = _digest(item["requestDigest"], "ticketReviewRequest.requestDigest")
    if supplied != _sealed_digest(item, "requestDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "ticket review request digest drifted")
    return item


def _resulting_review_status(current: str, decision: str) -> str:
    allowed = {
        "open": {"confirm-defect", "accept-intentional-change", "accept-fix", "mark-uncertain", "dismiss", "defer"},
        "acknowledged": {"confirm-defect", "accept-intentional-change", "accept-fix", "mark-uncertain", "dismiss", "defer"},
        "uncertain": {"confirm-defect", "accept-intentional-change", "accept-fix", "dismiss", "defer", "reopen"},
        "deferred": {"confirm-defect", "accept-intentional-change", "accept-fix", "mark-uncertain", "dismiss", "reopen"},
        "resolved": {"reopen"}, "dismissed": {"reopen"},
    }
    if current not in allowed or decision not in allowed[current]:
        raise ContinuityEngineError("continuity_review_transition_invalid", f"cannot {decision} a {current} ticket", status=409)
    return {
        "confirm-defect": "acknowledged", "accept-intentional-change": "resolved", "accept-fix": "resolved",
        "mark-uncertain": "uncertain", "dismiss": "dismissed", "defer": "deferred", "reopen": "open",
    }[decision]


def _dependent_update(
    request: Mapping[str, Any], ticket: Mapping[str, Any], review_sequence: int
) -> dict[str, Any] | None:
    resolution = request["resolution"]
    if resolution is None:
        return None
    identity = {
        "ticketId": ticket["ticketId"], "reviewId": request["reviewId"],
        "resolutionDigest": resolution["resolutionDigest"],
    }
    item = {
        "schemaVersion": UPDATE_SCHEMA_VERSION,
        "updateId": f"continuity-update-{_digest_document(identity)[:24]}",
        "ticketId": ticket["ticketId"], "ticketDigest": ticket["ticketDigest"],
        "reviewId": request["reviewId"], "reviewSequence": review_sequence,
        "modelId": ticket["modelId"], "modelRevisionId": ticket["modelRevisionId"],
        "projectId": ticket["projectId"], "manuscriptVersionId": ticket["manuscriptVersionId"],
        "resolutionKind": resolution["resolutionKind"], "targetStateKey": resolution["targetStateKey"],
        "dependentStateKeys": _copy(resolution["dependentStateKeys"]), "value": _copy(resolution["value"]),
        "effectiveAt": _copy(resolution["effectiveAt"]),
        "sourceAssertionIds": _copy(resolution["sourceAssertionIds"]),
        "evidenceSpanIds": _copy(resolution["evidenceSpanIds"]),
        "actorId": request["actorId"], "createdAt": request["createdAt"],
        "authority": _copy(REVIEW_AUTHORITY), "updateDigest": "",
    }
    item["updateDigest"] = _sealed_digest(item, "updateDigest")
    return validate_dependent_update(item)


def validate_dependent_update(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "updateId", "ticketId", "ticketDigest", "reviewId", "reviewSequence",
            "modelId", "modelRevisionId", "projectId", "manuscriptVersionId", "resolutionKind",
            "targetStateKey", "dependentStateKeys", "value", "effectiveAt", "sourceAssertionIds",
            "evidenceSpanIds", "actorId", "createdAt", "authority", "updateDigest",
        },
        "dependentUpdate",
    )
    if item["schemaVersion"] != UPDATE_SCHEMA_VERSION or item["resolutionKind"] not in RESOLUTION_KINDS:
        raise ContinuityEngineError("continuity_store_tampered", "dependent update schema or kind is invalid")
    for field in ("updateId", "ticketId", "reviewId", "modelId", "modelRevisionId", "projectId", "manuscriptVersionId", "actorId"):
        item[field] = _identifier(item[field], f"dependentUpdate.{field}")
    item["ticketDigest"] = _digest(item["ticketDigest"], "dependentUpdate.ticketDigest")
    item["reviewSequence"] = _positive_integer(item["reviewSequence"], "dependentUpdate.reviewSequence")
    item["targetStateKey"] = _stable_key(item["targetStateKey"], "dependentUpdate.targetStateKey")
    if not isinstance(item["dependentStateKeys"], list) or not item["dependentStateKeys"]:
        raise ContinuityEngineError("continuity_store_tampered", "dependent update has no dependent state keys")
    item["dependentStateKeys"] = [_stable_key(key, "dependentUpdate.dependentStateKeys[]") for key in item["dependentStateKeys"]]
    if item["dependentStateKeys"] != sorted(set(item["dependentStateKeys"])):
        raise ContinuityEngineError("continuity_store_tampered", "dependent update state keys are not ordered")
    item["value"] = validate_state_value(item["value"])
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    item["sourceAssertionIds"] = _id_list(item["sourceAssertionIds"], "dependentUpdate.sourceAssertionIds", minimum=2)
    item["evidenceSpanIds"] = _id_list(item["evidenceSpanIds"], "dependentUpdate.evidenceSpanIds", minimum=2)
    item["createdAt"] = _timestamp(item["createdAt"], "dependentUpdate.createdAt")
    if item["authority"] != REVIEW_AUTHORITY or not item["actorId"].startswith("human:"):
        raise ContinuityEngineError("continuity_authority_forbidden", "dependent update must be a human-only overlay", status=403)
    supplied = _digest(item["updateDigest"], "dependentUpdate.updateDigest")
    if supplied != _sealed_digest(item, "updateDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "dependent update digest drifted")
    return item


def _ticket_review_record(
    request: Mapping[str, Any], ticket: Mapping[str, Any], sequence: int, current_status: str
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    resulting = _resulting_review_status(current_status, request["decision"])
    update = _dependent_update(request, ticket, sequence)
    record = {
        "schemaVersion": REVIEW_SCHEMA_VERSION,
        "reviewId": request["reviewId"], "ticketId": request["ticketId"],
        "ticketDigest": request["ticketDigest"], "modelId": request["modelId"],
        "modelRevisionId": request["modelRevisionId"], "sequence": sequence,
        "parentReviewId": request["expectedParentReviewId"],
        "parentReviewDigest": request["expectedParentReviewDigest"],
        "decision": request["decision"], "resultingStatus": resulting,
        "resolution": _copy(request["resolution"]),
        "dependentUpdateId": update["updateId"] if update else None,
        "dependentUpdateDigest": update["updateDigest"] if update else None,
        "rationale": request["rationale"],
        "request": {
            "schemaVersion": request["schemaVersion"], "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"], "requestDigest": request["requestDigest"],
        },
        "actorId": request["actorId"], "createdAt": request["createdAt"],
        "authority": _copy(REVIEW_AUTHORITY), "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_ticket_review(record), update


def validate_ticket_review(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "reviewId", "ticketId", "ticketDigest", "modelId", "modelRevisionId",
            "sequence", "parentReviewId", "parentReviewDigest", "decision", "resultingStatus",
            "resolution", "dependentUpdateId", "dependentUpdateDigest", "rationale", "request",
            "actorId", "createdAt", "authority", "recordDigest",
        },
        "ticketReview",
    )
    if item["schemaVersion"] != REVIEW_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_store_tampered", "ticket review schema is unsupported")
    for field in ("reviewId", "ticketId", "modelId", "modelRevisionId", "actorId"):
        item[field] = _identifier(item[field], f"ticketReview.{field}")
    item["ticketDigest"] = _digest(item["ticketDigest"], "ticketReview.ticketDigest")
    item["sequence"] = _positive_integer(item["sequence"], "ticketReview.sequence")
    item["parentReviewId"] = _nullable_identifier(item["parentReviewId"], "ticketReview.parentReviewId")
    item["parentReviewDigest"] = _nullable_digest(item["parentReviewDigest"], "ticketReview.parentReviewDigest")
    if item["decision"] not in REVIEW_DECISIONS or item["resultingStatus"] not in REVIEW_STATUSES:
        raise ContinuityEngineError("continuity_store_tampered", "ticket review decision or status is invalid")
    item["resolution"] = validate_resolution(item["resolution"]) if item["resolution"] is not None else None
    item["dependentUpdateId"] = _nullable_identifier(item["dependentUpdateId"], "ticketReview.dependentUpdateId")
    item["dependentUpdateDigest"] = _nullable_digest(item["dependentUpdateDigest"], "ticketReview.dependentUpdateDigest")
    if (item["resolution"] is None) != (item["dependentUpdateId"] is None) or (
        item["dependentUpdateId"] is None
    ) != (item["dependentUpdateDigest"] is None):
        raise ContinuityEngineError("continuity_store_tampered", "review resolution and dependent update must pair")
    item["rationale"] = _text(item["rationale"], "ticketReview.rationale", 4_000)
    identity = _closed(item["request"], {"schemaVersion", "requestId", "idempotencyKey", "requestDigest"}, "ticketReview.request")
    if identity["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise ContinuityEngineError("continuity_store_tampered", "stored review request schema is unsupported")
    for field in ("requestId", "idempotencyKey"):
        identity[field] = _identifier(identity[field], f"ticketReview.request.{field}")
    identity["requestDigest"] = _digest(identity["requestDigest"], "ticketReview.request.requestDigest")
    item["request"] = identity
    item["createdAt"] = _timestamp(item["createdAt"], "ticketReview.createdAt")
    if item["authority"] != REVIEW_AUTHORITY or not item["actorId"].startswith("human:"):
        raise ContinuityEngineError("continuity_authority_forbidden", "stored review authority is invalid", status=403)
    supplied = _digest(item["recordDigest"], "ticketReview.recordDigest")
    if supplied != _sealed_digest(item, "recordDigest"):
        raise ContinuityEngineError("continuity_digest_drift", "ticket review digest drifted")
    return item


class ContinuityEngineStore:
    """Append-only continuity revisions, human reviews, and dependent-state overlays."""

    def __init__(self, db: Database):
        self.db = db
        self.coreference = CharacterCoreferenceStore(db)
        self.temporal = TemporalModelStore(db)
        self.knowledge = KnowledgeBeliefStateStore(db)
        self.world = WorldSystemsStore(db)
        self.hierarchy = HierarchyStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS continuity_models (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,manuscript_version_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_continuity_models_project
              ON continuity_models(project_id,manuscript_version_id,created_at);

            CREATE TABLE IF NOT EXISTS continuity_revisions (
              revision_id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES continuity_models(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              model_version TEXT NOT NULL,
              change_class TEXT NOT NULL CHECK(change_class IN ('initial','patch','minor','major')),
              parent_revision_id TEXT REFERENCES continuity_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              binding_digest TEXT NOT NULL CHECK(length(binding_digest)=64),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(model_id,sequence),
              UNIQUE(model_id,request_id),
              UNIQUE(model_id,idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_continuity_root
              ON continuity_revisions(model_id) WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_continuity_tail
              ON continuity_revisions(model_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS continuity_defect_tickets (
              id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES continuity_models(id),
              model_revision_id TEXT NOT NULL REFERENCES continuity_revisions(revision_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              finding_class TEXT NOT NULL CHECK(finding_class IN ('contradiction','uncertainty','intentional-change')),
              domain TEXT NOT NULL,
              severity TEXT NOT NULL CHECK(severity IN ('critical','high','medium','low')),
              record_json TEXT NOT NULL,
              ticket_digest TEXT NOT NULL CHECK(length(ticket_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(model_revision_id,ticket_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_continuity_tickets_revision
              ON continuity_defect_tickets(model_revision_id,finding_class,domain,severity,id);

            CREATE TABLE IF NOT EXISTS continuity_ticket_reviews (
              review_id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES continuity_defect_tickets(id),
              model_id TEXT NOT NULL REFERENCES continuity_models(id),
              model_revision_id TEXT NOT NULL REFERENCES continuity_revisions(revision_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_review_id TEXT REFERENCES continuity_ticket_reviews(review_id),
              parent_review_digest TEXT,
              decision TEXT NOT NULL,
              resulting_status TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(ticket_id,sequence),
              UNIQUE(ticket_id,idempotency_key),
              UNIQUE(parent_review_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_continuity_review_root
              ON continuity_ticket_reviews(ticket_id) WHERE parent_review_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_continuity_review_tail
              ON continuity_ticket_reviews(ticket_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS continuity_dependent_state_updates (
              update_id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES continuity_defect_tickets(id),
              review_id TEXT NOT NULL UNIQUE REFERENCES continuity_ticket_reviews(review_id),
              model_id TEXT NOT NULL REFERENCES continuity_models(id),
              model_revision_id TEXT NOT NULL REFERENCES continuity_revisions(revision_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              target_state_key TEXT NOT NULL,
              record_json TEXT NOT NULL,
              update_digest TEXT NOT NULL CHECK(length(update_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_continuity_updates_model
              ON continuity_dependent_state_updates(project_id,model_id,model_revision_id,created_at,update_id);

            CREATE TRIGGER IF NOT EXISTS continuity_models_no_update
            BEFORE UPDATE ON continuity_models
            BEGIN SELECT RAISE(ABORT, 'continuity model identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_models_no_delete
            BEFORE DELETE ON continuity_models
            BEGIN SELECT RAISE(ABORT, 'continuity model identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_revisions_no_update
            BEFORE UPDATE ON continuity_revisions
            BEGIN SELECT RAISE(ABORT, 'continuity revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_revisions_no_delete
            BEFORE DELETE ON continuity_revisions
            BEGIN SELECT RAISE(ABORT, 'continuity revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_tickets_no_update
            BEFORE UPDATE ON continuity_defect_tickets
            BEGIN SELECT RAISE(ABORT, 'continuity tickets are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_tickets_no_delete
            BEFORE DELETE ON continuity_defect_tickets
            BEGIN SELECT RAISE(ABORT, 'continuity tickets are durable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_reviews_no_update
            BEFORE UPDATE ON continuity_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'continuity ticket reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_reviews_no_delete
            BEFORE DELETE ON continuity_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'continuity ticket reviews are durable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_updates_no_update
            BEFORE UPDATE ON continuity_dependent_state_updates
            BEGIN SELECT RAISE(ABORT, 'continuity dependent-state updates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_updates_no_delete
            BEFORE DELETE ON continuity_dependent_state_updates
            BEGIN SELECT RAISE(ABORT, 'continuity dependent-state updates are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def _hierarchy_projection(self, project_id: str, manuscript_version_id: str) -> dict[str, Any]:
        manifest = self.db.one(
            "SELECT * FROM hierarchy_manifests WHERE project_id=? AND manuscript_version_id=?",
            (project_id, manuscript_version_id),
        )
        version = self.db.one(
            "SELECT content,content_digest FROM manuscript_versions WHERE project_id=? AND id=?",
            (project_id, manuscript_version_id),
        )
        if manifest is None or version is None or version["content_digest"] != manifest["source_digest"]:
            raise ContinuityEngineError("continuity_source_stale", "exact hierarchy manifest is unavailable", status=404)
        corrections = self.hierarchy._correction_rows(manifest["id"])
        units, _ = self.hierarchy._replay(manifest, corrections, version["content"])
        base = json_load(manifest["base_manifest_json"], {})
        projection_digest = base["projectionDigest"] if not corrections else corrections[-1]["after_digest"]
        return {
            "manifestId": manifest["id"], "projectionDigest": projection_digest,
            "manuscriptVersionId": manuscript_version_id, "manuscriptDigest": version["content_digest"],
            "units": units,
        }

    def _project_binding(self, project_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if project is None or not project["current_manuscript_version_id"]:
            raise ContinuityEngineError("continuity_project_unknown", "project or accepted head is unavailable", status=404)
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=? AND accepted=1",
            (project["current_manuscript_version_id"], project_id),
        )
        if version is None:
            raise ContinuityEngineError("continuity_source_stale", "current manuscript is not an accepted version")
        source = self.db.one("SELECT * FROM source_documents WHERE id=? AND project_id=?", (version["source_document_id"], project_id))
        if source is None:
            raise ContinuityEngineError("continuity_source_stale", "accepted source document is unavailable")
        project_binding = {
            "projectId": project["id"], "name": project["name"], "kind": project["kind"], "status": project["status"],
            "constitutionDigest": _digest_document(json_load(project["constitution_json"], {})),
            "projectRecordDigest": "",
        }
        project_binding["projectRecordDigest"] = _sealed_digest(project_binding, "projectRecordDigest")
        head = {
            "manuscriptVersionId": version["id"], "manuscriptDigest": version["content_digest"],
            "sourceDocumentId": source["id"], "sourceDocumentDigest": source["content_digest"],
        }
        return project_binding, head, version

    def _semantic_binding(
        self, project_id: str, manuscript_version_id: str, candidate_revision_id: str,
        hierarchy: Mapping[str, Any],
    ) -> dict[str, Any]:
        row = self.db.one(
            """SELECT c.*,b.request_id,b.request_digest,b.provider_id,b.provider_version,
                      b.model_id,b.model_version,b.adapter_id,b.adapter_version,b.prompt_id,b.prompt_version,
                      b.actor_id,b.created_at AS batch_created_at
               FROM semantic_distillation_candidates c
               JOIN semantic_distillation_batches b ON b.id=c.batch_id
               WHERE c.project_id=? AND c.manuscript_version_id=? AND c.revision_id=?""",
            (project_id, manuscript_version_id, candidate_revision_id),
        )
        if row is None:
            raise ContinuityEngineError("continuity_source_stale", "semantic candidate revision is unavailable", status=404)
        unit = next((item for item in hierarchy["units"] if item["unitId"] == row["hierarchy_unit_id"]), None)
        if unit is None:
            raise ContinuityEngineError("continuity_source_stale", "semantic candidate hierarchy unit is unavailable")
        reviews = self.db.all(
            """SELECT d.* FROM semantic_distillation_review_decisions d
               WHERE d.candidate_revision_id=? AND NOT EXISTS (
                 SELECT 1 FROM semantic_distillation_review_decisions child
                 WHERE child.supersedes_decision_id=d.id
               ) ORDER BY d.id""",
            (candidate_revision_id,),
        )
        if len(reviews) > 1:
            raise ContinuityEngineError("continuity_source_ambiguous", "semantic candidate has multiple review tails")
        review_status = reviews[0]["decision"] if reviews else "pending-human-review"
        return seal_semantic_binding({
            "schemaVersion": SEMANTIC_BINDING_SCHEMA_VERSION,
            "candidateId": row["candidate_id"], "candidateRevisionId": row["revision_id"],
            "candidateDigest": row["payload_digest"], "semanticKind": row["semantic_kind"],
            "evidenceStatus": row["evidence_status"], "reviewStatus": review_status,
            "projectId": project_id, "manuscriptVersionId": manuscript_version_id,
            "hierarchyUnitId": row["hierarchy_unit_id"], "unitDigest": unit["contentDigest"],
            "batchId": row["batch_id"], "requestId": row["request_id"], "requestDigest": row["request_digest"],
            "providerId": row["provider_id"], "providerVersion": row["provider_version"],
            "modelId": row["model_id"], "modelVersion": row["model_version"],
            "adapterId": row["adapter_id"], "adapterVersion": row["adapter_version"],
            "promptId": row["prompt_id"], "promptVersion": row["prompt_version"],
            "actorId": row["actor_id"], "createdAt": row["batch_created_at"],
        })

    def _story_object_projection_digest(self, project_id: str) -> str:
        rows = self.db.all(
            """SELECT o.id,o.object_type,o.stable_key,o.current_revision_id,
                      r.revision_number,r.parent_revision_id,r.payload_json,r.source_refs_json,
                      r.truth_status,r.confidence,r.derived_by,r.actor_id,r.created_at
               FROM story_objects o LEFT JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=? ORDER BY o.object_type,o.stable_key,o.id""",
            (project_id,),
        )
        return _digest_document(rows)

    def binding_bundle(
        self,
        project_id: str,
        temporal_model_id: str,
        temporal_revision_id: str,
        knowledge_model_id: str,
        knowledge_revision_id: str,
        world_model_id: str,
        world_revision_id: str,
        semantic_candidate_revision_ids: Sequence[str],
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        project, head, _ = self._project_binding(project_id)
        hierarchy = self._hierarchy_projection(project_id, head["manuscriptVersionId"])
        coreference = self.coreference.projection(project_id)
        temporal = self.temporal.get(project_id, temporal_model_id, temporal_revision_id)
        knowledge = self.knowledge.get(project_id, knowledge_model_id, knowledge_revision_id)
        world = self.world.get(project_id, world_model_id, world_revision_id)
        if any(record["manuscriptVersionId"] != head["manuscriptVersionId"] for record in (temporal, knowledge, world)):
            raise ContinuityEngineError("continuity_cross_project_reference", "upstream models do not share the accepted manuscript")
        if (
            knowledge["temporalBinding"]["temporalRevisionId"] != temporal["revisionId"]
            or knowledge["temporalBinding"]["temporalRecordDigest"] != temporal["recordDigest"]
            or world["temporalBinding"]["temporalRevisionId"] != temporal["revisionId"]
            or world["temporalBinding"]["temporalRecordDigest"] != temporal["recordDigest"]
        ):
            raise ContinuityEngineError("continuity_temporal_stale", "knowledge or world model binds another temporal revision")
        candidate_ids = [_identifier(item, "semanticCandidateRevisionIds[]") for item in semantic_candidate_revision_ids]
        if candidate_ids != sorted(set(candidate_ids)) or not candidate_ids:
            raise ContinuityEngineError("continuity_input_invalid", "semantic candidate IDs must be non-empty, unique, and ordered", status=400)
        semantic = [self._semantic_binding(project_id, head["manuscriptVersionId"], item, hierarchy) for item in candidate_ids]
        return seal_binding_bundle({
            "schemaVersion": BINDING_SCHEMA_VERSION, "project": project, "acceptedHead": head,
            "hierarchy": {
                "manifestId": hierarchy["manifestId"], "projectionDigest": hierarchy["projectionDigest"],
                "manuscriptVersionId": hierarchy["manuscriptVersionId"], "manuscriptDigest": hierarchy["manuscriptDigest"],
                "unitCount": len(hierarchy["units"]),
            },
            "coreference": {
                "projectId": coreference["projectId"], "projectionDigest": coreference["projectionDigest"],
                "headResolutionId": coreference["headResolutionId"], "headRecordDigest": coreference["headRecordDigest"],
                "resolutionCount": coreference["resolutionCount"],
            },
            "temporal": {
                "modelId": temporal["modelId"], "revisionId": temporal["revisionId"],
                "modelVersion": temporal["modelVersion"], "recordDigest": temporal["recordDigest"],
                "temporalIndexDigest": temporal["temporalIndex"]["indexDigest"],
            },
            "knowledge": {
                "modelId": knowledge["modelId"], "revisionId": knowledge["revisionId"],
                "modelVersion": knowledge["modelVersion"], "recordDigest": knowledge["recordDigest"],
                "knowledgeIndexDigest": knowledge["knowledgeIndex"]["indexDigest"],
            },
            "world": {
                "modelId": world["modelId"], "revisionId": world["revisionId"],
                "modelVersion": world["modelVersion"], "recordDigest": world["recordDigest"],
                "systemIndexDigest": world["systemIndex"]["indexDigest"],
            },
            "storyObjectProjectionDigest": self._story_object_projection_digest(project_id),
            "semanticCandidates": semantic,
        })

    def source_span(
        self,
        project_id: str,
        manuscript_version_id: str,
        hierarchy_unit_id: str,
        span_start_offset: int,
        span_end_offset: int,
        evidence_role: str,
        span_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        span_id = _identifier(span_id, "spanId")
        hierarchy = self._hierarchy_projection(project_id, manuscript_version_id)
        unit = next((item for item in hierarchy["units"] if item["unitId"] == hierarchy_unit_id), None)
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE project_id=? AND id=?",
            (project_id, manuscript_version_id),
        )
        if unit is None or version is None:
            raise ContinuityEngineError("continuity_source_stale", "source hierarchy unit is unavailable", status=404)
        if (
            isinstance(span_start_offset, bool) or isinstance(span_end_offset, bool)
            or not isinstance(span_start_offset, int) or not isinstance(span_end_offset, int)
            or not int(unit["startOffset"]) <= span_start_offset < span_end_offset <= int(unit["endOffset"])
        ):
            raise ContinuityEngineError("continuity_span_invalid", "source span is outside its hierarchy unit", status=400)
        source = self.db.one(
            "SELECT * FROM source_documents WHERE project_id=? AND id=?",
            (project_id, version["source_document_id"]),
        )
        if source is None:
            raise ContinuityEngineError("continuity_source_stale", "source document is unavailable")
        chunks = self.db.all(
            """SELECT id,content_digest FROM chunks
               WHERE manuscript_version_id=? AND start_offset<? AND end_offset>?
               ORDER BY id""",
            (manuscript_version_id, span_end_offset, span_start_offset),
        )
        if not chunks:
            raise ContinuityEngineError("continuity_source_stale", "source span does not overlap an immutable chunk")
        quote = version["content"][span_start_offset:span_end_offset]
        return seal_source_span({
            "schemaVersion": SPAN_SCHEMA_VERSION, "spanId": span_id, "projectId": project_id,
            "sourceDocumentId": source["id"], "sourceDocumentDigest": source["content_digest"],
            "manuscriptVersionId": manuscript_version_id, "manuscriptDigest": version["content_digest"],
            "hierarchyManifestId": hierarchy["manifestId"], "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "hierarchyUnitId": hierarchy_unit_id, "unitDigest": unit["contentDigest"],
            "unitStartOffset": int(unit["startOffset"]), "unitEndOffset": int(unit["endOffset"]),
            "spanStartOffset": span_start_offset, "spanEndOffset": span_end_offset,
            "quote": quote, "quoteDigest": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
            "sourceChunkIds": [item["id"] for item in chunks],
            "sourceChunkDigests": [item["content_digest"] for item in chunks],
            "evidenceRole": evidence_role,
        })

    def temporal_point(
        self,
        project_id: str,
        temporal_model_id: str,
        temporal_revision_id: str,
        event_id: str,
        occurrence_id: str | None = None,
    ) -> dict[str, Any]:
        record = self.temporal.get(project_id, temporal_model_id, temporal_revision_id)
        event = next((item for item in record["storyEvents"] if item["eventId"] == event_id), None)
        if event is None:
            raise ContinuityEngineError("continuity_temporal_invalid", "event is outside the bound temporal revision", status=404)
        occurrence = None
        if occurrence_id is not None:
            occurrence = next(
                (item for item in record["discourseOccurrences"] if item["occurrenceId"] == occurrence_id), None
            )
            if occurrence is None or occurrence["eventId"] != event_id:
                raise ContinuityEngineError("continuity_temporal_invalid", "occurrence does not present the event", status=404)
        hierarchy_ids = sorted(
            occurrence["hierarchyUnitIds"] if occurrence is not None else {
                unit_id for item in record["discourseOccurrences"] if item["eventId"] == event_id
                for unit_id in item["hierarchyUnitIds"]
            }
        )
        return seal_temporal_point({
            "schemaVersion": "hapa.continuity-temporal-point.v1",
            "temporalRevisionId": record["revisionId"], "temporalRecordDigest": record["recordDigest"],
            "eventId": event["eventId"], "eventDigest": event["eventDigest"],
            "storyOrdinal": int(event["storyPosition"]["storyOrdinal"]),
            "occurrenceId": occurrence["occurrenceId"] if occurrence else None,
            "occurrenceDigest": occurrence["occurrenceDigest"] if occurrence else None,
            "discourseOrdinal": int(occurrence["discourseOrdinal"]) if occurrence else None,
            "hierarchyUnitIds": hierarchy_ids,
        })

    def upstream_ref(
        self,
        binding_bundle: Mapping[str, Any],
        ref_type: str,
        item_id: str,
        ref_id: str,
    ) -> dict[str, Any]:
        bundle = validate_binding_bundle(binding_bundle)
        if ref_type not in REF_TYPES:
            raise ContinuityEngineError("continuity_input_invalid", "upstream ref type is unsupported", status=400)
        project_id = bundle["project"]["projectId"]
        item: Mapping[str, Any] | None = None
        truth_status = "exact-upstream-record"
        if ref_type in ("coreference-alias", "coreference-cluster"):
            projection = self.coreference.projection(project_id)
            collection = "aliases" if ref_type == "coreference-alias" else "clusters"
            key = "aliasId" if ref_type == "coreference-alias" else "clusterId"
            item = next((candidate for candidate in projection[collection] if candidate[key] == item_id), None)
            truth_status = "human-reviewed-not-canon"
        elif ref_type in ("temporal-event", "temporal-occurrence"):
            record = self.temporal.get(project_id, bundle["temporal"]["modelId"], bundle["temporal"]["revisionId"])
            collection = "storyEvents" if ref_type == "temporal-event" else "discourseOccurrences"
            key = "eventId" if ref_type == "temporal-event" else "occurrenceId"
            item = next((candidate for candidate in record[collection] if candidate[key] == item_id), None)
        elif ref_type in ("knowledge-claim", "knowledge-access"):
            record = self.knowledge.get(project_id, bundle["knowledge"]["modelId"], bundle["knowledge"]["revisionId"])
            collection = "claims" if ref_type == "knowledge-claim" else "accessStates"
            key = "claimId" if ref_type == "knowledge-claim" else "accessId"
            item = next((candidate for candidate in record[collection] if candidate[key] == item_id), None)
        elif ref_type in ("world-object", "world-claim", "world-edge"):
            record = self.world.get(project_id, bundle["world"]["modelId"], bundle["world"]["revisionId"])
            collection, key = {
                "world-object": ("worldObjects", "objectId"),
                "world-claim": ("worldClaims", "claimId"), "world-edge": ("systemEdges", "edgeId"),
            }[ref_type]
            item = next((candidate for candidate in record[collection] if candidate[key] == item_id), None)
        elif ref_type == "semantic-candidate":
            item = next((candidate for candidate in bundle["semanticCandidates"] if candidate["candidateRevisionId"] == item_id), None)
            truth_status = "semantic-candidate-not-canon"
        elif ref_type == "story-object-revision":
            row = self.db.one(
                """SELECT r.*,o.project_id,o.object_type,o.stable_key
                   FROM story_object_revisions r JOIN story_objects o ON o.id=r.story_object_id
                   WHERE r.id=? AND o.project_id=?""",
                (item_id, project_id),
            )
            item = row
            truth_status = "human-reviewed-not-canon"
        elif ref_type == "project":
            if item_id == project_id:
                item = bundle["project"]
                truth_status = "human-canon-reference-not-engine-promotion"
        if item is None:
            raise ContinuityEngineError("continuity_reference_invalid", "upstream item is unavailable", status=404)
        digest_field = {
            "temporal-event": "eventDigest", "temporal-occurrence": "occurrenceDigest",
            "knowledge-claim": "claimDigest", "knowledge-access": "accessDigest",
            "world-object": "objectDigest", "world-claim": "claimDigest", "world-edge": "edgeDigest",
            "semantic-candidate": "candidateDigest", "project": "projectRecordDigest",
        }.get(ref_type)
        item_digest = str(item[digest_field]) if digest_field else _digest_document(item)
        return seal_upstream_ref({
            "schemaVersion": REF_SCHEMA_VERSION, "refId": ref_id, "refType": ref_type,
            "itemId": item_id, "itemDigest": item_digest, "bindingDigest": bundle["bindingDigest"],
            "truthStatus": truth_status,
        })

    def _validate_external_bindings(self, request: Mapping[str, Any]) -> None:
        bundle = request["bindingBundle"]
        rebuilt = self.binding_bundle(
            request["projectId"], bundle["temporal"]["modelId"], bundle["temporal"]["revisionId"],
            bundle["knowledge"]["modelId"], bundle["knowledge"]["revisionId"],
            bundle["world"]["modelId"], bundle["world"]["revisionId"],
            [item["candidateRevisionId"] for item in bundle["semanticCandidates"]],
        )
        if rebuilt != bundle:
            raise ContinuityEngineError("continuity_upstream_stale", "upstream binding bundle drifted before append")
        for span in request["sourceSpans"]:
            expected = self.source_span(
                span["projectId"], span["manuscriptVersionId"], span["hierarchyUnitId"],
                span["spanStartOffset"], span["spanEndOffset"], span["evidenceRole"], span["spanId"],
            )
            if expected != span:
                raise ContinuityEngineError("continuity_source_stale", "source span drifted before append")
        for ref in request["upstreamRefs"]:
            expected = self.upstream_ref(bundle, ref["refType"], ref["itemId"], ref["refId"])
            if expected != ref:
                raise ContinuityEngineError("continuity_upstream_stale", "upstream item ref drifted before append")
        points = {
            point["pointDigest"]: point for assertion in request["assertions"]
            for point in ([assertion["effectiveAt"]] + ([assertion["endsAt"]] if assertion["endsAt"] else []))
        }
        for point in points.values():
            expected = self.temporal_point(
                request["projectId"], bundle["temporal"]["modelId"], bundle["temporal"]["revisionId"],
                point["eventId"], point["occurrenceId"],
            )
            if expected != point:
                raise ContinuityEngineError("continuity_temporal_stale", "temporal point drifted before append")

    def _validate_mutable_heads_in_transaction(self, request: Mapping[str, Any]) -> None:
        """Recheck mutable pointers while the append owns SQLite's immediate write lock."""

        bundle = request["bindingBundle"]
        project, head, _ = self._project_binding(request["projectId"])
        if project != bundle["project"] or head != bundle["acceptedHead"]:
            raise ContinuityEngineError("continuity_source_stale", "project or accepted-head binding changed")
        hierarchy = self._hierarchy_projection(request["projectId"], request["manuscriptVersionId"])
        if (
            hierarchy["manifestId"] != bundle["hierarchy"]["manifestId"]
            or hierarchy["projectionDigest"] != bundle["hierarchy"]["projectionDigest"]
            or len(hierarchy["units"]) != bundle["hierarchy"]["unitCount"]
        ):
            raise ContinuityEngineError("continuity_source_stale", "hierarchy projection changed before append")
        coreference = self.coreference.projection(request["projectId"])
        expected_coreference = {
            "projectId": coreference["projectId"], "projectionDigest": coreference["projectionDigest"],
            "headResolutionId": coreference["headResolutionId"], "headRecordDigest": coreference["headRecordDigest"],
            "resolutionCount": coreference["resolutionCount"],
        }
        if expected_coreference != bundle["coreference"]:
            raise ContinuityEngineError("continuity_upstream_stale", "character-coreference projection changed")
        if self._story_object_projection_digest(request["projectId"]) != bundle["storyObjectProjectionDigest"]:
            raise ContinuityEngineError("continuity_upstream_stale", "Story Object projection changed")
        semantic = [
            self._semantic_binding(request["projectId"], request["manuscriptVersionId"], item["candidateRevisionId"], hierarchy)
            for item in bundle["semanticCandidates"]
        ]
        if semantic != bundle["semanticCandidates"]:
            raise ContinuityEngineError("continuity_upstream_stale", "semantic candidate review tail changed")

    def _stored_model(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = validate_revision(json_load(row["record_json"], {}))
        expected = {
            "revision_id": record["revisionId"], "model_id": record["modelId"], "sequence": record["sequence"],
            "model_version": record["modelVersion"], "change_class": record["changeClass"],
            "parent_revision_id": record["parentRevisionId"], "parent_record_digest": record["parentRecordDigest"],
            "project_id": record["projectId"], "manuscript_version_id": record["manuscriptVersionId"],
            "manuscript_digest": record["manuscriptDigest"], "binding_digest": record["bindingBundle"]["bindingDigest"],
            "request_id": record["request"]["requestId"], "idempotency_key": record["request"]["idempotencyKey"],
            "request_digest": record["request"]["requestDigest"], "record_digest": record["recordDigest"],
            "actor_id": record["actorId"], "created_at": record["createdAt"],
        }
        if any(row[key] != value for key, value in expected.items()):
            raise ContinuityEngineError("continuity_store_tampered", "revision index differs from its immutable record")
        ticket_rows = self.db.all(
            "SELECT record_json FROM continuity_defect_tickets WHERE model_revision_id=? ORDER BY id",
            (record["revisionId"],),
        )
        if [validate_ticket(json_load(item["record_json"], {})) for item in ticket_rows] != record["tickets"]:
            raise ContinuityEngineError("continuity_store_tampered", "ticket index differs from revision record")
        return record

    @staticmethod
    def _stored_ticket(row: Mapping[str, Any]) -> dict[str, Any]:
        ticket = validate_ticket(json_load(row["record_json"], {}))
        if any(
            row[key] != value for key, value in {
                "id": ticket["ticketId"], "model_id": ticket["modelId"],
                "model_revision_id": ticket["modelRevisionId"], "project_id": ticket["projectId"],
                "manuscript_version_id": ticket["manuscriptVersionId"], "finding_class": ticket["findingClass"],
                "domain": ticket["domain"], "severity": ticket["severity"], "ticket_digest": ticket["ticketDigest"],
            }.items()
        ):
            raise ContinuityEngineError("continuity_store_tampered", "ticket index differs from its record")
        return ticket

    @staticmethod
    def _stored_review(row: Mapping[str, Any]) -> dict[str, Any]:
        review = validate_ticket_review(json_load(row["record_json"], {}))
        if any(
            row[key] != value for key, value in {
                "review_id": review["reviewId"], "ticket_id": review["ticketId"],
                "model_id": review["modelId"], "model_revision_id": review["modelRevisionId"],
                "sequence": review["sequence"], "parent_review_id": review["parentReviewId"],
                "parent_review_digest": review["parentReviewDigest"], "decision": review["decision"],
                "resulting_status": review["resultingStatus"], "idempotency_key": review["request"]["idempotencyKey"],
                "request_digest": review["request"]["requestDigest"], "record_digest": review["recordDigest"],
                "actor_id": review["actorId"], "created_at": review["createdAt"],
            }.items()
        ):
            raise ContinuityEngineError("continuity_store_tampered", "review index differs from its record")
        return review

    @staticmethod
    def _stored_update(row: Mapping[str, Any]) -> dict[str, Any]:
        update = validate_dependent_update(json_load(row["record_json"], {}))
        if any(
            row[key] != value for key, value in {
                "update_id": update["updateId"], "ticket_id": update["ticketId"],
                "review_id": update["reviewId"], "model_id": update["modelId"],
                "model_revision_id": update["modelRevisionId"], "project_id": update["projectId"],
                "target_state_key": update["targetStateKey"], "update_digest": update["updateDigest"],
                "actor_id": update["actorId"], "created_at": update["createdAt"],
            }.items()
        ):
            raise ContinuityEngineError("continuity_store_tampered", "dependent update index differs from its record")
        return update

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        existing = self.db.one(
            "SELECT * FROM continuity_revisions WHERE model_id=? AND idempotency_key=?",
            (request["modelId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise ContinuityEngineError("continuity_idempotency_conflict", "idempotency key binds another request")
            return {"model": _copy(self._stored_model(existing)), "eventId": existing["event_id"], "idempotentReplay": True}
        self._validate_external_bindings(request)
        try:
            with self.db.transaction() as connection:
                existing = self._one(
                    connection, "SELECT * FROM continuity_revisions WHERE model_id=? AND idempotency_key=?",
                    (request["modelId"], request["idempotencyKey"]),
                )
                if existing is not None:
                    if existing["request_digest"] != request["requestDigest"]:
                        raise ContinuityEngineError("continuity_idempotency_conflict", "idempotency key binds another request")
                    return {"model": _copy(self._stored_model(existing)), "eventId": existing["event_id"], "idempotentReplay": True}
                project = self._one(connection, "SELECT * FROM projects WHERE id=?", (request["projectId"],))
                version = self._one(
                    connection, "SELECT * FROM manuscript_versions WHERE id=? AND project_id=? AND accepted=1",
                    (request["manuscriptVersionId"], request["projectId"]),
                )
                if (
                    project is None or version is None
                    or project["current_manuscript_version_id"] != request["manuscriptVersionId"]
                    or version["content_digest"] != request["manuscriptDigest"]
                ):
                    raise ContinuityEngineError("continuity_source_stale", "accepted project head changed before append")
                self._validate_mutable_heads_in_transaction(request)
                identity = self._one(connection, "SELECT * FROM continuity_models WHERE id=?", (request["modelId"],))
                tail = self._one(
                    connection, "SELECT * FROM continuity_revisions WHERE model_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["modelId"],),
                )
                if identity is None:
                    if request["changeClass"] != "initial" or request["expectedParentRevisionId"] is not None:
                        raise StaleContinuityRevisionError("new continuity model must begin at initial 1.0.0")
                    sequence = 1
                    connection.execute(
                        "INSERT INTO continuity_models(id,project_id,manuscript_version_id,created_at) VALUES(?,?,?,?)",
                        (request["modelId"], request["projectId"], request["manuscriptVersionId"], request["createdAt"]),
                    )
                else:
                    if identity["project_id"] != request["projectId"] or identity["manuscript_version_id"] != request["manuscriptVersionId"]:
                        raise ContinuityEngineError("continuity_cross_project_reference", "model identity belongs to another source")
                    if tail is None or (
                        request["expectedParentRevisionId"] != tail["revision_id"]
                        or request["expectedParentRecordDigest"] != tail["record_digest"]
                    ):
                        raise StaleContinuityRevisionError()
                    expected_version = _expected_version(tail["model_version"], request["changeClass"])
                    if request["modelVersion"] != expected_version:
                        raise ContinuityEngineError("continuity_version_invalid", f"model version must be {expected_version}", status=400)
                    sequence = int(tail["sequence"]) + 1
                if self._one(connection, "SELECT revision_id FROM continuity_revisions WHERE revision_id=?", (request["revisionId"],)):
                    raise ContinuityEngineError("continuity_duplicate_id", "revision ID already exists")
                record = _model_record(request, sequence)
                event_id = self.db.append_event(
                    "continuity-engine.revision-appended", "continuity-model", request["modelId"],
                    {
                        "revisionId": record["revisionId"], "sequence": record["sequence"],
                        "modelVersion": record["modelVersion"], "assertionCount": len(record["assertions"]),
                        "ticketCount": len(record["tickets"]), "recordDigest": record["recordDigest"],
                        "bindingDigest": record["bindingBundle"]["bindingDigest"],
                        "canonMutationPerformed": False, "manuscriptMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=request["actorId"], correlation_id=request["modelId"],
                    causation_id=request["expectedParentRevisionId"], connection=connection,
                )
                connection.execute(
                    """INSERT INTO continuity_revisions(
                       revision_id,model_id,sequence,model_version,change_class,parent_revision_id,
                       parent_record_digest,project_id,manuscript_version_id,manuscript_digest,binding_digest,
                       request_id,idempotency_key,request_digest,record_json,record_digest,event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], record["modelId"], record["sequence"], record["modelVersion"],
                        record["changeClass"], record["parentRevisionId"], record["parentRecordDigest"],
                        record["projectId"], record["manuscriptVersionId"], record["manuscriptDigest"],
                        record["bindingBundle"]["bindingDigest"], record["request"]["requestId"],
                        record["request"]["idempotencyKey"], record["request"]["requestDigest"],
                        json_dump(record), record["recordDigest"], event_id, record["actorId"], record["createdAt"],
                    ),
                )
                for ticket in record["tickets"]:
                    connection.execute(
                        """INSERT INTO continuity_defect_tickets(
                           id,model_id,model_revision_id,project_id,manuscript_version_id,finding_class,
                           domain,severity,record_json,ticket_digest,created_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            ticket["ticketId"], ticket["modelId"], ticket["modelRevisionId"], ticket["projectId"],
                            ticket["manuscriptVersionId"], ticket["findingClass"], ticket["domain"], ticket["severity"],
                            json_dump(ticket), ticket["ticketDigest"], record["createdAt"],
                        ),
                    )
            return {"model": _copy(record), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise StaleContinuityRevisionError("continuity append lost an optimistic concurrency race") from error

    def get(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM continuity_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
        else:
            row = self.db.one(
                "SELECT * FROM continuity_revisions WHERE project_id=? AND model_id=? AND revision_id=?",
                (project_id, model_id, _identifier(revision_id, "revisionId")),
            )
        if row is None:
            raise KeyError(revision_id or model_id)
        return _copy(self._stored_model(row))

    def history(self, project_id: str, model_id: str) -> dict[str, Any]:
        rows = self.db.all(
            "SELECT * FROM continuity_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (_identifier(project_id, "projectId"), _identifier(model_id, "modelId")),
        )
        if not rows:
            raise KeyError(model_id)
        revisions = [self._stored_model(row) for row in rows]
        result = {
            "schemaVersion": "hapa.continuity-engine-history.v1", "projectId": project_id,
            "modelId": model_id, "revisionCount": len(revisions), "revisions": revisions, "historyDigest": "",
        }
        result["historyDigest"] = _sealed_digest(result, "historyDigest")
        return result

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        before = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM continuity_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        if not before:
            raise KeyError(model_id)
        rows = self.db.all(
            "SELECT * FROM continuity_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        prior_version = None
        for expected_sequence, row in enumerate(rows, start=1):
            record = self._stored_model(row)
            if record["sequence"] != expected_sequence or (
                record["parentRevisionId"], record["parentRecordDigest"]
            ) != (parent_id, parent_digest):
                raise ContinuityEngineError("continuity_store_tampered", "revision sequence or parent chain is invalid")
            if expected_sequence == 1:
                if record["modelVersion"] != "1.0.0" or record["changeClass"] != "initial":
                    raise ContinuityEngineError("continuity_store_tampered", "root semantic version is invalid")
            elif record["modelVersion"] != _expected_version(str(prior_version), record["changeClass"]):
                raise ContinuityEngineError("continuity_store_tampered", "semantic version chain is invalid")
            parent_id, parent_digest, prior_version = record["revisionId"], record["recordDigest"], record["modelVersion"]
            revisions.append(record)
        after = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM continuity_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION, "storeVersion": STORE_VERSION,
            "projectId": project_id, "modelId": model_id, "revisionCount": len(revisions),
            "revisionDigests": [{"revisionId": item["revisionId"], "recordDigest": item["recordDigest"]} for item in revisions],
            "headRevisionId": revisions[-1]["revisionId"], "headRecordDigest": revisions[-1]["recordDigest"],
            "ledgerRowsChanged": 0, "deterministic": before == after,
            "upstreamRevalidationPerformed": False, "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False, "acceptedHeadMutationPerformed": False, "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def _ticket_history(self, ticket_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        row = self.db.one("SELECT * FROM continuity_defect_tickets WHERE id=?", (_identifier(ticket_id, "ticketId"),))
        if row is None:
            raise KeyError(ticket_id)
        ticket = self._stored_ticket(row)
        reviews = [
            self._stored_review(item) for item in self.db.all(
                "SELECT * FROM continuity_ticket_reviews WHERE ticket_id=? ORDER BY sequence", (ticket_id,)
            )
        ]
        updates = [
            self._stored_update(item) for item in self.db.all(
                "SELECT * FROM continuity_dependent_state_updates WHERE ticket_id=? ORDER BY created_at,update_id", (ticket_id,)
            )
        ]
        parent_id = None
        parent_digest = None
        status = "open"
        updates_by_review = {item["reviewId"]: item for item in updates}
        for expected_sequence, review in enumerate(reviews, start=1):
            if review["sequence"] != expected_sequence or (
                review["parentReviewId"], review["parentReviewDigest"]
            ) != (parent_id, parent_digest):
                raise ContinuityEngineError("continuity_store_tampered", "ticket review sequence or parent chain is invalid")
            status = _resulting_review_status(status, review["decision"])
            if review["resultingStatus"] != status:
                raise ContinuityEngineError("continuity_store_tampered", "ticket review status replay drifted")
            update = updates_by_review.get(review["reviewId"])
            if review["dependentUpdateId"] is None:
                if update is not None:
                    raise ContinuityEngineError("continuity_store_tampered", "review has an unindexed dependent update")
            elif update is None or (
                review["dependentUpdateId"], review["dependentUpdateDigest"]
            ) != (update["updateId"], update["updateDigest"]):
                raise ContinuityEngineError("continuity_store_tampered", "review dependent update binding drifted")
            parent_id, parent_digest = review["reviewId"], review["recordDigest"]
        if len(updates) != sum(review["dependentUpdateId"] is not None for review in reviews):
            raise ContinuityEngineError("continuity_store_tampered", "dependent update ledger has an orphan")
        return ticket, reviews, updates

    def ticket_projection(self, ticket_id: str) -> dict[str, Any]:
        ticket, reviews, updates = self._ticket_history(ticket_id)
        current = reviews[-1]["resultingStatus"] if reviews else "open"
        active_update = None
        if current in ("resolved", "uncertain") and reviews[-1]["dependentUpdateId"] is not None:
            active_update = next(item for item in updates if item["reviewId"] == reviews[-1]["reviewId"])
        result = {
            "schemaVersion": "hapa.continuity-ticket-projection.v1", "ticket": ticket,
            "currentStatus": current, "reviewCount": len(reviews), "reviews": _copy(reviews),
            "historicalDependentUpdates": _copy(updates), "activeDependentUpdate": _copy(active_update),
            "authority": _copy(REVIEW_AUTHORITY), "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def _validate_resolution_scope(
        self, request: Mapping[str, Any], ticket: Mapping[str, Any], model: Mapping[str, Any]
    ) -> None:
        resolution = request["resolution"]
        if resolution is None:
            return
        if request["decision"] == "accept-intentional-change" and ticket["findingClass"] != "intentional-change":
            raise ContinuityEngineError(
                "continuity_resolution_invalid", "only an intentional-change finding can use this decision", status=400
            )
        if resolution["sourceAssertionIds"] != ticket["assertionIds"] or resolution["targetStateKey"] != ticket["stateKey"]:
            raise ContinuityEngineError("continuity_resolution_invalid", "resolution must bind the exact ticket assertions and state key", status=400)
        if resolution["dependentStateKeys"] != ticket["impact"]["dependentStateKeys"]:
            raise ContinuityEngineError("continuity_resolution_invalid", "resolution must update every declared dependent state", status=400)
        ticket_span_ids = {item["spanId"] for item in ticket["spanCitations"]}
        if not set(resolution["evidenceSpanIds"]).issubset(ticket_span_ids):
            raise ContinuityEngineError("continuity_resolution_invalid", "resolution evidence must come from ticket citations", status=400)
        assertions = [item for item in model["assertions"] if item["assertionId"] in ticket["assertionIds"]]
        assertions.sort(key=lambda item: (item["effectiveAt"]["storyOrdinal"], item["assertionId"]))
        if len(assertions) != 2:
            raise ContinuityEngineError("continuity_store_tampered", "ticket assertion scope is unavailable")
        known_refs = {item["refId"] for item in model["upstreamRefs"]}
        if set(resolution["value"]["referenceIds"]) - known_refs:
            raise ContinuityEngineError(
                "continuity_resolution_invalid", "resolution value cites an upstream ref outside the model", status=400
            )
        kind = resolution["resolutionKind"]
        if kind == "retain-earlier" and resolution["value"] != assertions[0]["value"]:
            raise ContinuityEngineError("continuity_resolution_invalid", "retain-earlier must preserve the earlier value", status=400)
        if kind == "retain-later" and resolution["value"] != assertions[1]["value"]:
            raise ContinuityEngineError("continuity_resolution_invalid", "retain-later must preserve the later value", status=400)
        if kind == "mark-uncertain" and resolution["value"]["kind"] != "unknown":
            raise ContinuityEngineError("continuity_resolution_invalid", "mark-uncertain must project an unknown value", status=400)
        point_digests = {item["effectiveAt"]["pointDigest"] for item in assertions}
        if resolution["effectiveAt"]["pointDigest"] not in point_digests:
            raise ContinuityEngineError("continuity_resolution_invalid", "resolution effective time must be one conflicting point", status=400)

    def review_ticket(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_ticket_review_request(value)
        ticket_row = self.db.one("SELECT * FROM continuity_defect_tickets WHERE id=?", (request["ticketId"],))
        if ticket_row is None:
            raise KeyError(request["ticketId"])
        ticket = self._stored_ticket(ticket_row)
        if (
            request["ticketDigest"] != ticket["ticketDigest"] or request["modelId"] != ticket["modelId"]
            or request["modelRevisionId"] != ticket["modelRevisionId"]
        ):
            raise ContinuityEngineError("continuity_review_stale", "review does not bind the exact immutable ticket")
        model = self.get(ticket["projectId"], ticket["modelId"], ticket["modelRevisionId"])
        self._validate_resolution_scope(request, ticket, model)
        existing = self.db.one(
            "SELECT * FROM continuity_ticket_reviews WHERE ticket_id=? AND idempotency_key=?",
            (ticket["ticketId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise ContinuityEngineError("continuity_idempotency_conflict", "review idempotency key binds another request")
            review = self._stored_review(existing)
            return {"review": review, "projection": self.ticket_projection(ticket["ticketId"]), "eventId": existing["event_id"], "idempotentReplay": True}
        try:
            with self.db.transaction() as connection:
                tail = self._one(
                    connection, "SELECT * FROM continuity_ticket_reviews WHERE ticket_id=? ORDER BY sequence DESC LIMIT 1",
                    (ticket["ticketId"],),
                )
                expected_parent = (tail["review_id"], tail["record_digest"]) if tail else (None, None)
                if (request["expectedParentReviewId"], request["expectedParentReviewDigest"]) != expected_parent:
                    raise ContinuityEngineError("continuity_review_stale", "ticket review parent is stale")
                current_status = tail["resulting_status"] if tail else "open"
                sequence = int(tail["sequence"]) + 1 if tail else 1
                review, update = _ticket_review_record(request, ticket, sequence, current_status)
                event_id = self.db.append_event(
                    "continuity-engine.ticket-reviewed", "continuity-ticket", ticket["ticketId"],
                    {
                        "reviewId": review["reviewId"], "sequence": sequence, "decision": review["decision"],
                        "resultingStatus": review["resultingStatus"], "recordDigest": review["recordDigest"],
                        "dependentUpdateId": review["dependentUpdateId"], "upstreamMutationPerformed": False,
                        "canonMutationPerformed": False, "manuscriptMutationPerformed": False,
                    },
                    actor_id=review["actorId"], causation_id=review["parentReviewId"],
                    correlation_id=ticket["modelId"], connection=connection,
                )
                connection.execute(
                    """INSERT INTO continuity_ticket_reviews(
                       review_id,ticket_id,model_id,model_revision_id,sequence,parent_review_id,
                       parent_review_digest,decision,resulting_status,idempotency_key,request_digest,
                       record_json,record_digest,event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        review["reviewId"], review["ticketId"], review["modelId"], review["modelRevisionId"],
                        review["sequence"], review["parentReviewId"], review["parentReviewDigest"],
                        review["decision"], review["resultingStatus"], review["request"]["idempotencyKey"],
                        review["request"]["requestDigest"], json_dump(review), review["recordDigest"], event_id,
                        review["actorId"], review["createdAt"],
                    ),
                )
                if update is not None:
                    connection.execute(
                        """INSERT INTO continuity_dependent_state_updates(
                           update_id,ticket_id,review_id,model_id,model_revision_id,project_id,
                           target_state_key,record_json,update_digest,actor_id,created_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            update["updateId"], update["ticketId"], update["reviewId"], update["modelId"],
                            update["modelRevisionId"], update["projectId"], update["targetStateKey"],
                            json_dump(update), update["updateDigest"], update["actorId"], update["createdAt"],
                        ),
                    )
            return {"review": review, "projection": self.ticket_projection(ticket["ticketId"]), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise ContinuityEngineError("continuity_review_stale", "ticket review append lost an optimistic concurrency race") from error

    def state_projection(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        model = self.get(project_id, model_id, revision_id)
        state: dict[str, dict[str, Any]] = {}
        for assertion in sorted(model["assertions"], key=lambda item: (item["effectiveAt"]["storyOrdinal"], item["assertionId"])):
            state[assertion["stateKey"]] = {
                "stateKey": assertion["stateKey"], "value": _copy(assertion["value"]),
                "effectiveAt": _copy(assertion["effectiveAt"]), "sourceKind": "assertion",
                "sourceId": assertion["assertionId"], "sourceDigest": assertion["assertionDigest"],
                "targetStateKey": assertion["stateKey"], "dependencyKind": None,
            }
        active_updates: list[dict[str, Any]] = []
        historical_count = 0
        for ticket in model["tickets"]:
            projection = self.ticket_projection(ticket["ticketId"])
            historical_count += len(projection["historicalDependentUpdates"])
            update = projection["activeDependentUpdate"]
            if update is None:
                continue
            active_updates.append(update)
            keys = [(update["targetStateKey"], None)] + [
                (f"{update['targetStateKey']}::dependent::{key}", key) for key in update["dependentStateKeys"]
            ]
            for key, dependency_kind in keys:
                value = _copy(update["value"])
                if dependency_kind is not None:
                    value = seal_state_value({
                        "schemaVersion": VALUE_SCHEMA_VERSION, "kind": "unknown", "textValue": None,
                        "numberValue": None, "booleanValue": None, "referenceIds": [],
                        "minimum": None, "maximum": None, "unit": None,
                    })
                state[key] = {
                    "stateKey": key, "value": value, "effectiveAt": _copy(update["effectiveAt"]),
                    "sourceKind": "human-resolution-overlay", "sourceId": update["updateId"],
                    "sourceDigest": update["updateDigest"], "targetStateKey": update["targetStateKey"],
                    "dependencyKind": dependency_kind,
                }
        result = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION, "projectId": model["projectId"],
            "modelId": model["modelId"], "revisionId": model["revisionId"],
            "sourceRecordDigest": model["recordDigest"], "entries": [state[key] for key in sorted(state)],
            "activeUpdateCount": len(active_updates), "historicalUpdateCount": historical_count,
            "activeUpdates": sorted(active_updates, key=lambda item: item["updateId"]),
            "authority": _copy(REVIEW_AUTHORITY), "truthBoundary": TRUTH_BOUNDARY, "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def recovery(self, project_id: str, model_id: str) -> dict[str, Any]:
        replay = self.replay(project_id, model_id)
        model = self.get(project_id, model_id, replay["headRevisionId"])
        ticket_rows = self.db.all(
            "SELECT id FROM continuity_defect_tickets WHERE project_id=? AND model_id=? ORDER BY model_revision_id,id",
            (project_id, model_id),
        )
        ticket_projections = [self.ticket_projection(item["id"]) for item in ticket_rows]
        state = self.state_projection(project_id, model_id, model["revisionId"])
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION, "storeVersion": STORE_VERSION,
            "projectId": project_id, "modelId": model_id, "headRevisionId": model["revisionId"],
            "headRecordDigest": model["recordDigest"], "revisionReplayDigest": replay["replayDigest"],
            "ticketProjectionDigests": sorted(item["projectionDigest"] for item in ticket_projections),
            "stateProjectionDigest": state["projectionDigest"], "ledgerRowsChanged": 0,
            "repairRequired": False, "deterministic": replay["deterministic"],
            "upstreamRevalidationPerformed": False, "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False, "acceptedHeadMutationPerformed": False,
            "recoveryDigest": "",
        }
        result["recoveryDigest"] = _sealed_digest(result, "recoveryDigest")
        return result


class ContinuityEngineService:
    """Transport-neutral UI/API/CLI seam; central route registration is intentionally external."""

    def __init__(self, db: Database):
        self.store = ContinuityEngineStore(db)

    def append(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.append(request)

    def get(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        return self.store.get(project_id, model_id, revision_id)

    def review_ticket(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.review_ticket(request)

    def ticket_projection(self, ticket_id: str) -> dict[str, Any]:
        return self.store.ticket_projection(ticket_id)

    def state_projection(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        return self.store.state_projection(project_id, model_id, revision_id)

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        return self.store.replay(project_id, model_id)

    def recovery(self, project_id: str, model_id: str) -> dict[str, Any]:
        return self.store.recovery(project_id, model_id)


__all__ = [
    "AUTHORITY", "BINDING_SCHEMA_VERSION", "ContinuityEngineError", "ContinuityEngineService",
    "ContinuityEngineStore", "DOMAINS", "FINDING_CLASSES", "RECOVERY_SCHEMA_VERSION",
    "REQUEST_SCHEMA_VERSION", "REVIEW_AUTHORITY", "REVIEW_REQUEST_SCHEMA_VERSION",
    "StaleContinuityRevisionError", "TRUTH_BOUNDARY", "build_append_request",
    "build_ticket_review_request", "compute_findings", "seal_assertion", "seal_binding_bundle",
    "seal_canon_attestation", "seal_provenance", "seal_resolution", "seal_state_value",
    "seal_temporal_point", "seal_upstream_ref", "validate_append_request", "validate_dependent_update",
    "validate_revision", "validate_ticket", "validate_ticket_review_request",
]
