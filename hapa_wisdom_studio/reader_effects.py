from __future__ import annotations

import copy
import hashlib
import re
from collections import Counter
from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from .db import Database, json_dump, json_load
from .genre_contract import GenreContractError, GenreContractStore, validate_source_binding


STORE_VERSION = "hapa-reader-effect-store/1.0.0"
PROFILE_REQUEST_SCHEMA_VERSION = "hapa.reader-effect-audience-profile-append-request.v1"
PROFILE_SCHEMA_VERSION = "hapa.reader-effect-audience-profile.v1"
PROFILE_REPLAY_SCHEMA_VERSION = "hapa.reader-effect-audience-profile-replay.v1"
ANALYSIS_REQUEST_SCHEMA_VERSION = "hapa.reader-effect-analysis-append-request.v1"
ANALYSIS_SCHEMA_VERSION = "hapa.reader-effect-analysis.v1"
ANALYSIS_REPLAY_SCHEMA_VERSION = "hapa.reader-effect-analysis-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.reader-effect-recovery.v1"
TARGET_SCHEMA_VERSION = "hapa.reader-effect-target.v1"
OBSERVATION_SCHEMA_VERSION = "hapa.reader-effect-observation.v1"
PARTICIPANT_SCHEMA_VERSION = "hapa.reader-effect-participant.v1"
UNCERTAINTY_SCHEMA_VERSION = "hapa.reader-effect-uncertainty.v1"
EVIDENCE_SCHEMA_VERSION = "hapa.reader-effect-evidence.v1"
PROVIDER_ATTESTATION_SCHEMA_VERSION = "hapa.reader-effect-provider-attestation.v1"

EFFECT_KINDS = (
    "inference",
    "curiosity",
    "emotion",
    "orientation",
    "moral-judgment",
)
TARGET_TIMINGS = ("immediate", "scene-end", "chapter-end", "delayed", "cumulative")
EVIDENCE_STATES = ("supported", "conflicting", "insufficient-evidence")
OBSERVATION_BASES = (
    "human-self-report",
    "human-task-response",
    "human-behavioral-observation",
    "provider-model-prediction",
)
RELATIONS_TO_TARGET = ("aligned", "divergent", "ambiguous", "not-assessed")
UNCERTAINTY_LEVELS = ("low", "medium", "high")
EVIDENCE_ROLES = ("intent-signal", "response-elicitor", "counterevidence", "context")
PROFILE_BASES = ("author-defined", "self-described-cohort", "research-informed")

TRUTH_STATUS_BY_BASIS = {
    "human-self-report": "human-attributed-self-report-not-independently-verified",
    "human-task-response": "human-attributed-task-response-not-internal-state-proof",
    "human-behavioral-observation": "human-attributed-behavior-not-internal-state-proof",
    "provider-model-prediction": "provider-model-prediction-not-reader-observation",
}

PROFILE_AUTHORITY = {
    "layer": "audience-profile-proposal",
    "decisionState": "proposed",
    "canonStatus": "not-canon",
    "projectUseApproval": "not-granted-by-profile-record",
    "stereotypeInferenceAllowed": False,
    "preferenceInferenceAllowed": False,
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "promotionAllowed": False,
    "humanReviewRequired": True,
}

ANALYSIS_AUTHORITY = {
    "layer": "reader-effect-analysis-proposal",
    "decisionState": "proposed",
    "canonStatus": "not-canon",
    "internalStateInferenceAllowed": False,
    "empathyDetectionAllowed": False,
    "lieDetectionAllowed": False,
    "preferenceInferenceAllowed": False,
    "providerPredictionCountsAsObservedResponse": False,
    "avatarParticipation": "not-established",
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "promotionAllowed": False,
    "humanReviewRequired": True,
}

COMPARISON_POLICY = (
    "author-intent-and-attributed-reader-response-remain-separate-provider-"
    "predictions-never-count-as-observed-response"
)

