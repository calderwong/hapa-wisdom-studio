from __future__ import annotations

import copy
import hashlib
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load
from .hierarchy import HierarchyStore
from .source_registry import REGISTRY_ID, REGISTRY_VERSION, SourceRegistry
from .temporal_model import AUTHORITY as TEMPORAL_AUTHORITY
from .temporal_model import TemporalModelStore


STORE_VERSION = "hapa-world-systems-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.world-systems-append-request.v1"
REVISION_SCHEMA_VERSION = "hapa.world-systems-revision.v1"
EVIDENCE_SCHEMA_VERSION = "hapa.world-evidence-binding.v1"
PROVIDER_PROVENANCE_SCHEMA_VERSION = "hapa.world-semantic-provider-provenance.v1"
PROVENANCE_SCHEMA_VERSION = "hapa.world-claim-provenance.v1"
TEMPORAL_BINDING_SCHEMA_VERSION = "hapa.world-temporal-model-binding.v1"
TEMPORAL_POINT_SCHEMA_VERSION = "hapa.world-temporal-point.v1"
RELEVANCE_SCHEMA_VERSION = "hapa.world-structural-relevance.v1"
OBJECT_SCHEMA_VERSION = "hapa.world-object.v1"
ASSUMPTION_SCHEMA_VERSION = "hapa.world-system-assumption.v1"
CLAIM_SCHEMA_VERSION = "hapa.world-claim.v1"
EDGE_SCHEMA_VERSION = "hapa.world-system-edge.v1"
MEASURE_SCHEMA_VERSION = "hapa.world-system-measure.v1"
STOCK_SCHEMA_VERSION = "hapa.world-system-stock.v1"
FLOW_SCHEMA_VERSION = "hapa.world-system-flow.v1"
DELAY_SCHEMA_VERSION = "hapa.world-system-delay.v1"
LOOP_SCHEMA_VERSION = "hapa.world-feedback-loop.v1"
MENTAL_MODEL_SCHEMA_VERSION = "hapa.world-mental-model.v1"
TICKET_SCHEMA_VERSION = "hapa.world-system-conflict-ticket.v1"
REVIEW_REQUEST_SCHEMA_VERSION = "hapa.world-system-ticket-review-request.v1"
REVIEW_SCHEMA_VERSION = "hapa.world-system-ticket-review.v1"
PROJECTION_SCHEMA_VERSION = "hapa.world-systems-projection.v1"
REPLAY_SCHEMA_VERSION = "hapa.world-systems-replay.v1"

MAX_ITEMS = 25_000
MAX_EVIDENCE = 50_000
MAX_REFS = 512

EVIDENCE_TYPES = ("prose-unit", "semantic-candidate", "research-section")
EVIDENCE_ROLES = ("supports", "contradicts", "context")
ACTOR_KINDS = ("human", "system", "agent", "provider-model")
OBJECT_KINDS = ("place", "faction", "institution", "rule", "resource", "constraint", "pressure")
TRUTH_STATUSES = (
    "source-supported-not-canon", "research-supported-not-canon",
    "candidate-supported-not-canon", "human-hypothesis-not-canon",
    "conflicting-not-canon", "insufficient-evidence-not-canon",
)
EVIDENCE_STATUSES = ("supported", "contradicting", "mixed", "insufficient")
RELEVANCE_CLASSES = ("structural", "decorative", "uncertain")
STRUCTURAL_ROLES = (
    "cause", "constraint", "resource", "rule", "institution", "pressure",
    "setting", "texture", "symbol", "unknown",
)
ASSUMPTION_STATUSES = (
    "source-supported-not-canon", "research-supported-not-canon",
    "candidate-hypothesis-not-canon", "human-hypothesis-not-canon", "contested-not-canon",
)
CLAIM_TYPES = (
    "identity", "attribute", "rule", "quantity", "relation", "causality",
    "capacity", "limitation", "goal", "history", "other",
)
EDGE_TYPES = (
    "influences", "depends-on", "governs", "constrains", "enables",
    "consumes", "produces", "supplies", "opposes", "belongs-to",
    "located-in", "other",
)
POLARITIES = ("positive", "negative", "mixed", "neutral", "unknown")
MEASURE_KINDS = ("exact", "bounded", "qualitative", "unknown")
FLOW_TYPES = (
    "transfer", "inflow", "outflow", "production", "consumption",
    "conversion", "loss", "gain", "other",
)
REF_TYPES = ("world-object", "world-claim", "system-edge", "stock", "flow")
LOOP_TYPES = ("reinforcing", "balancing", "mixed", "unknown")
HOLDER_KINDS = (
    "character", "faction", "institution", "collective", "narrator",
    "reader", "culture", "unspecified",
)
MENTAL_MODEL_STATUSES = ("espoused", "enacted", "attributed", "hypothesized", "contested", "unknown")
CHANGE_CLASSES = ("initial", "patch", "minor", "major")
CONFLICT_TYPES = (
    "claim-contradiction", "source-evidence-conflict", "edge-polarity-conflict",
    "stock-level-conflict", "delay-order-conflict", "feedback-polarity-conflict",
    "relevance-classification-conflict",
)
REVIEW_DECISIONS = ("acknowledge", "resolve", "dismiss", "reopen")
REVIEW_STATUSES = ("open", "acknowledged", "resolved", "dismissed")

AUTHORITY = {
    "layer": "world-systems-analysis-candidate",
    "canonStatus": "not-canon",
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "temporalModelMutationPerformed": False,
    "semanticCandidateMutationPerformed": False,
    "sourceRegistryMutationPerformed": False,
    "ticketReviewMayMutateWorldModel": False,
    "promotionAllowed": False,
}
REVIEW_AUTHORITY = {
    "scope": "world-system-conflict-ticket-only",
    "worldModelMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "resolutionIsStoryTruth": False,
}
TRUTH_BOUNDARY = (
    "This revision is an evidence-bound world-systems analysis candidate. It distinguishes structural "
    "claims from decorative detail, makes assumptions and uncertainty explicit, and never establishes "
    "canon, changes source prose, mutates semantic or temporal evidence, or moves the accepted head."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class WorldSystemsError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self), "details": _copy(self.details)}


class StaleWorldSystemsRevisionError(WorldSystemsError):
    def __init__(self, message: str = "world-systems parent binding is stale"):
        super().__init__("world_systems_stale_parent", message)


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
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be an object", status=400)
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise WorldSystemsError(
            "world_systems_input_invalid", f"{label} must use its closed contract", status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a portable identifier", status=400)
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    return None if value is None else _identifier(value, label)


def _stable_key(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _KEY_RE.fullmatch(value):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a lowercase stable key", status=400)
    return value


def _text(value: Any, label: str, maximum: int = 2_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be bounded non-empty text", status=400)
    return value.strip()


def _nullable_text(value: Any, label: str, maximum: int = 500) -> str | None:
    return None if value is None else _text(value, label, maximum)


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a lowercase SHA-256 digest", status=400)
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    return None if value is None else _digest(value, label)


def _timestamp(value: Any, label: str) -> str:
    text = _text(value, label, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be ISO-8601", status=400) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must include a timezone", status=400)
    return text


def _confidence(value: Any, label: str) -> float:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(float(value)) or not 0 <= float(value) <= 1
    ):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be between zero and one", status=400)
    return float(value)


def _number(value: Any, label: str, *, nullable: bool = False) -> float | int | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a finite number", status=400)
    return value


def _positive_integer(value: Any, label: str, *, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a positive integer", status=400)
    return value


def _id_list(value: Any, label: str, *, minimum: int = 0, maximum: int = MAX_REFS) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a bounded identifier array", status=400)
    result = [_identifier(item, f"{label}[]") for item in value]
    if result != sorted(set(result)):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be unique and canonically ordered", status=400)
    return result


def _semver(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be strict X.Y.Z", status=400)
    return value


def _expected_version(prior: str, change_class: str) -> str:
    major, minor, patch = (int(item) for item in prior.split("."))
    if change_class == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    if change_class == "major":
        return f"{major + 1}.0.0"
    raise WorldSystemsError("world_systems_version_invalid", "non-root revision cannot be initial", status=400)


def _seal(value: Mapping[str, Any], digest_field: str) -> dict[str, Any]:
    item = _copy(dict(value))
    item[digest_field] = _digest_document(item)
    return item


def seal_provider_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "batchId", "requestId", "requestDigest", "providerId",
            "providerVersion", "modelId", "modelVersion", "adapterId", "adapterVersion",
            "promptId", "promptVersion", "actorId", "createdAt",
        },
        "providerProvenance",
    )
    if item["schemaVersion"] != PROVIDER_PROVENANCE_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "provider provenance schema is unsupported", status=400)
    for field in ("batchId", "requestId", "actorId"):
        item[field] = _identifier(item[field], f"providerProvenance.{field}")
    item["requestDigest"] = _digest(item["requestDigest"], "providerProvenance.requestDigest")
    for field in (
        "providerId", "providerVersion", "modelId", "modelVersion", "adapterId",
        "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _text(item[field], f"providerProvenance.{field}", 200)
    item["createdAt"] = _timestamp(item["createdAt"], "providerProvenance.createdAt")
    return _seal(item, "provenanceDigest")


def validate_provider_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "batchId", "requestId", "requestDigest", "providerId",
            "providerVersion", "modelId", "modelVersion", "adapterId", "adapterVersion",
            "promptId", "promptVersion", "actorId", "createdAt", "provenanceDigest",
        },
        "providerProvenance",
    )
    supplied = _digest(item.pop("provenanceDigest"), "providerProvenance.provenanceDigest")
    rebuilt = seal_provider_provenance(item)
    if rebuilt["provenanceDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "provider provenance digest drifted")
    return rebuilt


def seal_evidence_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "evidenceId", "evidenceType", "evidenceRole",
        "projectId", "manuscriptVersionId", "manuscriptDigest", "hierarchyManifestId",
        "hierarchyProjectionDigest", "hierarchyUnitId", "unitDigest",
        "candidateId", "candidateRevisionId", "candidateDigest", "semanticKind",
        "evidenceStatus", "reviewStatus", "providerProvenance",
        "sourceRegistryId", "sourceRegistryVersion", "sourceRegistryDigest", "sourceId",
        "sourceDigest", "entryDigest", "locatorId", "locatorDigest", "citationUri",
        "truthStatus",
    }
    item = _closed(value, fields, "evidenceBinding")
    if item["schemaVersion"] != EVIDENCE_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "evidence schema is unsupported", status=400)
    item["evidenceId"] = _identifier(item["evidenceId"], "evidenceBinding.evidenceId")
    if item["evidenceType"] not in EVIDENCE_TYPES or item["evidenceRole"] not in EVIDENCE_ROLES:
        raise WorldSystemsError("world_systems_input_invalid", "evidence type or role is unsupported", status=400)
    id_fields = (
        "projectId", "manuscriptVersionId", "hierarchyManifestId", "hierarchyUnitId",
        "candidateId", "candidateRevisionId", "sourceRegistryId", "sourceId", "locatorId",
    )
    for field in id_fields:
        item[field] = _nullable_identifier(item[field], f"evidenceBinding.{field}")
    digest_fields = (
        "manuscriptDigest", "hierarchyProjectionDigest", "unitDigest", "candidateDigest",
        "sourceRegistryDigest", "sourceDigest", "entryDigest", "locatorDigest",
    )
    for field in digest_fields:
        item[field] = _nullable_digest(item[field], f"evidenceBinding.{field}")
    for field in ("sourceRegistryVersion", "semanticKind", "evidenceStatus", "reviewStatus", "citationUri"):
        item[field] = _nullable_text(item[field], f"evidenceBinding.{field}", 500)
    if item["providerProvenance"] is not None:
        item["providerProvenance"] = validate_provider_provenance(item["providerProvenance"])

    prose_fields = (
        "projectId", "manuscriptVersionId", "manuscriptDigest", "hierarchyManifestId",
        "hierarchyProjectionDigest", "hierarchyUnitId", "unitDigest",
    )
    semantic_fields = ("candidateId", "candidateRevisionId", "candidateDigest", "semanticKind", "evidenceStatus", "reviewStatus")
    research_fields = (
        "sourceRegistryId", "sourceRegistryVersion", "sourceRegistryDigest", "sourceId",
        "sourceDigest", "entryDigest", "locatorId", "locatorDigest", "citationUri",
    )
    if item["evidenceType"] == "prose-unit":
        if any(item[field] is None for field in prose_fields) or any(item[field] is not None for field in semantic_fields + research_fields) or item["providerProvenance"] is not None:
            raise WorldSystemsError("world_systems_evidence_invalid", "prose evidence must bind only one exact hierarchy unit", status=400)
        if item["truthStatus"] != "exact-source-prose":
            raise WorldSystemsError("world_systems_evidence_invalid", "prose evidence truth status drifted", status=400)
    elif item["evidenceType"] == "semantic-candidate":
        if any(item[field] is None for field in prose_fields + semantic_fields) or any(item[field] is not None for field in research_fields) or item["providerProvenance"] is None:
            raise WorldSystemsError("world_systems_evidence_invalid", "semantic evidence must bind one exact candidate and source unit", status=400)
        if item["truthStatus"] != "semantic-candidate-not-canon":
            raise WorldSystemsError("world_systems_evidence_invalid", "semantic evidence cannot claim canon", status=403)
    else:
        if any(item[field] is None for field in research_fields) or any(item[field] is not None for field in prose_fields + semantic_fields) or item["providerProvenance"] is not None:
            raise WorldSystemsError("world_systems_evidence_invalid", "research evidence must bind only one pinned registry section", status=400)
        if item["truthStatus"] != "exact-pinned-research-section":
            raise WorldSystemsError("world_systems_evidence_invalid", "research evidence truth status drifted", status=400)
    return _seal(item, "evidenceDigest")


