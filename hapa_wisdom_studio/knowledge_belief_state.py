from __future__ import annotations

import copy
import hashlib
import math
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .character_coreference import CharacterCoreferenceStore
from .db import Database, json_dump, json_load
from .temporal_model import AUTHORITY as TEMPORAL_AUTHORITY
from .temporal_model import TemporalModelStore


STORE_VERSION = "hapa-knowledge-belief-state-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.knowledge-belief-state-append-request.v1"
REVISION_SCHEMA_VERSION = "hapa.knowledge-belief-state-revision.v1"
IDENTITY_SCHEMA_VERSION = "hapa.knowledge-character-identity-binding.v1"
TEMPORAL_BINDING_SCHEMA_VERSION = "hapa.knowledge-temporal-model-binding.v1"
TEMPORAL_POINT_SCHEMA_VERSION = "hapa.knowledge-temporal-point.v1"
PROVENANCE_SCHEMA_VERSION = "hapa.knowledge-claim-provenance.v1"
CLAIM_SCHEMA_VERSION = "hapa.knowledge-claim.v1"
PERSPECTIVE_SCHEMA_VERSION = "hapa.knowledge-perspective.v1"
ACCESS_SCHEMA_VERSION = "hapa.knowledge-access-state.v1"
TICKET_SCHEMA_VERSION = "hapa.knowledge-state-conflict-ticket.v1"
REVIEW_REQUEST_SCHEMA_VERSION = "hapa.knowledge-state-ticket-review-request.v1"
REVIEW_SCHEMA_VERSION = "hapa.knowledge-state-ticket-review.v1"
PROJECTION_SCHEMA_VERSION = "hapa.knowledge-state-projection.v1"
IRONY_SCHEMA_VERSION = "hapa.dramatic-irony-query.v1"
REPLAY_SCHEMA_VERSION = "hapa.knowledge-belief-state-replay.v1"

MAX_IDENTITIES = 1_000
MAX_CLAIMS = 25_000
MAX_ACCESS_STATES = 100_000
MAX_SOURCE_REFS = 256

ACTOR_KINDS = ("human", "system", "agent", "provider-model")
CLAIM_TYPES = (
    "fact", "identity", "intent", "plan", "history", "world-rule",
    "relationship", "location", "causality", "other",
)
CLAIM_TRUTH_STATUSES = (
    "source-supported", "source-contradicted", "conflicting", "unknown",
    "human-stipulated-not-canon", "provider-hypothesis-not-canon",
)
EVIDENCE_STATUSES = ("supported", "contradicting", "mixed", "insufficient")
PERSPECTIVE_KINDS = ("narrator", "focalizer", "character", "reader")
STATE_KINDS = ("knowledge", "belief", "secret", "lie", "memory")
EPISTEMIC_STATUSES = (
    "knows", "unaware", "believes", "suspects", "doubts", "denies",
    "withholds", "communicates-as-true", "remembers", "forgotten",
)
ASSERTION_STATUSES = (
    "source-supported", "provider-hypothesis-not-canon",
    "human-stipulated-not-canon", "conflicting", "unknown",
)
CHANGE_CLASSES = ("initial", "patch", "minor", "major")
CONFLICT_TYPES = (
    "simultaneous-state-contradiction", "knowledge-truth-conflict",
    "memory-continuity-conflict", "knowledge-regression-conflict",
    "secret-access-conflict", "source-evidence-conflict",
)
REVIEW_DECISIONS = ("acknowledge", "resolve", "dismiss", "reopen")
REVIEW_STATUSES = ("open", "acknowledged", "resolved", "dismissed")

STATE_STATUS_RULES = {
    "knowledge": {"knows", "unaware"},
    "belief": {"believes", "suspects", "doubts", "denies"},
    "secret": {"withholds"},
    "lie": {"communicates-as-true"},
    "memory": {"remembers", "forgotten"},
}

AUTHORITY = {
    "layer": "narrative-epistemic-analysis-candidate",
    "canonStatus": "not-canon",
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "storyObjectMutationPerformed": False,
    "coreferenceMutationPerformed": False,
    "temporalModelMutationPerformed": False,
    "empathyInferenceAllowed": False,
    "lieDetectionAllowed": False,
    "ticketReviewMayMutateState": False,
    "promotionAllowed": False,
}

REVIEW_AUTHORITY = {
    "scope": "knowledge-state-conflict-ticket-only",
    "stateMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "resolutionIsStoryTruth": False,
}

TRUTH_BOUNDARY = (
    "This model records attributed narrative claims about access, belief, memory, secrecy, and explicitly "
    "human-authored deceptive intent. It does not read minds, infer empathy, detect lies, establish canon, "
    "or alter Character objects, coreference, temporal history, manuscript text, or the accepted head."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_STABLE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class KnowledgeStateError(ValueError):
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
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class StaleKnowledgeRevisionError(KnowledgeStateError):
    def __init__(self, message: str = "knowledge-state parent binding is stale"):
        super().__init__("knowledge_state_stale_parent", message)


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
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be an object", status=400
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missing": missing, "extra": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            f"{label} must be a bounded portable identifier",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    return None if value is None else _identifier(value, label)


def _stable_key(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _STABLE_KEY_RE.fullmatch(value):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            f"{label} must be a lowercase stable key",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    return None if value is None else _digest(value, label)


def _text(value: Any, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            f"{label} must be bounded non-empty text",
            status=400,
        )
    return value.strip()


def _nullable_text(value: Any, label: str, maximum: int = 200) -> str | None:
    return None if value is None else _text(value, label, maximum)


def _timestamp(value: Any, label: str) -> str:
    text = _text(value, label, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be an ISO date-time", status=400
        ) from error
    if parsed.tzinfo is None:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must include a timezone", status=400
        )
    return text


def _confidence(value: Any, label: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0 <= float(value) <= 1
    ):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be between zero and one", status=400
        )
    return float(value)


def _positive_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be a positive integer", status=400
        )
    return value


def _id_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = MAX_SOURCE_REFS,
) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be a bounded identifier array", status=400
        )
    result = [_identifier(item, f"{label}[]") for item in value]
    if result != sorted(set(result)):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be unique and canonically ordered", status=400
        )
    return result


def _semver(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise KnowledgeStateError(
            "knowledge_state_input_invalid", f"{label} must be strict X.Y.Z semantic version", status=400
        )
    return value


def _expected_version(prior: str, change_class: str) -> str:
    major, minor, patch = (int(item) for item in prior.split("."))
    if change_class == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    if change_class == "major":
        return f"{major + 1}.0.0"
    raise KnowledgeStateError(
        "knowledge_state_version_invalid", "non-root revision must declare patch, minor, or major", status=400
    )


def seal_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "providerId",
            "providerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "methodId",
            "methodVersion", "createdAt", "truthBoundary",
            "empathyInferenceClaimed", "lieDetectionClaimed",
        },
        "provenance",
    )
    if item["schemaVersion"] != PROVENANCE_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "provenance schema is unsupported", status=400)
    item["actorId"] = _identifier(item["actorId"], "provenance.actorId")
    if item["actorKind"] not in ACTOR_KINDS:
        raise KnowledgeStateError("knowledge_state_input_invalid", "provenance actor kind is unsupported", status=400)
    item["invocationId"] = _nullable_identifier(item["invocationId"], "provenance.invocationId")
    for field in (
        "providerId", "providerVersion", "modelId", "modelVersion", "adapterId",
        "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _nullable_text(item[field], f"provenance.{field}")
    item["methodId"] = _identifier(item["methodId"], "provenance.methodId")
    item["methodVersion"] = _text(item["methodVersion"], "provenance.methodVersion", 100)
    item["createdAt"] = _timestamp(item["createdAt"], "provenance.createdAt")
    if (
        item["truthBoundary"] != "narrative-epistemic-claim-not-canon"
        or item["empathyInferenceClaimed"] is not False
        or item["lieDetectionClaimed"] is not False
    ):
        raise KnowledgeStateError(
            "knowledge_state_authority_forbidden",
            "provenance cannot claim empathy inference, lie detection, or canon authority",
            status=403,
        )
    if item["actorKind"] == "provider-model" and any(
        item[field] is None
        for field in ("invocationId", "providerId", "providerVersion", "modelId", "modelVersion")
    ):
        raise KnowledgeStateError(
            "knowledge_state_provenance_incomplete",
            "provider provenance requires exact invocation, provider, and model identity and versions",
            status=400,
        )
    item["provenanceDigest"] = _digest_document(item)
    return item


def validate_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "providerId",
            "providerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "methodId",
            "methodVersion", "createdAt", "truthBoundary",
            "empathyInferenceClaimed", "lieDetectionClaimed", "provenanceDigest",
        },
        "provenance",
    )
    supplied = _digest(item.pop("provenanceDigest"), "provenance.provenanceDigest")
    rebuilt = seal_provenance(item)
    if rebuilt["provenanceDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "provenance digest drifted")
    return rebuilt


def seal_identity_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "identityBindingId", "projectId",
            "coreferenceProjectionDigest", "coreferenceHeadResolutionId",
            "coreferenceHeadRecordDigest", "aliasIds", "characterObjectIds",
            "clusterId", "canonicalAliasId", "identityStatus",
        },
        "identityBinding",
    )
    if item["schemaVersion"] != IDENTITY_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "identity binding schema is unsupported", status=400)
    for field in ("identityBindingId", "projectId"):
        item[field] = _identifier(item[field], f"identityBinding.{field}")
    item["coreferenceProjectionDigest"] = _digest(
        item["coreferenceProjectionDigest"], "identityBinding.coreferenceProjectionDigest"
    )
    item["coreferenceHeadResolutionId"] = _nullable_identifier(
        item["coreferenceHeadResolutionId"], "identityBinding.coreferenceHeadResolutionId"
    )
    item["coreferenceHeadRecordDigest"] = _nullable_digest(
        item["coreferenceHeadRecordDigest"], "identityBinding.coreferenceHeadRecordDigest"
    )
    if (item["coreferenceHeadResolutionId"] is None) != (item["coreferenceHeadRecordDigest"] is None):
        raise KnowledgeStateError("knowledge_state_input_invalid", "coreference head ID and digest must be paired", status=400)
    item["aliasIds"] = _id_list(item["aliasIds"], "identityBinding.aliasIds", minimum=1, maximum=256)
    item["characterObjectIds"] = _id_list(
        item["characterObjectIds"], "identityBinding.characterObjectIds", minimum=1, maximum=256
    )
    item["clusterId"] = _nullable_identifier(item["clusterId"], "identityBinding.clusterId")
    item["canonicalAliasId"] = _identifier(item["canonicalAliasId"], "identityBinding.canonicalAliasId")
    if item["canonicalAliasId"] not in item["aliasIds"]:
        raise KnowledgeStateError("knowledge_state_identity_invalid", "canonical alias must belong to identity scope", status=400)
    allowed = {"resolved-coreference-cluster-not-canon", "singleton-alias-not-canon"}
    if item["identityStatus"] not in allowed:
        raise KnowledgeStateError("knowledge_state_identity_invalid", "identity status is unsupported", status=400)
    if (item["clusterId"] is None) != (item["identityStatus"] == "singleton-alias-not-canon"):
        raise KnowledgeStateError("knowledge_state_identity_invalid", "cluster status and cluster ID disagree", status=400)
    item["bindingDigest"] = _digest_document(item)
    return item