MAX_TEXT = 2_000
MAX_LIST_ITEMS = 32
MAX_TARGETS = 64
MAX_OBSERVATIONS = 256
MAX_EVIDENCE = 256
MAX_QUOTE_CHARACTERS = 12_000

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class ReaderEffectError(ValueError):
    """A reader-effect input, provenance claim, binding, or record failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class StaleAudienceProfileError(ReaderEffectError):
    def __init__(self) -> None:
        super().__init__(
            "reader_effect_profile_stale_parent",
            "audience profile parent binding is stale",
        )


class StaleReaderEffectError(ReaderEffectError):
    def __init__(self) -> None:
        super().__init__(
            "reader_effect_analysis_stale_parent",
            "reader-effect analysis parent binding is stale",
        )


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _without(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = _copy(dict(value))
    result.pop(field, None)
    return result


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    return _digest_document(_without(value, field))


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _digest(value, label)


def _text(value: Any, label: str, maximum: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be text",
            status=400,
        )
    normalized = value.strip()
    if not normalized or len(normalized) > maximum:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must contain 1-{maximum} characters",
            status=400,
        )
    return normalized


def _raw_text(value: Any, label: str, maximum: int = MAX_TEXT) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= maximum
        or not value.strip()
    ):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must contain 1-{maximum} exact characters",
            status=400,
        )
    return value


def _nullable_text(value: Any, label: str, maximum: int = MAX_TEXT) -> str | None:
    if value is None:
        return None
    return _text(value, label, maximum)


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be an ISO-8601 timestamp with timezone",
            status=400,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be an ISO-8601 timestamp with timezone",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return value


def _enum(value: Any, allowed: Sequence[str], label: str) -> str:
    if value not in allowed:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} is outside its closed vocabulary",
            status=400,
            details={"allowed": list(allowed)},
        )
    return str(value)


def _bounded_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int,
) -> list[Any]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must contain {minimum}-{maximum} items",
            status=400,
        )
    return _copy(value)


def _text_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = MAX_LIST_ITEMS,
    item_maximum: int = 500,
) -> list[str]:
    items = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_text(item, f"{label}[]", item_maximum) for item in items]
    if len(checked) != len(set(checked)):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must not repeat values",
            status=400,
        )
    return checked


def _sorted_identifiers(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = MAX_LIST_ITEMS,
) -> list[str]:
    items = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_identifier(item, f"{label}[]") for item in items]
    if checked != sorted(checked) or len(checked) != len(set(checked)):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must contain sorted unique IDs",
            status=400,
        )
    return checked


def _unique_sorted(items: Sequence[Mapping[str, Any]], key: str, label: str) -> None:
    values = [str(item[key]) for item in items]
    if values != sorted(values):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be sorted by {key}",
            status=400,
        )
    if len(values) != len(set(values)):
        raise ReaderEffectError(
            "reader_effect_duplicate_id",
            f"{label} contains duplicate IDs",
            status=400,
        )


def _confidence(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            f"{label} must be between zero and one",
            status=400,
        )
    return round(float(value), 6)


def validate_audience_profile_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "profileId",
            "revisionId",
            "projectId",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "name",
            "description",
            "profileBasis",
            "audienceSignals",
            "readingContexts",
            "relevantExperience",
            "accessNeeds",
            "interpretiveFrames",
            "limitations",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "audienceProfileRequest",
    )
    if request["schemaVersion"] != PROFILE_REQUEST_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "audienceProfileRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "profileId",
        "revisionId",
        "projectId",
        "actorId",
    ):
        request[field] = _identifier(request[field], f"audienceProfileRequest.{field}")
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"],
        "audienceProfileRequest.expectedParentRevisionId",
    )
    request["expectedParentRecordDigest"] = _nullable_digest(
        request["expectedParentRecordDigest"],
        "audienceProfileRequest.expectedParentRecordDigest",
    )
    if (request["expectedParentRevisionId"] is None) != (
        request["expectedParentRecordDigest"] is None
    ):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "audience profile parent ID and digest must both be null or both be present",
            status=400,
        )
    request["name"] = _text(request["name"], "audienceProfileRequest.name", 200)
    request["description"] = _text(
        request["description"], "audienceProfileRequest.description"
    )
    request["profileBasis"] = _enum(
        request["profileBasis"], PROFILE_BASES, "audienceProfileRequest.profileBasis"
    )
    for field in (
        "audienceSignals",
        "readingContexts",
        "relevantExperience",
        "accessNeeds",
        "interpretiveFrames",
    ):
        request[field] = _text_list(
            request[field], f"audienceProfileRequest.{field}"
        )
    if not request["audienceSignals"]:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "audience profiles require at least one explicit audience signal",
            status=400,
        )
    request["limitations"] = _text_list(
        request["limitations"],
        "audienceProfileRequest.limitations",
        minimum=1,
    )
    authority = _closed(
        request["authority"], set(PROFILE_AUTHORITY), "audienceProfileRequest.authority"
    )
    if authority != PROFILE_AUTHORITY:
        raise ReaderEffectError(
            "reader_effect_authority_forbidden",
            "audience profiles are proposals and cannot infer preference, grant use approval, or mutate story authority",
            status=403,
        )
    request["authority"] = _copy(PROFILE_AUTHORITY)
    request["createdAt"] = _timestamp(
        request["createdAt"], "audienceProfileRequest.createdAt"
    )
    if _digest(request["requestDigest"], "audienceProfileRequest.requestDigest") != _sealed_digest(
        request, "requestDigest"
    ):
        raise ReaderEffectError(
            "reader_effect_digest_drift",
            "audience profile request digest drifted",
        )
    return request


def build_audience_profile_request(
    *,
    request_id: str,
    idempotency_key: str,
    profile_id: str,
    revision_id: str,
    project_id: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    name: str,
    description: str,
    profile_basis: str,
    audience_signals: Sequence[str],
    reading_contexts: Sequence[str],
    relevant_experience: Sequence[str],
    access_needs: Sequence[str],
    interpretive_frames: Sequence[str],
    limitations: Sequence[str],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": PROFILE_REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "profileId": profile_id,
        "revisionId": revision_id,
        "projectId": project_id,
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "name": name,
        "description": description,
        "profileBasis": profile_basis,
        "audienceSignals": list(audience_signals),
        "readingContexts": list(reading_contexts),
        "relevantExperience": list(relevant_experience),
        "accessNeeds": list(access_needs),
        "interpretiveFrames": list(interpretive_frames),
        "limitations": list(limitations),
        "authority": _copy(PROFILE_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_audience_profile_request(request)


def validate_uncertainty(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(value, {"schemaVersion", "level", "reasons"}, "uncertainty")
    if item["schemaVersion"] != UNCERTAINTY_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "uncertainty.schemaVersion is unsupported",
            status=400,
        )
    item["level"] = _enum(item["level"], UNCERTAINTY_LEVELS, "uncertainty.level")
    item["reasons"] = _text_list(
        item["reasons"], "uncertainty.reasons", minimum=1
    )
    return item


def validate_target(value: Mapping[str, Any]) -> dict[str, Any]:
    target = _closed(
        value,
        {
            "schemaVersion",
            "targetId",
            "effectKind",
            "authorIntentStatement",
            "intendedReaderResponse",
            "timing",
            "rationale",
            "genreExpectationIds",
            "evidenceState",
            "evidenceIds",
            "evidenceGap",
        },
        "target",
    )
    if target["schemaVersion"] != TARGET_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "target.schemaVersion is unsupported",
            status=400,
        )
    target["targetId"] = _identifier(target["targetId"], "target.targetId")
    target["effectKind"] = _enum(target["effectKind"], EFFECT_KINDS, "target.effectKind")
    target["authorIntentStatement"] = _text(
        target["authorIntentStatement"], "target.authorIntentStatement"
    )
    target["intendedReaderResponse"] = _text(
        target["intendedReaderResponse"], "target.intendedReaderResponse"
    )
    target["timing"] = _enum(target["timing"], TARGET_TIMINGS, "target.timing")
    target["rationale"] = _text(target["rationale"], "target.rationale")
    target["genreExpectationIds"] = _sorted_identifiers(
        target["genreExpectationIds"],
        "target.genreExpectationIds",
        minimum=1,
    )
    target["evidenceState"] = _enum(
        target["evidenceState"], EVIDENCE_STATES, "target.evidenceState"
    )
    target["evidenceIds"] = _sorted_identifiers(
        target["evidenceIds"], "target.evidenceIds"
    )
    target["evidenceGap"] = _nullable_text(target["evidenceGap"], "target.evidenceGap")
    if target["evidenceState"] in {"supported", "conflicting"} and not target["evidenceIds"]:
        raise ReaderEffectError(
            "reader_effect_evidence_required",
            "supported or conflicting author intent requires exact source evidence",
            status=400,
        )
    if target["evidenceState"] == "insufficient-evidence":
        if target["evidenceGap"] is None:
            raise ReaderEffectError(
                "reader_effect_evidence_gap_required",
                "insufficient author-intent evidence requires an explicit gap",
                status=400,
            )
    elif target["evidenceGap"] is not None:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "target.evidenceGap is only valid for insufficient evidence",
            status=400,
        )
    return target


def _validate_execution_provenance(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _closed(
        value,
        {
            "providerId",
            "providerVersion",
            "modelId",
            "modelVersion",
            "invocationId",
            "verificationStatus",
        },
        "participant.executionProvenance",
    )
    for field in (
        "providerId",
        "providerVersion",
        "modelId",
        "modelVersion",
        "invocationId",
    ):
        item[field] = _identifier(item[field], f"participant.executionProvenance.{field}")
    if item["verificationStatus"] != "verified":
        raise ReaderEffectError(
            "reader_effect_provider_unverified",
            "provider-model predictions require verified execution provenance",
        )
    return item


def validate_participant(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "participantType",
            "actorId",
            "audienceProfileRevisionId",
            "method",
            "observedAt",
            "executionProvenance",
        },
        "participant",
    )
    if item["schemaVersion"] != PARTICIPANT_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "participant.schemaVersion is unsupported",
            status=400,
        )
    item["participantType"] = _enum(
        item["participantType"], ("human", "provider-model"), "participant.participantType"
    )
    item["actorId"] = _identifier(item["actorId"], "participant.actorId")
    actor_namespace = item["actorId"].casefold()
    if actor_namespace == "avatar" or actor_namespace.startswith(("avatar:", "avatar/")):
        raise ReaderEffectError(
            "reader_effect_avatar_forbidden",
            "reader-effect observations cannot claim Avatar participation",
            status=403,
        )
    item["audienceProfileRevisionId"] = _identifier(
        item["audienceProfileRevisionId"], "participant.audienceProfileRevisionId"
    )
    item["method"] = _text(item["method"], "participant.method", 200)
    item["observedAt"] = _timestamp(item["observedAt"], "participant.observedAt")
    item["executionProvenance"] = _validate_execution_provenance(
        item["executionProvenance"]
    )
    if item["participantType"] == "human" and item["executionProvenance"] is not None:
        raise ReaderEffectError(
            "reader_effect_participant_invalid",
            "human observations cannot claim provider execution",
            status=400,
        )
    if item["participantType"] == "provider-model" and item["executionProvenance"] is None:
        raise ReaderEffectError(
            "reader_effect_participant_invalid",
            "provider-model predictions require concrete execution provenance",
            status=400,
        )
    return item


def validate_observation(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "observationId",
            "targetId",
            "effectKind",
            "basis",
            "truthStatus",
            "responseRecordId",
            "responseStatement",
            "responseDigest",
            "relationToTarget",
            "confidence",
            "uncertainty",
            "conflictsWithObservationIds",
            "evidenceIds",
            "limitations",
            "participant",
        },
        "observation",
    )
    if item["schemaVersion"] != OBSERVATION_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "observation.schemaVersion is unsupported",
            status=400,
        )
    item["observationId"] = _identifier(item["observationId"], "observation.observationId")
    item["targetId"] = _identifier(item["targetId"], "observation.targetId")
    item["effectKind"] = _enum(item["effectKind"], EFFECT_KINDS, "observation.effectKind")
    item["basis"] = _enum(item["basis"], OBSERVATION_BASES, "observation.basis")
    expected_truth = TRUTH_STATUS_BY_BASIS[item["basis"]]
    if item["truthStatus"] != expected_truth:
        raise ReaderEffectError(
            "reader_effect_overclaim_forbidden",
            "observation truth status must preserve its attributed or predictive boundary",
            status=400,
            details={"requiredTruthStatus": expected_truth},
        )
    item["responseRecordId"] = _identifier(
        item["responseRecordId"], "observation.responseRecordId"
    )
    item["responseStatement"] = _raw_text(
        item["responseStatement"], "observation.responseStatement"
    )
    item["responseDigest"] = _digest(item["responseDigest"], "observation.responseDigest")
    if item["responseDigest"] != hashlib.sha256(
        item["responseStatement"].encode("utf-8")
    ).hexdigest():
        raise ReaderEffectError(
            "reader_effect_digest_drift",
            "observation response digest drifted",
        )
    item["relationToTarget"] = _enum(
        item["relationToTarget"], RELATIONS_TO_TARGET, "observation.relationToTarget"
    )
    item["confidence"] = _confidence(item["confidence"], "observation.confidence")
    item["uncertainty"] = validate_uncertainty(item["uncertainty"])
    item["conflictsWithObservationIds"] = _sorted_identifiers(
        item["conflictsWithObservationIds"], "observation.conflictsWithObservationIds"
    )
    if item["observationId"] in item["conflictsWithObservationIds"]:
        raise ReaderEffectError(
            "reader_effect_conflict_invalid",
            "an observation cannot conflict with itself",
            status=400,
        )
    item["evidenceIds"] = _sorted_identifiers(
        item["evidenceIds"], "observation.evidenceIds", minimum=1
    )
    item["limitations"] = _text_list(
        item["limitations"], "observation.limitations", minimum=1
    )
    item["participant"] = validate_participant(item["participant"])
    is_provider_basis = item["basis"] == "provider-model-prediction"
    is_provider_participant = item["participant"]["participantType"] == "provider-model"
    if is_provider_basis != is_provider_participant:
        raise ReaderEffectError(
            "reader_effect_participant_invalid",
            "provider-model basis and participant type must correspond exactly",
            status=400,
        )
    if (
        item["basis"] == "human-behavioral-observation"
        and item["effectKind"] in {"emotion", "moral-judgment"}
    ):
        raise ReaderEffectError(
            "reader_effect_overclaim_forbidden",
            "behavior alone cannot establish emotion or moral judgment",
            status=400,
        )
    return item


def _validate_evidence_material(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "evidenceId",
            "role",
            "targetIds",
            "observationIds",
            "sourceBinding",
        },
        "readerEffectEvidence",
    )
    if item["schemaVersion"] != EVIDENCE_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "readerEffectEvidence.schemaVersion is unsupported",
            status=400,
        )
    item["evidenceId"] = _identifier(item["evidenceId"], "readerEffectEvidence.evidenceId")
    item["role"] = _enum(item["role"], EVIDENCE_ROLES, "readerEffectEvidence.role")
    item["targetIds"] = _sorted_identifiers(
        item["targetIds"], "readerEffectEvidence.targetIds"
    )
    item["observationIds"] = _sorted_identifiers(
        item["observationIds"], "readerEffectEvidence.observationIds"
    )
    if not item["targetIds"] and not item["observationIds"]:
        raise ReaderEffectError(
            "reader_effect_evidence_orphan",
            "reader-effect evidence must bind an intent target or observation",
            status=400,
        )
    try:
        item["sourceBinding"] = validate_source_binding(item["sourceBinding"])
    except GenreContractError as error:
        raise ReaderEffectError(
            "reader_effect_evidence_invalid",
            str(error),
            status=error.status,
            details=error.details,
        ) from error
    return item


def seal_reader_effect_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _validate_evidence_material(value)
    item["evidenceDigest"] = _digest_document(item)
    return item


def validate_reader_effect_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "evidenceId",
            "role",
            "targetIds",
            "observationIds",
            "sourceBinding",
            "evidenceDigest",
        },
        "readerEffectEvidence",
    )
    supplied = _digest(item.pop("evidenceDigest"), "readerEffectEvidence.evidenceDigest")
    rebuilt = seal_reader_effect_evidence(item)
    if supplied != rebuilt["evidenceDigest"]:
        raise ReaderEffectError(
            "reader_effect_digest_drift",
            "reader-effect evidence digest drifted",
        )
    return rebuilt


def _validate_scope(value: Mapping[str, Any]) -> dict[str, Any]:
    scope = _closed(value, {"label", "startOffset", "endOffset"}, "scope")
    scope["label"] = _text(scope["label"], "scope.label", 300)
    if (
        isinstance(scope["startOffset"], bool)
        or not isinstance(scope["startOffset"], int)
        or scope["startOffset"] < 0
        or isinstance(scope["endOffset"], bool)
        or not isinstance(scope["endOffset"], int)
        or scope["endOffset"] <= scope["startOffset"]
    ):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "scope must be a non-empty Unicode range",
            status=400,
        )
    return scope


def _validate_analysis_links(request: Mapping[str, Any]) -> None:
    targets = {item["targetId"]: item for item in request["targets"]}
    observations = {item["observationId"]: item for item in request["observations"]}
    evidence = {item["evidenceId"]: item for item in request["evidence"]}

    for observation in request["observations"]:
        target = targets.get(observation["targetId"])
        if target is None:
            raise ReaderEffectError(
                "reader_effect_reference_unknown",
                "observation references an unknown author-intent target",
                status=400,
                details={"targetId": observation["targetId"]},
            )
        if target["effectKind"] != observation["effectKind"]:
            raise ReaderEffectError(
                "reader_effect_comparison_invalid",
                "observation and target effect kinds must match exactly",
                status=400,
            )
        if (
            observation["participant"]["audienceProfileRevisionId"]
            != request["audienceProfileRevisionId"]
        ):
            raise ReaderEffectError(
                "reader_effect_profile_binding_invalid",
                "every observation must bind the analysis audience-profile revision",
                status=400,
            )
        for conflict_id in observation["conflictsWithObservationIds"]:
            other = observations.get(conflict_id)
            if other is None:
                raise ReaderEffectError(
                    "reader_effect_reference_unknown",
                    "observation conflict references an unknown observation",
                    status=400,
                )
            if (
                observation["observationId"] not in other["conflictsWithObservationIds"]
                or other["targetId"] != observation["targetId"]
            ):
                raise ReaderEffectError(
                    "reader_effect_conflict_invalid",
                    "observation conflicts must be reciprocal and target-local",
                    status=400,
                )

    reverse_targets = {target_id: [] for target_id in targets}
    reverse_observations = {observation_id: [] for observation_id in observations}
    for item in request["evidence"]:
        unknown_targets = sorted(set(item["targetIds"]) - set(targets))
        unknown_observations = sorted(set(item["observationIds"]) - set(observations))
        if unknown_targets or unknown_observations:
            raise ReaderEffectError(
                "reader_effect_reference_unknown",
                "evidence references unknown intent targets or observations",
                status=400,
                details={
                    "targetIds": unknown_targets,
                    "observationIds": unknown_observations,
                },
            )
        for target_id in item["targetIds"]:
            reverse_targets[target_id].append(item["evidenceId"])
        for observation_id in item["observationIds"]:
            reverse_observations[observation_id].append(item["evidenceId"])
    for target_id, item in targets.items():
        if item["evidenceIds"] != sorted(reverse_targets[target_id]):
            raise ReaderEffectError(
                "reader_effect_evidence_link_mismatch",
                "target evidence links must be explicit and bidirectionally exact",
                status=400,
                details={"targetId": target_id},
            )
    for observation_id, item in observations.items():
        if item["evidenceIds"] != sorted(reverse_observations[observation_id]):
            raise ReaderEffectError(
                "reader_effect_evidence_link_mismatch",
                "observation evidence links must be explicit and bidirectionally exact",
                status=400,
                details={"observationId": observation_id},
            )
    unknown_evidence = sorted(
        {
            evidence_id
            for item in [*targets.values(), *observations.values()]
            for evidence_id in item["evidenceIds"]
            if evidence_id not in evidence
        }
    )
    if unknown_evidence:
        raise ReaderEffectError(
            "reader_effect_reference_unknown",
            "targets or observations declare unknown evidence IDs",
            status=400,
            details={"evidenceIds": unknown_evidence},
        )


def validate_analysis_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "analysisId",
            "revisionId",
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "audienceProfileId",
            "audienceProfileRevisionId",
            "audienceProfileRecordDigest",
            "genreContractId",
            "genreContractRevisionId",
            "genreContractRecordDigest",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "scope",
            "targets",
            "observations",
            "evidence",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "readerEffectAnalysisRequest",
    )
    if request["schemaVersion"] != ANALYSIS_REQUEST_SCHEMA_VERSION:
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "readerEffectAnalysisRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "analysisId",
        "revisionId",
        "projectId",
        "manuscriptVersionId",
        "audienceProfileId",
        "audienceProfileRevisionId",
        "genreContractId",
        "genreContractRevisionId",
        "actorId",
    ):
        request[field] = _identifier(request[field], f"readerEffectAnalysisRequest.{field}")
    for field in (
        "manuscriptDigest",
        "audienceProfileRecordDigest",
        "genreContractRecordDigest",
    ):
        request[field] = _digest(request[field], f"readerEffectAnalysisRequest.{field}")
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"],
        "readerEffectAnalysisRequest.expectedParentRevisionId",
    )
    request["expectedParentRecordDigest"] = _nullable_digest(
        request["expectedParentRecordDigest"],
        "readerEffectAnalysisRequest.expectedParentRecordDigest",
    )
    if (request["expectedParentRevisionId"] is None) != (
        request["expectedParentRecordDigest"] is None
    ):
        raise ReaderEffectError(
            "reader_effect_input_invalid",
            "analysis parent ID and digest must both be null or both be present",
            status=400,
        )
    request["scope"] = _validate_scope(request["scope"])
    target_values = _bounded_list(
        request["targets"], "readerEffectAnalysisRequest.targets", minimum=1, maximum=MAX_TARGETS
    )
    request["targets"] = [validate_target(item) for item in target_values]
    observation_values = _bounded_list(
        request["observations"],
        "readerEffectAnalysisRequest.observations",
        maximum=MAX_OBSERVATIONS,
    )
    request["observations"] = [validate_observation(item) for item in observation_values]
    evidence_values = _bounded_list(
        request["evidence"],
        "readerEffectAnalysisRequest.evidence",
        maximum=MAX_EVIDENCE,
    )
    request["evidence"] = [validate_reader_effect_evidence(item) for item in evidence_values]
    _unique_sorted(request["targets"], "targetId", "targets")
    _unique_sorted(request["observations"], "observationId", "observations")
    _unique_sorted(request["evidence"], "evidenceId", "evidence")
    _validate_analysis_links(request)
    authority = _closed(
        request["authority"], set(ANALYSIS_AUTHORITY), "readerEffectAnalysisRequest.authority"
    )
    if authority != ANALYSIS_AUTHORITY:
        raise ReaderEffectError(
            "reader_effect_authority_forbidden",
            "reader-effect analysis cannot claim internal-state detection, preference inference, canon, or accepted-head authority",
            status=403,
        )
    request["authority"] = _copy(ANALYSIS_AUTHORITY)
    request["createdAt"] = _timestamp(
        request["createdAt"], "readerEffectAnalysisRequest.createdAt"
    )
    if _digest(request["requestDigest"], "readerEffectAnalysisRequest.requestDigest") != _sealed_digest(
        request, "requestDigest"
    ):
        raise ReaderEffectError(
            "reader_effect_digest_drift",
            "reader-effect analysis request digest drifted",
        )
    return request


def build_analysis_request(
    *,
    request_id: str,
    idempotency_key: str,
    analysis_id: str,
    revision_id: str,
    project_id: str,
    manuscript_version_id: str,
    manuscript_digest: str,
    audience_profile_id: str,
    audience_profile_revision_id: str,
    audience_profile_record_digest: str,
    genre_contract_id: str,
    genre_contract_revision_id: str,
    genre_contract_record_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    scope: Mapping[str, Any],
    targets: Sequence[Mapping[str, Any]],
    observations: Sequence[Mapping[str, Any]],
    evidence: Sequence[Mapping[str, Any]],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": ANALYSIS_REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "analysisId": analysis_id,
        "revisionId": revision_id,
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "audienceProfileId": audience_profile_id,
        "audienceProfileRevisionId": audience_profile_revision_id,
        "audienceProfileRecordDigest": audience_profile_record_digest,
        "genreContractId": genre_contract_id,
        "genreContractRevisionId": genre_contract_revision_id,
        "genreContractRecordDigest": genre_contract_record_digest,
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "scope": _copy(dict(scope)),
        "targets": sorted(
            [_copy(dict(item)) for item in targets], key=lambda item: item.get("targetId", "")
        ),
        "observations": sorted(
            [_copy(dict(item)) for item in observations],
            key=lambda item: item.get("observationId", ""),
        ),
        "evidence": sorted(
            [_copy(dict(item)) for item in evidence],
            key=lambda item: item.get("evidenceId", ""),
        ),
        "authority": _copy(ANALYSIS_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_analysis_request(request)


def compute_observed_vs_intended(
    targets: Sequence[Mapping[str, Any]],
    observations: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    by_target: dict[str, list[Mapping[str, Any]]] = {
        target["targetId"]: [] for target in targets
    }
    for observation in observations:
        by_target[observation["targetId"]].append(observation)
    level_rank = {"low": 0, "medium": 1, "high": 2}
    comparisons: list[dict[str, Any]] = []
    for target in targets:
        items = sorted(by_target[target["targetId"]], key=lambda item: item["observationId"])
        human = [
            item for item in items if item["participant"]["participantType"] == "human"
        ]
        predictions = [
            item
            for item in items
            if item["participant"]["participantType"] == "provider-model"
        ]
        relations = {item["relationToTarget"] for item in human}
        conflicts = sorted(
            {
                conflict_id
                for item in human
                for conflict_id in item["conflictsWithObservationIds"]
                if conflict_id in {candidate["observationId"] for candidate in human}
            }
        )
        if not human:
            assessment = "unobserved"
            uncertainty = "high"
        elif conflicts or ({"aligned", "divergent"} <= relations):
            assessment = "mixed-conflicting"
            uncertainty = max(
                (item["uncertainty"]["level"] for item in human),
                key=level_rank.get,
            )
        elif relations == {"aligned"}:
            assessment = "aligned"
            uncertainty = max(
                (item["uncertainty"]["level"] for item in human),
                key=level_rank.get,
            )
        elif relations == {"divergent"}:
            assessment = "divergent"
            uncertainty = max(
                (item["uncertainty"]["level"] for item in human),
                key=level_rank.get,
            )
        else:
            assessment = "uncertain"
            uncertainty = max(
                (item["uncertainty"]["level"] for item in human),
                key=level_rank.get,
            )
        comparisons.append(
            {
                "targetId": target["targetId"],
                "effectKind": target["effectKind"],
                "humanObservationIds": [item["observationId"] for item in human],
                "providerPredictionIds": [item["observationId"] for item in predictions],
                "conflictObservationIds": conflicts,
                "assessment": assessment,
                "uncertaintyLevel": uncertainty,
                "truthBoundary": "comparison-of-author-intent-with-attributed-human-response-not-internal-state-detection",
            }
        )
    return comparisons


def _profile_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "profileId": record["profileId"],
        "revisionId": record["revisionId"],
        "projectId": record["projectId"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "name": record["name"],
        "description": record["description"],
        "profileBasis": record["profileBasis"],
        "audienceSignals": _copy(record["audienceSignals"]),
        "readingContexts": _copy(record["readingContexts"]),
        "relevantExperience": _copy(record["relevantExperience"]),
        "accessNeeds": _copy(record["accessNeeds"]),
        "interpretiveFrames": _copy(record["interpretiveFrames"]),
        "limitations": _copy(record["limitations"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


def _analysis_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "analysisId": record["analysisId"],
        "revisionId": record["revisionId"],
        "projectId": record["projectId"],
        "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"],
        "audienceProfileId": record["audienceProfileId"],
        "audienceProfileRevisionId": record["audienceProfileRevisionId"],
        "audienceProfileRecordDigest": record["audienceProfileRecordDigest"],
        "genreContractId": record["genreContractId"],
        "genreContractRevisionId": record["genreContractRevisionId"],
        "genreContractRecordDigest": record["genreContractRecordDigest"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "scope": _copy(record["scope"]),
        "targets": _copy(record["targets"]),
        "observations": _copy(record["observations"]),
        "evidence": _copy(record["evidence"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


def _analysis_diagnostics(request: Mapping[str, Any]) -> dict[str, Any]:
    effect_counts = Counter(item["effectKind"] for item in request["targets"])
    human = [
        item
        for item in request["observations"]
        if item["participant"]["participantType"] == "human"
    ]
    predictions = [
        item
        for item in request["observations"]
        if item["participant"]["participantType"] == "provider-model"
    ]
    uncertainty = Counter(item["uncertainty"]["level"] for item in request["observations"])
    comparisons = compute_observed_vs_intended(request["targets"], request["observations"])
    assessment_counts = Counter(item["assessment"] for item in comparisons)
    return {
        "targetCount": len(request["targets"]),
        "humanObservationCount": len(human),
        "providerPredictionCount": len(predictions),
        "evidenceCount": len(request["evidence"]),
        "effectKindCounts": {kind: effect_counts.get(kind, 0) for kind in EFFECT_KINDS},
        "uncertaintyCounts": {
            level: uncertainty.get(level, 0) for level in UNCERTAINTY_LEVELS
        },
        "comparisonCounts": {
            state: assessment_counts.get(state, 0)
            for state in (
                "aligned",
                "divergent",
                "mixed-conflicting",
                "uncertain",
                "unobserved",
            )
        },
        "reciprocalConflictLinkCount": sum(
            len(item["conflictsWithObservationIds"]) for item in request["observations"]
        )
        // 2,
        "comparisonPolicy": COMPARISON_POLICY,
    }


def _evidence_set_digest(
    observation: Mapping[str, Any],
    evidence_by_id: Mapping[str, Mapping[str, Any]],
) -> str:
    return _digest_document(
        [
            {
                "evidenceId": evidence_id,
                "evidenceDigest": evidence_by_id[evidence_id]["evidenceDigest"],
            }
            for evidence_id in observation["evidenceIds"]
        ]
    )


def _provider_attestation_expected(
    request: Mapping[str, Any],
    observation: Mapping[str, Any],
    evidence_by_id: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    participant = observation["participant"]
    execution = participant["executionProvenance"]
    if not isinstance(execution, Mapping):
        raise ReaderEffectError(
            "reader_effect_store_tampered",
            "provider prediction has no execution provenance",
        )
    return {
        "schemaVersion": PROVIDER_ATTESTATION_SCHEMA_VERSION,
        "verified": True,
        "sealed": True,
        "purpose": "reader-effect-provider-prediction",
        "projectId": request["projectId"],
        "manuscriptVersionId": request["manuscriptVersionId"],
        "analysisId": request["analysisId"],
        "observationId": observation["observationId"],
        "responseRecordId": observation["responseRecordId"],
        "responseDigest": observation["responseDigest"],
        "actorId": participant["actorId"],
        "audienceProfileRevisionId": request["audienceProfileRevisionId"],
        "genreContractRevisionId": request["genreContractRevisionId"],
        "providerId": execution["providerId"],
        "providerVersion": execution["providerVersion"],
        "modelId": execution["modelId"],
        "modelVersion": execution["modelVersion"],
        "invocationId": execution["invocationId"],
        "evidenceSetDigest": _evidence_set_digest(observation, evidence_by_id),
    }


def _validate_observation_attestations(
    value: Any,
    request: Mapping[str, Any],
) -> list[dict[str, Any]]:
    values = _bounded_list(
        value,
        "observationAttestations",
        minimum=len(request["observations"]),
        maximum=len(request["observations"]),
    )
    observations = {item["observationId"]: item for item in request["observations"]}
    evidence = {item["evidenceId"]: item for item in request["evidence"]}
    checked: list[dict[str, Any]] = []
    for raw in values:
        item = _closed(
            raw,
            {
                "observationId",
                "participantType",
                "status",
                "attestation",
                "attestationDigest",
            },
            "observationAttestation",
        )
        observation_id = _identifier(
            item["observationId"], "observationAttestation.observationId"
        )
        observation = observations.get(observation_id)
        if observation is None:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "observation attestation references unknown material",
            )
        participant_type = observation["participant"]["participantType"]
        if item["participantType"] != participant_type:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "observation attestation participant type drifted",
            )
        if participant_type == "human":
            expected = {
                "observationId": observation_id,
                "participantType": "human",
                "status": observation["truthStatus"],
                "attestation": None,
                "attestationDigest": None,
            }
            if item != expected:
                raise ReaderEffectError(
                    "reader_effect_store_tampered",
                    "human observation attribution drifted",
                )
        else:
            expected_attestation = _provider_attestation_expected(
                request, observation, evidence
            )
            attestation = _closed(
                item["attestation"],
                set(expected_attestation),
                "observationAttestation.attestation",
            )
            if attestation != expected_attestation:
                raise ReaderEffectError(
                    "reader_effect_provider_verification_failed",
                    "provider attestation is not exactly bound to the prediction and its sources",
                )
            attestation_digest = _digest(
                item["attestationDigest"], "observationAttestation.attestationDigest"
            )
            if attestation_digest != _digest_document(attestation):
                raise ReaderEffectError(
                    "reader_effect_digest_drift",
                    "provider attestation digest drifted",
                )
            expected = {
                "observationId": observation_id,
                "participantType": "provider-model",
                "status": "trusted-sealed-provider-prediction-not-reader-observation",
                "attestation": attestation,
                "attestationDigest": attestation_digest,
            }
            if item != expected:
                raise ReaderEffectError(
                    "reader_effect_store_tampered",
                    "provider prediction attestation drifted",
                )
        checked.append(item)
    _unique_sorted(checked, "observationId", "observationAttestations")
    if {item["observationId"] for item in checked} != set(observations):
        raise ReaderEffectError(
            "reader_effect_store_tampered",
            "each observation must have exactly one truth attestation",
        )
    return checked


class ReaderEffectStore:
    """Versioned audience models and proposal-only reader-effect comparisons.

    Author intent and attributed reader observations remain distinct. Human
    records are reports or bounded observations, never internal-state proof.
    Provider results remain predictions and require a trusted sealed verifier.
    """

    def __init__(
        self,
        db: Database,
        *,
        provider_observation_verifier: Callable[
            [Mapping[str, Any]], Mapping[str, Any] | None
        ]
        | None = None,
    ):
        self.db = db
        self.genre_contracts = GenreContractStore(db)
        self._provider_observation_verifier = provider_observation_verifier
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS reader_effect_audience_profiles (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_reader_effect_profiles_project
              ON reader_effect_audience_profiles(project_id,created_at);

            CREATE TABLE IF NOT EXISTS reader_effect_audience_profile_revisions (
              revision_id TEXT PRIMARY KEY,
              profile_id TEXT NOT NULL REFERENCES reader_effect_audience_profiles(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_revision_id TEXT REFERENCES reader_effect_audience_profile_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(profile_id,sequence),
              UNIQUE(profile_id,request_id),
              UNIQUE(profile_id,idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reader_effect_profile_root
              ON reader_effect_audience_profile_revisions(profile_id)
              WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_reader_effect_profile_tail
              ON reader_effect_audience_profile_revisions(profile_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS reader_effect_analyses (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              audience_profile_revision_id TEXT NOT NULL REFERENCES reader_effect_audience_profile_revisions(revision_id),
              audience_profile_record_digest TEXT NOT NULL CHECK(length(audience_profile_record_digest)=64),
              genre_contract_revision_id TEXT NOT NULL REFERENCES genre_contract_revisions(revision_id),
              genre_contract_record_digest TEXT NOT NULL CHECK(length(genre_contract_record_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,manuscript_version_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_reader_effect_analyses_project_version
              ON reader_effect_analyses(project_id,manuscript_version_id,created_at);

            CREATE TABLE IF NOT EXISTS reader_effect_analysis_revisions (
              revision_id TEXT PRIMARY KEY,
              analysis_id TEXT NOT NULL REFERENCES reader_effect_analyses(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_revision_id TEXT REFERENCES reader_effect_analysis_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              audience_profile_revision_id TEXT NOT NULL REFERENCES reader_effect_audience_profile_revisions(revision_id),
              audience_profile_record_digest TEXT NOT NULL CHECK(length(audience_profile_record_digest)=64),
              genre_contract_revision_id TEXT NOT NULL REFERENCES genre_contract_revisions(revision_id),
              genre_contract_record_digest TEXT NOT NULL CHECK(length(genre_contract_record_digest)=64),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(analysis_id,sequence),
              UNIQUE(analysis_id,request_id),
              UNIQUE(analysis_id,idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reader_effect_analysis_root
              ON reader_effect_analysis_revisions(analysis_id)
              WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_reader_effect_analysis_tail
              ON reader_effect_analysis_revisions(analysis_id,sequence DESC);

            CREATE TRIGGER IF NOT EXISTS reader_effect_profiles_no_update
            BEFORE UPDATE ON reader_effect_audience_profiles
            BEGIN SELECT RAISE(ABORT, 'reader-effect audience-profile identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_profiles_no_delete
            BEFORE DELETE ON reader_effect_audience_profiles
            BEGIN SELECT RAISE(ABORT, 'reader-effect audience-profile identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_profile_revisions_no_update
            BEFORE UPDATE ON reader_effect_audience_profile_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-effect audience-profile revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_profile_revisions_no_delete
            BEFORE DELETE ON reader_effect_audience_profile_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-effect audience-profile revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_analyses_no_update
            BEFORE UPDATE ON reader_effect_analyses
            BEGIN SELECT RAISE(ABORT, 'reader-effect analysis identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_analyses_no_delete
            BEFORE DELETE ON reader_effect_analyses
            BEGIN SELECT RAISE(ABORT, 'reader-effect analysis identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_analysis_revisions_no_update
            BEFORE UPDATE ON reader_effect_analysis_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-effect analysis revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_effect_analysis_revisions_no_delete
            BEFORE DELETE ON reader_effect_analysis_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-effect analysis revisions are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(
        connection: Any,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _profile_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
        record = {
            "schemaVersion": PROFILE_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "profileId": request["profileId"],
            "revisionId": request["revisionId"],
            "sequence": sequence,
            "parentRevisionId": request["expectedParentRevisionId"],
            "parentRecordDigest": request["expectedParentRecordDigest"],
            "projectId": request["projectId"],
            "name": request["name"],
            "description": request["description"],
            "profileBasis": request["profileBasis"],
            "audienceSignals": _copy(request["audienceSignals"]),
            "readingContexts": _copy(request["readingContexts"]),
            "relevantExperience": _copy(request["relevantExperience"]),
            "accessNeeds": _copy(request["accessNeeds"]),
            "interpretiveFrames": _copy(request["interpretiveFrames"]),
            "limitations": _copy(request["limitations"]),
            "decisionState": "proposed",
            "authority": _copy(PROFILE_AUTHORITY),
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

    def _stored_profile(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion",
            "storeVersion",
            "profileId",
            "revisionId",
            "sequence",
            "parentRevisionId",
            "parentRecordDigest",
            "projectId",
            "name",
            "description",
            "profileBasis",
            "audienceSignals",
            "readingContexts",
            "relevantExperience",
            "accessNeeds",
            "interpretiveFrames",
            "limitations",
            "decisionState",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored audience profile escaped its closed record contract",
            )
        try:
            request = validate_audience_profile_request(_profile_request_from_record(record))
            expected = self._profile_record(request, int(record["sequence"]))
            calculated = _sealed_digest(record, "recordDigest")
        except (ReaderEffectError, KeyError, TypeError, ValueError) as error:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored audience profile contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["profile_id"] != record["profileId"]
            or row["revision_id"] != record["revisionId"]
            or row["sequence"] != record["sequence"]
            or row["parent_revision_id"] != record["parentRevisionId"]
            or row["parent_record_digest"] != record["parentRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["decisionState"] != "proposed"
            or record["authority"] != PROFILE_AUTHORITY
        ):
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored audience profile failed closed replay",
            )
        if not self.db.one("SELECT id FROM projects WHERE id=?", (record["projectId"],)):
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "audience profile project binding is missing",
            )
        self._validate_profile_event(row, record)
        return record

    def _validate_profile_event(
        self, row: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        expected_payload = {
            "projectId": record["projectId"],
            "profileRevisionId": record["revisionId"],
            "sequence": record["sequence"],
            "parentRevisionId": record["parentRevisionId"],
            "recordDigest": record["recordDigest"],
            "decisionState": "proposed",
            "canonStatus": "not-canon",
            "preferenceInferencePerformed": False,
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            not event
            or event["event_type"] != "reader-audience-profile.revision-appended"
            or event["aggregate_type"] != "reader-audience-profile"
            or event["aggregate_id"] != record["profileId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["profileId"]
            or json_load(event["payload_json"], None) != expected_payload
        ):
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "audience profile event binding drifted",
            )

    def append_audience_profile(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_audience_profile_request(value)
        if not self.db.one("SELECT id FROM projects WHERE id=?", (request["projectId"],)):
            raise ReaderEffectError(
                "reader_effect_project_unknown",
                "audience profile project does not exist",
                status=404,
            )
        existing = self.db.one(
            "SELECT * FROM reader_effect_audience_profile_revisions WHERE profile_id=? AND idempotency_key=?",
            (request["profileId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise ReaderEffectError(
                    "reader_effect_idempotency_conflict",
                    "audience profile idempotency key binds different material",
                )
            return {
                "profile": _copy(self._stored_profile(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM reader_effect_audience_profile_revisions WHERE profile_id=? AND idempotency_key=?",
                (request["profileId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise ReaderEffectError(
                        "reader_effect_idempotency_conflict",
                        "audience profile idempotency key binds different material",
                    )
                return {
                    "profile": _copy(self._stored_profile(idempotent)),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }
            identity = self._one(
                connection,
                "SELECT * FROM reader_effect_audience_profiles WHERE id=?",
                (request["profileId"],),
            )
            tail = self._one(
                connection,
                "SELECT * FROM reader_effect_audience_profile_revisions WHERE profile_id=? ORDER BY sequence DESC LIMIT 1",
                (request["profileId"],),
            )
            if identity:
                if identity["project_id"] != request["projectId"]:
                    raise ReaderEffectError(
                        "reader_effect_cross_project_reference",
                        "audience profile identity belongs to another project",
                    )
                if not tail:
                    raise ReaderEffectError(
                        "reader_effect_store_tampered",
                        "audience profile identity has no root revision",
                    )
                if (
                    request["expectedParentRevisionId"] != tail["revision_id"]
                    or request["expectedParentRecordDigest"] != tail["record_digest"]
                ):
                    raise StaleAudienceProfileError()
                sequence = int(tail["sequence"]) + 1
            else:
                if tail:
                    raise ReaderEffectError(
                        "reader_effect_store_tampered",
                        "audience profile revision exists without its immutable identity",
                    )
                if (
                    request["expectedParentRevisionId"] is not None
                    or request["expectedParentRecordDigest"] is not None
                ):
                    raise StaleAudienceProfileError()
                sequence = 1
                connection.execute(
                    "INSERT INTO reader_effect_audience_profiles(id,project_id,created_at) VALUES(?,?,?)",
                    (request["profileId"], request["projectId"], request["createdAt"]),
                )
            if self._one(
                connection,
                "SELECT revision_id FROM reader_effect_audience_profile_revisions WHERE revision_id=?",
                (request["revisionId"],),
            ):
                raise ReaderEffectError(
                    "reader_effect_duplicate_id",
                    "audience profile revision ID is already immutable",
                )
            record = self._profile_record(request, sequence)
            payload = {
                "projectId": record["projectId"],
                "profileRevisionId": record["revisionId"],
                "sequence": record["sequence"],
                "parentRevisionId": record["parentRevisionId"],
                "recordDigest": record["recordDigest"],
                "decisionState": "proposed",
                "canonStatus": "not-canon",
                "preferenceInferencePerformed": False,
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "reader-audience-profile.revision-appended",
                "reader-audience-profile",
                request["profileId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["profileId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO reader_effect_audience_profile_revisions(
                   revision_id,profile_id,sequence,parent_revision_id,parent_record_digest,
                   project_id,request_id,idempotency_key,request_digest,record_json,
                   record_digest,event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["revisionId"],
                    request["profileId"],
                    sequence,
                    request["expectedParentRevisionId"],
                    request["expectedParentRecordDigest"],
                    request["projectId"],
                    request["requestId"],
                    request["idempotencyKey"],
                    request["requestDigest"],
                    json_dump(record),
                    record["recordDigest"],
                    event_id,
                    request["actorId"],
                    request["createdAt"],
                ),
            )
        return {"profile": _copy(record), "eventId": event_id, "idempotentReplay": False}

    def get_audience_profile(
        self,
        project_id: str,
        profile_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM reader_effect_audience_profile_revisions WHERE project_id=? AND profile_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, profile_id),
            )
        else:
            _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM reader_effect_audience_profile_revisions WHERE project_id=? AND profile_id=? AND revision_id=?",
                (project_id, profile_id, revision_id),
            )
        if not row:
            raise ReaderEffectError(
                "reader_effect_profile_missing",
                "audience profile does not belong to the project",
                status=404,
            )
        return _copy(self._stored_profile(row))

    def audience_profile_history(self, project_id: str, profile_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        rows = self.db.all(
            "SELECT * FROM reader_effect_audience_profile_revisions WHERE project_id=? AND profile_id=? ORDER BY sequence",
            (project_id, profile_id),
        )
        if not rows:
            raise ReaderEffectError(
                "reader_effect_profile_missing",
                "audience profile does not belong to the project",
                status=404,
            )
        return {
            "projectId": project_id,
            "profileId": profile_id,
            "items": [_copy(self._stored_profile(row)) for row in rows],
            "count": len(rows),
        }

    def list_audience_profiles(self, project_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ReaderEffectError(
                "reader_effect_project_unknown",
                "project does not exist",
                status=404,
            )
        rows = self.db.all(
            """SELECT revision.*
               FROM reader_effect_audience_profile_revisions revision
               WHERE revision.project_id=?
                 AND revision.sequence=(
                   SELECT MAX(candidate.sequence)
                   FROM reader_effect_audience_profile_revisions candidate
                   WHERE candidate.profile_id=revision.profile_id
                 )
               ORDER BY revision.created_at DESC,revision.profile_id""",
            (project_id,),
        )
        return {
            "projectId": project_id,
            "items": [_copy(self._stored_profile(row)) for row in rows],
            "count": len(rows),
        }

    def replay_audience_profile(self, project_id: str, profile_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        identity = self.db.one(
            "SELECT * FROM reader_effect_audience_profiles WHERE id=? AND project_id=?",
            (profile_id, project_id),
        )
        if not identity:
            raise ReaderEffectError(
                "reader_effect_profile_missing",
                "audience profile does not belong to the project",
                status=404,
            )
        rows = self.db.all(
            "SELECT * FROM reader_effect_audience_profile_revisions WHERE profile_id=? AND project_id=? ORDER BY sequence",
            (profile_id, project_id),
        )
        parent_id = None
        parent_digest = None
        revisions: list[dict[str, Any]] = []
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_profile(row)
            if (
                record["sequence"] != sequence
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise ReaderEffectError(
                    "reader_effect_store_tampered",
                    "audience profile parent chain does not replay",
                )
            revisions.append(
                {
                    "revisionId": record["revisionId"],
                    "sequence": sequence,
                    "parentRevisionId": record["parentRevisionId"],
                    "recordDigest": record["recordDigest"],
                }
            )
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        if not revisions:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "audience profile has no immutable revisions",
            )
        return {
            "schemaVersion": PROFILE_REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "profileId": profile_id,
            "revisionCount": len(revisions),
            "revisions": revisions,
            "headRevisionId": parent_id,
            "headRecordDigest": parent_digest,
            "healthy": True,
            "authority": _copy(PROFILE_AUTHORITY),
        }

    def _analysis_bindings(
        self,
        request: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        project = self.db.one(
            "SELECT id FROM projects WHERE id=?", (request["projectId"],)
        )
        if not project:
            raise ReaderEffectError(
                "reader_effect_project_unknown",
                "reader-effect project does not exist",
                status=404,
            )
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if not version:
            raise ReaderEffectError(
                "reader_effect_cross_project_reference",
                "manuscript version does not belong to the reader-effect project",
            )
        calculated = hashlib.sha256(version["content"].encode("utf-8")).hexdigest()
        if calculated != version["content_digest"] or calculated != request["manuscriptDigest"]:
            raise ReaderEffectError(
                "reader_effect_digest_drift",
                "reader-effect manuscript digest drifted",
            )
        scope = request["scope"]
        if scope["endOffset"] > len(version["content"]):
            raise ReaderEffectError(
                "reader_effect_scope_invalid",
                "reader-effect scope exceeds the immutable manuscript version",
                status=400,
            )
        profile = self.get_audience_profile(
            request["projectId"],
            request["audienceProfileId"],
            request["audienceProfileRevisionId"],
        )
        if profile["recordDigest"] != request["audienceProfileRecordDigest"]:
            raise ReaderEffectError(
                "reader_effect_digest_drift",
                "audience-profile revision digest drifted",
            )
        try:
            genre = self.genre_contracts.get(
                request["projectId"],
                request["genreContractId"],
                request["genreContractRevisionId"],
            )
        except GenreContractError as error:
            raise ReaderEffectError(
                "reader_effect_genre_contract_invalid",
                str(error),
                status=error.status,
                details=error.details,
            ) from error
        if (
            genre["recordDigest"] != request["genreContractRecordDigest"]
            or genre["manuscriptVersionId"] != request["manuscriptVersionId"]
            or genre["manuscriptDigest"] != request["manuscriptDigest"]
        ):
            raise ReaderEffectError(
                "reader_effect_genre_contract_invalid",
                "genre-contract revision is not exactly bound to this project manuscript version",
            )
        genre_expectations = {
            item["expectationId"] for item in genre["readerExpectations"]
        }
        for target in request["targets"]:
            unknown = sorted(set(target["genreExpectationIds"]) - genre_expectations)
            if unknown:
                raise ReaderEffectError(
                    "reader_effect_genre_contract_invalid",
                    "reader-effect target references unknown genre-contract expectations",
                    status=400,
                    details={"genreExpectationIds": unknown},
                )
        for evidence in request["evidence"]:
            source = evidence["sourceBinding"]
            if (
                source["projectId"] != request["projectId"]
                or source["manuscriptVersionId"] != request["manuscriptVersionId"]
                or source["manuscriptDigest"] != request["manuscriptDigest"]
            ):
                raise ReaderEffectError(
                    "reader_effect_cross_project_reference",
                    "reader-effect evidence crosses its project or manuscript version",
                )
            if (
                source["startOffset"] < scope["startOffset"]
                or source["endOffset"] > scope["endOffset"]
                or version["content"][source["startOffset"] : source["endOffset"]]
                != source["quote"]
            ):
                raise ReaderEffectError(
                    "reader_effect_evidence_invalid",
                    "reader-effect evidence is not an exact source quote inside the bounded scope",
                )
            if evidence["role"] == "intent-signal" and evidence["observationIds"]:
                raise ReaderEffectError(
                    "reader_effect_evidence_invalid",
                    "intent-signal evidence cannot be misrepresented as reader observation evidence",
                    status=400,
                )
            if evidence["role"] == "response-elicitor" and not evidence["observationIds"]:
                raise ReaderEffectError(
                    "reader_effect_evidence_invalid",
                    "response-elicitor evidence must bind at least one observation",
                    status=400,
                )
        return version, profile, genre

    def _build_observation_attestations(
        self,
        request: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        evidence = {item["evidenceId"]: item for item in request["evidence"]}
        attestations: list[dict[str, Any]] = []
        for observation in request["observations"]:
            participant_type = observation["participant"]["participantType"]
            if participant_type == "human":
                attestations.append(
                    {
                        "observationId": observation["observationId"],
                        "participantType": "human",
                        "status": observation["truthStatus"],
                        "attestation": None,
                        "attestationDigest": None,
                    }
                )
                continue
            if self._provider_observation_verifier is None:
                raise ReaderEffectError(
                    "reader_effect_provider_verification_unavailable",
                    "provider predictions require a trusted sealed invocation verifier",
                )
            verification_request = {
                "purpose": "reader-effect-provider-prediction",
                "projectId": request["projectId"],
                "manuscriptVersionId": request["manuscriptVersionId"],
                "analysisId": request["analysisId"],
                "observation": _copy(observation),
                "evidence": [
                    _copy(evidence[evidence_id])
                    for evidence_id in observation["evidenceIds"]
                ],
            }
            try:
                attestation = self._provider_observation_verifier(verification_request)
            except Exception as error:
                raise ReaderEffectError(
                    "reader_effect_provider_verification_failed",
                    "trusted provider prediction verification failed",
                ) from error
            expected = _provider_attestation_expected(request, observation, evidence)
            if not isinstance(attestation, Mapping) or dict(attestation) != expected:
                raise ReaderEffectError(
                    "reader_effect_provider_verification_failed",
                    "trusted provider attestation was not exactly bound to the prediction and sources",
                )
            sealed = _copy(dict(attestation))
            attestations.append(
                {
                    "observationId": observation["observationId"],
                    "participantType": "provider-model",
                    "status": "trusted-sealed-provider-prediction-not-reader-observation",
                    "attestation": sealed,
                    "attestationDigest": _digest_document(sealed),
                }
            )
        attestations.sort(key=lambda item: item["observationId"])
        return _validate_observation_attestations(attestations, request)

    @staticmethod
    def _analysis_record(
        request: Mapping[str, Any],
        sequence: int,
        attestations: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        comparisons = compute_observed_vs_intended(
            request["targets"], request["observations"]
        )
        record = {
            "schemaVersion": ANALYSIS_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "analysisId": request["analysisId"],
            "revisionId": request["revisionId"],
            "sequence": sequence,
            "parentRevisionId": request["expectedParentRevisionId"],
            "parentRecordDigest": request["expectedParentRecordDigest"],
            "projectId": request["projectId"],
            "manuscriptVersionId": request["manuscriptVersionId"],
            "manuscriptDigest": request["manuscriptDigest"],
            "audienceProfileId": request["audienceProfileId"],
            "audienceProfileRevisionId": request["audienceProfileRevisionId"],
            "audienceProfileRecordDigest": request["audienceProfileRecordDigest"],
            "genreContractId": request["genreContractId"],
            "genreContractRevisionId": request["genreContractRevisionId"],
            "genreContractRecordDigest": request["genreContractRecordDigest"],
            "scope": _copy(request["scope"]),
            "authorIntentTargets": _copy(request["targets"]),
            "attributedReaderObservations": _copy(request["observations"]),
            "evidence": _copy(request["evidence"]),
            "observationAttestations": _copy(list(attestations)),
            "observedVsIntendedComparisons": comparisons,
            "comparisonPolicy": COMPARISON_POLICY,
            "diagnostics": _analysis_diagnostics(request),
            "decisionState": "proposed",
            "authority": _copy(ANALYSIS_AUTHORITY),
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

    def _stored_analysis(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion",
            "storeVersion",
            "analysisId",
            "revisionId",
            "sequence",
            "parentRevisionId",
            "parentRecordDigest",
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "audienceProfileId",
            "audienceProfileRevisionId",
            "audienceProfileRecordDigest",
            "genreContractId",
            "genreContractRevisionId",
            "genreContractRecordDigest",
            "scope",
            "authorIntentTargets",
            "attributedReaderObservations",
            "evidence",
            "observationAttestations",
            "observedVsIntendedComparisons",
            "comparisonPolicy",
            "diagnostics",
            "decisionState",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored reader-effect analysis escaped its closed record contract",
            )
        try:
            request_record = {
                **record,
                "targets": record["authorIntentTargets"],
                "observations": record["attributedReaderObservations"],
            }
            request = validate_analysis_request(_analysis_request_from_record(request_record))
            attestations = _validate_observation_attestations(
                record["observationAttestations"], request
            )
            expected = self._analysis_record(request, int(record["sequence"]), attestations)
            calculated = _sealed_digest(record, "recordDigest")
        except (ReaderEffectError, KeyError, TypeError, ValueError) as error:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored reader-effect analysis contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["analysis_id"] != record["analysisId"]
            or row["revision_id"] != record["revisionId"]
            or row["sequence"] != record["sequence"]
            or row["parent_revision_id"] != record["parentRevisionId"]
            or row["parent_record_digest"] != record["parentRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["manuscript_version_id"] != record["manuscriptVersionId"]
            or row["manuscript_digest"] != record["manuscriptDigest"]
            or row["audience_profile_revision_id"] != record["audienceProfileRevisionId"]
            or row["audience_profile_record_digest"] != record["audienceProfileRecordDigest"]
            or row["genre_contract_revision_id"] != record["genreContractRevisionId"]
            or row["genre_contract_record_digest"] != record["genreContractRecordDigest"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["decisionState"] != "proposed"
            or record["authority"] != ANALYSIS_AUTHORITY
            or record["comparisonPolicy"] != COMPARISON_POLICY
        ):
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "stored reader-effect analysis failed closed replay",
            )
        request = validate_analysis_request(_analysis_request_from_record(request_record))
        self._analysis_bindings(request)
        self._validate_analysis_event(row, record)
        return record

    def _validate_analysis_event(
        self, row: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        expected_payload = {
            "projectId": record["projectId"],
            "manuscriptVersionId": record["manuscriptVersionId"],
            "analysisRevisionId": record["revisionId"],
            "sequence": record["sequence"],
            "parentRevisionId": record["parentRevisionId"],
            "recordDigest": record["recordDigest"],
            "targetCount": record["diagnostics"]["targetCount"],
            "humanObservationCount": record["diagnostics"]["humanObservationCount"],
            "providerPredictionCount": record["diagnostics"]["providerPredictionCount"],
            "decisionState": "proposed",
            "canonStatus": "not-canon",
            "internalStateInferencePerformed": False,
            "empathyDetectionPerformed": False,
            "lieDetectionPerformed": False,
            "preferenceInferencePerformed": False,
            "avatarParticipation": "not-established",
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            not event
            or event["event_type"] != "reader-effect-analysis.revision-appended"
            or event["aggregate_type"] != "reader-effect-analysis"
            or event["aggregate_id"] != record["analysisId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["analysisId"]
            or json_load(event["payload_json"], None) != expected_payload
        ):
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "reader-effect analysis event binding drifted",
            )

    def append_analysis(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_analysis_request(value)
        self._analysis_bindings(request)
        existing = self.db.one(
            "SELECT * FROM reader_effect_analysis_revisions WHERE analysis_id=? AND idempotency_key=?",
            (request["analysisId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise ReaderEffectError(
                    "reader_effect_idempotency_conflict",
                    "analysis idempotency key binds different material",
                )
            return {
                "analysis": _copy(self._stored_analysis(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        attestations = self._build_observation_attestations(request)
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM reader_effect_analysis_revisions WHERE analysis_id=? AND idempotency_key=?",
                (request["analysisId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise ReaderEffectError(
                        "reader_effect_idempotency_conflict",
                        "analysis idempotency key binds different material",
                    )
                return {
                    "analysis": _copy(self._stored_analysis(idempotent)),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }
            identity = self._one(
                connection,
                "SELECT * FROM reader_effect_analyses WHERE id=?",
                (request["analysisId"],),
            )
            tail = self._one(
                connection,
                "SELECT * FROM reader_effect_analysis_revisions WHERE analysis_id=? ORDER BY sequence DESC LIMIT 1",
                (request["analysisId"],),
            )
            if identity:
                identity_fields = {
                    "project_id": request["projectId"],
                    "manuscript_version_id": request["manuscriptVersionId"],
                    "manuscript_digest": request["manuscriptDigest"],
                    "audience_profile_revision_id": request["audienceProfileRevisionId"],
                    "audience_profile_record_digest": request["audienceProfileRecordDigest"],
                    "genre_contract_revision_id": request["genreContractRevisionId"],
                    "genre_contract_record_digest": request["genreContractRecordDigest"],
                }
                if any(identity[field] != expected for field, expected in identity_fields.items()):
                    raise ReaderEffectError(
                        "reader_effect_cross_project_reference",
                        "analysis identity is permanently bound to another project/version/profile/genre contract",
                    )
                if not tail:
                    raise ReaderEffectError(
                        "reader_effect_store_tampered",
                        "reader-effect analysis identity has no root revision",
                    )
                if (
                    request["expectedParentRevisionId"] != tail["revision_id"]
                    or request["expectedParentRecordDigest"] != tail["record_digest"]
                ):
                    raise StaleReaderEffectError()
                sequence = int(tail["sequence"]) + 1
            else:
                if tail:
                    raise ReaderEffectError(
                        "reader_effect_store_tampered",
                        "reader-effect analysis revision exists without its immutable identity",
                    )
                if (
                    request["expectedParentRevisionId"] is not None
                    or request["expectedParentRecordDigest"] is not None
                ):
                    raise StaleReaderEffectError()
                sequence = 1
                connection.execute(
                    """INSERT INTO reader_effect_analyses(
                       id,project_id,manuscript_version_id,manuscript_digest,
                       audience_profile_revision_id,audience_profile_record_digest,
                       genre_contract_revision_id,genre_contract_record_digest,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        request["analysisId"],
                        request["projectId"],
                        request["manuscriptVersionId"],
                        request["manuscriptDigest"],
                        request["audienceProfileRevisionId"],
                        request["audienceProfileRecordDigest"],
                        request["genreContractRevisionId"],
                        request["genreContractRecordDigest"],
                        request["createdAt"],
                    ),
                )
            if self._one(
                connection,
                "SELECT revision_id FROM reader_effect_analysis_revisions WHERE revision_id=?",
                (request["revisionId"],),
            ):
                raise ReaderEffectError(
                    "reader_effect_duplicate_id",
                    "reader-effect analysis revision ID is already immutable",
                )
            record = self._analysis_record(request, sequence, attestations)
            payload = {
                "projectId": record["projectId"],
                "manuscriptVersionId": record["manuscriptVersionId"],
                "analysisRevisionId": record["revisionId"],
                "sequence": record["sequence"],
                "parentRevisionId": record["parentRevisionId"],
                "recordDigest": record["recordDigest"],
                "targetCount": record["diagnostics"]["targetCount"],
                "humanObservationCount": record["diagnostics"]["humanObservationCount"],
                "providerPredictionCount": record["diagnostics"]["providerPredictionCount"],
                "decisionState": "proposed",
                "canonStatus": "not-canon",
                "internalStateInferencePerformed": False,
                "empathyDetectionPerformed": False,
                "lieDetectionPerformed": False,
                "preferenceInferencePerformed": False,
                "avatarParticipation": "not-established",
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "reader-effect-analysis.revision-appended",
                "reader-effect-analysis",
                request["analysisId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["analysisId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO reader_effect_analysis_revisions(
                   revision_id,analysis_id,sequence,parent_revision_id,parent_record_digest,
                   project_id,manuscript_version_id,manuscript_digest,
                   audience_profile_revision_id,audience_profile_record_digest,
                   genre_contract_revision_id,genre_contract_record_digest,
                   request_id,idempotency_key,request_digest,record_json,record_digest,
                   event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["revisionId"],
                    request["analysisId"],
                    sequence,
                    request["expectedParentRevisionId"],
                    request["expectedParentRecordDigest"],
                    request["projectId"],
                    request["manuscriptVersionId"],
                    request["manuscriptDigest"],
                    request["audienceProfileRevisionId"],
                    request["audienceProfileRecordDigest"],
                    request["genreContractRevisionId"],
                    request["genreContractRecordDigest"],
                    request["requestId"],
                    request["idempotencyKey"],
                    request["requestDigest"],
                    json_dump(record),
                    record["recordDigest"],
                    event_id,
                    request["actorId"],
                    request["createdAt"],
                ),
            )
        return {"analysis": _copy(record), "eventId": event_id, "idempotentReplay": False}

    def get_analysis(
        self,
        project_id: str,
        analysis_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(analysis_id, "analysisId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM reader_effect_analysis_revisions WHERE project_id=? AND analysis_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, analysis_id),
            )
        else:
            _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM reader_effect_analysis_revisions WHERE project_id=? AND analysis_id=? AND revision_id=?",
                (project_id, analysis_id, revision_id),
            )
        if not row:
            raise ReaderEffectError(
                "reader_effect_analysis_missing",
                "reader-effect analysis does not belong to the project",
                status=404,
            )
        return _copy(self._stored_analysis(row))

    def analysis_history(self, project_id: str, analysis_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(analysis_id, "analysisId")
        rows = self.db.all(
            "SELECT * FROM reader_effect_analysis_revisions WHERE project_id=? AND analysis_id=? ORDER BY sequence",
            (project_id, analysis_id),
        )
        if not rows:
            raise ReaderEffectError(
                "reader_effect_analysis_missing",
                "reader-effect analysis does not belong to the project",
                status=404,
            )
        return {
            "projectId": project_id,
            "analysisId": analysis_id,
            "items": [_copy(self._stored_analysis(row)) for row in rows],
            "count": len(rows),
        }

    def list_analyses(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ReaderEffectError(
                "reader_effect_project_unknown",
                "project does not exist",
                status=404,
            )
        clause = ""
        params: tuple[Any, ...] = (project_id,)
        if manuscript_version_id is not None:
            _identifier(manuscript_version_id, "manuscriptVersionId")
            if not self.db.one(
                "SELECT id FROM manuscript_versions WHERE id=? AND project_id=?",
                (manuscript_version_id, project_id),
            ):
                raise ReaderEffectError(
                    "reader_effect_cross_project_reference",
                    "manuscript version does not belong to the project",
                )
            clause = " AND revision.manuscript_version_id=?"
            params = (project_id, manuscript_version_id)
        rows = self.db.all(
            f"""SELECT revision.*
                FROM reader_effect_analysis_revisions revision
                WHERE revision.project_id=?{clause}
                  AND revision.sequence=(
                    SELECT MAX(candidate.sequence)
                    FROM reader_effect_analysis_revisions candidate
                    WHERE candidate.analysis_id=revision.analysis_id
                  )
                ORDER BY revision.created_at DESC,revision.analysis_id""",
            params,
        )
        return {
            "projectId": project_id,
            "manuscriptVersionId": manuscript_version_id,
            "items": [_copy(self._stored_analysis(row)) for row in rows],
            "count": len(rows),
        }

    def replay_analysis(self, project_id: str, analysis_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(analysis_id, "analysisId")
        identity = self.db.one(
            "SELECT * FROM reader_effect_analyses WHERE id=? AND project_id=?",
            (analysis_id, project_id),
        )
        if not identity:
            raise ReaderEffectError(
                "reader_effect_analysis_missing",
                "reader-effect analysis does not belong to the project",
                status=404,
            )
        rows = self.db.all(
            "SELECT * FROM reader_effect_analysis_revisions WHERE analysis_id=? AND project_id=? ORDER BY sequence",
            (analysis_id, project_id),
        )
        parent_id = None
        parent_digest = None
        revisions: list[dict[str, Any]] = []
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_analysis(row)
            if (
                record["sequence"] != sequence
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise ReaderEffectError(
                    "reader_effect_store_tampered",
                    "reader-effect analysis parent chain does not replay",
                )
            revisions.append(
                {
                    "revisionId": record["revisionId"],
                    "sequence": sequence,
                    "parentRevisionId": record["parentRevisionId"],
                    "recordDigest": record["recordDigest"],
                }
            )
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        if not revisions:
            raise ReaderEffectError(
                "reader_effect_store_tampered",
                "reader-effect analysis has no immutable revisions",
            )
        return {
            "schemaVersion": ANALYSIS_REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "analysisId": analysis_id,
            "manuscriptVersionId": identity["manuscript_version_id"],
            "manuscriptDigest": identity["manuscript_digest"],
            "audienceProfileRevisionId": identity["audience_profile_revision_id"],
            "audienceProfileRecordDigest": identity["audience_profile_record_digest"],
            "genreContractRevisionId": identity["genre_contract_revision_id"],
            "genreContractRecordDigest": identity["genre_contract_record_digest"],
            "revisionCount": len(revisions),
            "revisions": revisions,
            "headRevisionId": parent_id,
            "headRecordDigest": parent_digest,
            "healthy": True,
            "authority": _copy(ANALYSIS_AUTHORITY),
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ReaderEffectError(
                "reader_effect_project_unknown",
                "project does not exist",
                status=404,
            )
        profiles = self.db.all(
            "SELECT id FROM reader_effect_audience_profiles WHERE project_id=? ORDER BY id",
            (project_id,),
        )
        analyses = self.db.all(
            "SELECT id FROM reader_effect_analyses WHERE project_id=? ORDER BY id",
            (project_id,),
        )
        profile_reports = [
            self.replay_audience_profile(project_id, item["id"]) for item in profiles
        ]
        analysis_reports = [
            self.replay_analysis(project_id, item["id"]) for item in analyses
        ]
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "audienceProfileCount": len(profile_reports),
            "audienceProfileRevisionCount": sum(
                item["revisionCount"] for item in profile_reports
            ),
            "analysisCount": len(analysis_reports),
            "analysisRevisionCount": sum(
                item["revisionCount"] for item in analysis_reports
            ),
            "audienceProfileIds": [item["profileId"] for item in profile_reports],
            "analysisIds": [item["analysisId"] for item in analysis_reports],
            "healthy": all(
                item["healthy"] for item in [*profile_reports, *analysis_reports]
            ),
            "readOnly": True,
            "authority": {
                "audienceProfiles": _copy(PROFILE_AUTHORITY),
                "readerEffectAnalyses": _copy(ANALYSIS_AUTHORITY),
            },
        }