def validate_evidence_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop("evidenceDigest", None), "evidenceBinding.evidenceDigest")
    rebuilt = seal_evidence_binding(item)
    if rebuilt["evidenceDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "evidence binding digest drifted")
    return rebuilt


def seal_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "providerId",
            "providerVersion", "modelId", "modelVersion", "adapterId", "adapterVersion",
            "promptId", "promptVersion", "methodId", "methodVersion", "createdAt",
            "truthBoundary", "canonClaimed", "avatarParticipationClaimed",
        },
        "provenance",
    )
    if item["schemaVersion"] != PROVENANCE_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "provenance schema is unsupported", status=400)
    item["actorId"] = _identifier(item["actorId"], "provenance.actorId")
    if item["actorKind"] not in ACTOR_KINDS:
        raise WorldSystemsError("world_systems_input_invalid", "provenance actor kind is unsupported", status=400)
    item["invocationId"] = _nullable_identifier(item["invocationId"], "provenance.invocationId")
    for field in (
        "providerId", "providerVersion", "modelId", "modelVersion", "adapterId",
        "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _nullable_text(item[field], f"provenance.{field}", 200)
    item["methodId"] = _identifier(item["methodId"], "provenance.methodId")
    item["methodVersion"] = _text(item["methodVersion"], "provenance.methodVersion", 100)
    item["createdAt"] = _timestamp(item["createdAt"], "provenance.createdAt")
    if (
        item["truthBoundary"] != "world-systems-analysis-candidate-not-canon"
        or item["canonClaimed"] is not False or item["avatarParticipationClaimed"] is not False
    ):
        raise WorldSystemsError("world_systems_authority_forbidden", "provenance cannot claim canon or Avatar participation", status=403)
    if item["actorKind"] == "provider-model" and any(
        item[field] is None for field in ("invocationId", "providerId", "providerVersion", "modelId", "modelVersion")
    ):
        raise WorldSystemsError("world_systems_provenance_incomplete", "provider provenance is incomplete", status=400)
    return _seal(item, "provenanceDigest")


def validate_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop("provenanceDigest", None), "provenance.provenanceDigest")
    rebuilt = seal_provenance(item)
    if rebuilt["provenanceDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "provenance digest drifted")
    return rebuilt


def seal_temporal_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "projectId", "manuscriptVersionId", "manuscriptDigest",
            "temporalModelId", "temporalRevisionId", "temporalModelVersion",
            "temporalRecordDigest", "temporalIndexDigest", "authorityDigest",
        },
        "temporalBinding",
    )
    if item["schemaVersion"] != TEMPORAL_BINDING_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "temporal binding schema is unsupported", status=400)
    for field in ("projectId", "manuscriptVersionId", "temporalModelId", "temporalRevisionId"):
        item[field] = _identifier(item[field], f"temporalBinding.{field}")
    item["manuscriptDigest"] = _digest(item["manuscriptDigest"], "temporalBinding.manuscriptDigest")
    item["temporalModelVersion"] = _semver(item["temporalModelVersion"], "temporalBinding.temporalModelVersion")
    for field in ("temporalRecordDigest", "temporalIndexDigest", "authorityDigest"):
        item[field] = _digest(item[field], f"temporalBinding.{field}")
    return _seal(item, "bindingDigest")


def validate_temporal_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop("bindingDigest", None), "temporalBinding.bindingDigest")
    rebuilt = seal_temporal_binding(item)
    if rebuilt["bindingDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "temporal binding digest drifted")
    return rebuilt


def seal_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "temporalRevisionId", "temporalRecordDigest", "eventId",
            "eventDigest", "storyOrdinal", "occurrenceId", "occurrenceDigest",
            "discourseOrdinal", "hierarchyUnitIds", "temporalSourceBindingIds",
        },
        "temporalPoint",
    )
    if item["schemaVersion"] != TEMPORAL_POINT_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "temporal point schema is unsupported", status=400)
    for field in ("temporalRevisionId", "eventId"):
        item[field] = _identifier(item[field], f"temporalPoint.{field}")
    for field in ("temporalRecordDigest", "eventDigest"):
        item[field] = _digest(item[field], f"temporalPoint.{field}")
    item["storyOrdinal"] = _positive_integer(item["storyOrdinal"], "temporalPoint.storyOrdinal", nullable=True)
    item["occurrenceId"] = _nullable_identifier(item["occurrenceId"], "temporalPoint.occurrenceId")
    item["occurrenceDigest"] = _nullable_digest(item["occurrenceDigest"], "temporalPoint.occurrenceDigest")
    item["discourseOrdinal"] = _positive_integer(item["discourseOrdinal"], "temporalPoint.discourseOrdinal", nullable=True)
    occurrence_tuple = (item["occurrenceId"], item["occurrenceDigest"], item["discourseOrdinal"])
    if not (all(value is None for value in occurrence_tuple) or all(value is not None for value in occurrence_tuple)):
        raise WorldSystemsError("world_systems_temporal_invalid", "occurrence identity, digest, and ordinal must appear together", status=400)
    item["hierarchyUnitIds"] = _id_list(item["hierarchyUnitIds"], "temporalPoint.hierarchyUnitIds", minimum=0)
    item["temporalSourceBindingIds"] = _id_list(
        item["temporalSourceBindingIds"], "temporalPoint.temporalSourceBindingIds", minimum=1
    )
    return _seal(item, "pointDigest")


def validate_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop("pointDigest", None), "temporalPoint.pointDigest")
    rebuilt = seal_temporal_point(item)
    if rebuilt["pointDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "temporal point digest drifted")
    return rebuilt


def seal_relevance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "classification", "structuralRole", "rationale", "evidenceBindingIds"},
        "relevance",
    )
    if item["schemaVersion"] != RELEVANCE_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "relevance schema is unsupported", status=400)
    if item["classification"] not in RELEVANCE_CLASSES or item["structuralRole"] not in STRUCTURAL_ROLES:
        raise WorldSystemsError("world_systems_input_invalid", "relevance classification or role is unsupported", status=400)
    if item["classification"] == "structural" and item["structuralRole"] in ("texture", "symbol", "unknown"):
        raise WorldSystemsError("world_systems_relevance_invalid", "structural relevance needs an explicit systems role", status=400)
    if item["classification"] == "decorative" and item["structuralRole"] not in ("setting", "texture", "symbol"):
        raise WorldSystemsError("world_systems_relevance_invalid", "decorative relevance must identify setting, texture, or symbol", status=400)
    item["rationale"] = _text(item["rationale"], "relevance.rationale", 1_000)
    item["evidenceBindingIds"] = _id_list(item["evidenceBindingIds"], "relevance.evidenceBindingIds", minimum=1)
    return _seal(item, "relevanceDigest")


def validate_relevance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop("relevanceDigest", None), "relevance.relevanceDigest")
    rebuilt = seal_relevance(item)
    if rebuilt["relevanceDigest"] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", "relevance digest drifted")
    return rebuilt


def _seal_evidenced_item(
    item: dict[str, Any],
    *,
    label: str,
    id_field: str,
    key_field: str | None,
    digest_field: str,
) -> dict[str, Any]:
    item[id_field] = _identifier(item[id_field], f"{label}.{id_field}")
    if key_field:
        item[key_field] = _stable_key(item[key_field], f"{label}.{key_field}")
    if item["truthStatus"] not in TRUTH_STATUSES or item["evidenceStatus"] not in EVIDENCE_STATUSES:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} truth or evidence status is unsupported", status=400)
    item["confidence"] = _confidence(item["confidence"], f"{label}.confidence")
    item["evidenceBindingIds"] = _id_list(item["evidenceBindingIds"], f"{label}.evidenceBindingIds", minimum=1)
    item["relevance"] = validate_relevance(item["relevance"])
    item["provenance"] = validate_provenance(item["provenance"])
    if not set(item["relevance"]["evidenceBindingIds"]).issubset(item["evidenceBindingIds"]):
        raise WorldSystemsError("world_systems_evidence_invalid", f"{label} relevance evidence must belong to the item evidence set", status=400)
    return _seal(item, digest_field)


def _validate_sealed(value: Mapping[str, Any], digest_field: str, sealer: Any, label: str) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop(digest_field, None), f"{label}.{digest_field}")
    rebuilt = sealer(item)
    if rebuilt[digest_field] != supplied:
        raise WorldSystemsError("world_systems_digest_drift", f"{label} digest drifted")
    return rebuilt


def seal_world_object(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "objectId", "stableKey", "objectKind", "name", "description",
            "truthStatus", "evidenceStatus", "confidence", "evidenceBindingIds", "relevance", "provenance",
        },
        "worldObject",
    )
    if item["schemaVersion"] != OBJECT_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "world-object schema is unsupported", status=400)
    if item["objectKind"] not in OBJECT_KINDS:
        raise WorldSystemsError("world_systems_input_invalid", "world-object kind is unsupported", status=400)
    item["name"] = _text(item["name"], "worldObject.name", 300)
    item["description"] = _text(item["description"], "worldObject.description", 2_000)
    return _seal_evidenced_item(item, label="worldObject", id_field="objectId", key_field="stableKey", digest_field="objectDigest")


def validate_world_object(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "objectDigest", seal_world_object, "worldObject")


def seal_assumption(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "assumptionId", "stableKey", "statement", "assumptionStatus",
            "confidence", "evidenceBindingIds", "provenance",
        },
        "assumption",
    )
    if item["schemaVersion"] != ASSUMPTION_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "assumption schema is unsupported", status=400)
    item["assumptionId"] = _identifier(item["assumptionId"], "assumption.assumptionId")
    item["stableKey"] = _stable_key(item["stableKey"], "assumption.stableKey")
    item["statement"] = _text(item["statement"], "assumption.statement", 2_000)
    if item["assumptionStatus"] not in ASSUMPTION_STATUSES:
        raise WorldSystemsError("world_systems_input_invalid", "assumption status is unsupported", status=400)
    item["confidence"] = _confidence(item["confidence"], "assumption.confidence")
    item["evidenceBindingIds"] = _id_list(item["evidenceBindingIds"], "assumption.evidenceBindingIds", minimum=1)
    item["provenance"] = validate_provenance(item["provenance"])
    return _seal(item, "assumptionDigest")


def validate_assumption(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "assumptionDigest", seal_assumption, "assumption")


def seal_world_claim(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "claimId", "stableKey", "subjectObjectId", "claimType", "predicate",
            "proposition", "effectiveAt", "truthStatus", "evidenceStatus", "confidence",
            "evidenceBindingIds", "relevance", "provenance",
        },
        "worldClaim",
    )
    if item["schemaVersion"] != CLAIM_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "world-claim schema is unsupported", status=400)
    item["subjectObjectId"] = _identifier(item["subjectObjectId"], "worldClaim.subjectObjectId")
    if item["claimType"] not in CLAIM_TYPES:
        raise WorldSystemsError("world_systems_input_invalid", "world-claim type is unsupported", status=400)
    item["predicate"] = _stable_key(item["predicate"], "worldClaim.predicate")
    item["proposition"] = _text(item["proposition"], "worldClaim.proposition", 2_000)
    if item["effectiveAt"] is not None:
        item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    return _seal_evidenced_item(item, label="worldClaim", id_field="claimId", key_field="stableKey", digest_field="claimDigest")


def validate_world_claim(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "claimDigest", seal_world_claim, "worldClaim")


def seal_system_edge(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "edgeId", "stableKey", "fromObjectId", "toObjectId", "edgeType",
            "polarity", "assumptionIds", "effectiveAt", "truthStatus", "evidenceStatus", "confidence",
            "evidenceBindingIds", "relevance", "provenance",
        },
        "systemEdge",
    )
    if item["schemaVersion"] != EDGE_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "system-edge schema is unsupported", status=400)
    for field in ("fromObjectId", "toObjectId"):
        item[field] = _identifier(item[field], f"systemEdge.{field}")
    if item["fromObjectId"] == item["toObjectId"]:
        raise WorldSystemsError("world_systems_reference_invalid", "system edge endpoints must differ", status=400)
    if item["edgeType"] not in EDGE_TYPES or item["polarity"] not in POLARITIES:
        raise WorldSystemsError("world_systems_input_invalid", "system-edge type or polarity is unsupported", status=400)
    item["assumptionIds"] = _id_list(item["assumptionIds"], "systemEdge.assumptionIds", minimum=1)
    if item["effectiveAt"] is not None:
        item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    return _seal_evidenced_item(item, label="systemEdge", id_field="edgeId", key_field="stableKey", digest_field="edgeDigest")


def validate_system_edge(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "edgeDigest", seal_system_edge, "systemEdge")


def seal_measure(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "kind", "minimum", "maximum", "unit", "qualitativeLabel", "evidenceBindingIds"},
        "measure",
    )
    if item["schemaVersion"] != MEASURE_SCHEMA_VERSION or item["kind"] not in MEASURE_KINDS:
        raise WorldSystemsError("world_systems_input_invalid", "measure schema or kind is unsupported", status=400)
    item["minimum"] = _number(item["minimum"], "measure.minimum", nullable=True)
    item["maximum"] = _number(item["maximum"], "measure.maximum", nullable=True)
    item["unit"] = _nullable_text(item["unit"], "measure.unit", 100)
    item["qualitativeLabel"] = _nullable_text(item["qualitativeLabel"], "measure.qualitativeLabel", 200)
    item["evidenceBindingIds"] = _id_list(item["evidenceBindingIds"], "measure.evidenceBindingIds", minimum=1)
    if item["kind"] == "unknown":
        if any(item[field] is not None for field in ("minimum", "maximum", "unit", "qualitativeLabel")):
            raise WorldSystemsError("world_systems_measure_invalid", "unknown measure cannot claim a value", status=400)
    elif item["kind"] == "qualitative":
        if item["qualitativeLabel"] is None or any(item[field] is not None for field in ("minimum", "maximum", "unit")):
            raise WorldSystemsError("world_systems_measure_invalid", "qualitative measure requires only a label", status=400)
    else:
        if item["minimum"] is None or item["maximum"] is None or item["unit"] is None or item["qualitativeLabel"] is not None:
            raise WorldSystemsError("world_systems_measure_invalid", "numeric measure requires bounds and unit", status=400)
        if item["minimum"] > item["maximum"] or (item["kind"] == "exact" and item["minimum"] != item["maximum"]):
            raise WorldSystemsError("world_systems_measure_invalid", "measure bounds are invalid", status=400)
    return _seal(item, "measureDigest")