def validate_identity_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "identityBindingId", "projectId",
            "coreferenceProjectionDigest", "coreferenceHeadResolutionId",
            "coreferenceHeadRecordDigest", "aliasIds", "characterObjectIds",
            "clusterId", "canonicalAliasId", "identityStatus", "bindingDigest",
        },
        "identityBinding",
    )
    supplied = _digest(item.pop("bindingDigest"), "identityBinding.bindingDigest")
    rebuilt = seal_identity_binding(item)
    if rebuilt["bindingDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "identity binding digest drifted")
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
        raise KnowledgeStateError("knowledge_state_input_invalid", "temporal binding schema is unsupported", status=400)
    for field in ("projectId", "manuscriptVersionId", "temporalModelId", "temporalRevisionId"):
        item[field] = _identifier(item[field], f"temporalBinding.{field}")
    item["manuscriptDigest"] = _digest(item["manuscriptDigest"], "temporalBinding.manuscriptDigest")
    item["temporalModelVersion"] = _semver(item["temporalModelVersion"], "temporalBinding.temporalModelVersion")
    for field in ("temporalRecordDigest", "temporalIndexDigest", "authorityDigest"):
        item[field] = _digest(item[field], f"temporalBinding.{field}")
    item["bindingDigest"] = _digest_document(item)
    return item


def validate_temporal_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "projectId", "manuscriptVersionId", "manuscriptDigest",
            "temporalModelId", "temporalRevisionId", "temporalModelVersion",
            "temporalRecordDigest", "temporalIndexDigest", "authorityDigest", "bindingDigest",
        },
        "temporalBinding",
    )
    supplied = _digest(item.pop("bindingDigest"), "temporalBinding.bindingDigest")
    rebuilt = seal_temporal_binding(item)
    if rebuilt["bindingDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "temporal binding digest drifted")
    return rebuilt


def seal_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "temporalRevisionId", "temporalRecordDigest", "eventId",
            "eventDigest", "storyOrdinal", "occurrenceId", "occurrenceDigest",
            "discourseOrdinal", "hierarchyUnitIds", "sourceBindingIds",
        },
        "temporalPoint",
    )
    if item["schemaVersion"] != TEMPORAL_POINT_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "temporal point schema is unsupported", status=400)
    for field in ("temporalRevisionId", "eventId"):
        item[field] = _identifier(item[field], f"temporalPoint.{field}")
    for field in ("temporalRecordDigest", "eventDigest"):
        item[field] = _digest(item[field], f"temporalPoint.{field}")
    item["storyOrdinal"] = _positive_integer(item["storyOrdinal"], "temporalPoint.storyOrdinal")
    item["occurrenceId"] = _nullable_identifier(item["occurrenceId"], "temporalPoint.occurrenceId")
    item["occurrenceDigest"] = _nullable_digest(item["occurrenceDigest"], "temporalPoint.occurrenceDigest")
    if item["discourseOrdinal"] is not None:
        item["discourseOrdinal"] = _positive_integer(item["discourseOrdinal"], "temporalPoint.discourseOrdinal")
    if not (
        (item["occurrenceId"] is None and item["occurrenceDigest"] is None and item["discourseOrdinal"] is None)
        or (item["occurrenceId"] is not None and item["occurrenceDigest"] is not None and item["discourseOrdinal"] is not None)
    ):
        raise KnowledgeStateError(
            "knowledge_state_temporal_invalid",
            "occurrence ID, digest, and discourse ordinal must appear together",
            status=400,
        )
    item["hierarchyUnitIds"] = _id_list(
        item["hierarchyUnitIds"], "temporalPoint.hierarchyUnitIds", minimum=1, maximum=256
    )
    item["sourceBindingIds"] = _id_list(
        item["sourceBindingIds"], "temporalPoint.sourceBindingIds", minimum=1, maximum=256
    )
    item["pointDigest"] = _digest_document(item)
    return item


def validate_temporal_point(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "temporalRevisionId", "temporalRecordDigest", "eventId",
            "eventDigest", "storyOrdinal", "occurrenceId", "occurrenceDigest",
            "discourseOrdinal", "hierarchyUnitIds", "sourceBindingIds", "pointDigest",
        },
        "temporalPoint",
    )
    supplied = _digest(item.pop("pointDigest"), "temporalPoint.pointDigest")
    rebuilt = seal_temporal_point(item)
    if rebuilt["pointDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "temporal point digest drifted")
    return rebuilt


def seal_perspective(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "perspectiveId", "perspectiveKind", "identityBindingId"},
        "perspective",
    )
    if item["schemaVersion"] != PERSPECTIVE_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "perspective schema is unsupported", status=400)
    item["perspectiveId"] = _identifier(item["perspectiveId"], "perspective.perspectiveId")
    if item["perspectiveKind"] not in PERSPECTIVE_KINDS:
        raise KnowledgeStateError("knowledge_state_input_invalid", "perspective kind is unsupported", status=400)
    item["identityBindingId"] = _nullable_identifier(item["identityBindingId"], "perspective.identityBindingId")
    needs_identity = item["perspectiveKind"] in ("character", "focalizer")
    if needs_identity != (item["identityBindingId"] is not None):
        raise KnowledgeStateError(
            "knowledge_state_perspective_invalid",
            "character and focalizer perspectives require identity; narrator and reader do not",
            status=400,
        )
    item["perspectiveDigest"] = _digest_document(item)
    return item


def validate_perspective(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "perspectiveId", "perspectiveKind", "identityBindingId", "perspectiveDigest"},
        "perspective",
    )
    supplied = _digest(item.pop("perspectiveDigest"), "perspective.perspectiveDigest")
    rebuilt = seal_perspective(item)
    if rebuilt["perspectiveDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "perspective digest drifted")
    return rebuilt


def seal_claim(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "claimId", "stableKey", "claimType", "proposition",
            "truthStatus", "evidenceStatus", "confidence", "sourceBindingIds", "provenance",
        },
        "claim",
    )
    if item["schemaVersion"] != CLAIM_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "claim schema is unsupported", status=400)
    item["claimId"] = _identifier(item["claimId"], "claim.claimId")
    item["stableKey"] = _stable_key(item["stableKey"], "claim.stableKey")
    if item["claimType"] not in CLAIM_TYPES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "claim type is unsupported", status=400)
    item["proposition"] = _text(item["proposition"], "claim.proposition", 1_000)
    if item["truthStatus"] not in CLAIM_TRUTH_STATUSES or item["evidenceStatus"] not in EVIDENCE_STATUSES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "claim truth or evidence status is unsupported", status=400)
    item["confidence"] = _confidence(item["confidence"], "claim.confidence")
    item["sourceBindingIds"] = _id_list(
        item["sourceBindingIds"], "claim.sourceBindingIds", minimum=1, maximum=MAX_SOURCE_REFS
    )
    item["provenance"] = validate_provenance(item["provenance"])
    item["claimDigest"] = _digest_document(item)
    return item


def validate_claim(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "claimId", "stableKey", "claimType", "proposition",
            "truthStatus", "evidenceStatus", "confidence", "sourceBindingIds",
            "provenance", "claimDigest",
        },
        "claim",
    )
    supplied = _digest(item.pop("claimDigest"), "claim.claimDigest")
    rebuilt = seal_claim(item)
    if rebuilt["claimDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "claim digest drifted")
    return rebuilt


def seal_access_state(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "accessId", "claimId", "perspective", "stateKind",
            "epistemicStatus", "effectiveAt", "assertionStatus", "confidence",
            "sourceBindingIds", "intentAttestation", "provenance",
        },
        "accessState",
    )
    if item["schemaVersion"] != ACCESS_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "access-state schema is unsupported", status=400)
    for field in ("accessId", "claimId"):
        item[field] = _identifier(item[field], f"accessState.{field}")
    item["perspective"] = validate_perspective(item["perspective"])
    if item["stateKind"] not in STATE_KINDS or item["epistemicStatus"] not in EPISTEMIC_STATUSES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "access state kind or status is unsupported", status=400)
    if item["epistemicStatus"] not in STATE_STATUS_RULES[item["stateKind"]]:
        raise KnowledgeStateError(
            "knowledge_state_epistemic_invalid",
            "epistemic status is not valid for this state kind",
            status=400,
        )
    item["effectiveAt"] = validate_temporal_point(item["effectiveAt"])
    if item["perspective"]["perspectiveKind"] != "character" and item["effectiveAt"]["occurrenceId"] is None:
        raise KnowledgeStateError(
            "knowledge_state_temporal_invalid",
            "narrator, reader, and focalizer access must bind a discourse occurrence",
            status=400,
        )
    if item["stateKind"] in ("secret", "lie") and item["perspective"]["perspectiveKind"] != "character":
        raise KnowledgeStateError(
            "knowledge_state_perspective_invalid",
            "secret and lie states must be explicitly attributed to a character",
            status=400,
        )
    if item["stateKind"] == "memory" and item["perspective"]["perspectiveKind"] not in ("character", "focalizer"):
        raise KnowledgeStateError(
            "knowledge_state_perspective_invalid",
            "memory state must be attributed to a character or focalizer identity",
            status=400,
        )
    if item["assertionStatus"] not in ASSERTION_STATUSES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "access assertion status is unsupported", status=400)
    item["confidence"] = _confidence(item["confidence"], "accessState.confidence")
    item["sourceBindingIds"] = _id_list(
        item["sourceBindingIds"], "accessState.sourceBindingIds", minimum=1, maximum=MAX_SOURCE_REFS
    )
    item["intentAttestation"] = _nullable_text(item["intentAttestation"], "accessState.intentAttestation", 200)
    item["provenance"] = validate_provenance(item["provenance"])
    if item["stateKind"] == "lie":
        if (
            item["intentAttestation"] != "explicit-human-authored-deception-not-detection"
            or item["provenance"]["actorKind"] != "human"
        ):
            raise KnowledgeStateError(
                "knowledge_state_lie_detection_forbidden",
                "a lie state requires explicit human-authored deceptive intent and cannot be inferred",
                status=403,
            )
    elif item["intentAttestation"] is not None:
        raise KnowledgeStateError(
            "knowledge_state_input_invalid",
            "intent attestation is reserved for explicit human-authored lie state",
            status=400,
        )
    item["accessDigest"] = _digest_document(item)
    return item


