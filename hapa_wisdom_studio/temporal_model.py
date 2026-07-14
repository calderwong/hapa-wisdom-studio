from __future__ import annotations

import copy
import hashlib
import math
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load
from .hierarchy import HierarchyStore


STORE_VERSION = "hapa-temporal-model-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.temporal-model-append-request.v1"
MODEL_SCHEMA_VERSION = "hapa.temporal-model-revision.v1"
SOURCE_SCHEMA_VERSION = "hapa.temporal-source-binding.v1"
SOURCE_PROVENANCE_SCHEMA_VERSION = "hapa.temporal-source-provenance.v1"
COMPILER_PROVENANCE_SCHEMA_VERSION = "hapa.temporal-compiler-provenance.v1"
POSITION_SCHEMA_VERSION = "hapa.temporal-story-position.v1"
DURATION_SCHEMA_VERSION = "hapa.temporal-duration.v1"
FREQUENCY_SCHEMA_VERSION = "hapa.temporal-frequency.v1"
EVENT_SCHEMA_VERSION = "hapa.temporal-story-event.v1"
RELATION_SCHEMA_VERSION = "hapa.temporal-story-relation.v1"
OCCURRENCE_SCHEMA_VERSION = "hapa.temporal-discourse-occurrence.v1"
TRANSITION_SCHEMA_VERSION = "hapa.temporal-discourse-transition.v1"
TICKET_SCHEMA_VERSION = "hapa.temporal-conflict-ticket.v1"
REVIEW_REQUEST_SCHEMA_VERSION = "hapa.temporal-ticket-review-request.v1"
REVIEW_SCHEMA_VERSION = "hapa.temporal-ticket-review.v1"
TICKET_PROJECTION_SCHEMA_VERSION = "hapa.temporal-ticket-projection.v1"
REPLAY_SCHEMA_VERSION = "hapa.temporal-model-replay.v1"

MAX_SOURCE_BINDINGS = 10_000
MAX_EVENTS = 10_000
MAX_RELATIONS = 50_000
MAX_OCCURRENCES = 25_000
MAX_TRANSITIONS = 25_000
MAX_REFS_PER_ITEM = 256

SOURCE_TYPES = ("hierarchy-unit-source", "semantic-distillation-candidate")
SOURCE_TRUTH_STATUSES = (
    "source-text",
    "supported",
    "conflicting",
    "insufficient-evidence",
)
SOURCE_REVIEW_STATUSES = (
    "exact-source-not-semantic-claim",
    "unreviewed-candidate-not-canon",
    "confirmed-candidate-not-canon",
    "rejected-candidate-not-canon",
    "deferred-candidate-not-canon",
    "needs-revision-candidate-not-canon",
)
ACTOR_KINDS = ("human", "system", "agent", "provider-model")
ELEMENT_TRUTH_STATUSES = (
    "source-supported",
    "candidate-supported",
    "candidate-conflicting",
    "candidate-insufficient-evidence",
    "human-hypothesis",
)
POSITION_PRECISIONS = ("exact", "approximate", "relative", "unknown")
DURATION_KINDS = ("exact", "bounded", "approximate", "unknown")
DURATION_UNITS = (
    "milliseconds", "seconds", "minutes", "hours", "days", "weeks",
    "months", "years", "story-beats", "words", "pages",
    "discourse-units", "unknown",
)
FREQUENCY_MODES = ("singulative", "repeating", "iterative", "multiple-singulative", "unknown")
REPETITION_MODES = ("none", "recounted", "iterative", "multiple-instances", "unknown")
RELATION_TYPES = ("before", "after", "simultaneous", "overlaps", "contains", "during", "unknown")
PRESENTATION_MODES = ("scene", "summary", "pause", "recap", "iterative-summary", "atemporal")
DISPLACEMENTS = ("none", "flashback", "flashforward", "ambiguous")
TRANSITION_TYPES = ("continuous", "ellipsis", "scene-break", "summary-gap", "unknown")
CHANGE_CLASSES = ("initial", "patch", "minor", "major")
CONFLICT_TYPES = (
    "chronology-cycle",
    "relation-order-conflict",
    "story-order-collision",
    "discourse-order-collision",
    "flashback-direction-conflict",
    "flashback-unverifiable",
    "flashforward-direction-conflict",
    "flashforward-unverifiable",
    "unmarked-temporal-displacement",
    "frequency-count-conflict",
    "repetition-declaration-conflict",
    "ellipsis-order-conflict",
    "ellipsis-duration-conflict",
    "implicit-ellipsis-gap",
    "duration-order-conflict",
    "source-evidence-conflict",
)
REVIEW_DECISIONS = ("acknowledge", "resolve", "dismiss", "reopen")
REVIEW_STATUSES = ("open", "acknowledged", "resolved", "dismissed")

AUTHORITY = {
    "layer": "temporal-analysis-candidate",
    "canonStatus": "not-canon",
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "ticketReviewMayMutateTemporalModel": False,
    "promotionAllowed": False,
}
REVIEW_AUTHORITY = {
    "scope": "temporal-conflict-ticket-only",
    "modelMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "resolutionIsStoryTruth": False,
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_STABLE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class TemporalModelError(ValueError):
    """A temporal input, source binding, revision, or review failed closed."""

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


class StaleTemporalRevisionError(TemporalModelError):
    def __init__(self, message: str = "temporal model parent binding is stale"):
        super().__init__("temporal_model_stale_parent", message)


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
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _stable_key(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _STABLE_KEY_RE.fullmatch(value):
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be a lowercase path-safe semantic key",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 100:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be a bounded ISO-8601 timestamp",
            status=400,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must be an ISO-8601 timestamp",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _nullable_text(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 200:
        raise TemporalModelError(
            "temporal_model_input_invalid", f"{label} must be null or bounded text", status=400
        )
    return value


def _number(value: Any, label: str, *, nullable: bool = False) -> float | int | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise TemporalModelError(
            "temporal_model_input_invalid", f"{label} must be a finite number", status=400
        )
    if value < 0:
        raise TemporalModelError(
            "temporal_model_input_invalid", f"{label} cannot be negative", status=400
        )
    return value


def _positive_integer(value: Any, label: str, *, nullable: bool = False) -> int | None:
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TemporalModelError(
            "temporal_model_input_invalid", f"{label} must be a positive integer", status=400
        )
    return value


def _identifier_list(
    value: Any,
    label: str,
    *,
    minimum: int = 1,
    maximum: int = MAX_REFS_PER_ITEM,
    sorted_required: bool = True,
) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            f"{label} must contain between {minimum} and {maximum} identifiers",
            status=400,
        )
    result = [_identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise TemporalModelError(
            "temporal_model_duplicate_id", f"{label} contains duplicate IDs", status=400
        )
    if sorted_required and result != sorted(result):
        raise TemporalModelError(
            "temporal_model_noncanonical_order", f"{label} must be sorted", status=400
        )
    return result


def _semver(value: Any, label: str = "modelVersion") -> str:
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise TemporalModelError(
            "temporal_model_version_invalid",
            f"{label} must be strict MAJOR.MINOR.PATCH",
            status=400,
        )
    return value


def _expected_version(previous: str, change_class: str) -> str:
    match = _SEMVER_RE.fullmatch(previous)
    if match is None:
        raise TemporalModelError("temporal_model_store_tampered", "stored model version is invalid")
    major, minor, patch = (int(match.group(index)) for index in (1, 2, 3))
    if change_class == "major":
        return f"{major + 1}.0.0"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    if change_class == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return previous


def _review_status(decision: str | None) -> str:
    return {
        None: "unreviewed-candidate-not-canon",
        "confirm-candidate": "confirmed-candidate-not-canon",
        "reject": "rejected-candidate-not-canon",
        "defer": "deferred-candidate-not-canon",
        "needs-revision": "needs-revision-candidate-not-canon",
    }[decision]


def seal_source_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "producerId",
            "producerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "createdAt",
        },
        "sourceProvenance",
    )
    if item["schemaVersion"] != SOURCE_PROVENANCE_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "source provenance schema is unsupported", status=400)
    item["actorId"] = _identifier(item["actorId"], "sourceProvenance.actorId")
    if item["actorKind"] not in ACTOR_KINDS:
        raise TemporalModelError("temporal_model_input_invalid", "source provenance actorKind is unsupported", status=400)
    item["invocationId"] = _identifier(item["invocationId"], "sourceProvenance.invocationId")
    for field in (
        "producerId", "producerVersion", "modelId", "modelVersion", "adapterId",
        "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _nullable_text(item[field], f"sourceProvenance.{field}")
    item["createdAt"] = _timestamp(item["createdAt"], "sourceProvenance.createdAt")
    item["provenanceDigest"] = _digest_document(item)
    return item


def validate_source_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "producerId",
            "producerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "createdAt",
            "provenanceDigest",
        },
        "sourceProvenance",
    )
    supplied = _digest(item.pop("provenanceDigest"), "sourceProvenance.provenanceDigest")
    rebuilt = seal_source_provenance(item)
    if rebuilt["provenanceDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "source provenance digest drifted")
    return rebuilt


def seal_source_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "sourceBindingId", "sourceType", "recordId",
            "recordRevisionId", "recordDigest", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitId", "unitDigest", "truthStatus", "reviewStatus",
            "provenance",
        },
        "sourceBinding",
    )
    if item["schemaVersion"] != SOURCE_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "source binding schema is unsupported", status=400)
    for field in (
        "sourceBindingId", "recordId", "recordRevisionId", "projectId",
        "manuscriptVersionId", "hierarchyManifestId", "hierarchyUnitId",
    ):
        item[field] = _identifier(item[field], f"sourceBinding.{field}")
    if item["sourceType"] not in SOURCE_TYPES:
        raise TemporalModelError("temporal_model_input_invalid", "source binding type is unsupported", status=400)
    for field in ("recordDigest", "manuscriptDigest", "hierarchyProjectionDigest", "unitDigest"):
        item[field] = _digest(item[field], f"sourceBinding.{field}")
    if item["truthStatus"] not in SOURCE_TRUTH_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "source truthStatus is unsupported", status=400)
    if item["reviewStatus"] not in SOURCE_REVIEW_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "source reviewStatus is unsupported", status=400)
    item["provenance"] = validate_source_provenance(item["provenance"])
    item["bindingDigest"] = _digest_document(item)
    return item


def validate_source_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "sourceBindingId", "sourceType", "recordId",
            "recordRevisionId", "recordDigest", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitId", "unitDigest", "truthStatus", "reviewStatus",
            "provenance", "bindingDigest",
        },
        "sourceBinding",
    )
    supplied = _digest(item.pop("bindingDigest"), "sourceBinding.bindingDigest")
    rebuilt = seal_source_binding(item)
    if rebuilt["bindingDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "source binding digest drifted")
    return rebuilt


def seal_duration(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "kind", "minimum", "maximum", "unit", "sourceBindingIds"},
        "duration",
    )
    if item["schemaVersion"] != DURATION_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "duration schema is unsupported", status=400)
    if item["kind"] not in DURATION_KINDS or item["unit"] not in DURATION_UNITS:
        raise TemporalModelError("temporal_model_input_invalid", "duration kind or unit is unsupported", status=400)
    item["minimum"] = _number(item["minimum"], "duration.minimum", nullable=True)
    item["maximum"] = _number(item["maximum"], "duration.maximum", nullable=True)
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "duration.sourceBindingIds", sorted_required=False
    ))
    if item["kind"] == "unknown":
        if item["minimum"] is not None or item["maximum"] is not None or item["unit"] != "unknown":
            raise TemporalModelError("temporal_model_input_invalid", "unknown duration cannot claim a value or unit", status=400)
    else:
        if item["minimum"] is None or item["maximum"] is None or item["unit"] == "unknown":
            raise TemporalModelError("temporal_model_input_invalid", "known duration requires a bounded value and unit", status=400)
        if item["minimum"] > item["maximum"]:
            raise TemporalModelError("temporal_model_input_invalid", "duration minimum exceeds maximum", status=400)
        if item["kind"] == "exact" and item["minimum"] != item["maximum"]:
            raise TemporalModelError("temporal_model_input_invalid", "exact duration must use one value", status=400)
    item["durationDigest"] = _digest_document(item)
    return item