def validate_measure(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "measureDigest", seal_measure, "measure")


def seal_stock(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "stockId", "stableKey", "resourceObjectId", "holderObjectId", "level",
            "effectiveAt", "assumptionIds", "truthStatus", "evidenceStatus", "confidence",
            "evidenceBindingIds", "relevance", "provenance",
        },
        "stock",
    )
    if item["schemaVersion"] != STOCK_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "stock schema is unsupported", status=400)
    item["resourceObjectId"] = _identifier(item["resourceObjectId"], "stock.resourceObjectId")
    item["holderObjectId"] = _nullable_identifier(item["holderObjectId"], "stock.holderObjectId")
    item["level"] = validate_measure(item["level"])
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    item["assumptionIds"] = _id_list(item["assumptionIds"], "stock.assumptionIds", minimum=1)
    item = _seal_evidenced_item(item, label="stock", id_field="stockId", key_field="stableKey", digest_field="stockDigest")
    if not set(item["level"]["evidenceBindingIds"]).issubset(item["evidenceBindingIds"]):
        raise WorldSystemsError("world_systems_evidence_invalid", "stock level evidence must belong to stock evidence", status=400)
    return item


def validate_stock(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "stockDigest", seal_stock, "stock")


def seal_flow(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "flowId", "stableKey", "sourceStockId", "targetStockId",
            "resourceObjectId", "flowType", "rate", "polarity", "delayId", "effectiveAt",
            "assumptionIds", "truthStatus", "evidenceStatus", "confidence", "evidenceBindingIds",
            "relevance", "provenance",
        },
        "flow",
    )
    if item["schemaVersion"] != FLOW_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "flow schema is unsupported", status=400)
    item["sourceStockId"] = _nullable_identifier(item["sourceStockId"], "flow.sourceStockId")
    item["targetStockId"] = _nullable_identifier(item["targetStockId"], "flow.targetStockId")
    if item["sourceStockId"] is None and item["targetStockId"] is None:
        raise WorldSystemsError("world_systems_reference_invalid", "flow needs a source or target stock", status=400)
    if item["sourceStockId"] is not None and item["sourceStockId"] == item["targetStockId"]:
        raise WorldSystemsError("world_systems_reference_invalid", "flow source and target must differ", status=400)
    item["resourceObjectId"] = _identifier(item["resourceObjectId"], "flow.resourceObjectId")
    if item["flowType"] not in FLOW_TYPES or item["polarity"] not in POLARITIES:
        raise WorldSystemsError("world_systems_input_invalid", "flow type or polarity is unsupported", status=400)
    item["rate"] = validate_measure(item["rate"])
    item["delayId"] = _nullable_identifier(item["delayId"], "flow.delayId")
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    item["assumptionIds"] = _id_list(item["assumptionIds"], "flow.assumptionIds", minimum=1)
    item = _seal_evidenced_item(item, label="flow", id_field="flowId", key_field="stableKey", digest_field="flowDigest")
    if not set(item["rate"]["evidenceBindingIds"]).issubset(item["evidenceBindingIds"]):
        raise WorldSystemsError("world_systems_evidence_invalid", "flow rate evidence must belong to flow evidence", status=400)
    return item


def validate_flow(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "flowDigest", seal_flow, "flow")


def seal_delay(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "delayId", "stableKey", "causeRefType", "causeRefId",
            "effectRefType", "effectRefId", "duration", "startsAt", "endsAt", "assumptionIds",
            "truthStatus", "evidenceStatus", "confidence", "evidenceBindingIds", "relevance", "provenance",
        },
        "delay",
    )
    if item["schemaVersion"] != DELAY_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "delay schema is unsupported", status=400)
    if item["causeRefType"] not in REF_TYPES or item["effectRefType"] not in REF_TYPES:
        raise WorldSystemsError("world_systems_input_invalid", "delay reference type is unsupported", status=400)
    item["causeRefId"] = _identifier(item["causeRefId"], "delay.causeRefId")
    item["effectRefId"] = _identifier(item["effectRefId"], "delay.effectRefId")
    item["duration"] = validate_measure(item["duration"])
    item["startsAt"] = validate_temporal_point(item["startsAt"])
    item["endsAt"] = validate_temporal_point(item["endsAt"])
    item["assumptionIds"] = _id_list(item["assumptionIds"], "delay.assumptionIds", minimum=1)
    item = _seal_evidenced_item(item, label="delay", id_field="delayId", key_field="stableKey", digest_field="delayDigest")
    if not set(item["duration"]["evidenceBindingIds"]).issubset(item["evidenceBindingIds"]):
        raise WorldSystemsError("world_systems_evidence_invalid", "delay duration evidence must belong to delay evidence", status=400)
    return item


def validate_delay(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "delayDigest", seal_delay, "delay")


def seal_feedback_loop(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "loopId", "stableKey", "loopType", "memberEdgeIds",
            "memberFlowIds", "netPolarity", "delayIds", "assumptionIds", "truthStatus",
            "evidenceStatus", "confidence", "evidenceBindingIds", "relevance", "provenance",
        },
        "feedbackLoop",
    )
    if item["schemaVersion"] != LOOP_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "feedback-loop schema is unsupported", status=400)
    if item["loopType"] not in LOOP_TYPES or item["netPolarity"] not in ("positive", "negative", "mixed", "unknown"):
        raise WorldSystemsError("world_systems_input_invalid", "feedback-loop type or polarity is unsupported", status=400)
    item["memberEdgeIds"] = _id_list(item["memberEdgeIds"], "feedbackLoop.memberEdgeIds")
    item["memberFlowIds"] = _id_list(item["memberFlowIds"], "feedbackLoop.memberFlowIds")
    if not item["memberEdgeIds"] and not item["memberFlowIds"]:
        raise WorldSystemsError("world_systems_reference_invalid", "feedback loop must contain edges or flows", status=400)
    item["delayIds"] = _id_list(item["delayIds"], "feedbackLoop.delayIds")
    item["assumptionIds"] = _id_list(item["assumptionIds"], "feedbackLoop.assumptionIds", minimum=1)
    return _seal_evidenced_item(item, label="feedbackLoop", id_field="loopId", key_field="stableKey", digest_field="loopDigest")


def validate_feedback_loop(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "loopDigest", seal_feedback_loop, "feedbackLoop")


def seal_mental_model(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "mentalModelId", "stableKey", "holderKind", "holderRef",
            "statement", "representedObjectIds", "representedClaimIds", "assumptionIds",
            "effectiveAt", "mentalModelStatus", "truthStatus", "evidenceStatus", "confidence",
            "evidenceBindingIds", "relevance", "provenance",
        },
        "mentalModel",
    )
    if item["schemaVersion"] != MENTAL_MODEL_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "mental-model schema is unsupported", status=400)
    if item["holderKind"] not in HOLDER_KINDS or item["mentalModelStatus"] not in MENTAL_MODEL_STATUSES:
        raise WorldSystemsError("world_systems_input_invalid", "mental-model holder or status is unsupported", status=400)
    item["holderRef"] = _nullable_identifier(item["holderRef"], "mentalModel.holderRef")
    if (item["holderKind"] == "unspecified") != (item["holderRef"] is None):
        raise WorldSystemsError("world_systems_reference_invalid", "only an unspecified holder may omit holderRef", status=400)
    item["statement"] = _text(item["statement"], "mentalModel.statement", 2_000)
    item["representedObjectIds"] = _id_list(item["representedObjectIds"], "mentalModel.representedObjectIds")
    item["representedClaimIds"] = _id_list(item["representedClaimIds"], "mentalModel.representedClaimIds")
    if not item["representedObjectIds"] and not item["representedClaimIds"]:
        raise WorldSystemsError("world_systems_reference_invalid", "mental model must represent an object or claim", status=400)
    item["assumptionIds"] = _id_list(item["assumptionIds"], "mentalModel.assumptionIds", minimum=1)
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    return _seal_evidenced_item(
        item, label="mentalModel", id_field="mentalModelId", key_field="stableKey", digest_field="mentalModelDigest"
    )