def validate_access_state(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "accessId", "claimId", "perspective", "stateKind",
            "epistemicStatus", "effectiveAt", "assertionStatus", "confidence",
            "sourceBindingIds", "intentAttestation", "provenance", "accessDigest",
        },
        "accessState",
    )
    supplied = _digest(item.pop("accessDigest"), "accessState.accessDigest")
    rebuilt = seal_access_state(item)
    if rebuilt["accessDigest"] != supplied:
        raise KnowledgeStateError("knowledge_state_digest_drift", "access-state digest drifted")
    return rebuilt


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
    identity_bindings: Sequence[Mapping[str, Any]],
    claims: Sequence[Mapping[str, Any]],
    access_states: Sequence[Mapping[str, Any]],
    compiler_provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
    authority: Mapping[str, Any] = AUTHORITY,
) -> dict[str, Any]:
    request = {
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
        "acceptedHead": {
            "manuscriptVersionId": accepted_head_version_id,
            "manuscriptDigest": accepted_head_digest,
        },
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "temporalBinding": validate_temporal_binding(temporal_binding),
        "identityBindings": sorted(
            (validate_identity_binding(item) for item in identity_bindings),
            key=lambda item: item["identityBindingId"],
        ),
        "claims": sorted(
            (validate_claim(item) for item in claims), key=lambda item: item["claimId"]
        ),
        "accessStates": sorted(
            (validate_access_state(item) for item in access_states), key=lambda item: item["accessId"]
        ),
        "compilerProvenance": validate_provenance(compiler_provenance),
        "authority": _copy(dict(authority)),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_append_request(request)


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "requestId", "idempotencyKey", "modelId", "revisionId",
            "modelVersion", "changeClass", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "acceptedHead", "expectedParentRevisionId",
            "expectedParentRecordDigest", "temporalBinding", "identityBindings",
            "claims", "accessStates", "compilerProvenance", "authority", "actorId",
            "createdAt", "requestDigest",
        },
        "appendRequest",
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "append-request schema is unsupported", status=400)
    for field in (
        "requestId", "idempotencyKey", "modelId", "revisionId", "projectId",
        "manuscriptVersionId", "actorId",
    ):
        request[field] = _identifier(request[field], f"appendRequest.{field}")
    request["modelVersion"] = _semver(request["modelVersion"], "appendRequest.modelVersion")
    if request["changeClass"] not in CHANGE_CLASSES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "change class is unsupported", status=400)
    request["manuscriptDigest"] = _digest(request["manuscriptDigest"], "appendRequest.manuscriptDigest")
    head = _closed(
        request["acceptedHead"], {"manuscriptVersionId", "manuscriptDigest"}, "appendRequest.acceptedHead"
    )
    head["manuscriptVersionId"] = _identifier(head["manuscriptVersionId"], "appendRequest.acceptedHead.manuscriptVersionId")
    head["manuscriptDigest"] = _digest(head["manuscriptDigest"], "appendRequest.acceptedHead.manuscriptDigest")
    request["acceptedHead"] = head
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"], "appendRequest.expectedParentRevisionId"
    )
    request["expectedParentRecordDigest"] = _nullable_digest(
        request["expectedParentRecordDigest"], "appendRequest.expectedParentRecordDigest"
    )
    if (request["expectedParentRevisionId"] is None) != (request["expectedParentRecordDigest"] is None):
        raise KnowledgeStateError("knowledge_state_input_invalid", "parent ID and digest must appear together", status=400)
    if request["changeClass"] == "initial":
        if request["modelVersion"] != "1.0.0" or request["expectedParentRevisionId"] is not None:
            raise KnowledgeStateError(
                "knowledge_state_version_invalid", "root must be initial 1.0.0 with no parent", status=400
            )
    elif request["expectedParentRevisionId"] is None:
        raise KnowledgeStateError(
            "knowledge_state_version_invalid", "non-root revision requires exact parent", status=400
        )
    request["temporalBinding"] = validate_temporal_binding(request["temporalBinding"])
    if (
        request["temporalBinding"]["projectId"] != request["projectId"]
        or request["temporalBinding"]["manuscriptVersionId"] != request["manuscriptVersionId"]
        or request["temporalBinding"]["manuscriptDigest"] != request["manuscriptDigest"]
    ):
        raise KnowledgeStateError(
            "knowledge_state_cross_project_reference",
            "temporal binding must match the request project and manuscript",
            status=400,
        )
    if not isinstance(request["identityBindings"], list) or not 1 <= len(request["identityBindings"]) <= MAX_IDENTITIES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "identity bindings must be bounded and non-empty", status=400)
    request["identityBindings"] = [
        validate_identity_binding(item) for item in request["identityBindings"]
    ]
    identity_ids = [item["identityBindingId"] for item in request["identityBindings"]]
    if identity_ids != sorted(set(identity_ids)):
        raise KnowledgeStateError("knowledge_state_input_invalid", "identity bindings must be unique and ordered", status=400)
    if any(item["projectId"] != request["projectId"] for item in request["identityBindings"]):
        raise KnowledgeStateError("knowledge_state_cross_project_reference", "identity binding crosses project boundary", status=400)
    if not isinstance(request["claims"], list) or not 1 <= len(request["claims"]) <= MAX_CLAIMS:
        raise KnowledgeStateError("knowledge_state_input_invalid", "claims must be bounded and non-empty", status=400)
    request["claims"] = [validate_claim(item) for item in request["claims"]]
    claim_ids = [item["claimId"] for item in request["claims"]]
    stable_keys = [item["stableKey"] for item in request["claims"]]
    if claim_ids != sorted(set(claim_ids)) or len(stable_keys) != len(set(stable_keys)):
        raise KnowledgeStateError("knowledge_state_input_invalid", "claims must have unique ordered IDs and stable keys", status=400)
    if not isinstance(request["accessStates"], list) or not 1 <= len(request["accessStates"]) <= MAX_ACCESS_STATES:
        raise KnowledgeStateError("knowledge_state_input_invalid", "access states must be bounded and non-empty", status=400)
    request["accessStates"] = [validate_access_state(item) for item in request["accessStates"]]
    access_ids = [item["accessId"] for item in request["accessStates"]]
    if access_ids != sorted(set(access_ids)):
        raise KnowledgeStateError("knowledge_state_input_invalid", "access states must have unique ordered IDs", status=400)
    identity_set = set(identity_ids)
    claim_set = set(claim_ids)
    used_identities: set[str] = set()
    used_claims: set[str] = set()
    for access in request["accessStates"]:
        if access["claimId"] not in claim_set:
            raise KnowledgeStateError("knowledge_state_endpoint_unknown", "access state claim is unknown", status=400)
        used_claims.add(access["claimId"])
        identity_id = access["perspective"]["identityBindingId"]
        if identity_id is not None:
            if identity_id not in identity_set:
                raise KnowledgeStateError("knowledge_state_endpoint_unknown", "perspective identity is unknown", status=400)
            used_identities.add(identity_id)
        point = access["effectiveAt"]
        if (
            point["temporalRevisionId"] != request["temporalBinding"]["temporalRevisionId"]
            or point["temporalRecordDigest"] != request["temporalBinding"]["temporalRecordDigest"]
        ):
            raise KnowledgeStateError("knowledge_state_temporal_invalid", "access point crosses temporal revision", status=400)
    if used_claims != claim_set:
        raise KnowledgeStateError("knowledge_state_orphan_claim", "every claim must be used by an access state", status=400)
    if used_identities != identity_set:
        raise KnowledgeStateError("knowledge_state_orphan_identity", "every identity binding must be used", status=400)
    request["compilerProvenance"] = validate_provenance(request["compilerProvenance"])
    if request["compilerProvenance"]["actorId"] != request["actorId"]:
        raise KnowledgeStateError("knowledge_state_provenance_mismatch", "compiler actor does not match request actor", status=400)
    if request["authority"] != AUTHORITY:
        raise KnowledgeStateError(
            "knowledge_state_authority_forbidden",
            "knowledge-state analysis cannot mutate canon, head, Story Objects, coreference, or temporal history",
            status=403,
        )
    request["createdAt"] = _timestamp(request["createdAt"], "appendRequest.createdAt")
    supplied = _digest(request["requestDigest"], "appendRequest.requestDigest")
    if supplied != _sealed_digest(request, "requestDigest"):
        raise KnowledgeStateError("knowledge_state_digest_drift", "append request digest drifted")
    return request