def validate_duration(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "kind", "minimum", "maximum", "unit", "sourceBindingIds", "durationDigest"},
        "duration",
    )
    supplied = _digest(item.pop("durationDigest"), "duration.durationDigest")
    rebuilt = seal_duration(item)
    if rebuilt["durationDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "duration digest drifted")
    return rebuilt


def seal_story_position(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "storyOrdinal", "calendarTime", "precision", "sourceBindingIds"},
        "storyPosition",
    )
    if item["schemaVersion"] != POSITION_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "story position schema is unsupported", status=400)
    item["storyOrdinal"] = _positive_integer(item["storyOrdinal"], "storyPosition.storyOrdinal", nullable=True)
    if item["calendarTime"] is not None:
        item["calendarTime"] = _timestamp(item["calendarTime"], "storyPosition.calendarTime")
    if item["precision"] not in POSITION_PRECISIONS:
        raise TemporalModelError("temporal_model_input_invalid", "story position precision is unsupported", status=400)
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "storyPosition.sourceBindingIds", sorted_required=False
    ))
    if item["precision"] == "unknown":
        if item["storyOrdinal"] is not None or item["calendarTime"] is not None:
            raise TemporalModelError("temporal_model_input_invalid", "unknown story position cannot claim an ordinal or calendar time", status=400)
    elif item["storyOrdinal"] is None and item["calendarTime"] is None:
        raise TemporalModelError("temporal_model_input_invalid", "known story position requires an ordinal or calendar time", status=400)
    item["positionDigest"] = _digest_document(item)
    return item


def validate_story_position(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "storyOrdinal", "calendarTime", "precision", "sourceBindingIds", "positionDigest"},
        "storyPosition",
    )
    supplied = _digest(item.pop("positionDigest"), "storyPosition.positionDigest")
    rebuilt = seal_story_position(item)
    if rebuilt["positionDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "story position digest drifted")
    return rebuilt


def seal_frequency(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "frequencyMode", "repetitionMode", "storyOccurrenceCount",
            "discoursePresentationCount", "sourceBindingIds",
        },
        "frequency",
    )
    if item["schemaVersion"] != FREQUENCY_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "frequency schema is unsupported", status=400)
    if item["frequencyMode"] not in FREQUENCY_MODES or item["repetitionMode"] not in REPETITION_MODES:
        raise TemporalModelError("temporal_model_input_invalid", "frequency or repetition mode is unsupported", status=400)
    item["storyOccurrenceCount"] = _positive_integer(
        item["storyOccurrenceCount"], "frequency.storyOccurrenceCount", nullable=True
    )
    item["discoursePresentationCount"] = _positive_integer(
        item["discoursePresentationCount"], "frequency.discoursePresentationCount", nullable=True
    )
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "frequency.sourceBindingIds", sorted_required=False
    ))
    if item["frequencyMode"] == "unknown":
        if item["storyOccurrenceCount"] is not None or item["discoursePresentationCount"] is not None:
            raise TemporalModelError("temporal_model_input_invalid", "unknown frequency cannot claim counts", status=400)
    if item["frequencyMode"] == "singulative" and item["storyOccurrenceCount"] not in (None, 1):
        raise TemporalModelError("temporal_model_input_invalid", "singulative frequency cannot claim multiple story occurrences", status=400)
    if item["repetitionMode"] == "none" and item["frequencyMode"] == "repeating":
        raise TemporalModelError("temporal_model_input_invalid", "repeating frequency must explicitly declare repetition", status=400)
    item["frequencyDigest"] = _digest_document(item)
    return item


def validate_frequency(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "frequencyMode", "repetitionMode", "storyOccurrenceCount",
            "discoursePresentationCount", "sourceBindingIds", "frequencyDigest",
        },
        "frequency",
    )
    supplied = _digest(item.pop("frequencyDigest"), "frequency.frequencyDigest")
    rebuilt = seal_frequency(item)
    if rebuilt["frequencyDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "frequency digest drifted")
    return rebuilt


def seal_story_event(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "eventId", "stableKey", "storyObjectIds", "storyPosition",
            "storyDuration", "frequency", "sourceBindingIds", "truthStatus",
        },
        "storyEvent",
    )
    if item["schemaVersion"] != EVENT_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "story event schema is unsupported", status=400)
    item["eventId"] = _identifier(item["eventId"], "storyEvent.eventId")
    item["stableKey"] = _stable_key(item["stableKey"], "storyEvent.stableKey")
    item["storyObjectIds"] = sorted(_identifier_list(
        item["storyObjectIds"], "storyEvent.storyObjectIds", minimum=0, sorted_required=False
    ))
    item["storyPosition"] = validate_story_position(item["storyPosition"])
    item["storyDuration"] = validate_duration(item["storyDuration"])
    item["frequency"] = validate_frequency(item["frequency"])
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "storyEvent.sourceBindingIds", sorted_required=False
    ))
    if item["truthStatus"] not in ELEMENT_TRUTH_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "story event truthStatus is unsupported", status=400)
    for nested in (item["storyPosition"], item["storyDuration"], item["frequency"]):
        if not set(nested["sourceBindingIds"]).issubset(item["sourceBindingIds"]):
            raise TemporalModelError(
                "temporal_model_source_unsealed",
                "story position, duration, and frequency sources must be included in the event source set",
                status=400,
            )
    item["eventDigest"] = _digest_document(item)
    return item


def validate_story_event(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "eventId", "stableKey", "storyObjectIds", "storyPosition",
            "storyDuration", "frequency", "sourceBindingIds", "truthStatus", "eventDigest",
        },
        "storyEvent",
    )
    supplied = _digest(item.pop("eventDigest"), "storyEvent.eventDigest")
    rebuilt = seal_story_event(item)
    if rebuilt["eventDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "story event digest drifted")
    return rebuilt


def seal_story_relation(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "relationId", "stableKey", "fromEventId", "toEventId",
            "relationType", "sourceBindingIds", "truthStatus",
        },
        "storyRelation",
    )
    if item["schemaVersion"] != RELATION_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "story relation schema is unsupported", status=400)
    for field in ("relationId", "fromEventId", "toEventId"):
        item[field] = _identifier(item[field], f"storyRelation.{field}")
    item["stableKey"] = _stable_key(item["stableKey"], "storyRelation.stableKey")
    if item["relationType"] not in RELATION_TYPES:
        raise TemporalModelError("temporal_model_input_invalid", "story relation type is unsupported", status=400)
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "storyRelation.sourceBindingIds", sorted_required=False
    ))
    if item["truthStatus"] not in ELEMENT_TRUTH_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "story relation truthStatus is unsupported", status=400)
    item["relationDigest"] = _digest_document(item)
    return item


def validate_story_relation(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "relationId", "stableKey", "fromEventId", "toEventId",
            "relationType", "sourceBindingIds", "truthStatus", "relationDigest",
        },
        "storyRelation",
    )
    supplied = _digest(item.pop("relationDigest"), "storyRelation.relationDigest")
    rebuilt = seal_story_relation(item)
    if rebuilt["relationDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "story relation digest drifted")
    return rebuilt


def seal_discourse_occurrence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "occurrenceId", "eventId", "discourseOrdinal",
            "presentationMode", "displacement", "referenceOccurrenceId",
            "hierarchyUnitIds", "discourseDuration", "sourceBindingIds", "truthStatus",
        },
        "discourseOccurrence",
    )
    if item["schemaVersion"] != OCCURRENCE_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "discourse occurrence schema is unsupported", status=400)
    item["occurrenceId"] = _identifier(item["occurrenceId"], "discourseOccurrence.occurrenceId")
    item["eventId"] = _identifier(item["eventId"], "discourseOccurrence.eventId")
    item["discourseOrdinal"] = _positive_integer(
        item["discourseOrdinal"], "discourseOccurrence.discourseOrdinal"
    )
    if item["presentationMode"] not in PRESENTATION_MODES:
        raise TemporalModelError("temporal_model_input_invalid", "presentation mode is unsupported", status=400)
    if item["displacement"] not in DISPLACEMENTS:
        raise TemporalModelError("temporal_model_input_invalid", "temporal displacement is unsupported", status=400)
    item["referenceOccurrenceId"] = _nullable_identifier(
        item["referenceOccurrenceId"], "discourseOccurrence.referenceOccurrenceId"
    )
    if item["displacement"] in ("flashback", "flashforward") and item["referenceOccurrenceId"] is None:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            "flashback and flashforward occurrences require an exact reference occurrence",
            status=400,
        )
    if item["displacement"] == "none" and item["referenceOccurrenceId"] is not None:
        raise TemporalModelError(
            "temporal_model_input_invalid",
            "an occurrence without displacement cannot carry a reference occurrence",
            status=400,
        )
    item["hierarchyUnitIds"] = sorted(_identifier_list(
        item["hierarchyUnitIds"], "discourseOccurrence.hierarchyUnitIds", sorted_required=False
    ))
    item["discourseDuration"] = validate_duration(item["discourseDuration"])
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "discourseOccurrence.sourceBindingIds", sorted_required=False
    ))
    if not set(item["discourseDuration"]["sourceBindingIds"]).issubset(item["sourceBindingIds"]):
        raise TemporalModelError(
            "temporal_model_source_unsealed",
            "discourse duration sources must be included in the occurrence source set",
            status=400,
        )
    if item["truthStatus"] not in ELEMENT_TRUTH_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "occurrence truthStatus is unsupported", status=400)
    item["occurrenceDigest"] = _digest_document(item)
    return item


def validate_discourse_occurrence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "occurrenceId", "eventId", "discourseOrdinal",
            "presentationMode", "displacement", "referenceOccurrenceId",
            "hierarchyUnitIds", "discourseDuration", "sourceBindingIds", "truthStatus",
            "occurrenceDigest",
        },
        "discourseOccurrence",
    )
    supplied = _digest(item.pop("occurrenceDigest"), "discourseOccurrence.occurrenceDigest")
    rebuilt = seal_discourse_occurrence(item)
    if rebuilt["occurrenceDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "discourse occurrence digest drifted")
    return rebuilt


def seal_discourse_transition(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "transitionId", "fromOccurrenceId", "toOccurrenceId",
            "transitionType", "omittedDuration", "sourceBindingIds", "truthStatus",
        },
        "discourseTransition",
    )
    if item["schemaVersion"] != TRANSITION_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "discourse transition schema is unsupported", status=400)
    for field in ("transitionId", "fromOccurrenceId", "toOccurrenceId"):
        item[field] = _identifier(item[field], f"discourseTransition.{field}")
    if item["transitionType"] not in TRANSITION_TYPES:
        raise TemporalModelError("temporal_model_input_invalid", "discourse transition type is unsupported", status=400)
    item["omittedDuration"] = validate_duration(item["omittedDuration"])
    item["sourceBindingIds"] = sorted(_identifier_list(
        item["sourceBindingIds"], "discourseTransition.sourceBindingIds", sorted_required=False
    ))
    if not set(item["omittedDuration"]["sourceBindingIds"]).issubset(item["sourceBindingIds"]):
        raise TemporalModelError(
            "temporal_model_source_unsealed",
            "omitted-duration sources must be included in the transition source set",
            status=400,
        )
    if item["transitionType"] != "ellipsis" and item["omittedDuration"]["kind"] != "unknown":
        raise TemporalModelError(
            "temporal_model_input_invalid",
            "only an explicit ellipsis transition may claim omitted duration",
            status=400,
        )
    if item["truthStatus"] not in ELEMENT_TRUTH_STATUSES:
        raise TemporalModelError("temporal_model_input_invalid", "transition truthStatus is unsupported", status=400)
    item["transitionDigest"] = _digest_document(item)
    return item