def validate_mental_model(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(value, "mentalModelDigest", seal_mental_model, "mentalModel")


def _ordered_collection(
    value: Any,
    *,
    label: str,
    validator: Any,
    id_field: str,
    minimum: int = 0,
    maximum: int = MAX_ITEMS,
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must be a bounded array", status=400)
    result = [validator(item) for item in value]
    ids = [item[id_field] for item in result]
    if ids != sorted(set(ids)):
        raise WorldSystemsError("world_systems_input_invalid", f"{label} must have unique IDs in canonical order", status=400)
    return result


def _evidence_contract(item: Mapping[str, Any], evidence: Mapping[str, Mapping[str, Any]], label: str) -> None:
    bindings = [evidence[item_id] for item_id in item["evidenceBindingIds"]]
    types = {binding["evidenceType"] for binding in bindings if binding["evidenceRole"] == "supports"}
    roles = {binding["evidenceRole"] for binding in bindings}
    status = item.get("truthStatus") or item.get("assumptionStatus")
    required_type = {
        "source-supported-not-canon": "prose-unit",
        "research-supported-not-canon": "research-section",
        "candidate-supported-not-canon": "semantic-candidate",
        "candidate-hypothesis-not-canon": "semantic-candidate",
    }.get(status)
    if required_type and required_type not in types:
        raise WorldSystemsError(
            "world_systems_evidence_invalid",
            f"{label} status requires supporting {required_type} evidence",
            status=400,
        )
    if status == "human-hypothesis-not-canon" and item["provenance"]["actorKind"] != "human":
        raise WorldSystemsError("world_systems_authority_forbidden", f"{label} human hypothesis requires human provenance", status=403)
    evidence_status = item.get("evidenceStatus")
    if evidence_status == "supported" and "supports" not in roles:
        raise WorldSystemsError("world_systems_evidence_invalid", f"{label} supported status requires support evidence", status=400)
    if evidence_status == "contradicting" and "contradicts" not in roles:
        raise WorldSystemsError("world_systems_evidence_invalid", f"{label} contradicting status requires contradiction evidence", status=400)
    if evidence_status == "mixed" and not {"supports", "contradicts"}.issubset(roles):
        raise WorldSystemsError("world_systems_evidence_invalid", f"{label} mixed status requires both evidence roles", status=400)


def _point_key(point: Mapping[str, Any] | None) -> str:
    return "atemporal" if point is None else point["pointDigest"]


def _validate_cross_references(request: Mapping[str, Any]) -> None:
    evidence = {item["evidenceId"]: item for item in request["evidenceBindings"]}
    objects = {item["objectId"]: item for item in request["worldObjects"]}
    assumptions = {item["assumptionId"]: item for item in request["assumptions"]}
    claims = {item["claimId"]: item for item in request["worldClaims"]}
    edges = {item["edgeId"]: item for item in request["systemEdges"]}
    stocks = {item["stockId"]: item for item in request["stocks"]}
    flows = {item["flowId"]: item for item in request["flows"]}
    delays = {item["delayId"]: item for item in request["delays"]}

    def require_ids(ids: Sequence[str], known: Mapping[str, Any], label: str) -> None:
        unknown = sorted(set(ids) - set(known))
        if unknown:
            raise WorldSystemsError(
                "world_systems_reference_invalid", f"{label} references unknown IDs", status=400,
                details={"unknownIds": unknown},
            )

    for item in request["evidenceBindings"]:
        if item["evidenceType"] != "research-section" and (
            item["projectId"] != request["projectId"]
            or item["manuscriptVersionId"] != request["manuscriptVersionId"]
            or item["manuscriptDigest"] != request["manuscriptDigest"]
        ):
            raise WorldSystemsError("world_systems_cross_project_reference", "story evidence must match request source", status=400)

    all_evidenced = [
        *request["worldObjects"], *request["worldClaims"], *request["systemEdges"],
        *request["stocks"], *request["flows"], *request["delays"],
        *request["feedbackLoops"], *request["mentalModels"],
    ]
    for item in all_evidenced:
        require_ids(item["evidenceBindingIds"], evidence, "world item evidence")
        _evidence_contract(item, evidence, next(key for key in item if key.endswith("Id")))
    for item in request["assumptions"]:
        require_ids(item["evidenceBindingIds"], evidence, "assumption evidence")
        _evidence_contract(item, evidence, "assumption")

    for claim in request["worldClaims"]:
        require_ids([claim["subjectObjectId"]], objects, "world claim subject")
    for edge in request["systemEdges"]:
        require_ids([edge["fromObjectId"], edge["toObjectId"]], objects, "system edge endpoints")
        require_ids(edge["assumptionIds"], assumptions, "system edge assumptions")
    for stock in request["stocks"]:
        require_ids([stock["resourceObjectId"]], objects, "stock resource")
        if objects[stock["resourceObjectId"]]["objectKind"] != "resource":
            raise WorldSystemsError("world_systems_reference_invalid", "stock resource must be a resource world object", status=400)
        if stock["holderObjectId"] is not None:
            require_ids([stock["holderObjectId"]], objects, "stock holder")
        require_ids(stock["assumptionIds"], assumptions, "stock assumptions")
    for flow in request["flows"]:
        require_ids([item for item in (flow["sourceStockId"], flow["targetStockId"]) if item], stocks, "flow stock")
        require_ids([flow["resourceObjectId"]], objects, "flow resource")
        if objects[flow["resourceObjectId"]]["objectKind"] != "resource":
            raise WorldSystemsError("world_systems_reference_invalid", "flow resource must be a resource world object", status=400)
        for stock_id in (flow["sourceStockId"], flow["targetStockId"]):
            if stock_id and stocks[stock_id]["resourceObjectId"] != flow["resourceObjectId"]:
                raise WorldSystemsError("world_systems_reference_invalid", "flow and endpoint stocks must share a resource", status=400)
        if flow["delayId"] is not None:
            require_ids([flow["delayId"]], delays, "flow delay")
        require_ids(flow["assumptionIds"], assumptions, "flow assumptions")
    reference_maps = {
        "world-object": objects, "world-claim": claims, "system-edge": edges,
        "stock": stocks, "flow": flows,
    }
    for delay in request["delays"]:
        require_ids([delay["causeRefId"]], reference_maps[delay["causeRefType"]], "delay cause")
        require_ids([delay["effectRefId"]], reference_maps[delay["effectRefType"]], "delay effect")
        require_ids(delay["assumptionIds"], assumptions, "delay assumptions")
    for loop in request["feedbackLoops"]:
        require_ids(loop["memberEdgeIds"], edges, "feedback-loop edges")
        require_ids(loop["memberFlowIds"], flows, "feedback-loop flows")
        require_ids(loop["delayIds"], delays, "feedback-loop delays")
        require_ids(loop["assumptionIds"], assumptions, "feedback-loop assumptions")
    for model in request["mentalModels"]:
        require_ids(model["representedObjectIds"], objects, "mental-model objects")
        require_ids(model["representedClaimIds"], claims, "mental-model claims")
        require_ids(model["assumptionIds"], assumptions, "mental-model assumptions")
        if model["holderKind"] in ("faction", "institution"):
            require_ids([model["holderRef"]], objects, "mental-model holder")
            if objects[model["holderRef"]]["objectKind"] != model["holderKind"]:
                raise WorldSystemsError("world_systems_reference_invalid", "mental-model holder kind mismatches world object", status=400)

    temporal_revision = request["temporalBinding"]["temporalRevisionId"]
    temporal_digest = request["temporalBinding"]["temporalRecordDigest"]
    points: list[Mapping[str, Any]] = []
    for item in [*request["worldClaims"], *request["systemEdges"]]:
        if item["effectiveAt"] is not None:
            points.append(item["effectiveAt"])
    for item in [*request["stocks"], *request["flows"], *request["mentalModels"]]:
        points.append(item["effectiveAt"])
    for item in request["delays"]:
        points.extend((item["startsAt"], item["endsAt"]))
    if any(
        point["temporalRevisionId"] != temporal_revision or point["temporalRecordDigest"] != temporal_digest
        for point in points
    ):
        raise WorldSystemsError("world_systems_temporal_invalid", "all temporal points must bind the exact temporal revision", status=400)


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
    accepted_head_version_id: str,
    accepted_head_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    temporal_binding: Mapping[str, Any],
    evidence_bindings: Sequence[Mapping[str, Any]],
    world_objects: Sequence[Mapping[str, Any]],
    assumptions: Sequence[Mapping[str, Any]],
    world_claims: Sequence[Mapping[str, Any]],
    system_edges: Sequence[Mapping[str, Any]],
    stocks: Sequence[Mapping[str, Any]],
    flows: Sequence[Mapping[str, Any]],
    delays: Sequence[Mapping[str, Any]],
    feedback_loops: Sequence[Mapping[str, Any]],
    mental_models: Sequence[Mapping[str, Any]],
    compiler_provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
    authority: Mapping[str, Any] = AUTHORITY,
) -> dict[str, Any]:
    collections = (
        ("evidenceBindings", evidence_bindings, validate_evidence_binding, "evidenceId"),
        ("worldObjects", world_objects, validate_world_object, "objectId"),
        ("assumptions", assumptions, validate_assumption, "assumptionId"),
        ("worldClaims", world_claims, validate_world_claim, "claimId"),
        ("systemEdges", system_edges, validate_system_edge, "edgeId"),
        ("stocks", stocks, validate_stock, "stockId"),
        ("flows", flows, validate_flow, "flowId"),
        ("delays", delays, validate_delay, "delayId"),
        ("feedbackLoops", feedback_loops, validate_feedback_loop, "loopId"),
        ("mentalModels", mental_models, validate_mental_model, "mentalModelId"),
    )
    request: dict[str, Any] = {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "modelId": model_id,
        "revisionId": revision_id,
        "modelVersion": model_version,
        "changeClass": change_class,
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "acceptedHead": {"manuscriptVersionId": accepted_head_version_id, "manuscriptDigest": accepted_head_digest},
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "temporalBinding": validate_temporal_binding(temporal_binding),
        "compilerProvenance": validate_provenance(compiler_provenance),
        "authority": _copy(dict(authority)),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    for field, values, validator, id_field in collections:
        request[field] = sorted((validator(item) for item in values), key=lambda item: item[id_field])
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_append_request(request)


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "requestId", "idempotencyKey", "modelId", "revisionId", "modelVersion",
        "changeClass", "projectId", "manuscriptVersionId", "manuscriptDigest", "acceptedHead",
        "expectedParentRevisionId", "expectedParentRecordDigest", "temporalBinding", "evidenceBindings",
        "worldObjects", "assumptions", "worldClaims", "systemEdges", "stocks", "flows", "delays",
        "feedbackLoops", "mentalModels", "compilerProvenance", "authority", "actorId", "createdAt", "requestDigest",
    }
    request = _closed(value, fields, "appendRequest")
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "append request schema is unsupported", status=400)
    for field in ("requestId", "idempotencyKey", "modelId", "revisionId", "projectId", "manuscriptVersionId", "actorId"):
        request[field] = _identifier(request[field], f"appendRequest.{field}")
    request["modelVersion"] = _semver(request["modelVersion"], "appendRequest.modelVersion")
    if request["changeClass"] not in CHANGE_CLASSES:
        raise WorldSystemsError("world_systems_input_invalid", "change class is unsupported", status=400)
    request["manuscriptDigest"] = _digest(request["manuscriptDigest"], "appendRequest.manuscriptDigest")
    head = _closed(request["acceptedHead"], {"manuscriptVersionId", "manuscriptDigest"}, "appendRequest.acceptedHead")
    head["manuscriptVersionId"] = _identifier(head["manuscriptVersionId"], "appendRequest.acceptedHead.manuscriptVersionId")
    head["manuscriptDigest"] = _digest(head["manuscriptDigest"], "appendRequest.acceptedHead.manuscriptDigest")
    request["acceptedHead"] = head
    request["expectedParentRevisionId"] = _nullable_identifier(request["expectedParentRevisionId"], "appendRequest.expectedParentRevisionId")
    request["expectedParentRecordDigest"] = _nullable_digest(request["expectedParentRecordDigest"], "appendRequest.expectedParentRecordDigest")
    if (request["expectedParentRevisionId"] is None) != (request["expectedParentRecordDigest"] is None):
        raise WorldSystemsError("world_systems_input_invalid", "parent ID and digest must appear together", status=400)
    if request["changeClass"] == "initial":
        if request["modelVersion"] != "1.0.0" or request["expectedParentRevisionId"] is not None:
            raise WorldSystemsError("world_systems_version_invalid", "root must be initial 1.0.0 with no parent", status=400)
    elif request["expectedParentRevisionId"] is None:
        raise WorldSystemsError("world_systems_version_invalid", "non-root revision needs an exact parent", status=400)
    request["temporalBinding"] = validate_temporal_binding(request["temporalBinding"])
    if (
        request["temporalBinding"]["projectId"] != request["projectId"]
        or request["temporalBinding"]["manuscriptVersionId"] != request["manuscriptVersionId"]
        or request["temporalBinding"]["manuscriptDigest"] != request["manuscriptDigest"]
    ):
        raise WorldSystemsError("world_systems_cross_project_reference", "temporal binding must match request source", status=400)
    specs = (
        ("evidenceBindings", validate_evidence_binding, "evidenceId", 1, MAX_EVIDENCE),
        ("worldObjects", validate_world_object, "objectId", 1, MAX_ITEMS),
        ("assumptions", validate_assumption, "assumptionId", 1, MAX_ITEMS),
        ("worldClaims", validate_world_claim, "claimId", 0, MAX_ITEMS),
        ("systemEdges", validate_system_edge, "edgeId", 0, MAX_ITEMS),
        ("stocks", validate_stock, "stockId", 0, MAX_ITEMS),
        ("flows", validate_flow, "flowId", 0, MAX_ITEMS),
        ("delays", validate_delay, "delayId", 0, MAX_ITEMS),
        ("feedbackLoops", validate_feedback_loop, "loopId", 0, MAX_ITEMS),
        ("mentalModels", validate_mental_model, "mentalModelId", 0, MAX_ITEMS),
    )
    for field, validator, id_field, minimum, maximum in specs:
        request[field] = _ordered_collection(
            request[field], label=f"appendRequest.{field}", validator=validator,
            id_field=id_field, minimum=minimum, maximum=maximum,
        )
    request["compilerProvenance"] = validate_provenance(request["compilerProvenance"])
    if request["compilerProvenance"]["actorId"] != request["actorId"]:
        raise WorldSystemsError("world_systems_provenance_mismatch", "compiler actor must match request actor", status=400)
    request["authority"] = _closed(request["authority"], set(AUTHORITY), "appendRequest.authority")
    if request["authority"] != AUTHORITY:
        raise WorldSystemsError("world_systems_authority_forbidden", "world analysis cannot mutate canon, source, or evidence", status=403)
    request["createdAt"] = _timestamp(request["createdAt"], "appendRequest.createdAt")
    _validate_cross_references(request)
    supplied = _digest(request["requestDigest"], "appendRequest.requestDigest")
    if supplied != _sealed_digest(request, "requestDigest"):
        raise WorldSystemsError("world_systems_digest_drift", "append request digest drifted")
    return request


def _ticket(
    request: Mapping[str, Any],
    conflict_type: str,
    severity: str,
    *,
    object_ids: Sequence[str] = (),
    claim_ids: Sequence[str] = (),
    edge_ids: Sequence[str] = (),
    stock_ids: Sequence[str] = (),
    flow_ids: Sequence[str] = (),
    delay_ids: Sequence[str] = (),
    loop_ids: Sequence[str] = (),
    evidence_ids: Sequence[str] = (),
    observation_codes: Sequence[str] = (),
) -> dict[str, Any]:
    facts = {
        "objectIds": sorted(set(object_ids)),
        "claimIds": sorted(set(claim_ids)),
        "edgeIds": sorted(set(edge_ids)),
        "stockIds": sorted(set(stock_ids)),
        "flowIds": sorted(set(flow_ids)),
        "delayIds": sorted(set(delay_ids)),
        "loopIds": sorted(set(loop_ids)),
        "evidenceBindingIds": sorted(set(evidence_ids)),
        "observationCodes": sorted(set(observation_codes)),
    }
    identity = {
        "modelId": request["modelId"], "revisionId": request["revisionId"],
        "conflictType": conflict_type, "facts": facts,
    }
    record = {
        "schemaVersion": TICKET_SCHEMA_VERSION,
        "ticketId": f"world-ticket-{_digest_document(identity)[:24]}",
        "modelId": request["modelId"],
        "modelRevisionId": request["revisionId"],
        "projectId": request["projectId"],
        "manuscriptVersionId": request["manuscriptVersionId"],
        "conflictType": conflict_type,
        "severity": severity,
        "summaryCode": conflict_type,
        "facts": facts,
        "statusAtCreation": "open",
        "reviewRequired": True,
        "reviewRoute": "human:creative-director",
        "autoResolutionAllowed": False,
        "authority": _copy(REVIEW_AUTHORITY),
        "ticketDigest": "",
    }
    record["ticketDigest"] = _sealed_digest(record, "ticketDigest")
    return validate_conflict_ticket(record)


def validate_conflict_ticket(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "ticketId", "modelId", "modelRevisionId", "projectId",
            "manuscriptVersionId", "conflictType", "severity", "summaryCode", "facts",
            "statusAtCreation", "reviewRequired", "reviewRoute", "autoResolutionAllowed",
            "authority", "ticketDigest",
        },
        "conflictTicket",
    )
    if item["schemaVersion"] != TICKET_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_store_tampered", "ticket schema is unsupported")
    for field in ("ticketId", "modelId", "modelRevisionId", "projectId", "manuscriptVersionId"):
        item[field] = _identifier(item[field], f"conflictTicket.{field}")
    if item["conflictType"] not in CONFLICT_TYPES or item["summaryCode"] != item["conflictType"]:
        raise WorldSystemsError("world_systems_store_tampered", "ticket conflict type is invalid")
    if item["severity"] not in ("warning", "error"):
        raise WorldSystemsError("world_systems_store_tampered", "ticket severity is invalid")
    facts = _closed(
        item["facts"],
        {
            "objectIds", "claimIds", "edgeIds", "stockIds", "flowIds", "delayIds",
            "loopIds", "evidenceBindingIds", "observationCodes",
        },
        "conflictTicket.facts",
    )
    for field in (
        "objectIds", "claimIds", "edgeIds", "stockIds", "flowIds", "delayIds",
        "loopIds", "evidenceBindingIds", "observationCodes",
    ):
        facts[field] = _id_list(facts[field], f"conflictTicket.facts.{field}", minimum=0)
    if not facts["observationCodes"]:
        raise WorldSystemsError("world_systems_store_tampered", "ticket must carry a deterministic observation code")
    item["facts"] = facts
    if (
        item["statusAtCreation"] != "open" or item["reviewRequired"] is not True
        or item["reviewRoute"] != "human:creative-director" or item["autoResolutionAllowed"] is not False
        or item["authority"] != REVIEW_AUTHORITY
    ):
        raise WorldSystemsError("world_systems_store_tampered", "ticket review boundary drifted")
    supplied = _digest(item["ticketDigest"], "conflictTicket.ticketDigest")
    if supplied != _sealed_digest(item, "ticketDigest"):
        raise WorldSystemsError("world_systems_digest_drift", "ticket digest drifted")
    return item