def _ticket(
    request: Mapping[str, Any],
    conflict_type: str,
    severity: str,
    *,
    claim_ids: Sequence[str] = (),
    access_ids: Sequence[str] = (),
    identity_binding_ids: Sequence[str] = (),
    event_ids: Sequence[str] = (),
    source_binding_ids: Sequence[str] = (),
    observation_codes: Sequence[str],
) -> dict[str, Any]:
    facts = {
        "claimIds": sorted(set(claim_ids)),
        "accessIds": sorted(set(access_ids)),
        "identityBindingIds": sorted(set(identity_binding_ids)),
        "eventIds": sorted(set(event_ids)),
        "sourceBindingIds": sorted(set(source_binding_ids)),
        "observationCodes": sorted(set(observation_codes)),
    }
    material = {
        "modelId": request["modelId"],
        "revisionId": request["revisionId"],
        "conflictType": conflict_type,
        "facts": facts,
    }
    ticket = {
        "schemaVersion": TICKET_SCHEMA_VERSION,
        "ticketId": f"knowledge-ticket-{_digest_document(material)[:24]}",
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
    ticket["ticketDigest"] = _sealed_digest(ticket, "ticketDigest")
    return validate_conflict_ticket(ticket)


def validate_conflict_ticket(value: Mapping[str, Any]) -> dict[str, Any]:
    ticket = _closed(
        value,
        {
            "schemaVersion", "ticketId", "modelId", "modelRevisionId", "projectId",
            "manuscriptVersionId", "conflictType", "severity", "summaryCode", "facts",
            "statusAtCreation", "reviewRequired", "reviewRoute", "autoResolutionAllowed",
            "authority", "ticketDigest",
        },
        "conflictTicket",
    )
    if ticket["schemaVersion"] != TICKET_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_store_tampered", "ticket schema is unsupported")
    for field in ("ticketId", "modelId", "modelRevisionId", "projectId", "manuscriptVersionId"):
        ticket[field] = _identifier(ticket[field], f"conflictTicket.{field}")
    if ticket["conflictType"] not in CONFLICT_TYPES or ticket["summaryCode"] != ticket["conflictType"]:
        raise KnowledgeStateError("knowledge_state_store_tampered", "ticket conflict type is invalid")
    if ticket["severity"] not in ("warning", "error"):
        raise KnowledgeStateError("knowledge_state_store_tampered", "ticket severity is invalid")
    facts = _closed(
        ticket["facts"],
        {
            "claimIds", "accessIds", "identityBindingIds", "eventIds",
            "sourceBindingIds", "observationCodes",
        },
        "conflictTicket.facts",
    )
    for field in ("claimIds", "accessIds", "identityBindingIds", "eventIds", "sourceBindingIds"):
        facts[field] = _id_list(facts[field], f"conflictTicket.facts.{field}", maximum=MAX_SOURCE_REFS)
    facts["observationCodes"] = _id_list(
        facts["observationCodes"], "conflictTicket.facts.observationCodes", minimum=1, maximum=64
    )
    ticket["facts"] = facts
    if (
        ticket["statusAtCreation"] != "open"
        or ticket["reviewRequired"] is not True
        or ticket["reviewRoute"] != "human:creative-director"
        or ticket["autoResolutionAllowed"] is not False
        or ticket["authority"] != REVIEW_AUTHORITY
    ):
        raise KnowledgeStateError("knowledge_state_store_tampered", "ticket review boundary drifted")
    supplied = _digest(ticket["ticketDigest"], "conflictTicket.ticketDigest")
    if supplied != _sealed_digest(ticket, "ticketDigest"):
        raise KnowledgeStateError("knowledge_state_digest_drift", "ticket digest drifted")
    return ticket


def _access_axis(access: Mapping[str, Any]) -> int:
    if access["perspective"]["perspectiveKind"] == "character":
        return int(access["effectiveAt"]["storyOrdinal"])
    return int(access["effectiveAt"]["discourseOrdinal"])


def compute_conflicts(
    request: Mapping[str, Any], temporal_record: Mapping[str, Any]
) -> list[dict[str, Any]]:
    claims = {item["claimId"]: item for item in request["claims"]}
    accesses = request["accessStates"]
    conflicting_sources = {
        item["sourceBindingId"]
        for item in temporal_record["sourceBindings"]
        if item["truthStatus"] == "conflicting"
    }
    tickets: dict[str, dict[str, Any]] = {}

    def add(ticket: dict[str, Any]) -> None:
        tickets[ticket["ticketId"]] = ticket

    simultaneous: dict[tuple[str, str, str, str, str | None], list[Mapping[str, Any]]] = defaultdict(list)
    for access in accesses:
        point = access["effectiveAt"]
        simultaneous[(
            access["perspective"]["perspectiveId"], access["claimId"], access["stateKind"],
            point["eventId"], point["occurrenceId"],
        )].append(access)
    for group in simultaneous.values():
        if len({item["epistemicStatus"] for item in group}) > 1:
            add(_ticket(
                request, "simultaneous-state-contradiction", "error",
                claim_ids=[group[0]["claimId"]],
                access_ids=[item["accessId"] for item in group],
                identity_binding_ids=[
                    item["perspective"]["identityBindingId"] for item in group
                    if item["perspective"]["identityBindingId"] is not None
                ],
                event_ids=[group[0]["effectiveAt"]["eventId"]],
                source_binding_ids=[source for item in group for source in item["sourceBindingIds"]],
                observation_codes=["same-perspective-claim-kind-and-point-has-incompatible-statuses"],
            ))

    for access in accesses:
        claim = claims[access["claimId"]]
        if (
            access["stateKind"] in ("knowledge", "memory")
            and access["epistemicStatus"] in ("knows", "remembers")
            and claim["truthStatus"] in ("source-contradicted", "conflicting")
        ):
            add(_ticket(
                request, "knowledge-truth-conflict", "warning",
                claim_ids=[claim["claimId"]], access_ids=[access["accessId"]],
                identity_binding_ids=[access["perspective"]["identityBindingId"]]
                if access["perspective"]["identityBindingId"] else [],
                event_ids=[access["effectiveAt"]["eventId"]],
                source_binding_ids=sorted(set(claim["sourceBindingIds"] + access["sourceBindingIds"])),
                observation_codes=["attributed-knowledge-cites-contradicted-or-conflicting-claim"],
            ))

    histories: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for access in accesses:
        histories[(access["perspective"]["perspectiveId"], access["claimId"])].append(access)
    for group in histories.values():
        ordered = sorted(group, key=lambda item: (_access_axis(item), item["accessId"]))
        prior_awareness: list[Mapping[str, Any]] = []
        prior_knows: Mapping[str, Any] | None = None
        for access in ordered:
            status = access["epistemicStatus"]
            if access["stateKind"] == "memory" and status == "forgotten" and not prior_awareness:
                add(_ticket(
                    request, "memory-continuity-conflict", "warning",
                    claim_ids=[access["claimId"]], access_ids=[access["accessId"]],
                    identity_binding_ids=[access["perspective"]["identityBindingId"]]
                    if access["perspective"]["identityBindingId"] else [],
                    event_ids=[access["effectiveAt"]["eventId"]],
                    source_binding_ids=access["sourceBindingIds"],
                    observation_codes=["forgotten-state-has-no-prior-knows-or-remembers-state"],
                ))
            if access["stateKind"] == "knowledge" and status == "unaware" and prior_knows is not None:
                intervening_forgetting = any(
                    item["stateKind"] == "memory"
                    and item["epistemicStatus"] == "forgotten"
                    and _access_axis(prior_knows) <= _access_axis(item) <= _access_axis(access)
                    for item in ordered
                )
                if not intervening_forgetting:
                    add(_ticket(
                        request, "knowledge-regression-conflict", "warning",
                        claim_ids=[access["claimId"]],
                        access_ids=[prior_knows["accessId"], access["accessId"]],
                        identity_binding_ids=[access["perspective"]["identityBindingId"]]
                        if access["perspective"]["identityBindingId"] else [],
                        event_ids=[prior_knows["effectiveAt"]["eventId"], access["effectiveAt"]["eventId"]],
                        source_binding_ids=sorted(set(
                            prior_knows["sourceBindingIds"] + access["sourceBindingIds"]
                        )),
                        observation_codes=["known-to-unaware-transition-lacks-explicit-forgetting-state"],
                    ))
            if status in ("knows", "remembers"):
                prior_awareness.append(access)
            if access["stateKind"] == "knowledge" and status == "knows":
                prior_knows = access

    point_states: dict[tuple[str, str, str, str | None], list[Mapping[str, Any]]] = defaultdict(list)
    for access in accesses:
        point = access["effectiveAt"]
        point_states[(
            access["perspective"]["perspectiveId"], access["claimId"],
            point["eventId"], point["occurrenceId"],
        )].append(access)
    for group in point_states.values():
        secret = next((item for item in group if item["stateKind"] == "secret"), None)
        unaware = next((item for item in group if item["stateKind"] == "knowledge" and item["epistemicStatus"] == "unaware"), None)
        if secret is not None and unaware is not None:
            add(_ticket(
                request, "secret-access-conflict", "error",
                claim_ids=[secret["claimId"]],
                access_ids=[secret["accessId"], unaware["accessId"]],
                identity_binding_ids=[secret["perspective"]["identityBindingId"]]
                if secret["perspective"]["identityBindingId"] else [],
                event_ids=[secret["effectiveAt"]["eventId"]],
                source_binding_ids=sorted(set(secret["sourceBindingIds"] + unaware["sourceBindingIds"])),
                observation_codes=["character-cannot-withhold-claim-while-explicitly-unaware-of-it"],
            ))

    for claim in claims.values():
        conflicting = sorted(set(claim["sourceBindingIds"]) & conflicting_sources)
        if conflicting:
            add(_ticket(
                request, "source-evidence-conflict", "warning",
                claim_ids=[claim["claimId"]], source_binding_ids=conflicting,
                observation_codes=["claim-cites-temporal-source-marked-conflicting"],
            ))
    for access in accesses:
        conflicting = sorted(set(access["sourceBindingIds"]) & conflicting_sources)
        if conflicting:
            add(_ticket(
                request, "source-evidence-conflict", "warning",
                claim_ids=[access["claimId"]], access_ids=[access["accessId"]],
                identity_binding_ids=[access["perspective"]["identityBindingId"]]
                if access["perspective"]["identityBindingId"] else [],
                event_ids=[access["effectiveAt"]["eventId"]], source_binding_ids=conflicting,
                observation_codes=["access-state-cites-temporal-source-marked-conflicting"],
            ))
    return [tickets[ticket_id] for ticket_id in sorted(tickets)]


def build_ticket_review_request(
    *,
    review_id: str,
    idempotency_key: str,
    ticket_id: str,
    model_id: str,
    model_revision_id: str,
    model_record_digest: str,
    ticket_digest: str,
    expected_parent_review_id: str | None,
    expected_parent_review_digest: str | None,
    decision: str,
    rationale: str,
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REVIEW_REQUEST_SCHEMA_VERSION,
        "reviewId": review_id,
        "idempotencyKey": idempotency_key,
        "ticketId": ticket_id,
        "modelId": model_id,
        "modelRevisionId": model_revision_id,
        "modelRecordDigest": model_record_digest,
        "ticketDigest": ticket_digest,
        "expectedParentReviewId": expected_parent_review_id,
        "expectedParentReviewDigest": expected_parent_review_digest,
        "decision": decision,
        "rationale": rationale,
        "actorId": actor_id,
        "actorKind": "human",
        "createdAt": created_at,
        "authority": _copy(REVIEW_AUTHORITY),
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_ticket_review_request(request)


def validate_ticket_review_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "reviewId", "idempotencyKey", "ticketId", "modelId",
            "modelRevisionId", "modelRecordDigest", "ticketDigest",
            "expectedParentReviewId", "expectedParentReviewDigest", "decision",
            "rationale", "actorId", "actorKind", "createdAt", "authority", "requestDigest",
        },
        "ticketReviewRequest",
    )
    if request["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_input_invalid", "ticket-review schema is unsupported", status=400)
    for field in ("reviewId", "idempotencyKey", "ticketId", "modelId", "modelRevisionId", "actorId"):
        request[field] = _identifier(request[field], f"ticketReviewRequest.{field}")
    for field in ("modelRecordDigest", "ticketDigest"):
        request[field] = _digest(request[field], f"ticketReviewRequest.{field}")
    request["expectedParentReviewId"] = _nullable_identifier(
        request["expectedParentReviewId"], "ticketReviewRequest.expectedParentReviewId"
    )
    request["expectedParentReviewDigest"] = _nullable_digest(
        request["expectedParentReviewDigest"], "ticketReviewRequest.expectedParentReviewDigest"
    )
    if (request["expectedParentReviewId"] is None) != (request["expectedParentReviewDigest"] is None):
        raise KnowledgeStateError("knowledge_state_input_invalid", "review parent ID and digest must be paired", status=400)
    if request["decision"] not in REVIEW_DECISIONS:
        raise KnowledgeStateError("knowledge_state_input_invalid", "ticket-review decision is unsupported", status=400)
    request["rationale"] = _text(request["rationale"], "ticketReviewRequest.rationale", 4_000)
    if request["actorKind"] != "human" or (
        request["actorId"] != "human" and not request["actorId"].startswith("human:")
    ):
        raise KnowledgeStateError(
            "knowledge_state_human_review_required", "ticket review requires an explicit human actor", status=403
        )
    request["createdAt"] = _timestamp(request["createdAt"], "ticketReviewRequest.createdAt")
    if request["authority"] != REVIEW_AUTHORITY:
        raise KnowledgeStateError(
            "knowledge_state_authority_forbidden",
            "ticket review cannot mutate state, canon, head, or story truth",
            status=403,
        )
    supplied = _digest(request["requestDigest"], "ticketReviewRequest.requestDigest")
    if supplied != _sealed_digest(request, "requestDigest"):
        raise KnowledgeStateError("knowledge_state_digest_drift", "ticket-review request digest drifted")
    return request


def _resulting_review_status(current: str, decision: str) -> str:
    transitions = {
        ("open", "acknowledge"): "acknowledged",
        ("open", "resolve"): "resolved",
        ("open", "dismiss"): "dismissed",
        ("acknowledged", "resolve"): "resolved",
        ("acknowledged", "dismiss"): "dismissed",
        ("resolved", "reopen"): "open",
        ("dismissed", "reopen"): "open",
    }
    result = transitions.get((current, decision))
    if result is None:
        raise KnowledgeStateError(
            "knowledge_state_review_transition_invalid",
            f"review decision {decision} is invalid from {current}",
            status=400,
        )
    return result