def validate_discourse_transition(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "transitionId", "fromOccurrenceId", "toOccurrenceId",
            "transitionType", "omittedDuration", "sourceBindingIds", "truthStatus",
            "transitionDigest",
        },
        "discourseTransition",
    )
    supplied = _digest(item.pop("transitionDigest"), "discourseTransition.transitionDigest")
    rebuilt = seal_discourse_transition(item)
    if rebuilt["transitionDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "discourse transition digest drifted")
    return rebuilt


def seal_compiler_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "producerId",
            "producerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "createdAt",
            "truthBoundary", "avatarParticipationClaimed",
        },
        "compilerProvenance",
    )
    if item["schemaVersion"] != COMPILER_PROVENANCE_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "compiler provenance schema is unsupported", status=400)
    item["actorId"] = _identifier(item["actorId"], "compilerProvenance.actorId")
    if item["actorKind"] not in ACTOR_KINDS:
        raise TemporalModelError("temporal_model_input_invalid", "compiler actorKind is unsupported", status=400)
    item["invocationId"] = _identifier(item["invocationId"], "compilerProvenance.invocationId")
    for field in (
        "producerId", "producerVersion", "modelId", "modelVersion", "adapterId",
        "adapterVersion", "promptId", "promptVersion",
    ):
        item[field] = _nullable_text(item[field], f"compilerProvenance.{field}")
    item["createdAt"] = _timestamp(item["createdAt"], "compilerProvenance.createdAt")
    if item["truthBoundary"] != "temporal-analysis-candidate-not-canon":
        raise TemporalModelError("temporal_model_canon_promotion_forbidden", "compiler truth boundary cannot promote story truth", status=403)
    if item["avatarParticipationClaimed"] is not False:
        raise TemporalModelError("temporal_model_avatar_claim_forbidden", "temporal compilation cannot claim Avatar participation", status=403)
    item["provenanceDigest"] = _digest_document(item)
    return item


def validate_compiler_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "actorId", "actorKind", "invocationId", "producerId",
            "producerVersion", "modelId", "modelVersion", "adapterId",
            "adapterVersion", "promptId", "promptVersion", "createdAt",
            "truthBoundary", "avatarParticipationClaimed", "provenanceDigest",
        },
        "compilerProvenance",
    )
    supplied = _digest(item.pop("provenanceDigest"), "compilerProvenance.provenanceDigest")
    rebuilt = seal_compiler_provenance(item)
    if rebuilt["provenanceDigest"] != supplied:
        raise TemporalModelError("temporal_model_digest_drift", "compiler provenance digest drifted")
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
    hierarchy_manifest_id: str,
    hierarchy_projection_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    source_bindings: Sequence[Mapping[str, Any]],
    story_events: Sequence[Mapping[str, Any]],
    story_relations: Sequence[Mapping[str, Any]],
    discourse_occurrences: Sequence[Mapping[str, Any]],
    discourse_transitions: Sequence[Mapping[str, Any]],
    compiler_provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
    authority: Mapping[str, Any] | None = None,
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
        "hierarchyManifestId": hierarchy_manifest_id,
        "hierarchyProjectionDigest": hierarchy_projection_digest,
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "sourceBindings": sorted(
            [validate_source_binding(item) for item in source_bindings],
            key=lambda item: item["sourceBindingId"],
        ),
        "storyEvents": sorted(
            [validate_story_event(item) for item in story_events],
            key=lambda item: item["eventId"],
        ),
        "storyRelations": sorted(
            [validate_story_relation(item) for item in story_relations],
            key=lambda item: item["relationId"],
        ),
        "discourseOccurrences": sorted(
            [validate_discourse_occurrence(item) for item in discourse_occurrences],
            key=lambda item: item["occurrenceId"],
        ),
        "discourseTransitions": sorted(
            [validate_discourse_transition(item) for item in discourse_transitions],
            key=lambda item: item["transitionId"],
        ),
        "compilerProvenance": validate_compiler_provenance(compiler_provenance),
        "authority": _copy(dict(authority or AUTHORITY)),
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
            "manuscriptDigest", "acceptedHead", "hierarchyManifestId",
            "hierarchyProjectionDigest", "expectedParentRevisionId",
            "expectedParentRecordDigest", "sourceBindings", "storyEvents",
            "storyRelations", "discourseOccurrences", "discourseTransitions",
            "compilerProvenance", "authority", "actorId", "createdAt", "requestDigest",
        },
        "request",
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "request schema is unsupported", status=400)
    for field in (
        "requestId", "idempotencyKey", "modelId", "revisionId", "projectId",
        "manuscriptVersionId", "hierarchyManifestId", "actorId",
    ):
        request[field] = _identifier(request[field], f"request.{field}")
    request["modelVersion"] = _semver(request["modelVersion"])
    if request["changeClass"] not in CHANGE_CLASSES:
        raise TemporalModelError("temporal_model_input_invalid", "request changeClass is unsupported", status=400)
    request["manuscriptDigest"] = _digest(request["manuscriptDigest"], "request.manuscriptDigest")
    request["hierarchyProjectionDigest"] = _digest(
        request["hierarchyProjectionDigest"], "request.hierarchyProjectionDigest"
    )
    head = _closed(request["acceptedHead"], {"manuscriptVersionId", "manuscriptDigest"}, "request.acceptedHead")
    head["manuscriptVersionId"] = _identifier(head["manuscriptVersionId"], "request.acceptedHead.manuscriptVersionId")
    head["manuscriptDigest"] = _digest(head["manuscriptDigest"], "request.acceptedHead.manuscriptDigest")
    request["acceptedHead"] = head
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"], "request.expectedParentRevisionId"
    )
    if request["expectedParentRecordDigest"] is not None:
        request["expectedParentRecordDigest"] = _digest(
            request["expectedParentRecordDigest"], "request.expectedParentRecordDigest"
        )
    if (request["expectedParentRevisionId"] is None) != (request["expectedParentRecordDigest"] is None):
        raise TemporalModelError("temporal_model_input_invalid", "parent revision ID and digest must appear together", status=400)
    if (request["expectedParentRevisionId"] is None) != (request["changeClass"] == "initial"):
        raise TemporalModelError(
            "temporal_model_version_invalid",
            "only a root revision may use changeClass initial",
            status=400,
        )
    request["compilerProvenance"] = validate_compiler_provenance(request["compilerProvenance"])
    if request["compilerProvenance"]["actorId"] != request["actorId"]:
        raise TemporalModelError("temporal_model_provenance_mismatch", "compiler actor does not match request actor", status=400)
    authority = _closed(request["authority"], set(AUTHORITY), "request.authority")
    if authority != AUTHORITY:
        raise TemporalModelError(
            "temporal_model_canon_promotion_forbidden",
            "temporal requests cannot mutate canon, accepted head, or model state through ticket review",
            status=403,
        )
    request["authority"] = authority
    request["createdAt"] = _timestamp(request["createdAt"], "request.createdAt")

    collections = (
        ("sourceBindings", validate_source_binding, "sourceBindingId", 1, MAX_SOURCE_BINDINGS),
        ("storyEvents", validate_story_event, "eventId", 1, MAX_EVENTS),
        ("storyRelations", validate_story_relation, "relationId", 0, MAX_RELATIONS),
        ("discourseOccurrences", validate_discourse_occurrence, "occurrenceId", 1, MAX_OCCURRENCES),
        ("discourseTransitions", validate_discourse_transition, "transitionId", 0, MAX_TRANSITIONS),
    )
    for field, validator, id_field, minimum, maximum in collections:
        raw = request[field]
        if not isinstance(raw, list) or not minimum <= len(raw) <= maximum:
            raise TemporalModelError(
                "temporal_model_input_invalid",
                f"request.{field} must contain between {minimum} and {maximum} items",
                status=400,
            )
        request[field] = [validator(item) for item in raw]
        ids = [item[id_field] for item in request[field]]
        if ids != sorted(ids):
            raise TemporalModelError("temporal_model_noncanonical_order", f"request.{field} must be sorted", status=400)
        if len(ids) != len(set(ids)):
            raise TemporalModelError("temporal_model_duplicate_id", f"request.{field} contains duplicate IDs", status=400)

    expected = _sealed_digest(request, "requestDigest")
    request["requestDigest"] = _digest(request["requestDigest"], "request.requestDigest")
    if request["requestDigest"] != expected:
        raise TemporalModelError("temporal_model_digest_drift", "request digest drifted")
    return request


def _ticket(
    request: Mapping[str, Any],
    conflict_type: str,
    severity: str,
    *,
    event_ids: Sequence[str] = (),
    occurrence_ids: Sequence[str] = (),
    relation_ids: Sequence[str] = (),
    transition_ids: Sequence[str] = (),
    source_binding_ids: Sequence[str] = (),
    observation_codes: Sequence[str] = (),
) -> dict[str, Any]:
    facts = {
        "eventIds": sorted(set(event_ids)),
        "occurrenceIds": sorted(set(occurrence_ids)),
        "relationIds": sorted(set(relation_ids)),
        "transitionIds": sorted(set(transition_ids)),
        "sourceBindingIds": sorted(set(source_binding_ids)),
        "observationCodes": sorted(set(observation_codes)),
    }
    identity_material = {
        "modelId": request["modelId"],
        "revisionId": request["revisionId"],
        "conflictType": conflict_type,
        "facts": facts,
    }
    ticket_id = f"temporal-ticket-{_digest_document(identity_material)[:24]}"
    document = {
        "schemaVersion": TICKET_SCHEMA_VERSION,
        "ticketId": ticket_id,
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
    document["ticketDigest"] = _sealed_digest(document, "ticketDigest")
    return validate_conflict_ticket(document)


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
        raise TemporalModelError("temporal_model_store_tampered", "conflict ticket schema is unsupported")
    for field in ("ticketId", "modelId", "modelRevisionId", "projectId", "manuscriptVersionId"):
        item[field] = _identifier(item[field], f"conflictTicket.{field}")
    if item["conflictType"] not in CONFLICT_TYPES or item["summaryCode"] != item["conflictType"]:
        raise TemporalModelError("temporal_model_store_tampered", "conflict ticket type is invalid")
    if item["severity"] not in ("warning", "error"):
        raise TemporalModelError("temporal_model_store_tampered", "conflict ticket severity is invalid")
    facts = _closed(
        item["facts"],
        {
            "eventIds", "occurrenceIds", "relationIds", "transitionIds",
            "sourceBindingIds", "observationCodes",
        },
        "conflictTicket.facts",
    )
    for field in ("eventIds", "occurrenceIds", "relationIds", "transitionIds", "sourceBindingIds"):
        facts[field] = _identifier_list(
            facts[field], f"conflictTicket.facts.{field}", minimum=0, maximum=MAX_REFS_PER_ITEM
        )
    facts["observationCodes"] = _identifier_list(
        facts["observationCodes"],
        "conflictTicket.facts.observationCodes",
        minimum=1,
        maximum=64,
    )
    item["facts"] = facts
    if (
        item["statusAtCreation"] != "open"
        or item["reviewRequired"] is not True
        or item["reviewRoute"] != "human:creative-director"
        or item["autoResolutionAllowed"] is not False
        or item["authority"] != REVIEW_AUTHORITY
    ):
        raise TemporalModelError("temporal_model_store_tampered", "conflict ticket review boundary drifted")
    supplied = _digest(item["ticketDigest"], "conflictTicket.ticketDigest")
    if supplied != _sealed_digest(item, "ticketDigest"):
        raise TemporalModelError("temporal_model_digest_drift", "conflict ticket digest drifted")
    return item


def _before_edges(relations: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, str]]:
    result: list[tuple[str, str, str]] = []
    for relation in relations:
        if relation["relationType"] == "before":
            result.append((relation["fromEventId"], relation["toEventId"], relation["relationId"]))
        elif relation["relationType"] == "after":
            result.append((relation["toEventId"], relation["fromEventId"], relation["relationId"]))
    return sorted(result)


def _cyclic_components(
    event_ids: Sequence[str],
    before_edges: Sequence[tuple[str, str, str]],
) -> list[tuple[list[str], list[str]]]:
    adjacency: dict[str, list[str]] = {event_id: [] for event_id in event_ids}
    for source_id, target_id, _ in before_edges:
        adjacency[source_id].append(target_id)
    for targets in adjacency.values():
        targets.sort()
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    components: list[list[str]] = []

    def visit(event_id: str) -> None:
        nonlocal index
        indices[event_id] = index
        lowlink[event_id] = index
        index += 1
        stack.append(event_id)
        on_stack.add(event_id)
        for target_id in adjacency[event_id]:
            if target_id not in indices:
                visit(target_id)
                lowlink[event_id] = min(lowlink[event_id], lowlink[target_id])
            elif target_id in on_stack:
                lowlink[event_id] = min(lowlink[event_id], indices[target_id])
        if lowlink[event_id] == indices[event_id]:
            component: list[str] = []
            while stack:
                current = stack.pop()
                on_stack.remove(current)
                component.append(current)
                if current == event_id:
                    break
            components.append(sorted(component))

    for event_id in sorted(event_ids):
        if event_id not in indices:
            visit(event_id)
    result: list[tuple[list[str], list[str]]] = []
    for component in components:
        members = set(component)
        relation_ids = sorted(
            relation_id
            for source_id, target_id, relation_id in before_edges
            if source_id in members and target_id in members
        )
        self_loop = any(source_id == target_id and source_id in members for source_id, target_id, _ in before_edges)
        if len(component) > 1 or self_loop:
            result.append((component, relation_ids))
    return sorted(result)