def compute_conflicts(request: Mapping[str, Any]) -> list[dict[str, Any]]:
    tickets: list[dict[str, Any]] = []
    evidence = {item["evidenceId"]: item for item in request["evidenceBindings"]}

    claim_groups: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for claim in request["worldClaims"]:
        claim_groups[(claim["subjectObjectId"], claim["predicate"], _point_key(claim["effectiveAt"]))].append(claim)
        roles = {evidence[item_id]["evidenceRole"] for item_id in claim["evidenceBindingIds"]}
        if claim["evidenceStatus"] == "mixed" or {"supports", "contradicts"}.issubset(roles):
            tickets.append(_ticket(
                request, "source-evidence-conflict", "warning",
                object_ids=[claim["subjectObjectId"]], claim_ids=[claim["claimId"]],
                evidence_ids=claim["evidenceBindingIds"], observation_codes=["claim-evidence-mixed"],
            ))
    for group in claim_groups.values():
        propositions = {item["proposition"] for item in group}
        if len(group) > 1 and len(propositions) > 1:
            tickets.append(_ticket(
                request, "claim-contradiction", "error",
                object_ids=[item["subjectObjectId"] for item in group],
                claim_ids=[item["claimId"] for item in group],
                evidence_ids=[evidence_id for item in group for evidence_id in item["evidenceBindingIds"]],
                observation_codes=["same-subject-predicate-time-different-proposition"],
            ))
        relevance = {item["relevance"]["classification"] for item in group}
        if len(group) > 1 and "structural" in relevance and "decorative" in relevance:
            tickets.append(_ticket(
                request, "relevance-classification-conflict", "warning",
                object_ids=[item["subjectObjectId"] for item in group],
                claim_ids=[item["claimId"] for item in group],
                evidence_ids=[evidence_id for item in group for evidence_id in item["relevance"]["evidenceBindingIds"]],
                observation_codes=["same-claim-axis-structural-and-decorative"],
            ))

    edge_groups: dict[tuple[str, str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for edge in request["systemEdges"]:
        edge_groups[(edge["fromObjectId"], edge["toObjectId"], edge["edgeType"], _point_key(edge["effectiveAt"]))].append(edge)
    for group in edge_groups.values():
        polarities = {item["polarity"] for item in group}
        if len(polarities - {"unknown"}) > 1:
            tickets.append(_ticket(
                request, "edge-polarity-conflict", "warning",
                object_ids=[value for item in group for value in (item["fromObjectId"], item["toObjectId"])],
                edge_ids=[item["edgeId"] for item in group],
                evidence_ids=[evidence_id for item in group for evidence_id in item["evidenceBindingIds"]],
                observation_codes=["same-edge-axis-conflicting-polarity"],
            ))

    stock_groups: dict[tuple[str, str | None, str], list[Mapping[str, Any]]] = defaultdict(list)
    for stock in request["stocks"]:
        stock_groups[(stock["resourceObjectId"], stock["holderObjectId"], _point_key(stock["effectiveAt"]))].append(stock)
    for group in stock_groups.values():
        numeric = [item for item in group if item["level"]["kind"] in ("exact", "bounded")]
        units = {item["level"]["unit"] for item in numeric}
        nonoverlap = False
        if len(numeric) > 1 and len(units) == 1:
            intersection_min = max(float(item["level"]["minimum"]) for item in numeric)
            intersection_max = min(float(item["level"]["maximum"]) for item in numeric)
            nonoverlap = intersection_min > intersection_max
        if len(units) > 1 or nonoverlap:
            tickets.append(_ticket(
                request, "stock-level-conflict", "error",
                object_ids=[item["resourceObjectId"] for item in group],
                stock_ids=[item["stockId"] for item in group],
                evidence_ids=[evidence_id for item in group for evidence_id in item["evidenceBindingIds"]],
                observation_codes=["same-stock-time-incompatible-levels"],
            ))

    for delay in request["delays"]:
        start = delay["startsAt"]["storyOrdinal"]
        end = delay["endsAt"]["storyOrdinal"]
        if start is not None and end is not None and start > end:
            tickets.append(_ticket(
                request, "delay-order-conflict", "error", delay_ids=[delay["delayId"]],
                evidence_ids=delay["evidenceBindingIds"], observation_codes=["delay-effect-precedes-cause"],
            ))
    for loop in request["feedbackLoops"]:
        mismatch = (
            (loop["loopType"] == "reinforcing" and loop["netPolarity"] not in ("positive", "unknown"))
            or (loop["loopType"] == "balancing" and loop["netPolarity"] not in ("negative", "unknown"))
        )
        if mismatch:
            tickets.append(_ticket(
                request, "feedback-polarity-conflict", "warning",
                edge_ids=loop["memberEdgeIds"], flow_ids=loop["memberFlowIds"],
                delay_ids=loop["delayIds"], loop_ids=[loop["loopId"]],
                evidence_ids=loop["evidenceBindingIds"], observation_codes=["loop-type-net-polarity-mismatch"],
            ))
    by_id = {ticket["ticketId"]: ticket for ticket in tickets}
    return [by_id[ticket_id] for ticket_id in sorted(by_id)]


def _system_index(request: Mapping[str, Any]) -> dict[str, Any]:
    relevance: Counter[str] = Counter()
    by_collection: list[dict[str, Any]] = []
    collection_specs = (
        ("worldObjects", "objectId"), ("worldClaims", "claimId"), ("systemEdges", "edgeId"),
        ("stocks", "stockId"), ("flows", "flowId"), ("delays", "delayId"),
        ("feedbackLoops", "loopId"), ("mentalModels", "mentalModelId"),
    )
    for collection, id_field in collection_specs:
        grouped: dict[str, list[str]] = defaultdict(list)
        for item in request[collection]:
            classification = item["relevance"]["classification"]
            relevance[classification] += 1
            grouped[classification].append(item[id_field])
        by_collection.append({
            "collection": collection,
            "structuralIds": sorted(grouped["structural"]),
            "decorativeIds": sorted(grouped["decorative"]),
            "uncertainIds": sorted(grouped["uncertain"]),
        })
    object_kind_counts = Counter(item["objectKind"] for item in request["worldObjects"])
    result = {
        "schemaVersion": "hapa.world-systems-index.v1",
        "counts": {
            "evidenceBindings": len(request["evidenceBindings"]), "worldObjects": len(request["worldObjects"]),
            "assumptions": len(request["assumptions"]), "worldClaims": len(request["worldClaims"]),
            "systemEdges": len(request["systemEdges"]), "stocks": len(request["stocks"]),
            "flows": len(request["flows"]), "delays": len(request["delays"]),
            "feedbackLoops": len(request["feedbackLoops"]), "mentalModels": len(request["mentalModels"]),
        },
        "objectKindCounts": {kind: object_kind_counts.get(kind, 0) for kind in OBJECT_KINDS},
        "relevanceCounts": {kind: relevance.get(kind, 0) for kind in RELEVANCE_CLASSES},
        "relevanceByCollection": by_collection,
        "indexDigest": "",
    }
    result["indexDigest"] = _sealed_digest(result, "indexDigest")
    return result


def _model_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
    conflicts = compute_conflicts(request)
    conflict_set = {
        "schemaVersion": "hapa.world-system-conflict-set.v1",
        "ticketCount": len(conflicts),
        "openAtCreationCount": len(conflicts),
        "tickets": conflicts,
        "conflictDigest": "",
    }
    conflict_set["conflictDigest"] = _sealed_digest(conflict_set, "conflictDigest")
    record = {
        "schemaVersion": REVISION_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "modelId": request["modelId"], "revisionId": request["revisionId"], "sequence": sequence,
        "modelVersion": request["modelVersion"], "changeClass": request["changeClass"],
        "parentRevisionId": request["expectedParentRevisionId"],
        "parentRecordDigest": request["expectedParentRecordDigest"],
        "projectId": request["projectId"], "manuscriptVersionId": request["manuscriptVersionId"],
        "manuscriptDigest": request["manuscriptDigest"], "acceptedHead": _copy(request["acceptedHead"]),
        "temporalBinding": _copy(request["temporalBinding"]), "evidenceBindings": _copy(request["evidenceBindings"]),
        "worldObjects": _copy(request["worldObjects"]), "assumptions": _copy(request["assumptions"]),
        "worldClaims": _copy(request["worldClaims"]), "systemEdges": _copy(request["systemEdges"]),
        "stocks": _copy(request["stocks"]), "flows": _copy(request["flows"]), "delays": _copy(request["delays"]),
        "feedbackLoops": _copy(request["feedbackLoops"]), "mentalModels": _copy(request["mentalModels"]),
        "systemIndex": _system_index(request), "conflicts": conflict_set,
        "compilerProvenance": _copy(request["compilerProvenance"]), "authority": _copy(AUTHORITY),
        "truthBoundary": TRUTH_BOUNDARY,
        "request": {
            "schemaVersion": REQUEST_SCHEMA_VERSION, "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"], "requestDigest": request["requestDigest"],
        },
        "actorId": request["actorId"], "createdAt": request["createdAt"], "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return record


def build_ticket_review_request(
    *,
    request_id: str,
    idempotency_key: str,
    ticket_id: str,
    decision: str,
    rationale: str,
    expected_parent_review_id: str | None,
    expected_parent_review_digest: str | None,
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REVIEW_REQUEST_SCHEMA_VERSION, "requestId": request_id,
        "idempotencyKey": idempotency_key, "ticketId": ticket_id, "decision": decision,
        "rationale": rationale, "expectedParentReviewId": expected_parent_review_id,
        "expectedParentReviewDigest": expected_parent_review_digest, "actorId": actor_id,
        "createdAt": created_at, "authority": _copy(REVIEW_AUTHORITY), "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_ticket_review_request(request)


def validate_ticket_review_request(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "requestId", "idempotencyKey", "ticketId", "decision", "rationale",
            "expectedParentReviewId", "expectedParentReviewDigest", "actorId", "createdAt",
            "authority", "requestDigest",
        },
        "ticketReviewRequest",
    )
    if item["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_input_invalid", "ticket review request schema is unsupported", status=400)
    for field in ("requestId", "idempotencyKey", "ticketId", "actorId"):
        item[field] = _identifier(item[field], f"ticketReviewRequest.{field}")
    if item["decision"] not in REVIEW_DECISIONS:
        raise WorldSystemsError("world_systems_input_invalid", "ticket review decision is unsupported", status=400)
    item["rationale"] = _text(item["rationale"], "ticketReviewRequest.rationale", 4_000)
    item["expectedParentReviewId"] = _nullable_identifier(item["expectedParentReviewId"], "ticketReviewRequest.expectedParentReviewId")
    item["expectedParentReviewDigest"] = _nullable_digest(item["expectedParentReviewDigest"], "ticketReviewRequest.expectedParentReviewDigest")
    if (item["expectedParentReviewId"] is None) != (item["expectedParentReviewDigest"] is None):
        raise WorldSystemsError("world_systems_input_invalid", "review parent ID and digest must appear together", status=400)
    if not item["actorId"].startswith("human:"):
        raise WorldSystemsError("world_systems_authority_forbidden", "only a human may review world-system conflicts", status=403)
    item["createdAt"] = _timestamp(item["createdAt"], "ticketReviewRequest.createdAt")
    if item["authority"] != REVIEW_AUTHORITY:
        raise WorldSystemsError("world_systems_authority_forbidden", "ticket review cannot mutate world truth", status=403)
    supplied = _digest(item["requestDigest"], "ticketReviewRequest.requestDigest")
    if supplied != _sealed_digest(item, "requestDigest"):
        raise WorldSystemsError("world_systems_digest_drift", "ticket review request digest drifted")
    return item


def _resulting_status(current: str, decision: str) -> str:
    transitions = {
        "open": {"acknowledge": "acknowledged", "resolve": "resolved", "dismiss": "dismissed", "reopen": "open"},
        "acknowledged": {"acknowledge": "acknowledged", "resolve": "resolved", "dismiss": "dismissed", "reopen": "open"},
        "resolved": {"reopen": "open"}, "dismissed": {"reopen": "open"},
    }
    if decision not in transitions.get(current, {}):
        raise WorldSystemsError("world_systems_review_transition_invalid", f"cannot {decision} a {current} ticket", status=400)
    return transitions[current][decision]


def _review_record(request: Mapping[str, Any], ticket: Mapping[str, Any], sequence: int, status: str) -> dict[str, Any]:
    record = {
        "schemaVersion": REVIEW_SCHEMA_VERSION,
        "reviewId": f"world-review-{_digest_document({'ticketId': ticket['ticketId'], 'sequence': sequence, 'requestDigest': request['requestDigest']})[:24]}",
        "ticketId": ticket["ticketId"], "modelId": ticket["modelId"],
        "modelRevisionId": ticket["modelRevisionId"], "sequence": sequence,
        "parentReviewId": request["expectedParentReviewId"], "parentReviewDigest": request["expectedParentReviewDigest"],
        "decision": request["decision"], "resultingStatus": status, "rationale": request["rationale"],
        "request": {
            "schemaVersion": REVIEW_REQUEST_SCHEMA_VERSION, "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"], "requestDigest": request["requestDigest"],
        },
        "actorId": request["actorId"], "createdAt": request["createdAt"],
        "authority": _copy(REVIEW_AUTHORITY), "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_ticket_review(record)


def validate_ticket_review(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "reviewId", "ticketId", "modelId", "modelRevisionId", "sequence",
            "parentReviewId", "parentReviewDigest", "decision", "resultingStatus", "rationale",
            "request", "actorId", "createdAt", "authority", "recordDigest",
        },
        "ticketReview",
    )
    if item["schemaVersion"] != REVIEW_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_store_tampered", "ticket review schema is unsupported")
    for field in ("reviewId", "ticketId", "modelId", "modelRevisionId", "actorId"):
        item[field] = _identifier(item[field], f"ticketReview.{field}")
    item["sequence"] = _positive_integer(item["sequence"], "ticketReview.sequence")
    item["parentReviewId"] = _nullable_identifier(item["parentReviewId"], "ticketReview.parentReviewId")
    item["parentReviewDigest"] = _nullable_digest(item["parentReviewDigest"], "ticketReview.parentReviewDigest")
    if item["decision"] not in REVIEW_DECISIONS or item["resultingStatus"] not in REVIEW_STATUSES:
        raise WorldSystemsError("world_systems_store_tampered", "ticket review decision or status is invalid")
    item["rationale"] = _text(item["rationale"], "ticketReview.rationale", 4_000)
    item["request"] = _closed(item["request"], {"schemaVersion", "requestId", "idempotencyKey", "requestDigest"}, "ticketReview.request")
    if item["request"]["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise WorldSystemsError("world_systems_store_tampered", "ticket review request identity is invalid")
    for field in ("requestId", "idempotencyKey"):
        item["request"][field] = _identifier(item["request"][field], f"ticketReview.request.{field}")
    item["request"]["requestDigest"] = _digest(item["request"]["requestDigest"], "ticketReview.request.requestDigest")
    item["createdAt"] = _timestamp(item["createdAt"], "ticketReview.createdAt")
    if item["authority"] != REVIEW_AUTHORITY or not item["actorId"].startswith("human:"):
        raise WorldSystemsError("world_systems_store_tampered", "ticket review authority is invalid")
    supplied = _digest(item["recordDigest"], "ticketReview.recordDigest")
    if supplied != _sealed_digest(item, "recordDigest"):
        raise WorldSystemsError("world_systems_digest_drift", "ticket review digest drifted")
    return item


def _request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "requestId": record["request"]["requestId"],
        "idempotencyKey": record["request"]["idempotencyKey"],
        "modelId": record["modelId"], "revisionId": record["revisionId"],
        "modelVersion": record["modelVersion"], "changeClass": record["changeClass"],
        "projectId": record["projectId"], "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"], "acceptedHead": _copy(record["acceptedHead"]),
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "temporalBinding": _copy(record["temporalBinding"]),
        "evidenceBindings": _copy(record["evidenceBindings"]), "worldObjects": _copy(record["worldObjects"]),
        "assumptions": _copy(record["assumptions"]), "worldClaims": _copy(record["worldClaims"]),
        "systemEdges": _copy(record["systemEdges"]), "stocks": _copy(record["stocks"]),
        "flows": _copy(record["flows"]), "delays": _copy(record["delays"]),
        "feedbackLoops": _copy(record["feedbackLoops"]), "mentalModels": _copy(record["mentalModels"]),
        "compilerProvenance": _copy(record["compilerProvenance"]), "authority": _copy(record["authority"]),
        "actorId": record["actorId"], "createdAt": record["createdAt"],
        "requestDigest": record["request"]["requestDigest"],
    }