def _review_record(request: Mapping[str, Any], sequence: int, resulting_status: str) -> dict[str, Any]:
    record = {
        "schemaVersion": REVIEW_SCHEMA_VERSION,
        "reviewId": request["reviewId"],
        "ticketId": request["ticketId"],
        "modelId": request["modelId"],
        "modelRevisionId": request["modelRevisionId"],
        "modelRecordDigest": request["modelRecordDigest"],
        "ticketDigest": request["ticketDigest"],
        "sequence": sequence,
        "parentReviewId": request["expectedParentReviewId"],
        "parentReviewDigest": request["expectedParentReviewDigest"],
        "decision": request["decision"],
        "resultingStatus": resulting_status,
        "rationale": request["rationale"],
        "actorId": request["actorId"],
        "actorKind": request["actorKind"],
        "createdAt": request["createdAt"],
        "authority": _copy(REVIEW_AUTHORITY),
        "request": {
            "schemaVersion": request["schemaVersion"],
            "idempotencyKey": request["idempotencyKey"],
            "requestDigest": request["requestDigest"],
        },
        "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_ticket_review(record)


def validate_ticket_review(value: Mapping[str, Any]) -> dict[str, Any]:
    record = _closed(
        value,
        {
            "schemaVersion", "reviewId", "ticketId", "modelId", "modelRevisionId",
            "modelRecordDigest", "ticketDigest", "sequence", "parentReviewId",
            "parentReviewDigest", "decision", "resultingStatus", "rationale", "actorId",
            "actorKind", "createdAt", "authority", "request", "recordDigest",
        },
        "ticketReview",
    )
    if record["schemaVersion"] != REVIEW_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review schema is unsupported")
    for field in ("reviewId", "ticketId", "modelId", "modelRevisionId", "actorId"):
        record[field] = _identifier(record[field], f"ticketReview.{field}")
    for field in ("modelRecordDigest", "ticketDigest"):
        record[field] = _digest(record[field], f"ticketReview.{field}")
    record["sequence"] = _positive_integer(record["sequence"], "ticketReview.sequence")
    record["parentReviewId"] = _nullable_identifier(record["parentReviewId"], "ticketReview.parentReviewId")
    record["parentReviewDigest"] = _nullable_digest(record["parentReviewDigest"], "ticketReview.parentReviewDigest")
    if (record["parentReviewId"] is None) != (record["parentReviewDigest"] is None):
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review parent is incomplete")
    if record["decision"] not in REVIEW_DECISIONS or record["resultingStatus"] not in REVIEW_STATUSES:
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review state is invalid")
    record["rationale"] = _text(record["rationale"], "ticketReview.rationale", 4_000)
    if record["actorKind"] != "human" or (
        record["actorId"] != "human" and not record["actorId"].startswith("human:")
    ):
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review lacks human attribution")
    record["createdAt"] = _timestamp(record["createdAt"], "ticketReview.createdAt")
    if record["authority"] != REVIEW_AUTHORITY:
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review authority drifted")
    identity = _closed(
        record["request"], {"schemaVersion", "idempotencyKey", "requestDigest"}, "ticketReview.request"
    )
    if identity["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise KnowledgeStateError("knowledge_state_store_tampered", "stored review request schema is unsupported")
    identity["idempotencyKey"] = _identifier(identity["idempotencyKey"], "ticketReview.request.idempotencyKey")
    identity["requestDigest"] = _digest(identity["requestDigest"], "ticketReview.request.requestDigest")
    record["request"] = identity
    supplied = _digest(record["recordDigest"], "ticketReview.recordDigest")
    if supplied != _sealed_digest(record, "recordDigest"):
        raise KnowledgeStateError("knowledge_state_digest_drift", "stored review digest drifted")
    return record


def _knowledge_index(request: Mapping[str, Any]) -> dict[str, Any]:
    by_perspective: dict[str, list[str]] = defaultdict(list)
    by_identity: dict[str, list[str]] = defaultdict(list)
    by_event: dict[str, list[str]] = defaultdict(list)
    counts = {kind: 0 for kind in STATE_KINDS}
    for access in request["accessStates"]:
        by_perspective[access["perspective"]["perspectiveId"]].append(access["accessId"])
        identity_id = access["perspective"]["identityBindingId"]
        if identity_id is not None:
            by_identity[identity_id].append(access["accessId"])
        by_event[access["effectiveAt"]["eventId"]].append(access["accessId"])
        counts[access["stateKind"]] += 1
    index = {
        "schemaVersion": "hapa.knowledge-state-index.v1",
        "byPerspective": [
            {"perspectiveId": key, "accessIds": sorted(values)}
            for key, values in sorted(by_perspective.items())
        ],
        "byIdentity": [
            {"identityBindingId": key, "accessIds": sorted(values)}
            for key, values in sorted(by_identity.items())
        ],
        "byEvent": [
            {"eventId": key, "accessIds": sorted(values)} for key, values in sorted(by_event.items())
        ],
        "stateCounts": {
            "knowledge": counts["knowledge"],
            "belief": counts["belief"],
            "secrets": counts["secret"],
            "lies": counts["lie"],
            "memories": counts["memory"],
        },
        "indexDigest": "",
    }
    index["indexDigest"] = _sealed_digest(index, "indexDigest")
    return index


def _model_record(
    request: Mapping[str, Any], sequence: int, temporal_record: Mapping[str, Any]
) -> dict[str, Any]:
    tickets = compute_conflicts(request, temporal_record)
    conflict_set = {
        "schemaVersion": "hapa.knowledge-state-conflict-set.v1",
        "ticketCount": len(tickets),
        "openAtCreationCount": len(tickets),
        "tickets": tickets,
        "conflictDigest": "",
    }
    conflict_set["conflictDigest"] = _sealed_digest(conflict_set, "conflictDigest")
    record = {
        "schemaVersion": REVISION_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "modelId": request["modelId"],
        "revisionId": request["revisionId"],
        "sequence": sequence,
        "modelVersion": request["modelVersion"],
        "changeClass": request["changeClass"],
        "parentRevisionId": request["expectedParentRevisionId"],
        "parentRecordDigest": request["expectedParentRecordDigest"],
        "projectId": request["projectId"],
        "manuscriptVersionId": request["manuscriptVersionId"],
        "manuscriptDigest": request["manuscriptDigest"],
        "acceptedHead": _copy(request["acceptedHead"]),
        "temporalBinding": _copy(request["temporalBinding"]),
        "identityBindings": _copy(request["identityBindings"]),
        "claims": _copy(request["claims"]),
        "accessStates": _copy(request["accessStates"]),
        "knowledgeIndex": _knowledge_index(request),
        "conflicts": conflict_set,
        "compilerProvenance": _copy(request["compilerProvenance"]),
        "authority": _copy(AUTHORITY),
        "truthBoundary": TRUTH_BOUNDARY,
        "request": {
            "schemaVersion": request["schemaVersion"],
            "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"],
            "requestDigest": request["requestDigest"],
        },
        "actorId": request["actorId"],
        "createdAt": request["createdAt"],
        "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return record


def _request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    identity = record["request"]
    return {
        "schemaVersion": identity["schemaVersion"],
        "requestId": identity["requestId"],
        "idempotencyKey": identity["idempotencyKey"],
        "modelId": record["modelId"],
        "revisionId": record["revisionId"],
        "modelVersion": record["modelVersion"],
        "changeClass": record["changeClass"],
        "projectId": record["projectId"],
        "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"],
        "acceptedHead": record["acceptedHead"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "temporalBinding": record["temporalBinding"],
        "identityBindings": record["identityBindings"],
        "claims": record["claims"],
        "accessStates": record["accessStates"],
        "compilerProvenance": record["compilerProvenance"],
        "authority": record["authority"],
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": identity["requestDigest"],
    }


class KnowledgeBeliefStateStore:
    """Append-only narrative epistemic state bound to exact identity and time projections."""

    def __init__(self, db: Database):
        self.db = db
        self.coreference = CharacterCoreferenceStore(db)
        self.temporal = TemporalModelStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS knowledge_state_models (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,manuscript_version_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_knowledge_state_models_project
              ON knowledge_state_models(project_id,manuscript_version_id,created_at);

            CREATE TABLE IF NOT EXISTS knowledge_state_revisions (
              revision_id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES knowledge_state_models(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              model_version TEXT NOT NULL,
              change_class TEXT NOT NULL CHECK(change_class IN ('initial','patch','minor','major')),
              parent_revision_id TEXT REFERENCES knowledge_state_revisions(revision_id),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_knowledge_state_root
              ON knowledge_state_revisions(model_id) WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_knowledge_state_tail
              ON knowledge_state_revisions(model_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS knowledge_state_conflict_tickets (
              id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES knowledge_state_models(id),
              model_revision_id TEXT NOT NULL REFERENCES knowledge_state_revisions(revision_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              conflict_type TEXT NOT NULL,
              severity TEXT NOT NULL CHECK(severity IN ('warning','error')),
              record_json TEXT NOT NULL,
              ticket_digest TEXT NOT NULL CHECK(length(ticket_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(model_revision_id,ticket_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_knowledge_state_tickets_revision
              ON knowledge_state_conflict_tickets(model_revision_id,conflict_type,id);

            CREATE TABLE IF NOT EXISTS knowledge_state_ticket_reviews (
              review_id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES knowledge_state_conflict_tickets(id),
              model_id TEXT NOT NULL REFERENCES knowledge_state_models(id),
              model_revision_id TEXT NOT NULL REFERENCES knowledge_state_revisions(revision_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_review_id TEXT REFERENCES knowledge_state_ticket_reviews(review_id),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_knowledge_state_review_root
              ON knowledge_state_ticket_reviews(ticket_id) WHERE parent_review_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_knowledge_state_review_tail
              ON knowledge_state_ticket_reviews(ticket_id,sequence DESC);

            CREATE TRIGGER IF NOT EXISTS knowledge_state_models_no_update
            BEFORE UPDATE ON knowledge_state_models
            BEGIN SELECT RAISE(ABORT, 'knowledge-state model identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_models_no_delete
            BEFORE DELETE ON knowledge_state_models
            BEGIN SELECT RAISE(ABORT, 'knowledge-state model identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_revisions_no_update
            BEFORE UPDATE ON knowledge_state_revisions
            BEGIN SELECT RAISE(ABORT, 'knowledge-state revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_revisions_no_delete
            BEFORE DELETE ON knowledge_state_revisions
            BEGIN SELECT RAISE(ABORT, 'knowledge-state revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_tickets_no_update
            BEFORE UPDATE ON knowledge_state_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'knowledge-state conflict tickets are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_tickets_no_delete
            BEFORE DELETE ON knowledge_state_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'knowledge-state conflict tickets are durable'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_reviews_no_update
            BEFORE UPDATE ON knowledge_state_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'knowledge-state ticket reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS knowledge_state_reviews_no_delete
            BEFORE DELETE ON knowledge_state_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'knowledge-state ticket reviews are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def character_identity_binding(
        self,
        project_id: str,
        identity_binding_id: str,
        alias_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        identity_binding_id = _identifier(identity_binding_id, "identityBindingId")
        alias_id = _identifier(alias_id, "aliasId")
        projection = self.coreference.projection(project_id)
        aliases_by_id = {item["aliasId"]: item for item in projection["aliases"]}
        if alias_id not in aliases_by_id:
            raise KnowledgeStateError(
                "knowledge_state_identity_unknown",
                "identity alias is absent from the exact coreference projection",
                status=404,
            )
        cluster = next(
            (item for item in projection["clusters"] if alias_id in item["aliasIds"]), None
        )
        if cluster is None:
            if alias_id not in projection["singletonAliasIds"]:
                raise KnowledgeStateError("knowledge_state_identity_invalid", "alias has no coreference identity scope")
            alias_ids = [alias_id]
            canonical_alias_id = alias_id
            cluster_id = None
            identity_status = "singleton-alias-not-canon"
        else:
            alias_ids = list(cluster["aliasIds"])
            canonical_alias_id = cluster["canonicalAliasId"]
            cluster_id = cluster["clusterId"]
            identity_status = "resolved-coreference-cluster-not-canon"
        object_ids = sorted({
            aliases_by_id[item]["characterObjectId"]
            for item in alias_ids
            if aliases_by_id[item]["characterObjectId"] is not None
        })
        if not object_ids:
            raise KnowledgeStateError(
                "knowledge_state_identity_invalid",
                "coreference identity has no bound Character Story Object",
                status=400,
            )
        placeholders = ",".join("?" for _ in object_ids)
        rows = self.db.all(
            f"SELECT id FROM story_objects WHERE project_id=? AND object_type='character' AND id IN ({placeholders})",
            (project_id, *object_ids),
        )
        if {row["id"] for row in rows} != set(object_ids):
            raise KnowledgeStateError(
                "knowledge_state_identity_invalid",
                "coreference identity refers to missing or cross-project Character objects",
                status=400,
            )
        return seal_identity_binding({
            "schemaVersion": IDENTITY_SCHEMA_VERSION,
            "identityBindingId": identity_binding_id,
            "projectId": project_id,
            "coreferenceProjectionDigest": projection["projectionDigest"],
            "coreferenceHeadResolutionId": projection["headResolutionId"],
            "coreferenceHeadRecordDigest": projection["headRecordDigest"],
            "aliasIds": alias_ids,
            "characterObjectIds": object_ids,
            "clusterId": cluster_id,
            "canonicalAliasId": canonical_alias_id,
            "identityStatus": identity_status,
        })

    def temporal_model_binding(
        self,
        project_id: str,
        temporal_model_id: str,
        temporal_revision_id: str,
    ) -> dict[str, Any]:
        record = self.temporal.get(project_id, temporal_model_id, temporal_revision_id)
        if record["authority"] != TEMPORAL_AUTHORITY:
            raise KnowledgeStateError(
                "knowledge_state_temporal_authority_invalid",
                "temporal model widened beyond candidate non-canon authority",
            )
        return seal_temporal_binding({
            "schemaVersion": TEMPORAL_BINDING_SCHEMA_VERSION,
            "projectId": record["projectId"],
            "manuscriptVersionId": record["manuscriptVersionId"],
            "manuscriptDigest": record["manuscriptDigest"],
            "temporalModelId": record["modelId"],
            "temporalRevisionId": record["revisionId"],
            "temporalModelVersion": record["modelVersion"],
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
        event_id = _identifier(event_id, "eventId")
        occurrence_id = _nullable_identifier(occurrence_id, "occurrenceId")
        record = self.temporal.get(
            binding["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        )
        if self.temporal_model_binding(
            binding["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        ) != binding:
            raise KnowledgeStateError("knowledge_state_temporal_stale", "temporal model binding is stale")
        event = next((item for item in record["storyEvents"] if item["eventId"] == event_id), None)
        if event is None:
            raise KnowledgeStateError("knowledge_state_endpoint_unknown", "temporal event is unknown", status=404)
        story_ordinal = event["storyPosition"]["storyOrdinal"]
        if story_ordinal is None:
            raise KnowledgeStateError(
                "knowledge_state_temporal_unordered",
                "knowledge-state points require an explicit story ordinal",
                status=400,
            )
        event_occurrences = [
            item for item in record["discourseOccurrences"] if item["eventId"] == event_id
        ]
        occurrence = None
        if occurrence_id is not None:
            occurrence = next(
                (item for item in event_occurrences if item["occurrenceId"] == occurrence_id), None
            )
            if occurrence is None:
                raise KnowledgeStateError(
                    "knowledge_state_endpoint_unknown",
                    "discourse occurrence is unknown or belongs to another event",
                    status=404,
                )
        hierarchy_units = sorted({
            unit_id
            for item in ([occurrence] if occurrence is not None else event_occurrences)
            for unit_id in item["hierarchyUnitIds"]
        })
        if not hierarchy_units:
            raise KnowledgeStateError(
                "knowledge_state_temporal_invalid",
                "temporal event has no scene or hierarchy-unit presentation context",
                status=400,
            )
        source_ids = sorted(set(
            event["sourceBindingIds"]
            + ([] if occurrence is None else occurrence["sourceBindingIds"])
        ))
        return seal_temporal_point({
            "schemaVersion": TEMPORAL_POINT_SCHEMA_VERSION,
            "temporalRevisionId": record["revisionId"],
            "temporalRecordDigest": record["recordDigest"],
            "eventId": event["eventId"],
            "eventDigest": event["eventDigest"],
            "storyOrdinal": int(story_ordinal),
            "occurrenceId": None if occurrence is None else occurrence["occurrenceId"],
            "occurrenceDigest": None if occurrence is None else occurrence["occurrenceDigest"],
            "discourseOrdinal": None if occurrence is None else int(occurrence["discourseOrdinal"]),
            "hierarchyUnitIds": hierarchy_units,
            "sourceBindingIds": source_ids,
        })

    def _validate_external_bindings(
        self,
        connection: sqlite3.Connection,
        request: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        project = self._one(connection, "SELECT * FROM projects WHERE id=?", (request["projectId"],))
        if project is None:
            raise KnowledgeStateError("knowledge_state_project_unknown", "project does not exist", status=404)
        version = self._one(
            connection,
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if version is None or version["content_digest"] != request["manuscriptDigest"]:
            raise KnowledgeStateError("knowledge_state_manuscript_stale", "manuscript binding is stale")
        head = self._one(
            connection,
            "SELECT id,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (project["current_manuscript_version_id"], request["projectId"]),
        )
        if head is None or (
            head["id"] != request["acceptedHead"]["manuscriptVersionId"]
            or head["content_digest"] != request["acceptedHead"]["manuscriptDigest"]
        ):
            raise KnowledgeStateError(
                "knowledge_state_accepted_head_stale",
                "accepted-head observation is stale; rebuild without mutating the head",
            )
        binding = request["temporalBinding"]
        expected_temporal = self.temporal_model_binding(
            request["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        )
        if expected_temporal != binding:
            raise KnowledgeStateError(
                "knowledge_state_temporal_stale",
                "temporal model identity, ordering, authority, or digest drifted",
            )
        temporal_record = self.temporal.get(
            request["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        )
        for identity in request["identityBindings"]:
            expected = self.character_identity_binding(
                request["projectId"], identity["identityBindingId"], identity["canonicalAliasId"]
            )
            if expected != identity:
                raise KnowledgeStateError(
                    "knowledge_state_coreference_stale",
                    "character identity no longer matches the exact coreference projection and head revision",
                )
        source_ids = {item["sourceBindingId"] for item in temporal_record["sourceBindings"]}
        for claim in request["claims"]:
            unknown = sorted(set(claim["sourceBindingIds"]) - source_ids)
            if unknown:
                raise KnowledgeStateError(
                    "knowledge_state_source_unknown",
                    "claim cites a source outside the exact temporal model revision",
                    status=400,
                    details={"sourceBindingIds": unknown},
                )
        for access in request["accessStates"]:
            unknown = sorted(set(access["sourceBindingIds"]) - source_ids)
            if unknown:
                raise KnowledgeStateError(
                    "knowledge_state_source_unknown",
                    "access state cites a source outside the exact temporal model revision",
                    status=400,
                    details={"sourceBindingIds": unknown},
                )
            point = access["effectiveAt"]
            expected_point = self.temporal_point(binding, point["eventId"], point["occurrenceId"])
            if expected_point != point:
                raise KnowledgeStateError(
                    "knowledge_state_temporal_stale",
                    "access state event, occurrence, order, scene, or source binding drifted",
                )
        return temporal_record

    def _stored_ticket(self, row: Mapping[str, Any]) -> dict[str, Any]:
        ticket = json_load(row["record_json"], None)
        if not isinstance(ticket, dict):
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored ticket is malformed")
        checked = validate_conflict_ticket(ticket)
        if (
            checked["ticketId"] != row["id"]
            or checked["modelId"] != row["model_id"]
            or checked["modelRevisionId"] != row["model_revision_id"]
            or checked["ticketDigest"] != row["ticket_digest"]
            or checked["conflictType"] != row["conflict_type"]
            or checked["severity"] != row["severity"]
        ):
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored ticket columns drifted")
        return checked

    def _stored_review(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        if not isinstance(record, dict):
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored review is malformed")
        checked = validate_ticket_review(record)
        if (
            checked["reviewId"] != row["review_id"]
            or checked["ticketId"] != row["ticket_id"]
            or checked["sequence"] != row["sequence"]
            or checked["parentReviewId"] != row["parent_review_id"]
            or checked["parentReviewDigest"] != row["parent_review_digest"]
            or checked["resultingStatus"] != row["resulting_status"]
            or checked["request"]["idempotencyKey"] != row["idempotency_key"]
            or checked["request"]["requestDigest"] != row["request_digest"]
            or checked["recordDigest"] != row["record_digest"]
        ):
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored review columns drifted")
        return checked

    def _stored_model(self, row: Mapping[str, Any], *, verify_tickets: bool = True) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion", "storeVersion", "modelId", "revisionId", "sequence",
            "modelVersion", "changeClass", "parentRevisionId", "parentRecordDigest",
            "projectId", "manuscriptVersionId", "manuscriptDigest", "acceptedHead",
            "temporalBinding", "identityBindings", "claims", "accessStates",
            "knowledgeIndex", "conflicts", "compilerProvenance", "authority",
            "truthBoundary", "request", "actorId", "createdAt", "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields or record.get("schemaVersion") != REVISION_SCHEMA_VERSION:
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored revision escaped closed contract")
        request = validate_append_request(_request_from_record(record))
        temporal_record = self.temporal.get(
            record["projectId"],
            record["temporalBinding"]["temporalModelId"],
            record["temporalBinding"]["temporalRevisionId"],
        )
        expected = _model_record(request, int(record["sequence"]), temporal_record)
        if expected != record:
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored revision failed deterministic rebuild")
        column_values = (
            record["revisionId"], record["modelId"], record["sequence"], record["modelVersion"],
            record["changeClass"], record["parentRevisionId"], record["parentRecordDigest"],
            record["projectId"], record["manuscriptVersionId"], record["manuscriptDigest"],
            record["acceptedHead"]["manuscriptVersionId"], record["acceptedHead"]["manuscriptDigest"],
            record["temporalBinding"]["temporalModelId"], record["temporalBinding"]["temporalRevisionId"],
            record["temporalBinding"]["temporalRecordDigest"], record["request"]["requestId"],
            record["request"]["idempotencyKey"], record["request"]["requestDigest"],
            record["recordDigest"], record["actorId"], record["createdAt"],
        )
        row_values = (
            row["revision_id"], row["model_id"], row["sequence"], row["model_version"],
            row["change_class"], row["parent_revision_id"], row["parent_record_digest"],
            row["project_id"], row["manuscript_version_id"], row["manuscript_digest"],
            row["accepted_head_version_id"], row["accepted_head_digest"], row["temporal_model_id"],
            row["temporal_revision_id"], row["temporal_record_digest"], row["request_id"],
            row["idempotency_key"], row["request_digest"], row["record_digest"], row["actor_id"],
            row["created_at"],
        )
        if column_values != row_values:
            raise KnowledgeStateError("knowledge_state_store_tampered", "stored revision columns drifted")
        if verify_tickets:
            tickets = [
                self._stored_ticket(item)
                for item in self.db.all(
                    "SELECT * FROM knowledge_state_conflict_tickets WHERE model_revision_id=? ORDER BY id",
                    (record["revisionId"],),
                )
            ]
            if tickets != record["conflicts"]["tickets"]:
                raise KnowledgeStateError("knowledge_state_store_tampered", "ticket index differs from revision")
        return record

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        existing = self.db.one(
            "SELECT * FROM knowledge_state_revisions WHERE model_id=? AND idempotency_key=?",
            (request["modelId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise KnowledgeStateError(
                    "knowledge_state_idempotency_conflict",
                    "idempotency key already binds another immutable request",
                )
            return {
                "model": _copy(self._stored_model(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        try:
            with self.db.transaction() as connection:
                existing = self._one(
                    connection,
                    "SELECT * FROM knowledge_state_revisions WHERE model_id=? AND idempotency_key=?",
                    (request["modelId"], request["idempotencyKey"]),
                )
                if existing is not None:
                    if existing["request_digest"] != request["requestDigest"]:
                        raise KnowledgeStateError(
                            "knowledge_state_idempotency_conflict",
                            "idempotency key already binds another immutable request",
                        )
                    return {
                        "model": _copy(self._stored_model(existing)),
                        "eventId": existing["event_id"],
                        "idempotentReplay": True,
                    }
                temporal_record = self._validate_external_bindings(connection, request)
                identity = self._one(
                    connection, "SELECT * FROM knowledge_state_models WHERE id=?", (request["modelId"],)
                )
                tail = self._one(
                    connection,
                    "SELECT * FROM knowledge_state_revisions WHERE model_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["modelId"],),
                )
                if identity is None:
                    if request["changeClass"] != "initial" or request["expectedParentRevisionId"] is not None:
                        raise StaleKnowledgeRevisionError("new knowledge-state model must begin at initial 1.0.0")
                    if self._one(
                        connection, "SELECT revision_id FROM knowledge_state_revisions WHERE revision_id=?",
                        (request["revisionId"],),
                    ) is not None:
                        raise KnowledgeStateError("knowledge_state_duplicate_id", "revision ID already exists")
                    sequence = 1
                    connection.execute(
                        "INSERT INTO knowledge_state_models(id,project_id,manuscript_version_id,created_at) VALUES(?,?,?,?)",
                        (request["modelId"], request["projectId"], request["manuscriptVersionId"], request["createdAt"]),
                    )
                else:
                    if (
                        identity["project_id"] != request["projectId"]
                        or identity["manuscript_version_id"] != request["manuscriptVersionId"]
                    ):
                        raise KnowledgeStateError(
                            "knowledge_state_cross_project_reference",
                            "model identity belongs to another project or manuscript",
                        )
                    if tail is None or (
                        request["expectedParentRevisionId"] != tail["revision_id"]
                        or request["expectedParentRecordDigest"] != tail["record_digest"]
                    ):
                        raise StaleKnowledgeRevisionError()
                    if request["modelVersion"] != _expected_version(tail["model_version"], request["changeClass"]):
                        raise KnowledgeStateError(
                            "knowledge_state_version_invalid",
                            f"model version must be {_expected_version(tail['model_version'], request['changeClass'])}",
                            status=400,
                        )
                    sequence = int(tail["sequence"]) + 1
                if self._one(
                    connection, "SELECT revision_id FROM knowledge_state_revisions WHERE revision_id=?",
                    (request["revisionId"],),
                ) is not None:
                    raise KnowledgeStateError("knowledge_state_duplicate_id", "revision ID already exists")
                record = _model_record(request, sequence, temporal_record)
                event_id = self.db.append_event(
                    "knowledge-state.revision-appended",
                    "knowledge-state-model",
                    request["modelId"],
                    {
                        "revisionId": record["revisionId"],
                        "sequence": sequence,
                        "modelVersion": record["modelVersion"],
                        "claimCount": len(record["claims"]),
                        "accessStateCount": len(record["accessStates"]),
                        "conflictTicketCount": record["conflicts"]["ticketCount"],
                        "temporalRevisionId": record["temporalBinding"]["temporalRevisionId"],
                        "recordDigest": record["recordDigest"],
                        "canonMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=request["actorId"],
                    correlation_id=request["modelId"],
                    causation_id=request["expectedParentRevisionId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO knowledge_state_revisions(
                       revision_id,model_id,sequence,model_version,change_class,parent_revision_id,
                       parent_record_digest,project_id,manuscript_version_id,manuscript_digest,
                       accepted_head_version_id,accepted_head_digest,temporal_model_id,
                       temporal_revision_id,temporal_record_digest,request_id,idempotency_key,
                       request_digest,record_json,record_digest,event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
                        """INSERT INTO knowledge_state_conflict_tickets(
                           id,model_id,model_revision_id,project_id,manuscript_version_id,
                           conflict_type,severity,record_json,ticket_digest,created_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            ticket["ticketId"], ticket["modelId"], ticket["modelRevisionId"],
                            ticket["projectId"], ticket["manuscriptVersionId"], ticket["conflictType"],
                            ticket["severity"], json_dump(ticket), ticket["ticketDigest"], record["createdAt"],
                        ),
                    )
            return {"model": _copy(record), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise StaleKnowledgeRevisionError("knowledge-state append lost an optimistic concurrency race") from error

    def get(
        self,
        project_id: str,
        model_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
        else:
            revision_id = _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM knowledge_state_revisions WHERE project_id=? AND model_id=? AND revision_id=?",
                (project_id, model_id, revision_id),
            )
        if row is None:
            raise KeyError(revision_id or model_id)
        return _copy(self._stored_model(row))

    def list(self, project_id: str) -> dict[str, Any]:
        """Return each project-scoped model head without inventing a fallback model."""

        project_id = _identifier(project_id, "projectId")
        rows = self.db.all(
            """SELECT revisions.*
               FROM knowledge_state_revisions AS revisions
               JOIN (
                 SELECT model_id, MAX(sequence) AS head_sequence
                 FROM knowledge_state_revisions
                 WHERE project_id=?
                 GROUP BY model_id
               ) AS heads
                 ON heads.model_id=revisions.model_id
                AND heads.head_sequence=revisions.sequence
               WHERE revisions.project_id=?
               ORDER BY revisions.created_at,revisions.model_id""",
            (project_id, project_id),
        )
        items = [_copy(self._stored_model(row)) for row in rows]
        result = {
            "schemaVersion": "hapa.knowledge-belief-state-list.v1",
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "listDigest": "",
        }
        result["listDigest"] = _sealed_digest(result, "listDigest")
        return result

    def history(self, project_id: str, model_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        rows = self.db.all(
            "SELECT * FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        if not rows:
            raise KeyError(model_id)
        revisions = [self._stored_model(row) for row in rows]
        result = {
            "schemaVersion": "hapa.knowledge-belief-state-history.v1",
            "projectId": project_id,
            "modelId": model_id,
            "revisionCount": len(revisions),
            "revisions": revisions,
            "historyDigest": "",
        }
        result["historyDigest"] = _sealed_digest(result, "historyDigest")
        return result

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        before = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        if not before:
            raise KeyError(model_id)
        rows = self.db.all(
            "SELECT * FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        prior_version = None
        for expected_sequence, row in enumerate(rows, start=1):
            record = self._stored_model(row)
            if record["sequence"] != expected_sequence:
                raise KnowledgeStateError("knowledge_state_store_tampered", "revision sequence contains a gap")
            if (record["parentRevisionId"], record["parentRecordDigest"]) != (parent_id, parent_digest):
                raise KnowledgeStateError("knowledge_state_store_tampered", "revision parent chain is invalid")
            if expected_sequence == 1:
                if record["modelVersion"] != "1.0.0" or record["changeClass"] != "initial":
                    raise KnowledgeStateError("knowledge_state_store_tampered", "root semantic version is invalid")
            elif record["modelVersion"] != _expected_version(str(prior_version), record["changeClass"]):
                raise KnowledgeStateError("knowledge_state_store_tampered", "semantic version chain is invalid")
            parent_id, parent_digest = record["revisionId"], record["recordDigest"]
            prior_version = record["modelVersion"]
            revisions.append(record)
        after = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "modelId": model_id,
            "revisionCount": len(revisions),
            "revisionDigests": [
                {"revisionId": item["revisionId"], "recordDigest": item["recordDigest"]}
                for item in revisions
            ],
            "headRevisionId": revisions[-1]["revisionId"],
            "headRecordDigest": revisions[-1]["recordDigest"],
            "ledgerRowsChanged": 0,
            "deterministic": before == after,
            "currentCoreferenceRevalidationPerformed": False,
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def _ticket_history(self, ticket_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = self.db.one("SELECT * FROM knowledge_state_conflict_tickets WHERE id=?", (ticket_id,))
        if row is None:
            raise KeyError(ticket_id)
        ticket = self._stored_ticket(row)
        reviews = [
            self._stored_review(item)
            for item in self.db.all(
                "SELECT * FROM knowledge_state_ticket_reviews WHERE ticket_id=? ORDER BY sequence",
                (ticket_id,),
            )
        ]
        parent_id = None
        parent_digest = None
        status = "open"
        for expected_sequence, review in enumerate(reviews, start=1):
            if review["sequence"] != expected_sequence:
                raise KnowledgeStateError("knowledge_state_store_tampered", "review sequence contains a gap")
            if (review["parentReviewId"], review["parentReviewDigest"]) != (parent_id, parent_digest):
                raise KnowledgeStateError("knowledge_state_store_tampered", "review parent chain is invalid")
            status = _resulting_review_status(status, review["decision"])
            if review["resultingStatus"] != status:
                raise KnowledgeStateError("knowledge_state_store_tampered", "review status replay drifted")
            parent_id, parent_digest = review["reviewId"], review["recordDigest"]
        return ticket, reviews

    def ticket_projection(self, ticket_id: str) -> dict[str, Any]:
        ticket_id = _identifier(ticket_id, "ticketId")
        ticket, reviews = self._ticket_history(ticket_id)
        result = {
            "schemaVersion": "hapa.knowledge-state-ticket-projection.v1",
            "ticket": ticket,
            "currentStatus": reviews[-1]["resultingStatus"] if reviews else "open",
            "reviewCount": len(reviews),
            "latestReview": _copy(reviews[-1]) if reviews else None,
            "reviews": _copy(reviews),
            "authority": _copy(REVIEW_AUTHORITY),
            "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def list_tickets(
        self,
        project_id: str,
        model_id: str,
        revision_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        if status is not None and status not in REVIEW_STATUSES:
            raise KnowledgeStateError("knowledge_state_input_invalid", "ticket status filter is unsupported", status=400)
        if revision_id is None:
            row = self.db.one(
                "SELECT revision_id FROM knowledge_state_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
            if row is None:
                raise KeyError(model_id)
            revision_id = row["revision_id"]
        else:
            revision_id = _identifier(revision_id, "revisionId")
        rows = self.db.all(
            "SELECT id FROM knowledge_state_conflict_tickets WHERE project_id=? AND model_id=? AND model_revision_id=? ORDER BY id",
            (project_id, model_id, revision_id),
        )
        items = [self.ticket_projection(row["id"]) for row in rows]
        if status is not None:
            items = [item for item in items if item["currentStatus"] == status]
        result = {
            "schemaVersion": "hapa.knowledge-state-ticket-list.v1",
            "projectId": project_id,
            "modelId": model_id,
            "modelRevisionId": revision_id,
            "statusFilter": status,
            "count": len(items),
            "items": items,
            "listDigest": "",
        }
        result["listDigest"] = _sealed_digest(result, "listDigest")
        return result

    def review_ticket(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_ticket_review_request(value)
        try:
            with self.db.transaction() as connection:
                ticket_row = self._one(
                    connection, "SELECT * FROM knowledge_state_conflict_tickets WHERE id=?",
                    (request["ticketId"],),
                )
                if ticket_row is None:
                    raise KnowledgeStateError("knowledge_state_ticket_unknown", "ticket does not exist", status=404)
                ticket = self._stored_ticket(ticket_row)
                model_row = self._one(
                    connection,
                    "SELECT * FROM knowledge_state_revisions WHERE revision_id=? AND model_id=?",
                    (request["modelRevisionId"], request["modelId"]),
                )
                if model_row is None or (
                    ticket["modelId"] != request["modelId"]
                    or ticket["modelRevisionId"] != request["modelRevisionId"]
                    or ticket["ticketDigest"] != request["ticketDigest"]
                    or model_row["record_digest"] != request["modelRecordDigest"]
                ):
                    raise KnowledgeStateError(
                        "knowledge_state_digest_drift",
                        "review does not bind the exact ticket and model revision digests",
                    )
                existing = self._one(
                    connection,
                    "SELECT * FROM knowledge_state_ticket_reviews WHERE ticket_id=? AND idempotency_key=?",
                    (request["ticketId"], request["idempotencyKey"]),
                )
                if existing is not None:
                    if existing["request_digest"] != request["requestDigest"]:
                        raise KnowledgeStateError(
                            "knowledge_state_review_idempotency_conflict",
                            "review idempotency key already binds another request",
                        )
                    return {
                        "review": _copy(self._stored_review(existing)),
                        "projection": self.ticket_projection(request["ticketId"]),
                        "eventId": existing["event_id"],
                        "idempotentReplay": True,
                    }
                reviews = [
                    self._stored_review(row)
                    for row in self.db.all(
                        "SELECT * FROM knowledge_state_ticket_reviews WHERE ticket_id=? ORDER BY sequence",
                        (request["ticketId"],),
                    )
                ]
                tail = reviews[-1] if reviews else None
                expected_parent = None if tail is None else tail["reviewId"]
                expected_digest = None if tail is None else tail["recordDigest"]
                if (
                    request["expectedParentReviewId"] != expected_parent
                    or request["expectedParentReviewDigest"] != expected_digest
                ):
                    raise KnowledgeStateError(
                        "knowledge_state_review_stale_parent", "ticket-review parent binding is stale"
                    )
                current_status = "open" if tail is None else tail["resultingStatus"]
                resulting_status = _resulting_review_status(current_status, request["decision"])
                review = _review_record(request, len(reviews) + 1, resulting_status)
                event_id = self.db.append_event(
                    "knowledge-state.ticket-reviewed",
                    "knowledge-state-ticket",
                    request["ticketId"],
                    {
                        "reviewId": review["reviewId"],
                        "decision": review["decision"],
                        "resultingStatus": review["resultingStatus"],
                        "modelRevisionId": review["modelRevisionId"],
                        "recordDigest": review["recordDigest"],
                        "stateMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=review["actorId"],
                    correlation_id=review["ticketId"],
                    causation_id=review["parentReviewId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO knowledge_state_ticket_reviews(
                       review_id,ticket_id,model_id,model_revision_id,sequence,parent_review_id,
                       parent_review_digest,decision,resulting_status,idempotency_key,request_digest,
                       record_json,record_digest,event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        review["reviewId"], review["ticketId"], review["modelId"],
                        review["modelRevisionId"], review["sequence"], review["parentReviewId"],
                        review["parentReviewDigest"], review["decision"], review["resultingStatus"],
                        review["request"]["idempotencyKey"], review["request"]["requestDigest"],
                        json_dump(review), review["recordDigest"], event_id, review["actorId"], review["createdAt"],
                    ),
                )
            return {
                "review": _copy(review),
                "projection": self.ticket_projection(request["ticketId"]),
                "eventId": event_id,
                "idempotentReplay": False,
            }
        except sqlite3.IntegrityError as error:
            raise KnowledgeStateError(
                "knowledge_state_review_stale_parent", "ticket review lost an optimistic concurrency race"
            ) from error

    def _record_query_point(
        self,
        record: Mapping[str, Any],
        *,
        event_id: str | None,
        occurrence_id: str | None,
        hierarchy_unit_id: str | None,
    ) -> dict[str, Any]:
        supplied = sum(item is not None for item in (event_id, occurrence_id, hierarchy_unit_id))
        if supplied != 1:
            raise KnowledgeStateError(
                "knowledge_state_query_invalid",
                "query requires exactly one event ID, occurrence ID, or hierarchy-unit ID",
                status=400,
            )
        binding = record["temporalBinding"]
        if event_id is not None:
            event_id = _identifier(event_id, "eventId")
            return self.temporal_point(binding, event_id, None)
        temporal_record = self.temporal.get(
            record["projectId"], binding["temporalModelId"], binding["temporalRevisionId"]
        )
        if occurrence_id is not None:
            occurrence_id = _identifier(occurrence_id, "occurrenceId")
            candidates = [
                item for item in temporal_record["discourseOccurrences"]
                if item["occurrenceId"] == occurrence_id
            ]
        else:
            hierarchy_unit_id = _identifier(hierarchy_unit_id, "hierarchyUnitId")
            candidates = [
                item for item in temporal_record["discourseOccurrences"]
                if hierarchy_unit_id in item["hierarchyUnitIds"]
            ]
        if not candidates:
            raise KnowledgeStateError("knowledge_state_query_context_unknown", "scene or occurrence is unknown", status=404)
        if len(candidates) != 1:
            raise KnowledgeStateError(
                "knowledge_state_query_context_ambiguous",
                "scene resolves to multiple temporal occurrences; query the occurrence ID",
                status=409,
            )
        occurrence = candidates[0]
        return self.temporal_point(binding, occurrence["eventId"], occurrence["occurrenceId"])

    def state_at(
        self,
        project_id: str,
        model_id: str,
        revision_id: str,
        *,
        event_id: str | None = None,
        occurrence_id: str | None = None,
        hierarchy_unit_id: str | None = None,
        perspective_kind: str | None = None,
        perspective_id: str | None = None,
        identity_binding_id: str | None = None,
    ) -> dict[str, Any]:
        record = self.get(project_id, model_id, revision_id)
        point = self._record_query_point(
            record,
            event_id=event_id,
            occurrence_id=occurrence_id,
            hierarchy_unit_id=hierarchy_unit_id,
        )
        if perspective_kind is not None and perspective_kind not in PERSPECTIVE_KINDS:
            raise KnowledgeStateError("knowledge_state_query_invalid", "perspective kind is unsupported", status=400)
        perspective_id = _nullable_identifier(perspective_id, "perspectiveId")
        identity_binding_id = _nullable_identifier(identity_binding_id, "identityBindingId")
        if point["discourseOrdinal"] is None and perspective_kind != "character":
            raise KnowledgeStateError(
                "knowledge_state_query_axis_required",
                "event-only query must explicitly select character perspective; narrative access requires an occurrence or scene",
                status=400,
            )
        candidates: list[Mapping[str, Any]] = []
        for access in record["accessStates"]:
            perspective = access["perspective"]
            if perspective_kind is not None and perspective["perspectiveKind"] != perspective_kind:
                continue
            if perspective_id is not None and perspective["perspectiveId"] != perspective_id:
                continue
            if identity_binding_id is not None and perspective["identityBindingId"] != identity_binding_id:
                continue
            if perspective["perspectiveKind"] == "character":
                eligible = access["effectiveAt"]["storyOrdinal"] <= point["storyOrdinal"]
            else:
                eligible = (
                    point["discourseOrdinal"] is not None
                    and access["effectiveAt"]["discourseOrdinal"] <= point["discourseOrdinal"]
                )
            if eligible:
                candidates.append(access)
        latest: dict[tuple[str, str, str], Mapping[str, Any]] = {}
        for access in candidates:
            key = (access["perspective"]["perspectiveId"], access["claimId"], access["stateKind"])
            current = latest.get(key)
            if current is None or (_access_axis(access), access["accessId"]) > (
                _access_axis(current), current["accessId"]
            ):
                latest[key] = access
        claims = {item["claimId"]: item for item in record["claims"]}
        entries = [
            {"claim": _copy(claims[access["claimId"]]), "access": _copy(access)}
            for _, access in sorted(latest.items())
        ]
        result = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "projectId": record["projectId"],
            "modelId": record["modelId"],
            "modelRevisionId": record["revisionId"],
            "modelRecordDigest": record["recordDigest"],
            "queryPoint": point,
            "filters": {
                "perspectiveKind": perspective_kind,
                "perspectiveId": perspective_id,
                "identityBindingId": identity_binding_id,
            },
            "entryCount": len(entries),
            "entries": entries,
            "axisPolicy": {
                "character": "story-order",
                "narrator": "discourse-order",
                "focalizer": "discourse-order",
                "reader": "discourse-order",
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "projectionDigest": "",
        }
        result["projectionDigest"] = _sealed_digest(result, "projectionDigest")
        return result

    def dramatic_irony(
        self,
        project_id: str,
        model_id: str,
        revision_id: str,
        *,
        reader_perspective_id: str,
        focalizer_perspective_id: str,
        occurrence_id: str | None = None,
        hierarchy_unit_id: str | None = None,
    ) -> dict[str, Any]:
        reader = self.state_at(
            project_id, model_id, revision_id,
            occurrence_id=occurrence_id,
            hierarchy_unit_id=hierarchy_unit_id,
            perspective_kind="reader",
            perspective_id=reader_perspective_id,
        )
        focalizer = self.state_at(
            project_id, model_id, revision_id,
            occurrence_id=occurrence_id,
            hierarchy_unit_id=hierarchy_unit_id,
            perspective_kind="focalizer",
            perspective_id=focalizer_perspective_id,
        )
        reader_by_claim: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        focalizer_by_claim: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for entry in reader["entries"]:
            reader_by_claim[entry["claim"]["claimId"]].append(entry["access"])
        for entry in focalizer["entries"]:
            focalizer_by_claim[entry["claim"]["claimId"]].append(entry["access"])
        candidates = []
        for claim_id in sorted(set(reader_by_claim) & set(focalizer_by_claim)):
            reader_access = reader_by_claim[claim_id]
            focalizer_access = focalizer_by_claim[claim_id]
            reader_knows = [
                item for item in reader_access
                if item["epistemicStatus"] in ("knows", "remembers")
            ]
            unavailable = [
                item for item in focalizer_access
                if item["epistemicStatus"] in ("unaware", "forgotten", "denies")
            ]
            if not reader_knows or not unavailable:
                continue
            status = unavailable[-1]["epistemicStatus"]
            gap_type = {
                "unaware": "reader-knows-focalizer-explicitly-unaware",
                "forgotten": "reader-knows-focalizer-explicitly-forgotten",
                "denies": "reader-knows-focalizer-explicitly-denies",
            }[status]
            candidates.append({
                "claimId": claim_id,
                "readerAccessIds": sorted(item["accessId"] for item in reader_knows),
                "focalizerAccessIds": sorted(item["accessId"] for item in unavailable),
                "gapType": gap_type,
                "classification": "structural-access-gap-candidate-not-literary-judgment",
            })
        result = {
            "schemaVersion": IRONY_SCHEMA_VERSION,
            "projectId": reader["projectId"],
            "modelId": reader["modelId"],
            "modelRevisionId": reader["modelRevisionId"],
            "modelRecordDigest": reader["modelRecordDigest"],
            "queryPoint": reader["queryPoint"],
            "readerPerspectiveId": _identifier(reader_perspective_id, "readerPerspectiveId"),
            "focalizerPerspectiveId": _identifier(focalizer_perspective_id, "focalizerPerspectiveId"),
            "candidateCount": len(candidates),
            "candidates": candidates,
            "literaryEffectAsserted": False,
            "empathyInferred": False,
            "lieDetectionPerformed": False,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "queryDigest": "",
        }
        result["queryDigest"] = _sealed_digest(result, "queryDigest")
        return result


class KnowledgeBeliefStateService:
    def __init__(self, db: Database):
        self.store = KnowledgeBeliefStateStore(db)

    def append(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.append(request)

    def get(self, project_id: str, model_id: str, revision_id: str | None = None) -> dict[str, Any]:
        return self.store.get(project_id, model_id, revision_id)

    def state_at(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.store.state_at(*args, **kwargs)

    def dramatic_irony(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.store.dramatic_irony(*args, **kwargs)

    def review_ticket(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.review_ticket(request)

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        return self.store.replay(project_id, model_id)


__all__ = [
    "ACCESS_SCHEMA_VERSION",
    "AUTHORITY",
    "CLAIM_SCHEMA_VERSION",
    "IDENTITY_SCHEMA_VERSION",
    "KnowledgeBeliefStateService",
    "KnowledgeBeliefStateStore",
    "KnowledgeStateError",
    "PERSPECTIVE_SCHEMA_VERSION",
    "PROVENANCE_SCHEMA_VERSION",
    "REVIEW_AUTHORITY",
    "StaleKnowledgeRevisionError",
    "TEMPORAL_BINDING_SCHEMA_VERSION",
    "TEMPORAL_POINT_SCHEMA_VERSION",
    "TRUTH_BOUNDARY",
    "build_append_request",
    "build_ticket_review_request",
    "seal_access_state",
    "seal_claim",
    "seal_identity_binding",
    "seal_perspective",
    "seal_provenance",
    "seal_temporal_binding",
    "seal_temporal_point",
    "validate_access_state",
    "validate_append_request",
    "validate_claim",
    "validate_conflict_ticket",
    "validate_identity_binding",
    "validate_perspective",
    "validate_provenance",
    "validate_temporal_binding",
    "validate_temporal_point",
    "validate_ticket_review",
    "validate_ticket_review_request",
]