def _temporal_index(request: Mapping[str, Any]) -> dict[str, Any]:
    story_groups: dict[int, list[str]] = defaultdict(list)
    unknown_events: list[str] = []
    for event in request["storyEvents"]:
        ordinal = event["storyPosition"]["storyOrdinal"]
        if ordinal is None:
            unknown_events.append(event["eventId"])
        else:
            story_groups[int(ordinal)].append(event["eventId"])
    discourse_groups: dict[int, list[str]] = defaultdict(list)
    event_occurrences: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for occurrence in request["discourseOccurrences"]:
        ordinal = int(occurrence["discourseOrdinal"])
        discourse_groups[ordinal].append(occurrence["occurrenceId"])
        event_occurrences[occurrence["eventId"]].append((ordinal, occurrence["occurrenceId"]))
    feature_counts = {
        "flashbacks": sum(item["displacement"] == "flashback" for item in request["discourseOccurrences"]),
        "flashforwards": sum(item["displacement"] == "flashforward" for item in request["discourseOccurrences"]),
        "ellipses": sum(item["transitionType"] == "ellipsis" for item in request["discourseTransitions"]),
        "repetitionDeclarations": sum(
            item["frequency"]["repetitionMode"] not in ("none", "unknown")
            for item in request["storyEvents"]
        ),
        "knownStoryDurations": sum(item["storyDuration"]["kind"] != "unknown" for item in request["storyEvents"]),
        "knownDiscourseDurations": sum(
            item["discourseDuration"]["kind"] != "unknown"
            for item in request["discourseOccurrences"]
        ),
        "explicitFrequencies": sum(item["frequency"]["frequencyMode"] != "unknown" for item in request["storyEvents"]),
    }
    result = {
        "schemaVersion": "hapa.temporal-order-index.v1",
        "storyOrder": [
            {"storyOrdinal": ordinal, "eventIds": sorted(event_ids)}
            for ordinal, event_ids in sorted(story_groups.items())
        ],
        "unknownStoryOrderEventIds": sorted(unknown_events),
        "discourseOrder": [
            {"discourseOrdinal": ordinal, "occurrenceIds": sorted(occurrence_ids)}
            for ordinal, occurrence_ids in sorted(discourse_groups.items())
        ],
        "eventOccurrences": [
            {
                "eventId": event_id,
                "occurrenceIds": [occurrence_id for _, occurrence_id in sorted(values)],
            }
            for event_id, values in sorted(event_occurrences.items())
        ],
        "featureCounts": feature_counts,
        "indexDigest": "",
    }
    result["indexDigest"] = _sealed_digest(result, "indexDigest")
    return result


def _source_ids(*items: Mapping[str, Any]) -> list[str]:
    result: set[str] = set()
    for item in items:
        result.update(item.get("sourceBindingIds") or [])
    return sorted(result)


def compute_temporal_conflicts(request: Mapping[str, Any]) -> list[dict[str, Any]]:
    events = {item["eventId"]: item for item in request["storyEvents"]}
    occurrences = {item["occurrenceId"]: item for item in request["discourseOccurrences"]}
    relations = request["storyRelations"]
    transitions = request["discourseTransitions"]
    tickets: dict[str, dict[str, Any]] = {}

    def add(ticket: dict[str, Any]) -> None:
        tickets[ticket["ticketId"]] = ticket

    before_edges = _before_edges(relations)
    for event_ids, relation_ids in _cyclic_components(sorted(events), before_edges):
        source_ids = _source_ids(*(item for item in relations if item["relationId"] in relation_ids))
        add(_ticket(
            request, "chronology-cycle", "error", event_ids=event_ids,
            relation_ids=relation_ids, source_binding_ids=source_ids,
            observation_codes=["before-after-cycle"],
        ))

    simultaneous_pairs: set[frozenset[str]] = set()
    for relation in relations:
        left = events[relation["fromEventId"]]
        right = events[relation["toEventId"]]
        left_ordinal = left["storyPosition"]["storyOrdinal"]
        right_ordinal = right["storyPosition"]["storyOrdinal"]
        relation_type = relation["relationType"]
        if relation_type == "simultaneous":
            simultaneous_pairs.add(frozenset((left["eventId"], right["eventId"])))
        conflict = (
            relation_type == "before" and left_ordinal is not None and right_ordinal is not None and left_ordinal >= right_ordinal
        ) or (
            relation_type == "after" and left_ordinal is not None and right_ordinal is not None and left_ordinal <= right_ordinal
        ) or (
            relation_type == "simultaneous" and left_ordinal is not None and right_ordinal is not None and left_ordinal != right_ordinal
        )
        if conflict:
            add(_ticket(
                request, "relation-order-conflict", "error",
                event_ids=[left["eventId"], right["eventId"]],
                relation_ids=[relation["relationId"]],
                source_binding_ids=_source_ids(left, right, relation),
                observation_codes=[f"{relation_type}-contradicts-story-ordinals"],
            ))
        if (
            relation_type in ("before", "after")
            and left_ordinal is not None
            and right_ordinal is not None
        ):
            before_event, after_event = (left, right) if relation_type == "before" else (right, left)
            duration = before_event["storyDuration"]
            before_ordinal = before_event["storyPosition"]["storyOrdinal"]
            after_ordinal = after_event["storyPosition"]["storyOrdinal"]
            if (
                duration["kind"] != "unknown"
                and duration["unit"] == "story-beats"
                and before_ordinal is not None
                and after_ordinal is not None
                and before_ordinal + float(duration["maximum"]) > after_ordinal
            ):
                add(_ticket(
                    request, "duration-order-conflict", "warning",
                    event_ids=[before_event["eventId"], after_event["eventId"]],
                    relation_ids=[relation["relationId"]],
                    source_binding_ids=_source_ids(before_event, after_event, relation),
                    observation_codes=["story-duration-crosses-before-boundary"],
                ))

    story_ordinals: dict[int, list[str]] = defaultdict(list)
    for event in events.values():
        ordinal = event["storyPosition"]["storyOrdinal"]
        if ordinal is not None:
            story_ordinals[int(ordinal)].append(event["eventId"])
    for event_ids in story_ordinals.values():
        if len(event_ids) < 2:
            continue
        unexplained = [
            pair
            for index, left_id in enumerate(sorted(event_ids))
            for pair in [frozenset((left_id, right_id)) for right_id in sorted(event_ids)[index + 1:]]
            if pair not in simultaneous_pairs
        ]
        if unexplained:
            related_events = [events[event_id] for event_id in event_ids]
            add(_ticket(
                request, "story-order-collision", "warning", event_ids=event_ids,
                source_binding_ids=_source_ids(*related_events),
                observation_codes=["shared-story-ordinal-without-simultaneous-relation"],
            ))

    discourse_ordinals: dict[int, list[str]] = defaultdict(list)
    for occurrence in occurrences.values():
        discourse_ordinals[int(occurrence["discourseOrdinal"])].append(occurrence["occurrenceId"])
    for occurrence_ids in discourse_ordinals.values():
        if len(occurrence_ids) > 1:
            related = [occurrences[item] for item in occurrence_ids]
            add(_ticket(
                request, "discourse-order-collision", "warning", occurrence_ids=occurrence_ids,
                event_ids=[item["eventId"] for item in related],
                source_binding_ids=_source_ids(*related),
                observation_codes=["shared-discourse-ordinal"],
            ))

    ordered_occurrences = sorted(
        occurrences.values(), key=lambda item: (item["discourseOrdinal"], item["occurrenceId"])
    )
    for occurrence in ordered_occurrences:
        displacement = occurrence["displacement"]
        if displacement not in ("flashback", "flashforward"):
            continue
        reference = occurrences[occurrence["referenceOccurrenceId"]]
        current_ordinal = events[occurrence["eventId"]]["storyPosition"]["storyOrdinal"]
        reference_ordinal = events[reference["eventId"]]["storyPosition"]["storyOrdinal"]
        if current_ordinal is None or reference_ordinal is None:
            add(_ticket(
                request, f"{displacement}-unverifiable", "warning",
                event_ids=[occurrence["eventId"], reference["eventId"]],
                occurrence_ids=[occurrence["occurrenceId"], reference["occurrenceId"]],
                source_binding_ids=_source_ids(occurrence, reference),
                observation_codes=["missing-story-ordinal"],
            ))
        elif (displacement == "flashback" and current_ordinal >= reference_ordinal) or (
            displacement == "flashforward" and current_ordinal <= reference_ordinal
        ):
            add(_ticket(
                request, f"{displacement}-direction-conflict", "error",
                event_ids=[occurrence["eventId"], reference["eventId"]],
                occurrence_ids=[occurrence["occurrenceId"], reference["occurrenceId"]],
                source_binding_ids=_source_ids(occurrence, reference),
                observation_codes=[f"{displacement}-contradicts-story-order"],
            ))

    for previous, current in zip(ordered_occurrences, ordered_occurrences[1:]):
        previous_story = events[previous["eventId"]]["storyPosition"]["storyOrdinal"]
        current_story = events[current["eventId"]]["storyPosition"]["storyOrdinal"]
        if (
            previous_story is not None
            and current_story is not None
            and current_story < previous_story
            and current["displacement"] == "none"
        ):
            add(_ticket(
                request, "unmarked-temporal-displacement", "warning",
                event_ids=[previous["eventId"], current["eventId"]],
                occurrence_ids=[previous["occurrenceId"], current["occurrenceId"]],
                source_binding_ids=_source_ids(previous, current),
                observation_codes=["backward-story-jump-without-flashback"],
            ))

    occurrences_by_event: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for occurrence in occurrences.values():
        occurrences_by_event[occurrence["eventId"]].append(occurrence)
    for event in events.values():
        actual = len(occurrences_by_event[event["eventId"]])
        declared = event["frequency"]["discoursePresentationCount"]
        if declared is not None and declared != actual:
            add(_ticket(
                request, "frequency-count-conflict", "warning", event_ids=[event["eventId"]],
                occurrence_ids=[item["occurrenceId"] for item in occurrences_by_event[event["eventId"]]],
                source_binding_ids=_source_ids(event, *occurrences_by_event[event["eventId"]]),
                observation_codes=["declared-discourse-count-does-not-match-occurrences"],
            ))
        repetition = event["frequency"]["repetitionMode"]
        if (repetition == "recounted" and actual < 2) or (repetition == "none" and actual > 1):
            add(_ticket(
                request, "repetition-declaration-conflict", "warning",
                event_ids=[event["eventId"]],
                occurrence_ids=[item["occurrenceId"] for item in occurrences_by_event[event["eventId"]]],
                source_binding_ids=_source_ids(event, *occurrences_by_event[event["eventId"]]),
                observation_codes=["repetition-mode-does-not-match-occurrences"],
            ))

    transitions_by_pair = {
        (item["fromOccurrenceId"], item["toOccurrenceId"]): item for item in transitions
    }
    for transition in transitions:
        left = occurrences[transition["fromOccurrenceId"]]
        right = occurrences[transition["toOccurrenceId"]]
        if transition["transitionType"] == "ellipsis":
            if right["discourseOrdinal"] != left["discourseOrdinal"] + 1:
                add(_ticket(
                    request, "ellipsis-order-conflict", "error",
                    occurrence_ids=[left["occurrenceId"], right["occurrenceId"]],
                    event_ids=[left["eventId"], right["eventId"]],
                    transition_ids=[transition["transitionId"]],
                    source_binding_ids=_source_ids(left, right, transition),
                    observation_codes=["ellipsis-endpoints-not-adjacent-in-discourse"],
                ))
            duration = transition["omittedDuration"]
            if duration["kind"] == "exact" and float(duration["minimum"]) == 0:
                add(_ticket(
                    request, "ellipsis-duration-conflict", "warning",
                    occurrence_ids=[left["occurrenceId"], right["occurrenceId"]],
                    transition_ids=[transition["transitionId"]],
                    source_binding_ids=_source_ids(transition),
                    observation_codes=["explicit-ellipsis-has-zero-omitted-duration"],
                ))
            left_story = events[left["eventId"]]["storyPosition"]["storyOrdinal"]
            right_story = events[right["eventId"]]["storyPosition"]["storyOrdinal"]
            if left_story is not None and right_story is not None and right_story <= left_story:
                add(_ticket(
                    request, "ellipsis-order-conflict", "error",
                    occurrence_ids=[left["occurrenceId"], right["occurrenceId"]],
                    event_ids=[left["eventId"], right["eventId"]],
                    transition_ids=[transition["transitionId"]],
                    source_binding_ids=_source_ids(left, right, transition),
                    observation_codes=["ellipsis-does-not-advance-story-order"],
                ))
    for left, right in zip(ordered_occurrences, ordered_occurrences[1:]):
        left_story = events[left["eventId"]]["storyPosition"]["storyOrdinal"]
        right_story = events[right["eventId"]]["storyPosition"]["storyOrdinal"]
        transition = transitions_by_pair.get((left["occurrenceId"], right["occurrenceId"]))
        if (
            left_story is not None
            and right_story is not None
            and right_story > left_story + 1
            and (transition is None or transition["transitionType"] not in ("ellipsis", "summary-gap"))
        ):
            add(_ticket(
                request, "implicit-ellipsis-gap", "warning",
                occurrence_ids=[left["occurrenceId"], right["occurrenceId"]],
                event_ids=[left["eventId"], right["eventId"]],
                transition_ids=[] if transition is None else [transition["transitionId"]],
                source_binding_ids=_source_ids(left, right, *([] if transition is None else [transition])),
                observation_codes=["story-order-gap-without-explicit-ellipsis"],
            ))

    conflicting_sources = {
        item["sourceBindingId"] for item in request["sourceBindings"]
        if item["truthStatus"] == "conflicting"
    }
    for collection, id_field, fact_field in (
        (request["storyEvents"], "eventId", "event_ids"),
        (request["storyRelations"], "relationId", "relation_ids"),
        (request["discourseOccurrences"], "occurrenceId", "occurrence_ids"),
        (request["discourseTransitions"], "transitionId", "transition_ids"),
    ):
        for item in collection:
            used = sorted(set(item["sourceBindingIds"]) & conflicting_sources)
            if not used and item["truthStatus"] != "candidate-conflicting":
                continue
            kwargs: dict[str, Sequence[str]] = {
                "source_binding_ids": used or item["sourceBindingIds"],
                fact_field: [item[id_field]],
            }
            if "eventId" in item and id_field != "eventId":
                kwargs["event_ids"] = [item["eventId"]]
            add(_ticket(
                request, "source-evidence-conflict", "warning",
                observation_codes=["temporal-element-cites-conflicting-source"],
                **kwargs,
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
            "rationale", "actorId", "actorKind", "createdAt", "authority",
            "requestDigest",
        },
        "ticketReviewRequest",
    )
    if request["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_input_invalid", "ticket review schema is unsupported", status=400)
    for field in ("reviewId", "idempotencyKey", "ticketId", "modelId", "modelRevisionId", "actorId"):
        request[field] = _identifier(request[field], f"ticketReviewRequest.{field}")
    for field in ("modelRecordDigest", "ticketDigest"):
        request[field] = _digest(request[field], f"ticketReviewRequest.{field}")
    request["expectedParentReviewId"] = _nullable_identifier(
        request["expectedParentReviewId"], "ticketReviewRequest.expectedParentReviewId"
    )
    if request["expectedParentReviewDigest"] is not None:
        request["expectedParentReviewDigest"] = _digest(
            request["expectedParentReviewDigest"], "ticketReviewRequest.expectedParentReviewDigest"
        )
    if (request["expectedParentReviewId"] is None) != (request["expectedParentReviewDigest"] is None):
        raise TemporalModelError("temporal_model_input_invalid", "review parent ID and digest must appear together", status=400)
    if request["decision"] not in REVIEW_DECISIONS:
        raise TemporalModelError("temporal_model_input_invalid", "ticket review decision is unsupported", status=400)
    if not isinstance(request["rationale"], str) or not request["rationale"].strip() or len(request["rationale"].strip()) > 4_000:
        raise TemporalModelError("temporal_model_input_invalid", "ticket review rationale must be bounded non-empty text", status=400)
    request["rationale"] = request["rationale"].strip()
    if request["actorKind"] != "human" or (
        request["actorId"] != "human" and not request["actorId"].startswith("human:")
    ):
        raise TemporalModelError("temporal_model_human_review_required", "ticket review requires an explicit human actor", status=403)
    request["createdAt"] = _timestamp(request["createdAt"], "ticketReviewRequest.createdAt")
    if request["authority"] != REVIEW_AUTHORITY:
        raise TemporalModelError("temporal_model_canon_promotion_forbidden", "ticket review cannot mutate story truth, model, canon, or accepted head", status=403)
    expected = _sealed_digest(request, "requestDigest")
    request["requestDigest"] = _digest(request["requestDigest"], "ticketReviewRequest.requestDigest")
    if request["requestDigest"] != expected:
        raise TemporalModelError("temporal_model_digest_drift", "ticket review request digest drifted")
    return request