class WorldSystemsStore:
    """Immutable, evidence-bound world-system snapshots and review-only conflicts."""

    def __init__(self, db: Database, source_registry: SourceRegistry | None = None):
        self.db = db
        self.hierarchies = HierarchyStore(db)
        self.temporal = TemporalModelStore(db)
        self.source_registry = source_registry or SourceRegistry()
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS world_system_models (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,manuscript_version_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_world_system_models_project
              ON world_system_models(project_id,manuscript_version_id,created_at);

            CREATE TABLE IF NOT EXISTS world_system_revisions (
              revision_id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES world_system_models(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              model_version TEXT NOT NULL,
              change_class TEXT NOT NULL CHECK(change_class IN ('initial','patch','minor','major')),
              parent_revision_id TEXT REFERENCES world_system_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              accepted_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              accepted_head_digest TEXT NOT NULL CHECK(length(accepted_head_digest)=64),
              temporal_model_id TEXT NOT NULL REFERENCES temporal_models(id),
              temporal_revision_id TEXT NOT NULL REFERENCES temporal_model_revisions(revision_id),
              temporal_record_digest TEXT NOT NULL CHECK(length(temporal_record_digest)=64),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_world_system_root
              ON world_system_revisions(model_id) WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_world_system_tail
              ON world_system_revisions(model_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS world_system_conflict_tickets (
              id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES world_system_models(id),
              model_revision_id TEXT NOT NULL REFERENCES world_system_revisions(revision_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              conflict_type TEXT NOT NULL,
              severity TEXT NOT NULL CHECK(severity IN ('warning','error')),
              record_json TEXT NOT NULL,
              ticket_digest TEXT NOT NULL CHECK(length(ticket_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(model_revision_id,ticket_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_world_system_tickets_revision
              ON world_system_conflict_tickets(model_revision_id,conflict_type,id);

            CREATE TABLE IF NOT EXISTS world_system_ticket_reviews (
              review_id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES world_system_conflict_tickets(id),
              model_id TEXT NOT NULL REFERENCES world_system_models(id),
              model_revision_id TEXT NOT NULL REFERENCES world_system_revisions(revision_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_review_id TEXT REFERENCES world_system_ticket_reviews(review_id),
              parent_review_digest TEXT,
              decision TEXT NOT NULL CHECK(decision IN ('acknowledge','resolve','dismiss','reopen')),
              resulting_status TEXT NOT NULL CHECK(resulting_status IN ('open','acknowledged','resolved','dismissed')),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_world_system_review_root
              ON world_system_ticket_reviews(ticket_id) WHERE parent_review_id IS NULL;

            CREATE TRIGGER IF NOT EXISTS world_system_models_no_update
            BEFORE UPDATE ON world_system_models
            BEGIN SELECT RAISE(ABORT, 'world-system identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_models_no_delete
            BEFORE DELETE ON world_system_models
            BEGIN SELECT RAISE(ABORT, 'world-system identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_revisions_no_update
            BEFORE UPDATE ON world_system_revisions
            BEGIN SELECT RAISE(ABORT, 'world-system revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_revisions_no_delete
            BEFORE DELETE ON world_system_revisions
            BEGIN SELECT RAISE(ABORT, 'world-system revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_tickets_no_update
            BEFORE UPDATE ON world_system_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'world-system conflict tickets are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_tickets_no_delete
            BEFORE DELETE ON world_system_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'world-system conflict tickets are durable'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_reviews_no_update
            BEFORE UPDATE ON world_system_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'world-system ticket reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS world_system_reviews_no_delete
            BEFORE DELETE ON world_system_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'world-system ticket reviews are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    def temporal_model_binding(self, project_id: str, model_id: str, revision_id: str) -> dict[str, Any]:
        record = self.temporal.get(project_id, model_id, revision_id)
        if record["authority"] != TEMPORAL_AUTHORITY:
            raise WorldSystemsError("world_systems_temporal_invalid", "temporal authority boundary drifted")
        return seal_temporal_binding({
            "schemaVersion": TEMPORAL_BINDING_SCHEMA_VERSION,
            "projectId": record["projectId"], "manuscriptVersionId": record["manuscriptVersionId"],
            "manuscriptDigest": record["manuscriptDigest"], "temporalModelId": record["modelId"],
            "temporalRevisionId": record["revisionId"], "temporalModelVersion": record["modelVersion"],
            "temporalRecordDigest": record["recordDigest"],
            "temporalIndexDigest": record["temporalIndex"]["indexDigest"],
            "authorityDigest": _digest_document(record["authority"]),
        })

    def temporal_point(
        self,
        temporal_binding: Mapping[str, Any],
        event_id: str,
        occurrence_id: str | None = None,
    ) -> dict[str, Any]:
        binding = validate_temporal_binding(temporal_binding)
        record = self.temporal.get(
            binding["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        )
        if binding != self.temporal_model_binding(
            binding["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        ):
            raise WorldSystemsError("world_systems_temporal_stale", "temporal binding is stale")
        event_id = _identifier(event_id, "eventId")
        event = next((item for item in record["storyEvents"] if item["eventId"] == event_id), None)
        if event is None:
            raise WorldSystemsError("world_systems_temporal_invalid", "temporal event is not in bound revision", status=404)
        occurrence = None
        if occurrence_id is not None:
            occurrence_id = _identifier(occurrence_id, "occurrenceId")
            occurrence = next(
                (item for item in record["discourseOccurrences"] if item["occurrenceId"] == occurrence_id), None
            )
            if occurrence is None or occurrence["eventId"] != event_id:
                raise WorldSystemsError("world_systems_temporal_invalid", "occurrence does not present the bound event", status=404)
        source_ids = sorted(set(event["sourceBindingIds"]) | set(occurrence["sourceBindingIds"] if occurrence else []))
        return seal_temporal_point({
            "schemaVersion": TEMPORAL_POINT_SCHEMA_VERSION,
            "temporalRevisionId": record["revisionId"], "temporalRecordDigest": record["recordDigest"],
            "eventId": event["eventId"], "eventDigest": event["eventDigest"],
            "storyOrdinal": event["storyPosition"]["storyOrdinal"],
            "occurrenceId": occurrence["occurrenceId"] if occurrence else None,
            "occurrenceDigest": occurrence["occurrenceDigest"] if occurrence else None,
            "discourseOrdinal": occurrence["discourseOrdinal"] if occurrence else None,
            "hierarchyUnitIds": sorted(occurrence["hierarchyUnitIds"] if occurrence else []),
            "temporalSourceBindingIds": source_ids,
        })

    def prose_evidence_binding(
        self,
        project_id: str,
        manuscript_version_id: str,
        hierarchy_unit_id: str,
        evidence_id: str,
        *,
        role: str = "supports",
    ) -> dict[str, Any]:
        evidence_id = _identifier(evidence_id, "evidenceId")
        hierarchy = self.hierarchies.inspect(project_id, manuscript_version_id)
        unit = next((item for item in hierarchy["units"] if item["unitId"] == hierarchy_unit_id), None)
        if unit is None:
            raise WorldSystemsError("world_systems_source_stale", "hierarchy unit is not in the exact source projection", status=404)
        return seal_evidence_binding({
            "schemaVersion": EVIDENCE_SCHEMA_VERSION, "evidenceId": evidence_id,
            "evidenceType": "prose-unit", "evidenceRole": role,
            "projectId": project_id, "manuscriptVersionId": manuscript_version_id,
            "manuscriptDigest": hierarchy["manuscriptDigest"], "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"], "hierarchyUnitId": hierarchy_unit_id,
            "unitDigest": unit["contentDigest"], "candidateId": None, "candidateRevisionId": None,
            "candidateDigest": None, "semanticKind": None, "evidenceStatus": None, "reviewStatus": None,
            "providerProvenance": None, "sourceRegistryId": None, "sourceRegistryVersion": None,
            "sourceRegistryDigest": None, "sourceId": None, "sourceDigest": None, "entryDigest": None,
            "locatorId": None, "locatorDigest": None, "citationUri": None,
            "truthStatus": "exact-source-prose",
        })

    @staticmethod
    def _semantic_review_status(decision: str | None) -> str:
        return {
            None: "unreviewed-candidate-not-canon", "confirm-candidate": "confirmed-candidate-not-canon",
            "reject": "rejected-candidate-not-canon", "defer": "deferred-candidate-not-canon",
            "needs-revision": "needs-revision-candidate-not-canon",
        }.get(decision, "unknown-review-state-not-canon")

    def semantic_evidence_binding(
        self,
        project_id: str,
        candidate_revision_id: str,
        evidence_id: str,
        *,
        role: str = "supports",
    ) -> dict[str, Any]:
        row = self.db.one(
            """SELECT c.*,b.request_id,b.request_digest,b.provider_id,b.provider_version,
                      b.model_id,b.model_version,b.adapter_id,b.adapter_version,b.prompt_id,
                      b.prompt_version,b.actor_id AS batch_actor_id,b.created_at AS batch_created_at
               FROM semantic_distillation_candidates c
               JOIN semantic_distillation_batches b ON b.id=c.batch_id
               WHERE c.project_id=? AND c.revision_id=?""",
            (project_id, candidate_revision_id),
        )
        if row is None:
            raise WorldSystemsError("world_systems_source_stale", "semantic candidate revision is unavailable", status=404)
        hierarchy = self.hierarchies.inspect(project_id, row["manuscript_version_id"])
        unit = next((item for item in hierarchy["units"] if item["unitId"] == row["hierarchy_unit_id"]), None)
        if unit is None:
            raise WorldSystemsError("world_systems_source_stale", "semantic candidate source unit is unavailable")
        tails = self.db.all(
            """SELECT d.* FROM semantic_distillation_review_decisions d
               WHERE d.candidate_revision_id=? AND NOT EXISTS (
                 SELECT 1 FROM semantic_distillation_review_decisions child
                 WHERE child.supersedes_decision_id=d.id)
               ORDER BY d.created_at,d.id""",
            (candidate_revision_id,),
        )
        if len(tails) > 1:
            raise WorldSystemsError("world_systems_source_ambiguous", "semantic candidate has multiple review tails")
        provider = seal_provider_provenance({
            "schemaVersion": PROVIDER_PROVENANCE_SCHEMA_VERSION, "batchId": row["batch_id"],
            "requestId": row["request_id"], "requestDigest": row["request_digest"],
            "providerId": row["provider_id"], "providerVersion": row["provider_version"],
            "modelId": row["model_id"], "modelVersion": row["model_version"],
            "adapterId": row["adapter_id"], "adapterVersion": row["adapter_version"],
            "promptId": row["prompt_id"], "promptVersion": row["prompt_version"],
            "actorId": row["batch_actor_id"], "createdAt": row["batch_created_at"],
        })
        return seal_evidence_binding({
            "schemaVersion": EVIDENCE_SCHEMA_VERSION, "evidenceId": evidence_id,
            "evidenceType": "semantic-candidate", "evidenceRole": role,
            "projectId": project_id, "manuscriptVersionId": row["manuscript_version_id"],
            "manuscriptDigest": hierarchy["manuscriptDigest"], "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"], "hierarchyUnitId": row["hierarchy_unit_id"],
            "unitDigest": unit["contentDigest"], "candidateId": row["candidate_id"],
            "candidateRevisionId": row["revision_id"], "candidateDigest": row["payload_digest"],
            "semanticKind": row["semantic_kind"], "evidenceStatus": row["evidence_status"],
            "reviewStatus": self._semantic_review_status(tails[0]["decision"] if tails else None),
            "providerProvenance": provider, "sourceRegistryId": None, "sourceRegistryVersion": None,
            "sourceRegistryDigest": None, "sourceId": None, "sourceDigest": None, "entryDigest": None,
            "locatorId": None, "locatorDigest": None, "citationUri": None,
            "truthStatus": "semantic-candidate-not-canon",
        })

    def research_evidence_binding(
        self,
        source_id: str,
        locator_id: str,
        evidence_id: str,
        *,
        role: str = "supports",
    ) -> dict[str, Any]:
        entry = self.source_registry.entry(source_id)
        locator = self.source_registry.citation(locator_id)
        if locator.get("sourceId") != source_id or locator.get("locatorKind") != "markdown-section":
            raise WorldSystemsError("world_systems_source_invalid", "research evidence must bind an exact section in the named source", status=400)
        registry = self.source_registry.document()
        return seal_evidence_binding({
            "schemaVersion": EVIDENCE_SCHEMA_VERSION, "evidenceId": evidence_id,
            "evidenceType": "research-section", "evidenceRole": role,
            "projectId": None, "manuscriptVersionId": None, "manuscriptDigest": None,
            "hierarchyManifestId": None, "hierarchyProjectionDigest": None, "hierarchyUnitId": None,
            "unitDigest": None, "candidateId": None, "candidateRevisionId": None,
            "candidateDigest": None, "semanticKind": None, "evidenceStatus": None, "reviewStatus": None,
            "providerProvenance": None, "sourceRegistryId": REGISTRY_ID,
            "sourceRegistryVersion": REGISTRY_VERSION, "sourceRegistryDigest": registry["registrySha256"],
            "sourceId": source_id, "sourceDigest": entry["sha256"], "entryDigest": entry["entrySha256"],
            "locatorId": locator_id, "locatorDigest": _digest_document(locator),
            "citationUri": locator["citationUri"], "truthStatus": "exact-pinned-research-section",
        })

    def _expected_evidence(self, item: Mapping[str, Any]) -> dict[str, Any]:
        if item["evidenceType"] == "prose-unit":
            return self.prose_evidence_binding(
                item["projectId"], item["manuscriptVersionId"], item["hierarchyUnitId"],
                item["evidenceId"], role=item["evidenceRole"],
            )
        if item["evidenceType"] == "semantic-candidate":
            return self.semantic_evidence_binding(
                item["projectId"], item["candidateRevisionId"], item["evidenceId"], role=item["evidenceRole"],
            )
        return self.research_evidence_binding(
            item["sourceId"], item["locatorId"], item["evidenceId"], role=item["evidenceRole"],
        )

    def _validate_external_bindings(self, request: Mapping[str, Any]) -> None:
        self.source_registry.assert_replay()
        expected_temporal = self.temporal_model_binding(
            request["projectId"], request["temporalBinding"]["temporalModelId"],
            request["temporalBinding"]["temporalRevisionId"],
        )
        if request["temporalBinding"] != expected_temporal:
            raise WorldSystemsError("world_systems_temporal_stale", "temporal model binding is not exact")
        for item in request["evidenceBindings"]:
            if item != self._expected_evidence(item):
                raise WorldSystemsError(
                    "world_systems_source_stale", "evidence binding drifted from immutable source",
                    details={"evidenceId": item["evidenceId"]},
                )
        points: list[Mapping[str, Any]] = []
        for item in [*request["worldClaims"], *request["systemEdges"]]:
            if item["effectiveAt"] is not None:
                points.append(item["effectiveAt"])
        for item in [*request["stocks"], *request["flows"], *request["mentalModels"]]:
            points.append(item["effectiveAt"])
        for item in request["delays"]:
            points.extend((item["startsAt"], item["endsAt"]))
        for point in points:
            expected = self.temporal_point(
                request["temporalBinding"], point["eventId"], point["occurrenceId"]
            )
            if point != expected:
                raise WorldSystemsError(
                    "world_systems_temporal_stale", "temporal point drifted from exact event or occurrence",
                    details={"eventId": point["eventId"], "occurrenceId": point["occurrenceId"]},
                )

    def _project_binding(self, connection: sqlite3.Connection, request: Mapping[str, Any]) -> None:
        project = self._one(connection, "SELECT * FROM projects WHERE id=?", (request["projectId"],))
        if project is None:
            raise WorldSystemsError("world_systems_project_unknown", "project does not exist", status=404)
        version = self._one(
            connection, "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if version is None:
            raise WorldSystemsError("world_systems_cross_project_reference", "manuscript does not belong to project")
        if version["content_digest"] != request["manuscriptDigest"]:
            raise WorldSystemsError("world_systems_source_stale", "manuscript digest is stale")
        head = self._one(
            connection, "SELECT id,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (project["current_manuscript_version_id"], request["projectId"]),
        )
        if head is None or request["acceptedHead"] != {
            "manuscriptVersionId": head["id"], "manuscriptDigest": head["content_digest"]
        }:
            raise WorldSystemsError("world_systems_accepted_head_stale", "accepted-head observation is stale")

    def _validate_transaction_binding_tails(
        self,
        connection: sqlite3.Connection,
        request: Mapping[str, Any],
    ) -> None:
        """Close mutable projection races without starting a nested transaction."""
        temporal = self._one(
            connection,
            """SELECT model_id,project_id,manuscript_version_id,record_digest
               FROM temporal_model_revisions WHERE revision_id=?""",
            (request["temporalBinding"]["temporalRevisionId"],),
        )
        if temporal is None or (
            temporal["model_id"], temporal["project_id"], temporal["manuscript_version_id"],
            temporal["record_digest"],
        ) != (
            request["temporalBinding"]["temporalModelId"], request["projectId"],
            request["manuscriptVersionId"], request["temporalBinding"]["temporalRecordDigest"],
        ):
            raise WorldSystemsError("world_systems_temporal_stale", "temporal revision changed before append")
        for evidence in request["evidenceBindings"]:
            if evidence["evidenceType"] != "semantic-candidate":
                continue
            candidate = self._one(
                connection,
                """SELECT candidate_id,payload_digest,project_id,manuscript_version_id,hierarchy_unit_id
                   FROM semantic_distillation_candidates WHERE revision_id=?""",
                (evidence["candidateRevisionId"],),
            )
            if candidate is None or (
                candidate["candidate_id"], candidate["payload_digest"], candidate["project_id"],
                candidate["manuscript_version_id"], candidate["hierarchy_unit_id"],
            ) != (
                evidence["candidateId"], evidence["candidateDigest"], evidence["projectId"],
                evidence["manuscriptVersionId"], evidence["hierarchyUnitId"],
            ):
                raise WorldSystemsError("world_systems_source_stale", "semantic candidate changed before append")
            tails = [
                dict(row) for row in connection.execute(
                    """SELECT d.* FROM semantic_distillation_review_decisions d
                       WHERE d.candidate_revision_id=? AND NOT EXISTS (
                         SELECT 1 FROM semantic_distillation_review_decisions child
                         WHERE child.supersedes_decision_id=d.id)
                       ORDER BY d.created_at,d.id""",
                    (evidence["candidateRevisionId"],),
                ).fetchall()
            ]
            if len(tails) > 1:
                raise WorldSystemsError("world_systems_source_ambiguous", "semantic candidate has multiple review tails")
            status = self._semantic_review_status(tails[0]["decision"] if tails else None)
            if evidence["reviewStatus"] != status:
                raise WorldSystemsError("world_systems_source_stale", "semantic review tail changed before append")

    def _stored_ticket(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], {})
        ticket = validate_conflict_ticket(record)
        if ticket["ticketId"] != row["id"] or ticket["ticketDigest"] != row["ticket_digest"]:
            raise WorldSystemsError("world_systems_store_tampered", "stored ticket envelope drifted")
        return ticket

    def _stored_review(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], {})
        review = validate_ticket_review(record)
        if review["reviewId"] != row["review_id"] or review["recordDigest"] != row["record_digest"]:
            raise WorldSystemsError("world_systems_store_tampered", "stored review envelope drifted")
        return review

    def _stored_model(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], {})
        expected_fields = {
            "schemaVersion", "storeVersion", "modelId", "revisionId", "sequence", "modelVersion",
            "changeClass", "parentRevisionId", "parentRecordDigest", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "acceptedHead", "temporalBinding", "evidenceBindings", "worldObjects",
            "assumptions", "worldClaims", "systemEdges", "stocks", "flows", "delays", "feedbackLoops",
            "mentalModels", "systemIndex", "conflicts", "compilerProvenance", "authority", "truthBoundary",
            "request", "actorId", "createdAt", "recordDigest",
        }
        if not isinstance(record, Mapping) or set(record) != expected_fields:
            raise WorldSystemsError("world_systems_store_tampered", "stored world-system revision contract drifted")
        supplied_digest = _digest(record["recordDigest"], "worldRevision.recordDigest")
        if supplied_digest != _sealed_digest(record, "recordDigest") or supplied_digest != row["record_digest"]:
            raise WorldSystemsError("world_systems_digest_drift", "stored world-system record digest drifted")
        request = validate_append_request(_request_from_record(record))
        rebuilt = _model_record(request, int(row["sequence"]))
        if rebuilt != record:
            raise WorldSystemsError("world_systems_store_tampered", "stored world-system projection is not replayable")
        envelopes = {
            "revisionId": row["revision_id"], "modelId": row["model_id"], "sequence": row["sequence"],
            "modelVersion": row["model_version"], "changeClass": row["change_class"],
            "parentRevisionId": row["parent_revision_id"], "parentRecordDigest": row["parent_record_digest"],
            "projectId": row["project_id"], "manuscriptVersionId": row["manuscript_version_id"],
            "manuscriptDigest": row["manuscript_digest"], "recordDigest": row["record_digest"],
        }
        if any(record[field] != value for field, value in envelopes.items()):
            raise WorldSystemsError("world_systems_store_tampered", "stored world-system envelope differs from record")
        if (
            record["acceptedHead"] != {
                "manuscriptVersionId": row["accepted_head_version_id"],
                "manuscriptDigest": row["accepted_head_digest"],
            }
            or record["temporalBinding"]["temporalModelId"] != row["temporal_model_id"]
            or record["temporalBinding"]["temporalRevisionId"] != row["temporal_revision_id"]
            or record["temporalBinding"]["temporalRecordDigest"] != row["temporal_record_digest"]
            or record["request"]["requestId"] != row["request_id"]
            or record["request"]["idempotencyKey"] != row["idempotency_key"]
            or record["request"]["requestDigest"] != row["request_digest"]
            or record["actorId"] != row["actor_id"]
            or record["createdAt"] != row["created_at"]
        ):
            raise WorldSystemsError("world_systems_store_tampered", "stored world-system binding envelope drifted")
        ticket_rows = self.db.all(
            "SELECT * FROM world_system_conflict_tickets WHERE model_revision_id=? ORDER BY id",
            (record["revisionId"],),
        )
        if [self._stored_ticket(item) for item in ticket_rows] != record["conflicts"]["tickets"]:
            raise WorldSystemsError("world_systems_store_tampered", "stored ticket index differs from revision")
        return _copy(dict(record))

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        existing = self.db.one(
            "SELECT * FROM world_system_revisions WHERE model_id=? AND idempotency_key=?",
            (request["modelId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise WorldSystemsError("world_systems_idempotency_conflict", "idempotency key binds another request")
            return {"model": self._stored_model(existing), "eventId": existing["event_id"], "idempotentReplay": True}
        self._validate_external_bindings(request)
        try:
            with self.db.transaction() as connection:
                idempotent = self._one(
                    connection, "SELECT * FROM world_system_revisions WHERE model_id=? AND idempotency_key=?",
                    (request["modelId"], request["idempotencyKey"]),
                )
                if idempotent is not None:
                    if idempotent["request_digest"] != request["requestDigest"]:
                        raise WorldSystemsError("world_systems_idempotency_conflict", "idempotency key binds another request")
                    return {"model": self._stored_model(idempotent), "eventId": idempotent["event_id"], "idempotentReplay": True}
                if self._one(connection, "SELECT revision_id FROM world_system_revisions WHERE revision_id=?", (request["revisionId"],)):
                    raise WorldSystemsError("world_systems_duplicate_id", "revision ID already exists")
                self._project_binding(connection, request)
                self._validate_transaction_binding_tails(connection, request)
                identity = self._one(connection, "SELECT * FROM world_system_models WHERE id=?", (request["modelId"],))
                tail = self._one(
                    connection, "SELECT * FROM world_system_revisions WHERE model_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["modelId"],),
                )
                if identity is None:
                    if request["expectedParentRevisionId"] is not None:
                        raise StaleWorldSystemsRevisionError("new world model requires a null parent")
                    sequence = 1
                    connection.execute(
                        "INSERT INTO world_system_models(id,project_id,manuscript_version_id,created_at) VALUES(?,?,?,?)",
                        (request["modelId"], request["projectId"], request["manuscriptVersionId"], request["createdAt"]),
                    )
                else:
                    if identity["project_id"] != request["projectId"] or identity["manuscript_version_id"] != request["manuscriptVersionId"]:
                        raise WorldSystemsError("world_systems_cross_project_reference", "model identity belongs to another source")
                    if tail is None or (
                        request["expectedParentRevisionId"], request["expectedParentRecordDigest"]
                    ) != (tail["revision_id"], tail["record_digest"]):
                        raise StaleWorldSystemsRevisionError()
                    expected_version = _expected_version(tail["model_version"], request["changeClass"])
                    if request["modelVersion"] != expected_version:
                        raise WorldSystemsError(
                            "world_systems_version_invalid",
                            f"{request['changeClass']} revision from {tail['model_version']} must be {expected_version}",
                            status=400,
                        )
                    sequence = int(tail["sequence"]) + 1
                record = _model_record(request, sequence)
                event_id = self.db.append_event(
                    "world-systems.revision-appended", "world-systems-model", request["modelId"],
                    {
                        "projectId": request["projectId"], "manuscriptVersionId": request["manuscriptVersionId"],
                        "worldRevisionId": request["revisionId"], "modelVersion": request["modelVersion"],
                        "sequence": sequence, "parentRevisionId": request["expectedParentRevisionId"],
                        "recordDigest": record["recordDigest"], "counts": record["systemIndex"]["counts"],
                        "relevanceCounts": record["systemIndex"]["relevanceCounts"],
                        "conflictTicketCount": record["conflicts"]["ticketCount"],
                        "canonStatus": "unchanged-not-canon", "canonMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False, "rawProseStored": False,
                    },
                    actor_id=request["actorId"], causation_id=request["requestId"],
                    correlation_id=request["modelId"], connection=connection,
                )
                connection.execute(
                    """INSERT INTO world_system_revisions(
                       revision_id,model_id,sequence,model_version,change_class,parent_revision_id,
                       parent_record_digest,project_id,manuscript_version_id,manuscript_digest,
                       accepted_head_version_id,accepted_head_digest,temporal_model_id,
                       temporal_revision_id,temporal_record_digest,request_id,idempotency_key,
                       request_digest,record_json,record_digest,event_id,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], record["modelId"], record["sequence"], record["modelVersion"],
                        record["changeClass"], record["parentRevisionId"], record["parentRecordDigest"],
                        record["projectId"], record["manuscriptVersionId"], record["manuscriptDigest"],
                        record["acceptedHead"]["manuscriptVersionId"], record["acceptedHead"]["manuscriptDigest"],
                        record["temporalBinding"]["temporalModelId"], record["temporalBinding"]["temporalRevisionId"],
                        record["temporalBinding"]["temporalRecordDigest"], record["request"]["requestId"],
                        record["request"]["idempotencyKey"], record["request"]["requestDigest"],
                        json_dump(record), record["recordDigest"], event_id, record["actorId"], record["createdAt"],
                    ),
                )
                for ticket in record["conflicts"]["tickets"]:
                    connection.execute(
                        """INSERT INTO world_system_conflict_tickets(
                           id,model_id,model_revision_id,project_id,manuscript_version_id,
                           conflict_type,severity,record_json,ticket_digest,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            ticket["ticketId"], ticket["modelId"], ticket["modelRevisionId"], ticket["projectId"],
                            ticket["manuscriptVersionId"], ticket["conflictType"], ticket["severity"],
                            json_dump(ticket), ticket["ticketDigest"], record["createdAt"],
                        ),
                    )
            return {"model": _copy(record), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise StaleWorldSystemsRevisionError("world-system append lost an optimistic concurrency race") from error

    def get(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM world_system_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
        else:
            row = self.db.one(
                "SELECT * FROM world_system_revisions WHERE project_id=? AND model_id=? AND revision_id=?",
                (project_id, model_id, _identifier(revision_id, "revisionId")),
            )
        if row is None:
            raise KeyError(revision_id or model_id)
        return self._stored_model(row)

    def history(self, project_id: str, model_id: str) -> dict[str, Any]:
        rows = self.db.all(
            "SELECT * FROM world_system_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (_identifier(project_id, "projectId"), _identifier(model_id, "modelId")),
        )
        if not rows:
            raise KeyError(model_id)
        revisions = [self._stored_model(row) for row in rows]
        result = {
            "schemaVersion": "hapa.world-systems-history.v1", "projectId": project_id,
            "modelId": model_id, "revisionCount": len(revisions), "revisions": revisions,
            "historyDigest": "",
        }
        result["historyDigest"] = _sealed_digest(result, "historyDigest")
        return result

    def projection(
        self,
        project_id: str,
        model_id: str,
        revision_id: str | None = None,
        *,
        relevance: str | None = None,
        object_kind: str | None = None,
    ) -> dict[str, Any]:
        if relevance is not None and relevance not in RELEVANCE_CLASSES:
            raise WorldSystemsError("world_systems_input_invalid", "projection relevance is unsupported", status=400)
        if object_kind is not None and object_kind not in OBJECT_KINDS:
            raise WorldSystemsError("world_systems_input_invalid", "projection object kind is unsupported", status=400)
        model = self.get(project_id, model_id, revision_id)

        def filtered(collection: str) -> list[dict[str, Any]]:
            values = model[collection]
            if relevance is not None:
                values = [item for item in values if item["relevance"]["classification"] == relevance]
            return _copy(values)

        objects = filtered("worldObjects")
        if object_kind is not None:
            objects = [item for item in objects if item["objectKind"] == object_kind]
        result = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "projectId": model["projectId"], "modelId": model["modelId"],
            "revisionId": model["revisionId"], "recordDigest": model["recordDigest"],
            "filters": {"relevance": relevance, "objectKind": object_kind},
            "worldObjects": objects, "worldClaims": filtered("worldClaims"),
            "systemEdges": filtered("systemEdges"), "stocks": filtered("stocks"),
            "flows": filtered("flows"), "delays": filtered("delays"),
            "feedbackLoops": filtered("feedbackLoops"), "mentalModels": filtered("mentalModels"),
            "assumptions": _copy(model["assumptions"]),
            "relevanceCounts": _copy(model["systemIndex"]["relevanceCounts"]),
            "authority": _copy(AUTHORITY), "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        before = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM world_system_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        if not before:
            raise KeyError(model_id)
        rows = self.db.all(
            "SELECT * FROM world_system_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        prior_version = None
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_model(row)
            if record["sequence"] != sequence or (
                record["parentRevisionId"], record["parentRecordDigest"]
            ) != (parent_id, parent_digest):
                raise WorldSystemsError("world_systems_store_tampered", "world-system revision chain is invalid")
            if sequence == 1:
                if record["modelVersion"] != "1.0.0" or record["changeClass"] != "initial":
                    raise WorldSystemsError("world_systems_store_tampered", "world-system root version is invalid")
            else:
                if record["modelVersion"] != _expected_version(str(prior_version), record["changeClass"]):
                    raise WorldSystemsError("world_systems_store_tampered", "world-system semantic version chain is invalid")
            parent_id, parent_digest = record["revisionId"], record["recordDigest"]
            prior_version = record["modelVersion"]
            revisions.append(record)
        after = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM world_system_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION, "storeVersion": STORE_VERSION,
            "projectId": project_id, "modelId": model_id, "revisionCount": len(revisions),
            "revisionDigests": [
                {"revisionId": item["revisionId"], "recordDigest": item["recordDigest"]}
                for item in revisions
            ],
            "headRevisionId": revisions[-1]["revisionId"],
            "headRecordDigest": revisions[-1]["recordDigest"], "ledgerRowsChanged": 0,
            "deterministic": before == after, "externalEvidenceRevalidationPerformed": False,
            "canonMutationPerformed": False, "acceptedHeadMutationPerformed": False,
            "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def _ticket_chain(self, ticket_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = self.db.one("SELECT * FROM world_system_conflict_tickets WHERE id=?", (ticket_id,))
        if row is None:
            raise KeyError(ticket_id)
        ticket = self._stored_ticket(row)
        reviews = [
            self._stored_review(item)
            for item in self.db.all(
                "SELECT * FROM world_system_ticket_reviews WHERE ticket_id=? ORDER BY sequence", (ticket_id,)
            )
        ]
        parent_id = None
        parent_digest = None
        status = "open"
        for sequence, review in enumerate(reviews, start=1):
            if review["sequence"] != sequence or (
                review["parentReviewId"], review["parentReviewDigest"]
            ) != (parent_id, parent_digest):
                raise WorldSystemsError("world_systems_store_tampered", "ticket review chain is invalid")
            status = _resulting_status(status, review["decision"])
            if review["resultingStatus"] != status:
                raise WorldSystemsError("world_systems_store_tampered", "ticket review status drifted")
            parent_id, parent_digest = review["reviewId"], review["recordDigest"]
        return ticket, reviews

    def ticket_projection(self, ticket_id: str) -> dict[str, Any]:
        ticket, reviews = self._ticket_chain(_identifier(ticket_id, "ticketId"))
        result = {
            "schemaVersion": "hapa.world-system-ticket-projection.v1", "ticket": ticket,
            "currentStatus": reviews[-1]["resultingStatus"] if reviews else "open",
            "reviewCount": len(reviews), "latestReview": _copy(reviews[-1]) if reviews else None,
            "reviews": _copy(reviews), "authority": _copy(REVIEW_AUTHORITY), "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def review_ticket(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_ticket_review_request(value)
        ticket, reviews = self._ticket_chain(request["ticketId"])
        existing = self.db.one(
            "SELECT * FROM world_system_ticket_reviews WHERE ticket_id=? AND idempotency_key=?",
            (request["ticketId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise WorldSystemsError("world_systems_idempotency_conflict", "review idempotency key binds another request")
            return {"review": self._stored_review(existing), "eventId": existing["event_id"], "idempotentReplay": True}
        current = reviews[-1] if reviews else None
        if (
            request["expectedParentReviewId"], request["expectedParentReviewDigest"]
        ) != (
            current["reviewId"] if current else None, current["recordDigest"] if current else None,
        ):
            raise WorldSystemsError("world_systems_review_stale_parent", "ticket review parent is stale")
        status = _resulting_status(current["resultingStatus"] if current else "open", request["decision"])
        record = _review_record(request, ticket, len(reviews) + 1, status)
        try:
            with self.db.transaction() as connection:
                idempotent = self._one(
                    connection,
                    "SELECT * FROM world_system_ticket_reviews WHERE ticket_id=? AND idempotency_key=?",
                    (request["ticketId"], request["idempotencyKey"]),
                )
                if idempotent is not None:
                    if idempotent["request_digest"] != request["requestDigest"]:
                        raise WorldSystemsError(
                            "world_systems_idempotency_conflict",
                            "review idempotency key binds another request",
                        )
                    return {
                        "review": self._stored_review(idempotent),
                        "eventId": idempotent["event_id"],
                        "idempotentReplay": True,
                    }
                tail = self._one(
                    connection, "SELECT * FROM world_system_ticket_reviews WHERE ticket_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["ticketId"],),
                )
                if (
                    request["expectedParentReviewId"], request["expectedParentReviewDigest"]
                ) != (
                    tail["review_id"] if tail else None, tail["record_digest"] if tail else None,
                ):
                    raise WorldSystemsError("world_systems_review_stale_parent", "ticket review lost a concurrency race")
                event_id = self.db.append_event(
                    "world-systems.conflict-reviewed", "world-system-conflict", ticket["ticketId"],
                    {
                        "modelId": ticket["modelId"], "modelRevisionId": ticket["modelRevisionId"],
                        "reviewId": record["reviewId"], "decision": record["decision"],
                        "resultingStatus": record["resultingStatus"], "worldModelMutationPerformed": False,
                        "canonMutationPerformed": False, "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=record["actorId"], causation_id=request["requestId"],
                    correlation_id=ticket["modelId"], connection=connection,
                )
                connection.execute(
                    """INSERT INTO world_system_ticket_reviews(
                       review_id,ticket_id,model_id,model_revision_id,sequence,parent_review_id,
                       parent_review_digest,decision,resulting_status,idempotency_key,request_digest,
                       record_json,record_digest,event_id,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["reviewId"], record["ticketId"], record["modelId"], record["modelRevisionId"],
                        record["sequence"], record["parentReviewId"], record["parentReviewDigest"],
                        record["decision"], record["resultingStatus"], record["request"]["idempotencyKey"],
                        record["request"]["requestDigest"], json_dump(record), record["recordDigest"],
                        event_id, record["actorId"], record["createdAt"],
                    ),
                )
            return {"review": _copy(record), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise WorldSystemsError("world_systems_review_stale_parent", "ticket review lost a concurrency race") from error


class WorldSystemsService:
    """Thin integration boundary for later UI/API/CLI wiring."""

    def __init__(self, db: Database, source_registry: SourceRegistry | None = None):
        self.store = WorldSystemsStore(db, source_registry)

    def append(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.append(request)

    def get(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        return self.store.get(project_id, model_id, revision_id)

    def projection(self, project_id: str, model_id: str, revision_id: str | None = None, **filters: Any) -> dict[str, Any]:
        return self.store.projection(project_id, model_id, revision_id, **filters)

    def review_ticket(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.review_ticket(request)

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        return self.store.replay(project_id, model_id)


__all__ = [
    "ASSUMPTION_SCHEMA_VERSION", "AUTHORITY", "CLAIM_SCHEMA_VERSION", "DELAY_SCHEMA_VERSION",
    "EDGE_SCHEMA_VERSION", "EVIDENCE_SCHEMA_VERSION", "FLOW_SCHEMA_VERSION", "LOOP_SCHEMA_VERSION",
    "MEASURE_SCHEMA_VERSION", "MENTAL_MODEL_SCHEMA_VERSION", "OBJECT_SCHEMA_VERSION",
    "PROVENANCE_SCHEMA_VERSION", "RELEVANCE_SCHEMA_VERSION", "REVIEW_AUTHORITY", "STOCK_SCHEMA_VERSION",
    "TEMPORAL_BINDING_SCHEMA_VERSION", "TEMPORAL_POINT_SCHEMA_VERSION", "TRUTH_BOUNDARY",
    "WorldSystemsError", "StaleWorldSystemsRevisionError", "WorldSystemsService", "WorldSystemsStore",
    "build_append_request", "build_ticket_review_request", "compute_conflicts", "seal_assumption",
    "seal_delay", "seal_feedback_loop", "seal_flow", "seal_measure", "seal_mental_model",
    "seal_provenance", "seal_relevance", "seal_stock", "seal_system_edge", "seal_world_claim",
    "seal_world_object", "validate_append_request", "validate_conflict_ticket", "validate_ticket_review",
]