def _resulting_review_status(current: str, decision: str) -> str:
    if decision == "acknowledge" and current == "open":
        return "acknowledged"
    if decision == "resolve" and current in ("open", "acknowledged"):
        return "resolved"
    if decision == "dismiss" and current in ("open", "acknowledged"):
        return "dismissed"
    if decision == "reopen" and current in ("resolved", "dismissed"):
        return "open"
    raise TemporalModelError(
        "temporal_ticket_review_transition_invalid",
        f"ticket review decision {decision} is invalid from {current}",
        status=400,
    )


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
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review schema is unsupported")
    for field in ("reviewId", "ticketId", "modelId", "modelRevisionId", "actorId"):
        record[field] = _identifier(record[field], f"ticketReview.{field}")
    for field in ("modelRecordDigest", "ticketDigest"):
        record[field] = _digest(record[field], f"ticketReview.{field}")
    record["sequence"] = _positive_integer(record["sequence"], "ticketReview.sequence")
    record["parentReviewId"] = _nullable_identifier(record["parentReviewId"], "ticketReview.parentReviewId")
    if record["parentReviewDigest"] is not None:
        record["parentReviewDigest"] = _digest(record["parentReviewDigest"], "ticketReview.parentReviewDigest")
    if (record["parentReviewId"] is None) != (record["parentReviewDigest"] is None):
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review parent binding is incomplete")
    if record["decision"] not in REVIEW_DECISIONS or record["resultingStatus"] not in REVIEW_STATUSES:
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review state is invalid")
    if not isinstance(record["rationale"], str) or not record["rationale"] or len(record["rationale"]) > 4_000:
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review rationale is invalid")
    if record["actorKind"] != "human" or (
        record["actorId"] != "human" and not record["actorId"].startswith("human:")
    ):
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review lacks human attribution")
    record["createdAt"] = _timestamp(record["createdAt"], "ticketReview.createdAt")
    if record["authority"] != REVIEW_AUTHORITY:
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review authority drifted")
    identity = _closed(
        record["request"], {"schemaVersion", "idempotencyKey", "requestDigest"}, "ticketReview.request"
    )
    if identity["schemaVersion"] != REVIEW_REQUEST_SCHEMA_VERSION:
        raise TemporalModelError("temporal_model_store_tampered", "stored ticket review request schema is unsupported")
    identity["idempotencyKey"] = _identifier(identity["idempotencyKey"], "ticketReview.request.idempotencyKey")
    identity["requestDigest"] = _digest(identity["requestDigest"], "ticketReview.request.requestDigest")
    record["request"] = identity
    supplied = _digest(record["recordDigest"], "ticketReview.recordDigest")
    if supplied != _sealed_digest(record, "recordDigest"):
        raise TemporalModelError("temporal_model_digest_drift", "stored ticket review digest drifted")
    return record


def _model_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
    index = _temporal_index(request)
    tickets = compute_temporal_conflicts(request)
    conflicts = {
        "schemaVersion": "hapa.temporal-conflict-set.v1",
        "ticketCount": len(tickets),
        "openAtCreationCount": len(tickets),
        "tickets": tickets,
        "conflictDigest": "",
    }
    conflicts["conflictDigest"] = _sealed_digest(conflicts, "conflictDigest")
    record = {
        "schemaVersion": MODEL_SCHEMA_VERSION,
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
        "hierarchyManifestId": request["hierarchyManifestId"],
        "hierarchyProjectionDigest": request["hierarchyProjectionDigest"],
        "sourceBindings": _copy(request["sourceBindings"]),
        "storyEvents": _copy(request["storyEvents"]),
        "storyRelations": _copy(request["storyRelations"]),
        "discourseOccurrences": _copy(request["discourseOccurrences"]),
        "discourseTransitions": _copy(request["discourseTransitions"]),
        "temporalIndex": index,
        "conflicts": conflicts,
        "compilerProvenance": _copy(request["compilerProvenance"]),
        "authority": _copy(AUTHORITY),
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


def _request_from_model_record(record: Mapping[str, Any]) -> dict[str, Any]:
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
        "hierarchyManifestId": record["hierarchyManifestId"],
        "hierarchyProjectionDigest": record["hierarchyProjectionDigest"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "sourceBindings": record["sourceBindings"],
        "storyEvents": record["storyEvents"],
        "storyRelations": record["storyRelations"],
        "discourseOccurrences": record["discourseOccurrences"],
        "discourseTransitions": record["discourseTransitions"],
        "compilerProvenance": record["compilerProvenance"],
        "authority": record["authority"],
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": identity["requestDigest"],
    }


class TemporalModelStore:
    """Append-only story/discourse time models and review-only conflict tickets.

    The store consumes exact immutable source identities. It never stores source
    prose, moves an accepted manuscript head, or promotes a temporal claim to
    canon. Current model and ticket status are read projections over immutable
    revision/review chains.
    """

    def __init__(self, db: Database):
        self.db = db
        self.hierarchies = HierarchyStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS temporal_models (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,manuscript_version_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_temporal_models_project
              ON temporal_models(project_id,manuscript_version_id,created_at);

            CREATE TABLE IF NOT EXISTS temporal_model_revisions (
              revision_id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES temporal_models(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              model_version TEXT NOT NULL,
              change_class TEXT NOT NULL CHECK(change_class IN ('initial','patch','minor','major')),
              parent_revision_id TEXT REFERENCES temporal_model_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              accepted_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              accepted_head_digest TEXT NOT NULL CHECK(length(accepted_head_digest)=64),
              hierarchy_manifest_id TEXT NOT NULL,
              hierarchy_projection_digest TEXT NOT NULL CHECK(length(hierarchy_projection_digest)=64),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_temporal_model_root
              ON temporal_model_revisions(model_id) WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_temporal_model_tail
              ON temporal_model_revisions(model_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS temporal_conflict_tickets (
              id TEXT PRIMARY KEY,
              model_id TEXT NOT NULL REFERENCES temporal_models(id),
              model_revision_id TEXT NOT NULL REFERENCES temporal_model_revisions(revision_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              conflict_type TEXT NOT NULL,
              severity TEXT NOT NULL CHECK(severity IN ('warning','error')),
              record_json TEXT NOT NULL,
              ticket_digest TEXT NOT NULL CHECK(length(ticket_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(model_revision_id,ticket_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_temporal_tickets_revision
              ON temporal_conflict_tickets(model_revision_id,conflict_type,id);
            CREATE INDEX IF NOT EXISTS idx_temporal_tickets_project
              ON temporal_conflict_tickets(project_id,model_id,created_at,id);

            CREATE TABLE IF NOT EXISTS temporal_conflict_ticket_reviews (
              review_id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES temporal_conflict_tickets(id),
              model_id TEXT NOT NULL REFERENCES temporal_models(id),
              model_revision_id TEXT NOT NULL REFERENCES temporal_model_revisions(revision_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_review_id TEXT REFERENCES temporal_conflict_ticket_reviews(review_id),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_temporal_ticket_review_root
              ON temporal_conflict_ticket_reviews(ticket_id) WHERE parent_review_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_temporal_ticket_review_tail
              ON temporal_conflict_ticket_reviews(ticket_id,sequence DESC);

            CREATE TRIGGER IF NOT EXISTS temporal_models_no_update
            BEFORE UPDATE ON temporal_models
            BEGIN SELECT RAISE(ABORT, 'temporal model identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_models_no_delete
            BEFORE DELETE ON temporal_models
            BEGIN SELECT RAISE(ABORT, 'temporal model identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_model_revisions_no_update
            BEFORE UPDATE ON temporal_model_revisions
            BEGIN SELECT RAISE(ABORT, 'temporal model revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_model_revisions_no_delete
            BEFORE DELETE ON temporal_model_revisions
            BEGIN SELECT RAISE(ABORT, 'temporal model revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_conflict_tickets_no_update
            BEFORE UPDATE ON temporal_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'temporal conflict tickets are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_conflict_tickets_no_delete
            BEFORE DELETE ON temporal_conflict_tickets
            BEGIN SELECT RAISE(ABORT, 'temporal conflict tickets are durable'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_ticket_reviews_no_update
            BEFORE UPDATE ON temporal_conflict_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'temporal ticket reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS temporal_ticket_reviews_no_delete
            BEFORE DELETE ON temporal_conflict_ticket_reviews
            BEGIN SELECT RAISE(ABORT, 'temporal ticket reviews are durable'); END;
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
        return dict(row) if row is not None else None

    @staticmethod
    def _all(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        return [dict(row) for row in connection.execute(query, params).fetchall()]

    def hierarchy_source_binding(
        self,
        project_id: str,
        manuscript_version_id: str,
        hierarchy_unit_id: str,
        source_binding_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        manuscript_version_id = _identifier(manuscript_version_id, "manuscriptVersionId")
        hierarchy_unit_id = _identifier(hierarchy_unit_id, "hierarchyUnitId")
        source_binding_id = _identifier(source_binding_id, "sourceBindingId")
        hierarchy = self.hierarchies.inspect(project_id, manuscript_version_id)
        unit = next((item for item in hierarchy["units"] if item["unitId"] == hierarchy_unit_id), None)
        if unit is None:
            raise TemporalModelError("temporal_model_stale_hierarchy", "hierarchy source unit is not active", status=404)
        manifest = self.db.one(
            "SELECT actor_id,created_at,parser_version FROM hierarchy_manifests WHERE id=? AND project_id=?",
            (hierarchy["manifestId"], project_id),
        )
        if manifest is None:
            raise TemporalModelError("temporal_model_source_unsealed", "hierarchy manifest is unavailable")
        provenance = seal_source_provenance({
            "schemaVersion": SOURCE_PROVENANCE_SCHEMA_VERSION,
            "actorId": manifest["actor_id"],
            "actorKind": "system",
            "invocationId": hierarchy["manifestId"],
            "producerId": "hapa-hierarchy-parser",
            "producerVersion": manifest["parser_version"],
            "modelId": None,
            "modelVersion": None,
            "adapterId": None,
            "adapterVersion": None,
            "promptId": None,
            "promptVersion": None,
            "createdAt": manifest["created_at"],
        })
        return seal_source_binding({
            "schemaVersion": SOURCE_SCHEMA_VERSION,
            "sourceBindingId": source_binding_id,
            "sourceType": "hierarchy-unit-source",
            "recordId": hierarchy["manifestId"],
            "recordRevisionId": hierarchy_unit_id,
            "recordDigest": unit["contentDigest"],
            "projectId": project_id,
            "manuscriptVersionId": manuscript_version_id,
            "manuscriptDigest": hierarchy["manuscriptDigest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "hierarchyUnitId": hierarchy_unit_id,
            "unitDigest": unit["contentDigest"],
            "truthStatus": "source-text",
            "reviewStatus": "exact-source-not-semantic-claim",
            "provenance": provenance,
        })

    def candidate_source_binding(
        self,
        candidate_revision_id: str,
        source_binding_id: str,
    ) -> dict[str, Any]:
        candidate_revision_id = _identifier(candidate_revision_id, "candidateRevisionId")
        source_binding_id = _identifier(source_binding_id, "sourceBindingId")
        row = self.db.one(
            """SELECT c.*,b.request_id,b.request_digest,b.provider_id,b.provider_version,
                      b.model_id,b.model_version,b.adapter_id,b.adapter_version,
                      b.prompt_id,b.prompt_version,b.actor_id AS batch_actor_id,
                      b.created_at AS batch_created_at
               FROM semantic_distillation_candidates c
               JOIN semantic_distillation_batches b ON b.id=c.batch_id
               WHERE c.revision_id=? AND c.semantic_kind='chronology'""",
            (candidate_revision_id,),
        )
        if row is None:
            raise TemporalModelError(
                "temporal_model_source_unsealed",
                "temporal semantic source must be an immutable chronology candidate revision",
                status=404,
            )
        hierarchy = self.hierarchies.inspect(row["project_id"], row["manuscript_version_id"])
        unit = next((item for item in hierarchy["units"] if item["unitId"] == row["hierarchy_unit_id"]), None)
        if unit is None:
            raise TemporalModelError("temporal_model_stale_hierarchy", "candidate hierarchy unit is not active")
        tails = self.db.all(
            """SELECT d.* FROM semantic_distillation_review_decisions d
               WHERE d.candidate_revision_id=?
                 AND NOT EXISTS (
                   SELECT 1 FROM semantic_distillation_review_decisions child
                   WHERE child.supersedes_decision_id=d.id
                 )
               ORDER BY d.created_at,d.id""",
            (candidate_revision_id,),
        )
        if len(tails) > 1:
            raise TemporalModelError("temporal_model_source_ambiguous", "chronology candidate has multiple review tails")
        decision = tails[0]["decision"] if tails else None
        provenance = seal_source_provenance({
            "schemaVersion": SOURCE_PROVENANCE_SCHEMA_VERSION,
            "actorId": row["batch_actor_id"],
            "actorKind": "provider-model",
            "invocationId": row["request_id"],
            "producerId": row["provider_id"],
            "producerVersion": row["provider_version"],
            "modelId": row["model_id"],
            "modelVersion": row["model_version"],
            "adapterId": row["adapter_id"],
            "adapterVersion": row["adapter_version"],
            "promptId": row["prompt_id"],
            "promptVersion": row["prompt_version"],
            "createdAt": row["batch_created_at"],
        })
        return seal_source_binding({
            "schemaVersion": SOURCE_SCHEMA_VERSION,
            "sourceBindingId": source_binding_id,
            "sourceType": "semantic-distillation-candidate",
            "recordId": row["candidate_id"],
            "recordRevisionId": row["revision_id"],
            "recordDigest": row["payload_digest"],
            "projectId": row["project_id"],
            "manuscriptVersionId": row["manuscript_version_id"],
            "manuscriptDigest": hierarchy["manuscriptDigest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "hierarchyUnitId": row["hierarchy_unit_id"],
            "unitDigest": unit["contentDigest"],
            "truthStatus": row["evidence_status"],
            "reviewStatus": _review_status(decision),
            "provenance": provenance,
        })

    def _project_binding(
        self,
        connection: sqlite3.Connection,
        request: Mapping[str, Any],
        hierarchy: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        project = self._one(connection, "SELECT * FROM projects WHERE id=?", (request["projectId"],))
        if project is None:
            raise TemporalModelError("temporal_model_project_unknown", "temporal model project does not exist", status=404)
        version = self._one(
            connection,
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if version is None:
            raise TemporalModelError("temporal_model_cross_project_reference", "source manuscript version does not belong to project")
        if version["content_digest"] != request["manuscriptDigest"]:
            raise TemporalModelError("temporal_model_digest_drift", "source manuscript digest is stale")
        head = self._one(
            connection,
            "SELECT id,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (project["current_manuscript_version_id"], request["projectId"]),
        )
        if head is None or (
            head["id"] != request["acceptedHead"]["manuscriptVersionId"]
            or head["content_digest"] != request["acceptedHead"]["manuscriptDigest"]
        ):
            raise TemporalModelError(
                "temporal_model_accepted_head_stale",
                "accepted-head observation is stale; rebuild the proposal without mutating the head",
            )
        if (
            hierarchy["manifestId"] != request["hierarchyManifestId"]
            or hierarchy["projectionDigest"] != request["hierarchyProjectionDigest"]
            or hierarchy["manuscriptDigest"] != request["manuscriptDigest"]
        ):
            raise TemporalModelError("temporal_model_stale_hierarchy", "temporal model hierarchy binding is stale")
        return project, {item["unitId"]: item for item in hierarchy["units"]}

    def _expected_source_binding(
        self,
        source: Mapping[str, Any],
    ) -> dict[str, Any]:
        if source["sourceType"] == "hierarchy-unit-source":
            return self.hierarchy_source_binding(
                source["projectId"],
                source["manuscriptVersionId"],
                source["hierarchyUnitId"],
                source["sourceBindingId"],
            )
        return self.candidate_source_binding(source["recordRevisionId"], source["sourceBindingId"])

    def _validate_bindings(
        self,
        connection: sqlite3.Connection,
        request: Mapping[str, Any],
        units: Mapping[str, Mapping[str, Any]],
        expected_sources: Mapping[str, Mapping[str, Any]],
    ) -> None:
        source_by_id = {item["sourceBindingId"]: item for item in request["sourceBindings"]}
        for source in request["sourceBindings"]:
            if (
                source["projectId"] != request["projectId"]
                or source["manuscriptVersionId"] != request["manuscriptVersionId"]
                or source["manuscriptDigest"] != request["manuscriptDigest"]
                or source["hierarchyManifestId"] != request["hierarchyManifestId"]
                or source["hierarchyProjectionDigest"] != request["hierarchyProjectionDigest"]
            ):
                raise TemporalModelError(
                    "temporal_model_cross_project_reference",
                    "temporal source crosses project, manuscript, or hierarchy boundary",
                )
            unit = units.get(source["hierarchyUnitId"])
            if unit is None or unit["contentDigest"] != source["unitDigest"]:
                raise TemporalModelError("temporal_model_stale_hierarchy", "temporal source unit digest is stale")
            expected = expected_sources[source["sourceBindingId"]]
            if expected != source:
                raise TemporalModelError(
                    "temporal_model_provenance_mismatch",
                    "temporal source identity or producer provenance drifted from its immutable origin",
                )

        events = {item["eventId"]: item for item in request["storyEvents"]}
        occurrences = {item["occurrenceId"]: item for item in request["discourseOccurrences"]}
        used_sources: set[str] = set()

        def verify_sources(item: Mapping[str, Any], label: str) -> None:
            unknown = sorted(set(item["sourceBindingIds"]) - set(source_by_id))
            if unknown:
                raise TemporalModelError(
                    "temporal_model_source_unsealed",
                    f"{label} references unknown source bindings",
                    status=400,
                    details={"sourceBindingIds": unknown},
                )
            used_sources.update(item["sourceBindingIds"])

        story_object_ids = sorted({
            story_id for event in request["storyEvents"] for story_id in event["storyObjectIds"]
        })
        if story_object_ids:
            placeholders = ",".join("?" for _ in story_object_ids)
            rows = self._all(
                connection,
                f"SELECT id FROM story_objects WHERE project_id=? AND id IN ({placeholders})",
                (request["projectId"], *story_object_ids),
            )
            unknown_objects = sorted(set(story_object_ids) - {row["id"] for row in rows})
            if unknown_objects:
                raise TemporalModelError(
                    "temporal_model_cross_project_reference",
                    "temporal events reference unknown or cross-project Story Objects",
                    details={"storyObjectIds": unknown_objects},
                )

        for event in request["storyEvents"]:
            verify_sources(event, f"story event {event['eventId']}")
        for relation in request["storyRelations"]:
            verify_sources(relation, f"story relation {relation['relationId']}")
            if relation["fromEventId"] not in events or relation["toEventId"] not in events:
                raise TemporalModelError("temporal_model_endpoint_unknown", "story relation endpoint is unknown", status=400)
        for occurrence in request["discourseOccurrences"]:
            verify_sources(occurrence, f"discourse occurrence {occurrence['occurrenceId']}")
            if occurrence["eventId"] not in events:
                raise TemporalModelError("temporal_model_endpoint_unknown", "discourse occurrence event is unknown", status=400)
            if occurrence["referenceOccurrenceId"] is not None and occurrence["referenceOccurrenceId"] not in occurrences:
                raise TemporalModelError("temporal_model_endpoint_unknown", "displacement reference occurrence is unknown", status=400)
            source_units = {source_by_id[source_id]["hierarchyUnitId"] for source_id in occurrence["sourceBindingIds"]}
            if not source_units.issubset(occurrence["hierarchyUnitIds"]):
                raise TemporalModelError(
                    "temporal_model_selection_invalid",
                    "discourse occurrence hierarchy selection omits one of its exact source units",
                    status=400,
                )
            unknown_units = sorted(set(occurrence["hierarchyUnitIds"]) - set(units))
            if unknown_units:
                raise TemporalModelError(
                    "temporal_model_stale_hierarchy",
                    "discourse occurrence references inactive hierarchy units",
                    details={"hierarchyUnitIds": unknown_units},
                )
        for transition in request["discourseTransitions"]:
            verify_sources(transition, f"discourse transition {transition['transitionId']}")
            if transition["fromOccurrenceId"] not in occurrences or transition["toOccurrenceId"] not in occurrences:
                raise TemporalModelError("temporal_model_endpoint_unknown", "discourse transition endpoint is unknown", status=400)

        orphan_sources = sorted(set(source_by_id) - used_sources)
        if orphan_sources:
            raise TemporalModelError(
                "temporal_model_source_unsealed",
                "temporal request contains unused source bindings",
                status=400,
                details={"sourceBindingIds": orphan_sources},
            )

    def _stored_ticket(self, row: Mapping[str, Any]) -> dict[str, Any]:
        ticket = json_load(row["record_json"], None)
        if not isinstance(ticket, dict):
            raise TemporalModelError("temporal_model_store_tampered", "stored conflict ticket is malformed")
        checked = validate_conflict_ticket(ticket)
        if (
            checked["ticketId"] != row["id"]
            or checked["modelId"] != row["model_id"]
            or checked["modelRevisionId"] != row["model_revision_id"]
            or checked["projectId"] != row["project_id"]
            or checked["manuscriptVersionId"] != row["manuscript_version_id"]
            or checked["conflictType"] != row["conflict_type"]
            or checked["severity"] != row["severity"]
            or checked["ticketDigest"] != row["ticket_digest"]
        ):
            raise TemporalModelError("temporal_model_store_tampered", "stored conflict ticket columns drifted")
        return checked

    def _stored_review(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        if not isinstance(record, dict):
            raise TemporalModelError("temporal_model_store_tampered", "stored ticket review is malformed")
        checked = validate_ticket_review(record)
        if (
            checked["reviewId"] != row["review_id"]
            or checked["ticketId"] != row["ticket_id"]
            or checked["modelId"] != row["model_id"]
            or checked["modelRevisionId"] != row["model_revision_id"]
            or checked["sequence"] != row["sequence"]
            or checked["parentReviewId"] != row["parent_review_id"]
            or checked["parentReviewDigest"] != row["parent_review_digest"]
            or checked["decision"] != row["decision"]
            or checked["resultingStatus"] != row["resulting_status"]
            or checked["request"]["idempotencyKey"] != row["idempotency_key"]
            or checked["request"]["requestDigest"] != row["request_digest"]
            or checked["recordDigest"] != row["record_digest"]
            or checked["actorId"] != row["actor_id"]
            or checked["createdAt"] != row["created_at"]
        ):
            raise TemporalModelError("temporal_model_store_tampered", "stored ticket review columns drifted")
        return checked

    def _stored_model(self, row: Mapping[str, Any], *, verify_ticket_rows: bool = True) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion", "storeVersion", "modelId", "revisionId", "sequence",
            "modelVersion", "changeClass", "parentRevisionId", "parentRecordDigest",
            "projectId", "manuscriptVersionId", "manuscriptDigest", "acceptedHead",
            "hierarchyManifestId", "hierarchyProjectionDigest", "sourceBindings",
            "storyEvents", "storyRelations", "discourseOccurrences", "discourseTransitions",
            "temporalIndex", "conflicts", "compilerProvenance", "authority", "request",
            "actorId", "createdAt", "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields or record.get("schemaVersion") != MODEL_SCHEMA_VERSION:
            raise TemporalModelError("temporal_model_store_tampered", "stored temporal revision escaped its closed contract")
        try:
            request = validate_append_request(_request_from_model_record(record))
            expected = _model_record(request, int(record["sequence"]))
        except (TemporalModelError, KeyError, TypeError, ValueError) as error:
            raise TemporalModelError("temporal_model_store_tampered", "stored temporal revision contains invalid sealed material") from error
        if record != expected:
            raise TemporalModelError("temporal_model_store_tampered", "stored temporal revision failed deterministic rebuild")
        column_values = (
            record["revisionId"], record["modelId"], record["sequence"], record["modelVersion"],
            record["changeClass"], record["parentRevisionId"], record["parentRecordDigest"],
            record["projectId"], record["manuscriptVersionId"], record["manuscriptDigest"],
            record["acceptedHead"]["manuscriptVersionId"], record["acceptedHead"]["manuscriptDigest"],
            record["hierarchyManifestId"], record["hierarchyProjectionDigest"],
            record["request"]["requestId"], record["request"]["idempotencyKey"],
            record["request"]["requestDigest"], record["recordDigest"], record["actorId"],
            record["createdAt"],
        )
        row_values = (
            row["revision_id"], row["model_id"], row["sequence"], row["model_version"],
            row["change_class"], row["parent_revision_id"], row["parent_record_digest"],
            row["project_id"], row["manuscript_version_id"], row["manuscript_digest"],
            row["accepted_head_version_id"], row["accepted_head_digest"],
            row["hierarchy_manifest_id"], row["hierarchy_projection_digest"],
            row["request_id"], row["idempotency_key"], row["request_digest"],
            row["record_digest"], row["actor_id"], row["created_at"],
        )
        if column_values != row_values:
            raise TemporalModelError("temporal_model_store_tampered", "stored temporal revision columns drifted")
        if verify_ticket_rows:
            ticket_rows = self.db.all(
                "SELECT * FROM temporal_conflict_tickets WHERE model_revision_id=? ORDER BY id",
                (record["revisionId"],),
            )
            stored_tickets = [self._stored_ticket(ticket_row) for ticket_row in ticket_rows]
            if stored_tickets != record["conflicts"]["tickets"]:
                raise TemporalModelError("temporal_model_store_tampered", "stored ticket index differs from temporal revision")
        return record

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        existing_before = self.db.one(
            "SELECT * FROM temporal_model_revisions WHERE model_id=? AND idempotency_key=?",
            (request["modelId"], request["idempotencyKey"]),
        )
        if existing_before is not None:
            if existing_before["request_digest"] != request["requestDigest"]:
                raise TemporalModelError(
                    "temporal_model_idempotency_conflict",
                    "idempotency key already binds another immutable temporal request",
                )
            return {
                "model": _copy(self._stored_model(existing_before)),
                "eventId": existing_before["event_id"],
                "idempotentReplay": True,
            }
        hierarchy = self.hierarchies.inspect(request["projectId"], request["manuscriptVersionId"])
        expected_sources = {
            source["sourceBindingId"]: self._expected_source_binding(source)
            for source in request["sourceBindings"]
        }
        try:
            with self.db.transaction() as connection:
                idempotent = self._one(
                    connection,
                    "SELECT * FROM temporal_model_revisions WHERE model_id=? AND idempotency_key=?",
                    (request["modelId"], request["idempotencyKey"]),
                )
                if idempotent is not None:
                    if idempotent["request_digest"] != request["requestDigest"]:
                        raise TemporalModelError(
                            "temporal_model_idempotency_conflict",
                            "idempotency key already binds another immutable temporal request",
                        )
                    record = self._stored_model(idempotent)
                    return {
                        "model": _copy(record),
                        "eventId": idempotent["event_id"],
                        "idempotentReplay": True,
                    }

                collision = self._one(
                    connection,
                    "SELECT model_id,request_digest FROM temporal_model_revisions WHERE revision_id=?",
                    (request["revisionId"],),
                )
                if collision is not None:
                    raise TemporalModelError(
                        "temporal_model_duplicate_id",
                        "revision ID already belongs to an immutable temporal request",
                    )

                _, units = self._project_binding(connection, request, hierarchy)
                self._validate_bindings(connection, request, units, expected_sources)

                identity = self._one(connection, "SELECT * FROM temporal_models WHERE id=?", (request["modelId"],))
                tail = self._one(
                    connection,
                    "SELECT * FROM temporal_model_revisions WHERE model_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["modelId"],),
                )
                if identity is None:
                    if tail is not None:
                        raise TemporalModelError("temporal_model_store_tampered", "temporal revision exists without identity")
                    if request["expectedParentRevisionId"] is not None:
                        raise StaleTemporalRevisionError("new temporal model requires a null parent")
                    if request["modelVersion"] != "1.0.0" or request["changeClass"] != "initial":
                        raise TemporalModelError(
                            "temporal_model_version_invalid",
                            "new temporal models begin at version 1.0.0 with changeClass initial",
                            status=400,
                        )
                    sequence = 1
                    connection.execute(
                        "INSERT INTO temporal_models(id,project_id,manuscript_version_id,created_at) VALUES(?,?,?,?)",
                        (request["modelId"], request["projectId"], request["manuscriptVersionId"], request["createdAt"]),
                    )
                else:
                    if (
                        identity["project_id"] != request["projectId"]
                        or identity["manuscript_version_id"] != request["manuscriptVersionId"]
                    ):
                        raise TemporalModelError(
                            "temporal_model_cross_project_reference",
                            "temporal model identity belongs to another project or source manuscript",
                        )
                    if tail is None:
                        raise TemporalModelError("temporal_model_store_tampered", "temporal identity has no immutable root")
                    if (
                        request["expectedParentRevisionId"] != tail["revision_id"]
                        or request["expectedParentRecordDigest"] != tail["record_digest"]
                    ):
                        raise StaleTemporalRevisionError()
                    expected_version = _expected_version(tail["model_version"], request["changeClass"])
                    if request["changeClass"] == "initial" or request["modelVersion"] != expected_version:
                        raise TemporalModelError(
                            "temporal_model_version_invalid",
                            f"{request['changeClass']} revision from {tail['model_version']} must be {expected_version}",
                            status=400,
                        )
                    sequence = int(tail["sequence"]) + 1

                record = _model_record(request, sequence)
                event_id = self.db.append_event(
                    "temporal-model.revision-appended",
                    "temporal-model",
                    request["modelId"],
                    {
                        "projectId": request["projectId"],
                        "manuscriptVersionId": request["manuscriptVersionId"],
                        "temporalRevisionId": request["revisionId"],
                        "modelVersion": request["modelVersion"],
                        "sequence": sequence,
                        "parentRevisionId": request["expectedParentRevisionId"],
                        "recordDigest": record["recordDigest"],
                        "storyEventCount": len(record["storyEvents"]),
                        "discourseOccurrenceCount": len(record["discourseOccurrences"]),
                        "conflictTicketCount": record["conflicts"]["ticketCount"],
                        "featureCounts": record["temporalIndex"]["featureCounts"],
                        "canonStatus": "unchanged-not-canon",
                        "canonMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                        "rawProseStored": False,
                    },
                    actor_id=request["actorId"],
                    causation_id=request["requestId"],
                    correlation_id=request["modelId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO temporal_model_revisions(
                       revision_id,model_id,sequence,model_version,change_class,
                       parent_revision_id,parent_record_digest,project_id,manuscript_version_id,
                       manuscript_digest,accepted_head_version_id,accepted_head_digest,
                       hierarchy_manifest_id,hierarchy_projection_digest,request_id,
                       idempotency_key,request_digest,record_json,record_digest,event_id,
                       actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], record["modelId"], record["sequence"],
                        record["modelVersion"], record["changeClass"], record["parentRevisionId"],
                        record["parentRecordDigest"], record["projectId"],
                        record["manuscriptVersionId"], record["manuscriptDigest"],
                        record["acceptedHead"]["manuscriptVersionId"],
                        record["acceptedHead"]["manuscriptDigest"], record["hierarchyManifestId"],
                        record["hierarchyProjectionDigest"], record["request"]["requestId"],
                        record["request"]["idempotencyKey"], record["request"]["requestDigest"],
                        json_dump(record), record["recordDigest"], event_id, record["actorId"],
                        record["createdAt"],
                    ),
                )
                for ticket in record["conflicts"]["tickets"]:
                    connection.execute(
                        """INSERT INTO temporal_conflict_tickets(
                           id,model_id,model_revision_id,project_id,manuscript_version_id,
                           conflict_type,severity,record_json,ticket_digest,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (
                            ticket["ticketId"], ticket["modelId"], ticket["modelRevisionId"],
                            ticket["projectId"], ticket["manuscriptVersionId"],
                            ticket["conflictType"], ticket["severity"], json_dump(ticket),
                            ticket["ticketDigest"], record["createdAt"],
                        ),
                    )
            return {"model": _copy(record), "eventId": event_id, "idempotentReplay": False}
        except sqlite3.IntegrityError as error:
            raise StaleTemporalRevisionError("temporal model append lost an optimistic concurrency race") from error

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
                "SELECT * FROM temporal_model_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
        else:
            revision_id = _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM temporal_model_revisions WHERE project_id=? AND model_id=? AND revision_id=?",
                (project_id, model_id, revision_id),
            )
        if row is None:
            raise KeyError(revision_id or model_id)
        return _copy(self._stored_model(row))

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise TemporalModelError("temporal_model_project_unknown", "temporal model project does not exist", status=404)
        rows = self.db.all(
            """SELECT revision.* FROM temporal_model_revisions revision
               WHERE revision.project_id=?
                 AND revision.sequence=(
                   SELECT MAX(candidate.sequence) FROM temporal_model_revisions candidate
                   WHERE candidate.model_id=revision.model_id
                 )
               ORDER BY revision.created_at DESC,revision.model_id""",
            (project_id,),
        )
        return {
            "schemaVersion": "hapa.temporal-model-list.v1",
            "projectId": project_id,
            "items": [_copy(self._stored_model(row)) for row in rows],
        }

    def history(self, project_id: str, model_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        model_id = _identifier(model_id, "modelId")
        rows = self.db.all(
            "SELECT * FROM temporal_model_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        if not rows:
            raise KeyError(model_id)
        revisions = [_copy(self._stored_model(row)) for row in rows]
        result = {
            "schemaVersion": "hapa.temporal-model-history.v1",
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
        identity = self.db.one(
            "SELECT * FROM temporal_models WHERE project_id=? AND id=?", (project_id, model_id)
        )
        if identity is None:
            raise KeyError(model_id)
        before = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM temporal_model_revisions WHERE model_id=? ORDER BY sequence",
            (model_id,),
        )
        rows = self.db.all(
            "SELECT * FROM temporal_model_revisions WHERE project_id=? AND model_id=? ORDER BY sequence",
            (project_id, model_id),
        )
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        prior_version = None
        for expected_sequence, row in enumerate(rows, start=1):
            record = self._stored_model(row)
            if record["sequence"] != expected_sequence:
                raise TemporalModelError("temporal_model_store_tampered", "temporal revision sequence contains a gap")
            if (record["parentRevisionId"], record["parentRecordDigest"]) != (parent_id, parent_digest):
                raise TemporalModelError("temporal_model_store_tampered", "temporal revision parent chain is invalid")
            if expected_sequence == 1:
                if record["modelVersion"] != "1.0.0" or record["changeClass"] != "initial":
                    raise TemporalModelError("temporal_model_store_tampered", "temporal root version is invalid")
            else:
                expected_version = _expected_version(str(prior_version), record["changeClass"])
                if record["changeClass"] == "initial" or record["modelVersion"] != expected_version:
                    raise TemporalModelError("temporal_model_store_tampered", "temporal semantic version chain is invalid")
            parent_id, parent_digest = record["revisionId"], record["recordDigest"]
            prior_version = record["modelVersion"]
            revisions.append(record)
        after = self.db.all(
            "SELECT revision_id,record_digest,record_json FROM temporal_model_revisions WHERE model_id=? ORDER BY sequence",
            (model_id,),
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
            "currentSourceProjectionRevalidationPerformed": False,
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def _ticket_rows(self, ticket_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = self.db.one("SELECT * FROM temporal_conflict_tickets WHERE id=?", (ticket_id,))
        if row is None:
            raise KeyError(ticket_id)
        ticket = self._stored_ticket(row)
        reviews = [
            self._stored_review(item)
            for item in self.db.all(
                "SELECT * FROM temporal_conflict_ticket_reviews WHERE ticket_id=? ORDER BY sequence",
                (ticket_id,),
            )
        ]
        parent_id = None
        parent_digest = None
        current_status = "open"
        for expected_sequence, review in enumerate(reviews, start=1):
            if review["sequence"] != expected_sequence:
                raise TemporalModelError("temporal_model_store_tampered", "ticket review sequence contains a gap")
            if (review["parentReviewId"], review["parentReviewDigest"]) != (parent_id, parent_digest):
                raise TemporalModelError("temporal_model_store_tampered", "ticket review parent chain is invalid")
            expected_status = _resulting_review_status(current_status, review["decision"])
            if review["resultingStatus"] != expected_status:
                raise TemporalModelError("temporal_model_store_tampered", "ticket review status replay drifted")
            current_status = expected_status
            parent_id, parent_digest = review["reviewId"], review["recordDigest"]
        return ticket, reviews

    def ticket_projection(self, ticket_id: str) -> dict[str, Any]:
        ticket_id = _identifier(ticket_id, "ticketId")
        ticket, reviews = self._ticket_rows(ticket_id)
        current_status = reviews[-1]["resultingStatus"] if reviews else "open"
        result = {
            "schemaVersion": TICKET_PROJECTION_SCHEMA_VERSION,
            "ticket": ticket,
            "currentStatus": current_status,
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
            raise TemporalModelError("temporal_model_input_invalid", "ticket status filter is unsupported", status=400)
        if revision_id is None:
            head = self.db.one(
                "SELECT revision_id FROM temporal_model_revisions WHERE project_id=? AND model_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, model_id),
            )
            if head is None:
                raise KeyError(model_id)
            revision_id = head["revision_id"]
        else:
            revision_id = _identifier(revision_id, "revisionId")
            if self.db.one(
                "SELECT revision_id FROM temporal_model_revisions WHERE project_id=? AND model_id=? AND revision_id=?",
                (project_id, model_id, revision_id),
            ) is None:
                raise KeyError(revision_id)
        rows = self.db.all(
            "SELECT id FROM temporal_conflict_tickets WHERE project_id=? AND model_id=? AND model_revision_id=? ORDER BY id",
            (project_id, model_id, revision_id),
        )
        items = [self.ticket_projection(row["id"]) for row in rows]
        if status is not None:
            items = [item for item in items if item["currentStatus"] == status]
        result = {
            "schemaVersion": "hapa.temporal-ticket-list.v1",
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
                    connection, "SELECT * FROM temporal_conflict_tickets WHERE id=?", (request["ticketId"],)
                )
                if ticket_row is None:
                    raise TemporalModelError("temporal_ticket_unknown", "temporal conflict ticket does not exist", status=404)
                ticket = self._stored_ticket(ticket_row)
                model_row = self._one(
                    connection,
                    "SELECT * FROM temporal_model_revisions WHERE revision_id=? AND model_id=?",
                    (request["modelRevisionId"], request["modelId"]),
                )
                if model_row is None:
                    raise TemporalModelError("temporal_model_cross_project_reference", "ticket model revision binding is invalid")
                if (
                    ticket["modelId"] != request["modelId"]
                    or ticket["modelRevisionId"] != request["modelRevisionId"]
                    or ticket["ticketDigest"] != request["ticketDigest"]
                    or model_row["record_digest"] != request["modelRecordDigest"]
                ):
                    raise TemporalModelError(
                        "temporal_model_digest_drift",
                        "ticket review does not bind the exact ticket and model revision digests",
                    )

                existing = self._one(
                    connection,
                    "SELECT * FROM temporal_conflict_ticket_reviews WHERE ticket_id=? AND idempotency_key=?",
                    (request["ticketId"], request["idempotencyKey"]),
                )
                if existing is not None:
                    if existing["request_digest"] != request["requestDigest"]:
                        raise TemporalModelError(
                            "temporal_ticket_review_idempotency_conflict",
                            "ticket review idempotency key already binds another request",
                        )
                    return {
                        "review": _copy(self._stored_review(existing)),
                        "projection": self.ticket_projection(request["ticketId"]),
                        "eventId": existing["event_id"],
                        "idempotentReplay": True,
                    }
                collision = self._one(
                    connection,
                    "SELECT review_id FROM temporal_conflict_ticket_reviews WHERE review_id=?",
                    (request["reviewId"],),
                )
                if collision is not None:
                    raise TemporalModelError("temporal_model_duplicate_id", "ticket review ID already exists")
                tail = self._one(
                    connection,
                    "SELECT * FROM temporal_conflict_ticket_reviews WHERE ticket_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["ticketId"],),
                )
                actual_parent = (
                    (tail["review_id"], tail["record_digest"]) if tail is not None else (None, None)
                )
                if (
                    request["expectedParentReviewId"], request["expectedParentReviewDigest"]
                ) != actual_parent:
                    raise TemporalModelError(
                        "temporal_ticket_review_stale_parent",
                        "ticket review tail moved; refresh before appending",
                    )
                current_status = tail["resulting_status"] if tail is not None else "open"
                resulting_status = _resulting_review_status(current_status, request["decision"])
                sequence = int(tail["sequence"]) + 1 if tail is not None else 1
                record = _review_record(request, sequence, resulting_status)
                event_id = self.db.append_event(
                    "temporal-model.conflict-ticket-reviewed",
                    "temporal-conflict-ticket",
                    request["ticketId"],
                    {
                        "modelId": request["modelId"],
                        "modelRevisionId": request["modelRevisionId"],
                        "ticketDigest": request["ticketDigest"],
                        "reviewId": request["reviewId"],
                        "decision": request["decision"],
                        "resultingStatus": resulting_status,
                        "modelMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=request["actorId"],
                    causation_id=request["reviewId"],
                    correlation_id=request["ticketId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO temporal_conflict_ticket_reviews(
                       review_id,ticket_id,model_id,model_revision_id,sequence,
                       parent_review_id,parent_review_digest,decision,resulting_status,
                       idempotency_key,request_digest,record_json,record_digest,event_id,
                       actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["reviewId"], record["ticketId"], record["modelId"],
                        record["modelRevisionId"], record["sequence"], record["parentReviewId"],
                        record["parentReviewDigest"], record["decision"], record["resultingStatus"],
                        record["request"]["idempotencyKey"], record["request"]["requestDigest"],
                        json_dump(record), record["recordDigest"], event_id, record["actorId"],
                        record["createdAt"],
                    ),
                )
            return {
                "review": _copy(record),
                "projection": self.ticket_projection(request["ticketId"]),
                "eventId": event_id,
                "idempotentReplay": False,
            }
        except sqlite3.IntegrityError as error:
            raise TemporalModelError(
                "temporal_ticket_review_append_race",
                "ticket review append lost an optimistic concurrency race",
            ) from error


class TemporalModelService:
    """Application boundary for temporal revisions and conflict-ticket review."""

    def __init__(self, db: Database):
        self.store = TemporalModelStore(db)

    def append(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.append(request)

    def inspect(
        self,
        project_id: str,
        model_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        return self.store.get(project_id, model_id, revision_id)

    def tickets(
        self,
        project_id: str,
        model_id: str,
        revision_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        return self.store.list_tickets(project_id, model_id, revision_id, status)

    def review_ticket(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.review_ticket(request)

    def replay(self, project_id: str, model_id: str) -> dict[str, Any]:
        return self.store.replay(project_id, model_id)
