from __future__ import annotations

import copy
import hashlib
import re
from datetime import datetime
from typing import Any, Mapping, Sequence

from .blind_evaluation import BlindEvaluationError, validate_reader_profile
from .db import Database, json_dump, json_load
from .genre_contract import GenreContractError, validate_source_binding
from .reader_effects import ReaderEffectError, ReaderEffectStore


STORE_VERSION = "hapa-reader-profile-governance-store/1.0.0"
PROFILE_REQUEST_SCHEMA_VERSION = "hapa.reader-profile-governance-append-request.v1"
PROFILE_SCHEMA_VERSION = "hapa.reader-profile-governance.v1"
PREFERENCE_SCHEMA_VERSION = "hapa.reader-profile-explicit-preference.v1"
BLIND_BINDING_SCHEMA_VERSION = "hapa.reader-profile-blind-evaluation-binding.v1"
USE_REQUEST_SCHEMA_VERSION = "hapa.reader-profile-use-decision-request.v1"
USE_SCHEMA_VERSION = "hapa.reader-profile-use-decision.v1"
USE_PROOF_SCHEMA_VERSION = "hapa.reader-profile-use-proof.v1"
CALIBRATION_REQUEST_SCHEMA_VERSION = "hapa.reader-profile-calibration-case-append-request.v1"
CALIBRATION_SCHEMA_VERSION = "hapa.reader-profile-calibration-case.v1"
CALIBRATION_EVIDENCE_SCHEMA_VERSION = "hapa.reader-profile-calibration-evidence.v1"
EXPECTED_OUTCOME_SCHEMA_VERSION = "hapa.reader-profile-calibration-expected-outcome.v1"
OBSERVED_OUTCOME_SCHEMA_VERSION = "hapa.reader-profile-calibration-observed-outcome.v1"
CALIBRATION_PROVENANCE_SCHEMA_VERSION = "hapa.reader-profile-calibration-provenance.v1"
REPLAY_SCHEMA_VERSION = "hapa.reader-profile-governance-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.reader-profile-governance-recovery.v1"

PREFERENCE_BASES = ("human-self-described", "author-defined-project-goal")
PREFERENCE_TRUTH_BY_BASIS = {
    "human-self-described": (
        "human-attributed-self-described-preference-not-representative-audience-truth"
    ),
    "author-defined-project-goal": (
        "human-authored-project-preference-target-not-reader-fact"
    ),
}
USE_PURPOSES = (
    "reader-effect-analysis",
    "blind-evaluation",
    "storyboard-review",
    "rewrite-review",
)
USE_DECISION_TYPES = ("grant", "revoke")
CALIBRATION_CASE_KINDS = (
    "genre-recognition",
    "cadence-response",
    "preference-match",
    "boundary-counterexample",
)
CALIBRATION_BASES = (
    "human-self-report",
    "human-task-response",
    "human-close-reading",
)
CALIBRATION_TRUTH_BY_BASIS = {
    "human-self-report": (
        "human-attributed-calibration-self-report-not-representative-audience-truth"
    ),
    "human-task-response": (
        "human-attributed-calibration-task-response-not-internal-state-proof"
    ),
    "human-close-reading": (
        "human-attributed-calibration-reading-not-representative-audience-truth"
    ),
}
CALIBRATION_RELATIONS = ("matched", "diverged", "mixed", "not-assessed")

NON_STEREOTYPING_CONSTRAINTS = {
    "protectedTraitInferenceAllowed": False,
    "demographicProxyInferenceAllowed": False,
    "stereotypeGeneralizationAllowed": False,
    "representativeAudienceClaimAllowed": False,
    "individualPreferencePredictionAllowed": False,
    "unattributedPreferenceAllowed": False,
    "humanApprovalRequiredForProjectUse": True,
}

PROFILE_AUTHORITY = {
    "layer": "reader-profile-governance-proposal",
    "decisionState": "proposed",
    "projectUseApproved": False,
    "protectedTraitInferenceAllowed": False,
    "stereotypeGeneralizationAllowed": False,
    "representativeAudienceClaimAllowed": False,
    "providerParticipationAllowed": False,
    "avatarParticipation": "not-established",
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "promotionAllowed": False,
    "humanReviewRequired": True,
}

USE_AUTHORITY = {
    "layer": "reader-profile-project-use-governance",
    "decisionSource": "explicit-human-action",
    "automaticApprovalAllowed": False,
    "providerDecisionAllowed": False,
    "avatarDecisionAllowed": False,
    "representativeAudienceClaimAllowed": False,
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "humanDecisionRequired": True,
}

CALIBRATION_AUTHORITY = {
    "layer": "reader-profile-calibration-evidence",
    "evidenceOnly": True,
    "representativeAudienceClaimAllowed": False,
    "internalStateInferenceAllowed": False,
    "protectedTraitInferenceAllowed": False,
    "providerParticipationAllowed": False,
    "avatarParticipation": "not-established",
    "canonMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "humanReviewRequired": True,
}

MAX_TEXT = 4_000
MAX_LIST_ITEMS = 32
MAX_PREFERENCES_PER_GROUP = 32
MAX_CALIBRATION_EVIDENCE = 16

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class ReaderProfileGovernanceError(ValueError):
    """A profile, use decision, or calibration record failed closed."""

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


class StaleReaderProfileGovernanceError(ReaderProfileGovernanceError):
    def __init__(self) -> None:
        super().__init__(
            "reader_profile_governance_stale_parent",
            "reader-profile governance parent binding is stale",
        )


class StaleReaderProfileUseDecisionError(ReaderProfileGovernanceError):
    def __init__(self) -> None:
        super().__init__(
            "reader_profile_use_decision_stale_parent",
            "reader-profile use-decision parent binding is stale",
        )


class StaleCalibrationCaseError(ReaderProfileGovernanceError):
    def __init__(self) -> None:
        super().__init__(
            "reader_profile_calibration_stale_parent",
            "reader-profile calibration-case parent binding is stale",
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
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _human_actor(value: Any, label: str) -> str:
    actor = _identifier(value, label)
    if actor != "human" and not actor.startswith("human:"):
        raise ReaderProfileGovernanceError(
            "reader_profile_human_action_required",
            f"{label} requires an explicit human actor",
            status=403,
        )
    return actor


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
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
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be text",
            status=400,
        )
    normalized = value.strip()
    if not normalized or len(normalized) > maximum:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must contain 1-{maximum} characters",
            status=400,
        )
    return normalized


def _raw_text(value: Any, label: str, maximum: int = MAX_TEXT) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or not 1 <= len(value) <= maximum
    ):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must contain 1-{maximum} exact characters",
            status=400,
        )
    return value


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be an ISO-8601 timestamp with timezone",
            status=400,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be an ISO-8601 timestamp with timezone",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return value


def _enum(value: Any, allowed: Sequence[str], label: str) -> str:
    if value not in allowed:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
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
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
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
    item_maximum: int = 800,
) -> list[str]:
    values = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_text(item, f"{label}[]", item_maximum) for item in values]
    if len(checked) != len(set(checked)):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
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
    values = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_identifier(item, f"{label}[]") for item in values]
    if checked != sorted(checked) or len(checked) != len(set(checked)):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must contain sorted unique IDs",
            status=400,
        )
    return checked


def _confidence(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be between zero and one",
            status=400,
        )
    return round(float(value), 6)


def validate_explicit_preference(
    value: Mapping[str, Any],
    *,
    label: str = "preference",
) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "preferenceId",
            "statement",
            "applicabilityContext",
            "basis",
            "truthStatus",
            "sourceActorId",
            "sourceStatement",
            "sourceStatementDigest",
            "limitations",
        },
        label,
    )
    if item["schemaVersion"] != PREFERENCE_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label}.schemaVersion is unsupported",
            status=400,
        )
    item["preferenceId"] = _identifier(item["preferenceId"], f"{label}.preferenceId")
    item["statement"] = _text(item["statement"], f"{label}.statement")
    item["applicabilityContext"] = _text(
        item["applicabilityContext"], f"{label}.applicabilityContext"
    )
    item["basis"] = _enum(item["basis"], PREFERENCE_BASES, f"{label}.basis")
    expected_truth = PREFERENCE_TRUTH_BY_BASIS[item["basis"]]
    if item["truthStatus"] != expected_truth:
        raise ReaderProfileGovernanceError(
            "reader_profile_preference_overclaim_forbidden",
            "preference truth status must preserve its explicit, non-representative boundary",
            status=400,
            details={"requiredTruthStatus": expected_truth},
        )
    item["sourceActorId"] = _human_actor(
        item["sourceActorId"], f"{label}.sourceActorId"
    )
    item["sourceStatement"] = _raw_text(
        item["sourceStatement"], f"{label}.sourceStatement"
    )
    item["sourceStatementDigest"] = _digest(
        item["sourceStatementDigest"], f"{label}.sourceStatementDigest"
    )
    if item["sourceStatementDigest"] != hashlib.sha256(
        item["sourceStatement"].encode("utf-8")
    ).hexdigest():
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "preference source-statement digest drifted",
        )
    item["limitations"] = _text_list(
        item["limitations"], f"{label}.limitations", minimum=1
    )
    return item


def _preference_group(value: Any, label: str, *, minimum: int) -> list[dict[str, Any]]:
    values = _bounded_list(
        value,
        label,
        minimum=minimum,
        maximum=MAX_PREFERENCES_PER_GROUP,
    )
    checked = [
        validate_explicit_preference(item, label=f"{label}[{index}]")
        for index, item in enumerate(values)
    ]
    identifiers = [item["preferenceId"] for item in checked]
    if identifiers != sorted(identifiers) or len(identifiers) != len(set(identifiers)):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            f"{label} must be sorted by unique preferenceId",
            status=400,
        )
    return checked


def validate_blind_evaluation_binding(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _closed(
        value,
        {"schemaVersion", "profileId", "revisionId", "payloadDigest"},
        "blindEvaluationProfileBinding",
    )
    if item["schemaVersion"] != BLIND_BINDING_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "blindEvaluationProfileBinding.schemaVersion is unsupported",
            status=400,
        )
    item["profileId"] = _identifier(item["profileId"], "blindEvaluationProfileBinding.profileId")
    item["revisionId"] = _identifier(
        item["revisionId"], "blindEvaluationProfileBinding.revisionId"
    )
    item["payloadDigest"] = _digest(
        item["payloadDigest"], "blindEvaluationProfileBinding.payloadDigest"
    )
    return item


def validate_profile_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "profileId",
            "revisionId",
            "projectId",
            "baseAudienceProfileId",
            "baseAudienceProfileRevisionId",
            "baseAudienceProfileRecordDigest",
            "blindEvaluationProfileBinding",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "name",
            "description",
            "genrePreferences",
            "cadencePreferences",
            "otherPreferences",
            "nonStereotypingConstraints",
            "limitations",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "readerProfileGovernanceRequest",
    )
    if request["schemaVersion"] != PROFILE_REQUEST_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "readerProfileGovernanceRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "profileId",
        "revisionId",
        "projectId",
        "baseAudienceProfileId",
        "baseAudienceProfileRevisionId",
    ):
        request[field] = _identifier(
            request[field], f"readerProfileGovernanceRequest.{field}"
        )
    request["baseAudienceProfileRecordDigest"] = _digest(
        request["baseAudienceProfileRecordDigest"],
        "readerProfileGovernanceRequest.baseAudienceProfileRecordDigest",
    )
    request["blindEvaluationProfileBinding"] = validate_blind_evaluation_binding(
        request["blindEvaluationProfileBinding"]
    )
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"],
        "readerProfileGovernanceRequest.expectedParentRevisionId",
    )
    request["expectedParentRecordDigest"] = _nullable_digest(
        request["expectedParentRecordDigest"],
        "readerProfileGovernanceRequest.expectedParentRecordDigest",
    )
    if (request["expectedParentRevisionId"] is None) != (
        request["expectedParentRecordDigest"] is None
    ):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "profile parent ID and digest must both be null or both be present",
            status=400,
        )
    request["name"] = _text(request["name"], "readerProfileGovernanceRequest.name", 200)
    request["description"] = _text(
        request["description"], "readerProfileGovernanceRequest.description"
    )
    request["genrePreferences"] = _preference_group(
        request["genrePreferences"], "readerProfileGovernanceRequest.genrePreferences", minimum=1
    )
    request["cadencePreferences"] = _preference_group(
        request["cadencePreferences"],
        "readerProfileGovernanceRequest.cadencePreferences",
        minimum=1,
    )
    request["otherPreferences"] = _preference_group(
        request["otherPreferences"],
        "readerProfileGovernanceRequest.otherPreferences",
        minimum=0,
    )
    all_preference_ids = [
        item["preferenceId"]
        for group in (
            request["genrePreferences"],
            request["cadencePreferences"],
            request["otherPreferences"],
        )
        for item in group
    ]
    if len(all_preference_ids) != len(set(all_preference_ids)):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_duplicate_id",
            "preference IDs must be unique across genre, cadence, and other preferences",
            status=400,
        )
    constraints = _closed(
        request["nonStereotypingConstraints"],
        set(NON_STEREOTYPING_CONSTRAINTS),
        "readerProfileGovernanceRequest.nonStereotypingConstraints",
    )
    if constraints != NON_STEREOTYPING_CONSTRAINTS:
        raise ReaderProfileGovernanceError(
            "reader_profile_stereotype_constraint_forbidden",
            "reader profiles cannot enable stereotype, protected-trait, proxy, or representative-audience inference",
            status=403,
        )
    request["nonStereotypingConstraints"] = _copy(NON_STEREOTYPING_CONSTRAINTS)
    request["limitations"] = _text_list(
        request["limitations"], "readerProfileGovernanceRequest.limitations", minimum=1
    )
    authority = _closed(
        request["authority"], set(PROFILE_AUTHORITY), "readerProfileGovernanceRequest.authority"
    )
    if authority != PROFILE_AUTHORITY:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_authority_forbidden",
            "profile creation cannot approve project use or claim audience, Avatar, provider, canon, or manuscript authority",
            status=403,
        )
    request["authority"] = _copy(PROFILE_AUTHORITY)
    request["actorId"] = _human_actor(
        request["actorId"], "readerProfileGovernanceRequest.actorId"
    )
    request["createdAt"] = _timestamp(
        request["createdAt"], "readerProfileGovernanceRequest.createdAt"
    )
    if _digest(
        request["requestDigest"], "readerProfileGovernanceRequest.requestDigest"
    ) != _sealed_digest(request, "requestDigest"):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "reader-profile governance request digest drifted",
        )
    return request


def build_profile_request(
    *,
    request_id: str,
    idempotency_key: str,
    profile_id: str,
    revision_id: str,
    project_id: str,
    base_audience_profile_id: str,
    base_audience_profile_revision_id: str,
    base_audience_profile_record_digest: str,
    blind_evaluation_profile_binding: Mapping[str, Any] | None,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    name: str,
    description: str,
    genre_preferences: Sequence[Mapping[str, Any]],
    cadence_preferences: Sequence[Mapping[str, Any]],
    other_preferences: Sequence[Mapping[str, Any]],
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
        "baseAudienceProfileId": base_audience_profile_id,
        "baseAudienceProfileRevisionId": base_audience_profile_revision_id,
        "baseAudienceProfileRecordDigest": base_audience_profile_record_digest,
        "blindEvaluationProfileBinding": (
            _copy(dict(blind_evaluation_profile_binding))
            if blind_evaluation_profile_binding is not None
            else None
        ),
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "name": name,
        "description": description,
        "genrePreferences": sorted(
            [_copy(dict(item)) for item in genre_preferences],
            key=lambda item: item.get("preferenceId", ""),
        ),
        "cadencePreferences": sorted(
            [_copy(dict(item)) for item in cadence_preferences],
            key=lambda item: item.get("preferenceId", ""),
        ),
        "otherPreferences": sorted(
            [_copy(dict(item)) for item in other_preferences],
            key=lambda item: item.get("preferenceId", ""),
        ),
        "nonStereotypingConstraints": _copy(NON_STEREOTYPING_CONSTRAINTS),
        "limitations": list(limitations),
        "authority": _copy(PROFILE_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_profile_request(request)


def validate_use_decision_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "decisionId",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "purpose",
            "decisionType",
            "expectedParentDecisionId",
            "expectedParentDecisionRecordDigest",
            "decisionStatement",
            "decisionStatementDigest",
            "revokesGrantDecisionId",
            "revokesGrantDecisionRecordDigest",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "readerProfileUseDecisionRequest",
    )
    if request["schemaVersion"] != USE_REQUEST_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "readerProfileUseDecisionRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "decisionId",
        "projectId",
        "profileId",
        "profileRevisionId",
    ):
        request[field] = _identifier(
            request[field], f"readerProfileUseDecisionRequest.{field}"
        )
    request["profileRecordDigest"] = _digest(
        request["profileRecordDigest"], "readerProfileUseDecisionRequest.profileRecordDigest"
    )
    request["purpose"] = _enum(
        request["purpose"], USE_PURPOSES, "readerProfileUseDecisionRequest.purpose"
    )
    request["decisionType"] = _enum(
        request["decisionType"],
        USE_DECISION_TYPES,
        "readerProfileUseDecisionRequest.decisionType",
    )
    request["expectedParentDecisionId"] = _nullable_identifier(
        request["expectedParentDecisionId"],
        "readerProfileUseDecisionRequest.expectedParentDecisionId",
    )
    request["expectedParentDecisionRecordDigest"] = _nullable_digest(
        request["expectedParentDecisionRecordDigest"],
        "readerProfileUseDecisionRequest.expectedParentDecisionRecordDigest",
    )
    if (request["expectedParentDecisionId"] is None) != (
        request["expectedParentDecisionRecordDigest"] is None
    ):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "use-decision parent ID and digest must both be null or both be present",
            status=400,
        )
    request["decisionStatement"] = _raw_text(
        request["decisionStatement"], "readerProfileUseDecisionRequest.decisionStatement"
    )
    request["decisionStatementDigest"] = _digest(
        request["decisionStatementDigest"],
        "readerProfileUseDecisionRequest.decisionStatementDigest",
    )
    if request["decisionStatementDigest"] != hashlib.sha256(
        request["decisionStatement"].encode("utf-8")
    ).hexdigest():
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "use-decision statement digest drifted",
        )
    request["revokesGrantDecisionId"] = _nullable_identifier(
        request["revokesGrantDecisionId"],
        "readerProfileUseDecisionRequest.revokesGrantDecisionId",
    )
    request["revokesGrantDecisionRecordDigest"] = _nullable_digest(
        request["revokesGrantDecisionRecordDigest"],
        "readerProfileUseDecisionRequest.revokesGrantDecisionRecordDigest",
    )
    has_revocation = request["revokesGrantDecisionId"] is not None
    if has_revocation != (request["revokesGrantDecisionRecordDigest"] is not None):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "revoked grant ID and digest must both be null or both be present",
            status=400,
        )
    if request["decisionType"] == "grant" and has_revocation:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "grant decisions cannot name a revoked grant",
            status=400,
        )
    if request["decisionType"] == "revoke" and not has_revocation:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "revocation must bind the exact grant decision and digest",
            status=400,
        )
    authority = _closed(
        request["authority"], set(USE_AUTHORITY), "readerProfileUseDecisionRequest.authority"
    )
    if authority != USE_AUTHORITY:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_authority_forbidden",
            "use decisions require explicit human action and cannot grant provider, Avatar, audience-truth, canon, or manuscript authority",
            status=403,
        )
    request["authority"] = _copy(USE_AUTHORITY)
    request["actorId"] = _human_actor(
        request["actorId"], "readerProfileUseDecisionRequest.actorId"
    )
    request["createdAt"] = _timestamp(
        request["createdAt"], "readerProfileUseDecisionRequest.createdAt"
    )
    if _digest(
        request["requestDigest"], "readerProfileUseDecisionRequest.requestDigest"
    ) != _sealed_digest(request, "requestDigest"):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "reader-profile use-decision request digest drifted",
        )
    return request


def build_use_decision_request(
    *,
    request_id: str,
    idempotency_key: str,
    decision_id: str,
    project_id: str,
    profile_id: str,
    profile_revision_id: str,
    profile_record_digest: str,
    purpose: str,
    decision_type: str,
    expected_parent_decision_id: str | None,
    expected_parent_decision_record_digest: str | None,
    decision_statement: str,
    revokes_grant_decision_id: str | None,
    revokes_grant_decision_record_digest: str | None,
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": USE_REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "decisionId": decision_id,
        "projectId": project_id,
        "profileId": profile_id,
        "profileRevisionId": profile_revision_id,
        "profileRecordDigest": profile_record_digest,
        "purpose": purpose,
        "decisionType": decision_type,
        "expectedParentDecisionId": expected_parent_decision_id,
        "expectedParentDecisionRecordDigest": expected_parent_decision_record_digest,
        "decisionStatement": decision_statement,
        "decisionStatementDigest": hashlib.sha256(
            decision_statement.encode("utf-8")
        ).hexdigest(),
        "revokesGrantDecisionId": revokes_grant_decision_id,
        "revokesGrantDecisionRecordDigest": revokes_grant_decision_record_digest,
        "authority": _copy(USE_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_use_decision_request(request)


def _validate_calibration_evidence_material(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "evidenceId", "sourceBinding"},
        "calibrationEvidence",
    )
    if item["schemaVersion"] != CALIBRATION_EVIDENCE_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "calibrationEvidence.schemaVersion is unsupported",
            status=400,
        )
    item["evidenceId"] = _identifier(item["evidenceId"], "calibrationEvidence.evidenceId")
    try:
        item["sourceBinding"] = validate_source_binding(item["sourceBinding"])
    except GenreContractError as error:
        raise ReaderProfileGovernanceError(
            "reader_profile_calibration_evidence_invalid",
            str(error),
            status=error.status,
            details=error.details,
        ) from error
    return item


def seal_calibration_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _validate_calibration_evidence_material(value)
    item["evidenceDigest"] = _digest_document(item)
    return item


def validate_calibration_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "evidenceId", "sourceBinding", "evidenceDigest"},
        "calibrationEvidence",
    )
    supplied = _digest(item.pop("evidenceDigest"), "calibrationEvidence.evidenceDigest")
    rebuilt = seal_calibration_evidence(item)
    if supplied != rebuilt["evidenceDigest"]:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "calibration-evidence digest drifted",
        )
    return rebuilt


def validate_expected_outcome(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "statement", "truthStatus", "actorId"},
        "expectedOutcome",
    )
    if item["schemaVersion"] != EXPECTED_OUTCOME_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "expectedOutcome.schemaVersion is unsupported",
            status=400,
        )
    item["statement"] = _text(item["statement"], "expectedOutcome.statement")
    if item["truthStatus"] != "human-authored-calibration-expectation-not-reader-fact":
        raise ReaderProfileGovernanceError(
            "reader_profile_calibration_overclaim_forbidden",
            "calibration expectations are human-authored targets, not reader facts",
            status=400,
        )
    item["actorId"] = _human_actor(item["actorId"], "expectedOutcome.actorId")
    return item


def validate_calibration_provenance(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "participantType",
            "actorId",
            "basis",
            "method",
            "observedAt",
            "responseRecordId",
        },
        "calibrationProvenance",
    )
    if item["schemaVersion"] != CALIBRATION_PROVENANCE_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "calibrationProvenance.schemaVersion is unsupported",
            status=400,
        )
    if item["participantType"] != "human":
        raise ReaderProfileGovernanceError(
            "reader_profile_calibration_human_required",
            "calibration outcomes require an attributed human participant",
            status=403,
        )
    item["actorId"] = _human_actor(item["actorId"], "calibrationProvenance.actorId")
    item["basis"] = _enum(
        item["basis"], CALIBRATION_BASES, "calibrationProvenance.basis"
    )
    item["method"] = _text(item["method"], "calibrationProvenance.method", 500)
    item["observedAt"] = _timestamp(
        item["observedAt"], "calibrationProvenance.observedAt"
    )
    item["responseRecordId"] = _identifier(
        item["responseRecordId"], "calibrationProvenance.responseRecordId"
    )
    return item


def validate_observed_outcome(
    value: Mapping[str, Any],
    provenance: Mapping[str, Any],
) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "statement",
            "statementDigest",
            "relationToExpectation",
            "confidence",
            "uncertaintyReasons",
            "limitations",
            "truthStatus",
        },
        "observedOutcome",
    )
    if item["schemaVersion"] != OBSERVED_OUTCOME_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "observedOutcome.schemaVersion is unsupported",
            status=400,
        )
    item["statement"] = _raw_text(item["statement"], "observedOutcome.statement")
    item["statementDigest"] = _digest(
        item["statementDigest"], "observedOutcome.statementDigest"
    )
    if item["statementDigest"] != hashlib.sha256(
        item["statement"].encode("utf-8")
    ).hexdigest():
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "observed calibration outcome digest drifted",
        )
    item["relationToExpectation"] = _enum(
        item["relationToExpectation"],
        CALIBRATION_RELATIONS,
        "observedOutcome.relationToExpectation",
    )
    item["confidence"] = _confidence(item["confidence"], "observedOutcome.confidence")
    item["uncertaintyReasons"] = _text_list(
        item["uncertaintyReasons"], "observedOutcome.uncertaintyReasons", minimum=1
    )
    item["limitations"] = _text_list(
        item["limitations"], "observedOutcome.limitations", minimum=1
    )
    expected_truth = CALIBRATION_TRUTH_BY_BASIS[provenance["basis"]]
    if item["truthStatus"] != expected_truth:
        raise ReaderProfileGovernanceError(
            "reader_profile_calibration_overclaim_forbidden",
            "calibration outcome truth status must remain attributed and non-representative",
            status=400,
            details={"requiredTruthStatus": expected_truth},
        )
    return item


def validate_calibration_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "caseId",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "expectedPreviousCaseId",
            "expectedPreviousCaseRecordDigest",
            "supersedesCaseId",
            "supersedesCaseRecordDigest",
            "caseKind",
            "preferenceIds",
            "prompt",
            "evidence",
            "expectedOutcome",
            "observedOutcome",
            "provenance",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "readerProfileCalibrationRequest",
    )
    if request["schemaVersion"] != CALIBRATION_REQUEST_SCHEMA_VERSION:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "readerProfileCalibrationRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "caseId",
        "projectId",
        "profileId",
        "profileRevisionId",
    ):
        request[field] = _identifier(
            request[field], f"readerProfileCalibrationRequest.{field}"
        )
    request["profileRecordDigest"] = _digest(
        request["profileRecordDigest"], "readerProfileCalibrationRequest.profileRecordDigest"
    )
    for field in ("expectedPreviousCaseId", "supersedesCaseId"):
        request[field] = _nullable_identifier(
            request[field], f"readerProfileCalibrationRequest.{field}"
        )
    for field in (
        "expectedPreviousCaseRecordDigest",
        "supersedesCaseRecordDigest",
    ):
        request[field] = _nullable_digest(
            request[field], f"readerProfileCalibrationRequest.{field}"
        )
    if (request["expectedPreviousCaseId"] is None) != (
        request["expectedPreviousCaseRecordDigest"] is None
    ):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "previous calibration case ID and digest must both be null or both be present",
            status=400,
        )
    if (request["supersedesCaseId"] is None) != (
        request["supersedesCaseRecordDigest"] is None
    ):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "superseded calibration case ID and digest must both be null or both be present",
            status=400,
        )
    if request["supersedesCaseId"] == request["caseId"]:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "a calibration case cannot supersede itself",
            status=400,
        )
    request["caseKind"] = _enum(
        request["caseKind"], CALIBRATION_CASE_KINDS, "readerProfileCalibrationRequest.caseKind"
    )
    request["preferenceIds"] = _sorted_identifiers(
        request["preferenceIds"],
        "readerProfileCalibrationRequest.preferenceIds",
        minimum=1,
    )
    request["prompt"] = _text(request["prompt"], "readerProfileCalibrationRequest.prompt")
    evidence_values = _bounded_list(
        request["evidence"],
        "readerProfileCalibrationRequest.evidence",
        minimum=1,
        maximum=MAX_CALIBRATION_EVIDENCE,
    )
    request["evidence"] = [validate_calibration_evidence(item) for item in evidence_values]
    evidence_ids = [item["evidenceId"] for item in request["evidence"]]
    if evidence_ids != sorted(evidence_ids) or len(evidence_ids) != len(set(evidence_ids)):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_input_invalid",
            "calibration evidence must be sorted by unique evidenceId",
            status=400,
        )
    request["expectedOutcome"] = validate_expected_outcome(request["expectedOutcome"])
    request["provenance"] = validate_calibration_provenance(request["provenance"])
    request["observedOutcome"] = validate_observed_outcome(
        request["observedOutcome"], request["provenance"]
    )
    authority = _closed(
        request["authority"],
        set(CALIBRATION_AUTHORITY),
        "readerProfileCalibrationRequest.authority",
    )
    if authority != CALIBRATION_AUTHORITY:
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_authority_forbidden",
            "calibration cases cannot claim representative audience, internal-state, protected-trait, provider, Avatar, canon, or manuscript authority",
            status=403,
        )
    request["authority"] = _copy(CALIBRATION_AUTHORITY)
    request["actorId"] = _human_actor(
        request["actorId"], "readerProfileCalibrationRequest.actorId"
    )
    request["createdAt"] = _timestamp(
        request["createdAt"], "readerProfileCalibrationRequest.createdAt"
    )
    if _digest(
        request["requestDigest"], "readerProfileCalibrationRequest.requestDigest"
    ) != _sealed_digest(request, "requestDigest"):
        raise ReaderProfileGovernanceError(
            "reader_profile_governance_digest_drift",
            "reader-profile calibration request digest drifted",
        )
    return request


def build_calibration_request(
    *,
    request_id: str,
    idempotency_key: str,
    case_id: str,
    project_id: str,
    profile_id: str,
    profile_revision_id: str,
    profile_record_digest: str,
    expected_previous_case_id: str | None,
    expected_previous_case_record_digest: str | None,
    supersedes_case_id: str | None,
    supersedes_case_record_digest: str | None,
    case_kind: str,
    preference_ids: Sequence[str],
    prompt: str,
    evidence: Sequence[Mapping[str, Any]],
    expected_outcome: Mapping[str, Any],
    observed_outcome: Mapping[str, Any],
    provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": CALIBRATION_REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "caseId": case_id,
        "projectId": project_id,
        "profileId": profile_id,
        "profileRevisionId": profile_revision_id,
        "profileRecordDigest": profile_record_digest,
        "expectedPreviousCaseId": expected_previous_case_id,
        "expectedPreviousCaseRecordDigest": expected_previous_case_record_digest,
        "supersedesCaseId": supersedes_case_id,
        "supersedesCaseRecordDigest": supersedes_case_record_digest,
        "caseKind": case_kind,
        "preferenceIds": sorted(preference_ids),
        "prompt": prompt,
        "evidence": sorted(
            [_copy(dict(item)) for item in evidence],
            key=lambda item: item.get("evidenceId", ""),
        ),
        "expectedOutcome": _copy(dict(expected_outcome)),
        "observedOutcome": _copy(dict(observed_outcome)),
        "provenance": _copy(dict(provenance)),
        "authority": _copy(CALIBRATION_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_calibration_request(request)


def _profile_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "profileId": record["profileId"],
        "revisionId": record["revisionId"],
        "projectId": record["projectId"],
        "baseAudienceProfileId": record["baseAudienceProfileId"],
        "baseAudienceProfileRevisionId": record["baseAudienceProfileRevisionId"],
        "baseAudienceProfileRecordDigest": record["baseAudienceProfileRecordDigest"],
        "blindEvaluationProfileBinding": _copy(record["blindEvaluationProfileBinding"]),
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "name": record["name"],
        "description": record["description"],
        "genrePreferences": _copy(record["genrePreferences"]),
        "cadencePreferences": _copy(record["cadencePreferences"]),
        "otherPreferences": _copy(record["otherPreferences"]),
        "nonStereotypingConstraints": _copy(record["nonStereotypingConstraints"]),
        "limitations": _copy(record["limitations"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


def _use_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "decisionId": record["decisionId"],
        "projectId": record["projectId"],
        "profileId": record["profileId"],
        "profileRevisionId": record["profileRevisionId"],
        "profileRecordDigest": record["profileRecordDigest"],
        "purpose": record["purpose"],
        "decisionType": record["decisionType"],
        "expectedParentDecisionId": record["parentDecisionId"],
        "expectedParentDecisionRecordDigest": record["parentDecisionRecordDigest"],
        "decisionStatement": record["decisionStatement"],
        "decisionStatementDigest": record["decisionStatementDigest"],
        "revokesGrantDecisionId": record["revokesGrantDecisionId"],
        "revokesGrantDecisionRecordDigest": record["revokesGrantDecisionRecordDigest"],
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


def _calibration_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "caseId": record["caseId"],
        "projectId": record["projectId"],
        "profileId": record["profileId"],
        "profileRevisionId": record["profileRevisionId"],
        "profileRecordDigest": record["profileRecordDigest"],
        "expectedPreviousCaseId": record["previousCaseId"],
        "expectedPreviousCaseRecordDigest": record["previousCaseRecordDigest"],
        "supersedesCaseId": record["supersedesCaseId"],
        "supersedesCaseRecordDigest": record["supersedesCaseRecordDigest"],
        "caseKind": record["caseKind"],
        "preferenceIds": _copy(record["preferenceIds"]),
        "prompt": record["prompt"],
        "evidence": _copy(record["evidence"]),
        "expectedOutcome": _copy(record["expectedOutcome"]),
        "observedOutcome": _copy(record["observedOutcome"]),
        "provenance": _copy(record["provenance"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


class ReaderProfileGovernanceStore:
    """Human-governed profile use and append-only calibration evidence.

    A profile revision is a proposal. Only an exact, explicit human grant makes
    that revision usable for one named purpose. Revocations and calibration
    corrections append new records; nothing rewrites prior truth.
    """

    def __init__(self, db: Database):
        self.db = db
        self.reader_effects = ReaderEffectStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS reader_profile_governance_profiles (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              base_audience_profile_id TEXT NOT NULL REFERENCES reader_effect_audience_profiles(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_reader_profile_governance_profiles_project
              ON reader_profile_governance_profiles(project_id,created_at);

            CREATE TABLE IF NOT EXISTS reader_profile_governance_revisions (
              revision_id TEXT PRIMARY KEY,
              profile_id TEXT NOT NULL REFERENCES reader_profile_governance_profiles(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_revision_id TEXT REFERENCES reader_profile_governance_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              base_audience_profile_revision_id TEXT NOT NULL REFERENCES reader_effect_audience_profile_revisions(revision_id),
              base_audience_profile_record_digest TEXT NOT NULL CHECK(length(base_audience_profile_record_digest)=64),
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
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reader_profile_governance_root
              ON reader_profile_governance_revisions(profile_id)
              WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_reader_profile_governance_tail
              ON reader_profile_governance_revisions(profile_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS reader_profile_use_decisions (
              decision_id TEXT PRIMARY KEY,
              profile_id TEXT NOT NULL REFERENCES reader_profile_governance_profiles(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_decision_id TEXT REFERENCES reader_profile_use_decisions(decision_id),
              parent_decision_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              profile_revision_id TEXT NOT NULL REFERENCES reader_profile_governance_revisions(revision_id),
              profile_record_digest TEXT NOT NULL CHECK(length(profile_record_digest)=64),
              purpose TEXT NOT NULL CHECK(purpose IN ('reader-effect-analysis','blind-evaluation','storyboard-review','rewrite-review')),
              decision_type TEXT NOT NULL CHECK(decision_type IN ('grant','revoke')),
              revokes_grant_decision_id TEXT REFERENCES reader_profile_use_decisions(decision_id),
              revokes_grant_decision_record_digest TEXT,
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
              UNIQUE(parent_decision_id),
              UNIQUE(revokes_grant_decision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reader_profile_use_decision_root
              ON reader_profile_use_decisions(profile_id)
              WHERE parent_decision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_reader_profile_use_decision_tail
              ON reader_profile_use_decisions(profile_id,sequence DESC);

            CREATE TABLE IF NOT EXISTS reader_profile_calibration_cases (
              case_id TEXT PRIMARY KEY,
              profile_id TEXT NOT NULL REFERENCES reader_profile_governance_profiles(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              previous_case_id TEXT REFERENCES reader_profile_calibration_cases(case_id),
              previous_case_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              profile_revision_id TEXT NOT NULL REFERENCES reader_profile_governance_revisions(revision_id),
              profile_record_digest TEXT NOT NULL CHECK(length(profile_record_digest)=64),
              supersedes_case_id TEXT REFERENCES reader_profile_calibration_cases(case_id),
              supersedes_case_record_digest TEXT,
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
              UNIQUE(previous_case_id),
              UNIQUE(supersedes_case_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_reader_profile_calibration_root
              ON reader_profile_calibration_cases(profile_id)
              WHERE previous_case_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_reader_profile_calibration_tail
              ON reader_profile_calibration_cases(profile_id,sequence DESC);

            CREATE TRIGGER IF NOT EXISTS reader_profile_governance_profiles_no_update
            BEFORE UPDATE ON reader_profile_governance_profiles
            BEGIN SELECT RAISE(ABORT, 'reader-profile governance identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_governance_profiles_no_delete
            BEFORE DELETE ON reader_profile_governance_profiles
            BEGIN SELECT RAISE(ABORT, 'reader-profile governance identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_governance_revisions_no_update
            BEFORE UPDATE ON reader_profile_governance_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-profile governance revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_governance_revisions_no_delete
            BEFORE DELETE ON reader_profile_governance_revisions
            BEGIN SELECT RAISE(ABORT, 'reader-profile governance revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_use_decisions_no_update
            BEFORE UPDATE ON reader_profile_use_decisions
            BEGIN SELECT RAISE(ABORT, 'reader-profile use decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_use_decisions_no_delete
            BEFORE DELETE ON reader_profile_use_decisions
            BEGIN SELECT RAISE(ABORT, 'reader-profile use decisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_calibration_cases_no_update
            BEFORE UPDATE ON reader_profile_calibration_cases
            BEGIN SELECT RAISE(ABORT, 'reader-profile calibration cases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_calibration_cases_no_delete
            BEFORE DELETE ON reader_profile_calibration_cases
            BEGIN SELECT RAISE(ABORT, 'reader-profile calibration cases are durable'); END;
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

    def _profile_bindings(
        self, request: Mapping[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if not self.db.one("SELECT id FROM projects WHERE id=?", (request["projectId"],)):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_project_missing",
                "reader-profile governance project does not exist",
                status=404,
            )
        try:
            base = self.reader_effects.get_audience_profile(
                request["projectId"],
                request["baseAudienceProfileId"],
                request["baseAudienceProfileRevisionId"],
            )
        except ReaderEffectError as error:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_base_profile_invalid",
                str(error),
                status=error.status,
                details=error.details,
            ) from error
        if base["recordDigest"] != request["baseAudienceProfileRecordDigest"]:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_digest_drift",
                "base reader-effect audience-profile digest drifted",
            )

        binding = request["blindEvaluationProfileBinding"]
        if binding is None:
            return base, None
        table_names = {
            row["name"]
            for row in self.db.all(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('reader_profiles','reader_profile_revisions')"
            )
        }
        if table_names != {"reader_profiles", "reader_profile_revisions"}:
            raise ReaderProfileGovernanceError(
                "reader_profile_blind_binding_unavailable",
                "blind-evaluation profile tables are not available for exact binding",
            )
        row = self.db.one(
            """SELECT revision.*, profile.created_by
               FROM reader_profile_revisions revision
               JOIN reader_profiles profile ON profile.id=revision.profile_id
               WHERE revision.id=? AND revision.profile_id=? AND revision.project_id=?
                 AND profile.project_id=?""",
            (
                binding["revisionId"],
                binding["profileId"],
                request["projectId"],
                request["projectId"],
            ),
        )
        if not row:
            raise ReaderProfileGovernanceError(
                "reader_profile_blind_binding_invalid",
                "blind-evaluation profile revision does not belong to the project",
            )
        payload = json_load(row["payload_json"], None)
        try:
            checked_payload = validate_reader_profile(payload)
        except BlindEvaluationError as error:
            raise ReaderProfileGovernanceError(
                "reader_profile_blind_binding_invalid", str(error), status=error.status
            ) from error
        calculated = _digest_document(checked_payload)
        if (
            calculated != row["payload_digest"]
            or calculated != binding["payloadDigest"]
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_digest_drift",
                "blind-evaluation reader-profile payload digest drifted",
            )
        _human_actor(row["actor_id"], "blindEvaluationProfileBinding.actorId")
        _human_actor(row["created_by"], "blindEvaluationProfileBinding.createdBy")
        return base, checked_payload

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
            "baseAudienceProfileId": request["baseAudienceProfileId"],
            "baseAudienceProfileRevisionId": request["baseAudienceProfileRevisionId"],
            "baseAudienceProfileRecordDigest": request["baseAudienceProfileRecordDigest"],
            "blindEvaluationProfileBinding": _copy(request["blindEvaluationProfileBinding"]),
            "name": request["name"],
            "description": request["description"],
            "genrePreferences": _copy(request["genrePreferences"]),
            "cadencePreferences": _copy(request["cadencePreferences"]),
            "otherPreferences": _copy(request["otherPreferences"]),
            "nonStereotypingConstraints": _copy(NON_STEREOTYPING_CONSTRAINTS),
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

    def _validate_profile_event(
        self, row: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        expected = {
            "projectId": record["projectId"],
            "profileRevisionId": record["revisionId"],
            "sequence": record["sequence"],
            "parentRevisionId": record["parentRevisionId"],
            "recordDigest": record["recordDigest"],
            "baseAudienceProfileRevisionId": record["baseAudienceProfileRevisionId"],
            "blindEvaluationBindingPresent": record["blindEvaluationProfileBinding"] is not None,
            "projectUseApproved": False,
            "representativeAudienceClaimPerformed": False,
            "protectedTraitInferencePerformed": False,
            "providerParticipation": False,
            "avatarParticipation": "not-established",
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            not event
            or event["event_type"] != "reader-profile-governance.revision-appended"
            or event["aggregate_type"] != "reader-profile-governance"
            or event["aggregate_id"] != record["profileId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["profileId"]
            or json_load(event["payload_json"], None) != expected
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "reader-profile governance event binding drifted",
            )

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
            "baseAudienceProfileId",
            "baseAudienceProfileRevisionId",
            "baseAudienceProfileRecordDigest",
            "blindEvaluationProfileBinding",
            "name",
            "description",
            "genrePreferences",
            "cadencePreferences",
            "otherPreferences",
            "nonStereotypingConstraints",
            "limitations",
            "decisionState",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored reader-profile revision escaped its closed contract",
            )
        try:
            request = validate_profile_request(_profile_request_from_record(record))
            expected = self._profile_record(request, int(record["sequence"]))
            calculated = _sealed_digest(record, "recordDigest")
        except (ReaderProfileGovernanceError, KeyError, TypeError, ValueError) as error:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored reader-profile revision contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["revision_id"] != record["revisionId"]
            or row["profile_id"] != record["profileId"]
            or row["sequence"] != record["sequence"]
            or row["parent_revision_id"] != record["parentRevisionId"]
            or row["parent_record_digest"] != record["parentRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["base_audience_profile_revision_id"]
            != record["baseAudienceProfileRevisionId"]
            or row["base_audience_profile_record_digest"]
            != record["baseAudienceProfileRecordDigest"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["decisionState"] != "proposed"
            or record["authority"] != PROFILE_AUTHORITY
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored reader-profile revision failed closed replay",
            )
        self._profile_bindings(request)
        self._validate_profile_event(row, record)
        return record

    def append_profile(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_profile_request(value)
        self._profile_bindings(request)
        existing = self.db.one(
            "SELECT * FROM reader_profile_governance_revisions WHERE profile_id=? AND idempotency_key=?",
            (request["profileId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_idempotency_conflict",
                    "profile idempotency key binds different material",
                )
            return {
                "profile": _copy(self._stored_profile(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM reader_profile_governance_revisions WHERE profile_id=? AND idempotency_key=?",
                (request["profileId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_idempotency_conflict",
                        "profile idempotency key binds different material",
                    )
                return {
                    "profile": _copy(self._stored_profile(idempotent)),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }
            identity = self._one(
                connection,
                "SELECT * FROM reader_profile_governance_profiles WHERE id=?",
                (request["profileId"],),
            )
            tail = self._one(
                connection,
                "SELECT * FROM reader_profile_governance_revisions WHERE profile_id=? ORDER BY sequence DESC LIMIT 1",
                (request["profileId"],),
            )
            if identity:
                if (
                    identity["project_id"] != request["projectId"]
                    or identity["base_audience_profile_id"]
                    != request["baseAudienceProfileId"]
                ):
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_cross_project_reference",
                        "profile identity is permanently bound to another project or base audience profile",
                    )
                if not tail:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "reader-profile identity has no immutable root revision",
                    )
                if (
                    request["expectedParentRevisionId"] != tail["revision_id"]
                    or request["expectedParentRecordDigest"] != tail["record_digest"]
                ):
                    raise StaleReaderProfileGovernanceError()
                sequence = int(tail["sequence"]) + 1
            else:
                if tail:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "reader-profile revision exists without its immutable identity",
                    )
                if (
                    request["expectedParentRevisionId"] is not None
                    or request["expectedParentRecordDigest"] is not None
                ):
                    raise StaleReaderProfileGovernanceError()
                sequence = 1
                connection.execute(
                    "INSERT INTO reader_profile_governance_profiles(id,project_id,base_audience_profile_id,created_at) VALUES(?,?,?,?)",
                    (
                        request["profileId"],
                        request["projectId"],
                        request["baseAudienceProfileId"],
                        request["createdAt"],
                    ),
                )
            if self._one(
                connection,
                "SELECT revision_id FROM reader_profile_governance_revisions WHERE revision_id=?",
                (request["revisionId"],),
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_duplicate_id",
                    "reader-profile governance revision ID is already immutable",
                )
            record = self._profile_record(request, sequence)
            payload = {
                "projectId": record["projectId"],
                "profileRevisionId": record["revisionId"],
                "sequence": record["sequence"],
                "parentRevisionId": record["parentRevisionId"],
                "recordDigest": record["recordDigest"],
                "baseAudienceProfileRevisionId": record["baseAudienceProfileRevisionId"],
                "blindEvaluationBindingPresent": record["blindEvaluationProfileBinding"]
                is not None,
                "projectUseApproved": False,
                "representativeAudienceClaimPerformed": False,
                "protectedTraitInferencePerformed": False,
                "providerParticipation": False,
                "avatarParticipation": "not-established",
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "reader-profile-governance.revision-appended",
                "reader-profile-governance",
                request["profileId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["profileId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO reader_profile_governance_revisions(
                   revision_id,profile_id,sequence,parent_revision_id,parent_record_digest,
                   project_id,base_audience_profile_revision_id,base_audience_profile_record_digest,
                   request_id,idempotency_key,request_digest,record_json,record_digest,
                   event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["revisionId"],
                    request["profileId"],
                    sequence,
                    request["expectedParentRevisionId"],
                    request["expectedParentRecordDigest"],
                    request["projectId"],
                    request["baseAudienceProfileRevisionId"],
                    request["baseAudienceProfileRecordDigest"],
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

    def get_profile(
        self,
        project_id: str,
        profile_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM reader_profile_governance_revisions WHERE project_id=? AND profile_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, profile_id),
            )
        else:
            _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM reader_profile_governance_revisions WHERE project_id=? AND profile_id=? AND revision_id=?",
                (project_id, profile_id, revision_id),
            )
        if not row:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_profile_missing",
                "reader-profile governance revision does not belong to the project",
                status=404,
            )
        return _copy(self._stored_profile(row))

    def profile_history(self, project_id: str, profile_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        rows = self.db.all(
            "SELECT * FROM reader_profile_governance_revisions WHERE project_id=? AND profile_id=? ORDER BY sequence",
            (project_id, profile_id),
        )
        if not rows:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_profile_missing",
                "reader-profile governance profile does not belong to the project",
                status=404,
            )
        return {
            "projectId": project_id,
            "profileId": profile_id,
            "items": [_copy(self._stored_profile(row)) for row in rows],
            "count": len(rows),
        }

    def list_profiles(self, project_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_project_missing",
                "reader-profile governance project does not exist",
                status=404,
            )
        rows = self.db.all(
            """SELECT revision.*
               FROM reader_profile_governance_revisions revision
               WHERE revision.project_id=?
                 AND revision.sequence=(
                   SELECT MAX(candidate.sequence)
                   FROM reader_profile_governance_revisions candidate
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

    @staticmethod
    def _use_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
        record = {
            "schemaVersion": USE_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "decisionId": request["decisionId"],
            "sequence": sequence,
            "parentDecisionId": request["expectedParentDecisionId"],
            "parentDecisionRecordDigest": request[
                "expectedParentDecisionRecordDigest"
            ],
            "projectId": request["projectId"],
            "profileId": request["profileId"],
            "profileRevisionId": request["profileRevisionId"],
            "profileRecordDigest": request["profileRecordDigest"],
            "purpose": request["purpose"],
            "decisionType": request["decisionType"],
            "decisionState": (
                "approved-for-exact-purpose"
                if request["decisionType"] == "grant"
                else "revoked-for-exact-purpose"
            ),
            "decisionStatement": request["decisionStatement"],
            "decisionStatementDigest": request["decisionStatementDigest"],
            "revokesGrantDecisionId": request["revokesGrantDecisionId"],
            "revokesGrantDecisionRecordDigest": request[
                "revokesGrantDecisionRecordDigest"
            ],
            "truthBoundary": "explicit-human-project-use-decision-not-audience-truth",
            "authority": _copy(USE_AUTHORITY),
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

    def _validate_use_event(
        self, row: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        expected = {
            "projectId": record["projectId"],
            "profileRevisionId": record["profileRevisionId"],
            "decisionId": record["decisionId"],
            "sequence": record["sequence"],
            "parentDecisionId": record["parentDecisionId"],
            "purpose": record["purpose"],
            "decisionType": record["decisionType"],
            "recordDigest": record["recordDigest"],
            "explicitHumanAction": True,
            "representativeAudienceClaimPerformed": False,
            "providerDecision": False,
            "avatarDecision": False,
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            not event
            or event["event_type"]
            != "reader-profile-governance.use-decision-appended"
            or event["aggregate_type"] != "reader-profile-governance"
            or event["aggregate_id"] != record["profileId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["profileId"]
            or json_load(event["payload_json"], None) != expected
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "reader-profile use-decision event binding drifted",
            )

    def _stored_use_decision(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion",
            "storeVersion",
            "decisionId",
            "sequence",
            "parentDecisionId",
            "parentDecisionRecordDigest",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "purpose",
            "decisionType",
            "decisionState",
            "decisionStatement",
            "decisionStatementDigest",
            "revokesGrantDecisionId",
            "revokesGrantDecisionRecordDigest",
            "truthBoundary",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored use decision escaped its closed contract",
            )
        try:
            request = validate_use_decision_request(_use_request_from_record(record))
            expected = self._use_record(request, int(record["sequence"]))
            calculated = _sealed_digest(record, "recordDigest")
        except (ReaderProfileGovernanceError, KeyError, TypeError, ValueError) as error:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored use decision contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["decision_id"] != record["decisionId"]
            or row["profile_id"] != record["profileId"]
            or row["sequence"] != record["sequence"]
            or row["parent_decision_id"] != record["parentDecisionId"]
            or row["parent_decision_record_digest"]
            != record["parentDecisionRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["profile_revision_id"] != record["profileRevisionId"]
            or row["profile_record_digest"] != record["profileRecordDigest"]
            or row["purpose"] != record["purpose"]
            or row["decision_type"] != record["decisionType"]
            or row["revokes_grant_decision_id"] != record["revokesGrantDecisionId"]
            or row["revokes_grant_decision_record_digest"]
            != record["revokesGrantDecisionRecordDigest"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["authority"] != USE_AUTHORITY
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored use decision failed closed replay",
            )
        profile = self.get_profile(
            record["projectId"], record["profileId"], record["profileRevisionId"]
        )
        if profile["recordDigest"] != record["profileRecordDigest"]:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "use decision profile binding drifted",
            )
        self._validate_use_event(row, record)
        return record

    @staticmethod
    def _derive_active_grants(
        decisions: Sequence[Mapping[str, Any]],
    ) -> dict[tuple[str, str], Mapping[str, Any]]:
        by_id: dict[str, Mapping[str, Any]] = {}
        active: dict[tuple[str, str], Mapping[str, Any]] = {}
        revoked: set[str] = set()
        for decision in decisions:
            decision_id = decision["decisionId"]
            if decision["decisionType"] == "grant":
                key = (decision["profileRevisionId"], decision["purpose"])
                if key in active:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "multiple active grants exist for one exact profile revision and purpose",
                    )
                active[key] = decision
            else:
                grant_id = decision["revokesGrantDecisionId"]
                grant = by_id.get(grant_id)
                if (
                    grant is None
                    or grant["decisionType"] != "grant"
                    or grant_id in revoked
                    or grant["recordDigest"]
                    != decision["revokesGrantDecisionRecordDigest"]
                    or grant["profileRevisionId"] != decision["profileRevisionId"]
                    or grant["profileRecordDigest"] != decision["profileRecordDigest"]
                    or grant["purpose"] != decision["purpose"]
                ):
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "revocation does not bind one active exact grant",
                    )
                key = (grant["profileRevisionId"], grant["purpose"])
                if active.get(key, {}).get("decisionId") != grant_id:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "revocation does not target the derived active grant",
                    )
                active.pop(key)
                revoked.add(grant_id)
            by_id[decision_id] = decision
        return active

    def _verified_use_decisions(
        self, project_id: str, profile_id: str
    ) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM reader_profile_use_decisions WHERE project_id=? AND profile_id=? ORDER BY sequence",
            (project_id, profile_id),
        )
        decisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_use_decision(row)
            if (
                record["sequence"] != sequence
                or record["parentDecisionId"] != parent_id
                or record["parentDecisionRecordDigest"] != parent_digest
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_store_tampered",
                    "use-decision parent chain does not replay",
                )
            decisions.append(record)
            parent_id = record["decisionId"]
            parent_digest = record["recordDigest"]
        self._derive_active_grants(decisions)
        return decisions

    def append_use_decision(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_use_decision_request(value)
        profile = self.get_profile(
            request["projectId"], request["profileId"], request["profileRevisionId"]
        )
        if profile["recordDigest"] != request["profileRecordDigest"]:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_digest_drift",
                "use-decision profile digest drifted",
            )
        if (
            request["purpose"] == "blind-evaluation"
            and profile["blindEvaluationProfileBinding"] is None
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_blind_binding_required",
                "blind-evaluation use requires an exact blind-evaluation profile revision binding",
            )
        existing = self.db.one(
            "SELECT * FROM reader_profile_use_decisions WHERE profile_id=? AND idempotency_key=?",
            (request["profileId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_idempotency_conflict",
                    "use-decision idempotency key binds different material",
                )
            return {
                "decision": _copy(self._stored_use_decision(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        decisions = self._verified_use_decisions(request["projectId"], request["profileId"])
        active = self._derive_active_grants(decisions)
        active_key = (request["profileRevisionId"], request["purpose"])
        if request["decisionType"] == "grant":
            if active_key in active:
                raise ReaderProfileGovernanceError(
                    "reader_profile_use_already_approved",
                    "exact profile revision is already approved for this purpose",
                )
        else:
            grant = active.get(active_key)
            if (
                grant is None
                or grant["decisionId"] != request["revokesGrantDecisionId"]
                or grant["recordDigest"]
                != request["revokesGrantDecisionRecordDigest"]
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_use_revocation_invalid",
                    "revocation must bind the currently active exact grant",
                )
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM reader_profile_use_decisions WHERE profile_id=? AND idempotency_key=?",
                (request["profileId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_idempotency_conflict",
                        "use-decision idempotency key binds different material",
                    )
                return {
                    "decision": _copy(self._stored_use_decision(idempotent)),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }
            tail = self._one(
                connection,
                "SELECT * FROM reader_profile_use_decisions WHERE profile_id=? ORDER BY sequence DESC LIMIT 1",
                (request["profileId"],),
            )
            if tail:
                if (
                    request["expectedParentDecisionId"] != tail["decision_id"]
                    or request["expectedParentDecisionRecordDigest"]
                    != tail["record_digest"]
                ):
                    raise StaleReaderProfileUseDecisionError()
                sequence = int(tail["sequence"]) + 1
            else:
                if (
                    request["expectedParentDecisionId"] is not None
                    or request["expectedParentDecisionRecordDigest"] is not None
                ):
                    raise StaleReaderProfileUseDecisionError()
                sequence = 1
            if self._one(
                connection,
                "SELECT decision_id FROM reader_profile_use_decisions WHERE decision_id=?",
                (request["decisionId"],),
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_duplicate_id",
                    "use-decision ID is already immutable",
                )
            record = self._use_record(request, sequence)
            payload = {
                "projectId": record["projectId"],
                "profileRevisionId": record["profileRevisionId"],
                "decisionId": record["decisionId"],
                "sequence": record["sequence"],
                "parentDecisionId": record["parentDecisionId"],
                "purpose": record["purpose"],
                "decisionType": record["decisionType"],
                "recordDigest": record["recordDigest"],
                "explicitHumanAction": True,
                "representativeAudienceClaimPerformed": False,
                "providerDecision": False,
                "avatarDecision": False,
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "reader-profile-governance.use-decision-appended",
                "reader-profile-governance",
                request["profileId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["profileId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO reader_profile_use_decisions(
                   decision_id,profile_id,sequence,parent_decision_id,parent_decision_record_digest,
                   project_id,profile_revision_id,profile_record_digest,purpose,decision_type,
                   revokes_grant_decision_id,revokes_grant_decision_record_digest,
                   request_id,idempotency_key,request_digest,record_json,record_digest,
                   event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["decisionId"],
                    request["profileId"],
                    sequence,
                    request["expectedParentDecisionId"],
                    request["expectedParentDecisionRecordDigest"],
                    request["projectId"],
                    request["profileRevisionId"],
                    request["profileRecordDigest"],
                    request["purpose"],
                    request["decisionType"],
                    request["revokesGrantDecisionId"],
                    request["revokesGrantDecisionRecordDigest"],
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
        return {
            "decision": _copy(record),
            "eventId": event_id,
            "idempotentReplay": False,
        }

    def list_use_decisions(self, project_id: str, profile_id: str) -> dict[str, Any]:
        self.get_profile(project_id, profile_id)
        decisions = self._verified_use_decisions(project_id, profile_id)
        active = self._derive_active_grants(decisions)
        return {
            "projectId": project_id,
            "profileId": profile_id,
            "items": _copy(decisions),
            "count": len(decisions),
            "activeGrants": [
                {
                    "profileRevisionId": revision_id,
                    "purpose": purpose,
                    "grantDecisionId": grant["decisionId"],
                    "grantDecisionRecordDigest": grant["recordDigest"],
                }
                for (revision_id, purpose), grant in sorted(active.items())
            ],
        }

    def require_project_use(
        self,
        project_id: str,
        profile_id: str,
        profile_revision_id: str,
        purpose: str,
    ) -> dict[str, Any]:
        _enum(purpose, USE_PURPOSES, "purpose")
        profile = self.get_profile(project_id, profile_id, profile_revision_id)
        decisions = self._verified_use_decisions(project_id, profile_id)
        grant = self._derive_active_grants(decisions).get((profile_revision_id, purpose))
        if grant is None:
            raise ReaderProfileGovernanceError(
                "reader_profile_use_not_approved",
                "exact reader-profile revision is not currently approved for this project purpose",
                status=403,
            )
        if purpose == "blind-evaluation" and profile["blindEvaluationProfileBinding"] is None:
            raise ReaderProfileGovernanceError(
                "reader_profile_blind_binding_required",
                "blind-evaluation use requires an exact blind-evaluation profile binding",
            )
        return {
            "schemaVersion": USE_PROOF_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "profileId": profile_id,
            "profileRevisionId": profile_revision_id,
            "profileRecordDigest": profile["recordDigest"],
            "purpose": purpose,
            "approved": True,
            "grantDecisionId": grant["decisionId"],
            "grantDecisionRecordDigest": grant["recordDigest"],
            "humanActorId": grant["actorId"],
            "decisionStatement": grant["decisionStatement"],
            "decisionStatementDigest": grant["decisionStatementDigest"],
            "grantedAt": grant["createdAt"],
            "truthBoundary": "explicit-human-project-use-grant-not-representative-audience-truth",
            "authority": _copy(USE_AUTHORITY),
        }

    def _calibration_bindings(
        self, request: Mapping[str, Any]
    ) -> dict[str, Any]:
        profile = self.get_profile(
            request["projectId"], request["profileId"], request["profileRevisionId"]
        )
        if profile["recordDigest"] != request["profileRecordDigest"]:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_digest_drift",
                "calibration-case profile digest drifted",
            )
        known_preferences = {
            item["preferenceId"]
            for group in (
                profile["genrePreferences"],
                profile["cadencePreferences"],
                profile["otherPreferences"],
            )
            for item in group
        }
        unknown = sorted(set(request["preferenceIds"]) - known_preferences)
        if unknown:
            raise ReaderProfileGovernanceError(
                "reader_profile_calibration_preference_unknown",
                "calibration case references preferences outside the exact profile revision",
                status=400,
                details={"preferenceIds": unknown},
            )
        for evidence in request["evidence"]:
            source = evidence["sourceBinding"]
            if source["projectId"] != request["projectId"]:
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_cross_project_reference",
                    "calibration evidence crosses its reader-profile project",
                )
            version = self.db.one(
                "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
                (source["manuscriptVersionId"], request["projectId"]),
            )
            if not version:
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_cross_project_reference",
                    "calibration evidence manuscript version does not belong to the project",
                )
            calculated = hashlib.sha256(version["content"].encode("utf-8")).hexdigest()
            if (
                calculated != version["content_digest"]
                or calculated != source["manuscriptDigest"]
                or source["endOffset"] > len(version["content"])
                or version["content"][source["startOffset"] : source["endOffset"]]
                != source["quote"]
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_calibration_evidence_invalid",
                    "calibration evidence is not exact source-bound manuscript material",
                )
        return profile

    @staticmethod
    def _calibration_record(
        request: Mapping[str, Any], sequence: int
    ) -> dict[str, Any]:
        record = {
            "schemaVersion": CALIBRATION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "caseId": request["caseId"],
            "sequence": sequence,
            "previousCaseId": request["expectedPreviousCaseId"],
            "previousCaseRecordDigest": request["expectedPreviousCaseRecordDigest"],
            "projectId": request["projectId"],
            "profileId": request["profileId"],
            "profileRevisionId": request["profileRevisionId"],
            "profileRecordDigest": request["profileRecordDigest"],
            "supersedesCaseId": request["supersedesCaseId"],
            "supersedesCaseRecordDigest": request["supersedesCaseRecordDigest"],
            "caseKind": request["caseKind"],
            "preferenceIds": _copy(request["preferenceIds"]),
            "prompt": request["prompt"],
            "evidence": _copy(request["evidence"]),
            "expectedOutcome": _copy(request["expectedOutcome"]),
            "observedOutcome": _copy(request["observedOutcome"]),
            "provenance": _copy(request["provenance"]),
            "recordState": "append-only-calibration-evidence",
            "authority": _copy(CALIBRATION_AUTHORITY),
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

    def _validate_calibration_event(
        self, row: Mapping[str, Any], record: Mapping[str, Any]
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        expected = {
            "projectId": record["projectId"],
            "profileRevisionId": record["profileRevisionId"],
            "caseId": record["caseId"],
            "sequence": record["sequence"],
            "previousCaseId": record["previousCaseId"],
            "supersedesCaseId": record["supersedesCaseId"],
            "caseKind": record["caseKind"],
            "preferenceCount": len(record["preferenceIds"]),
            "evidenceCount": len(record["evidence"]),
            "outcomeTruthStatus": record["observedOutcome"]["truthStatus"],
            "recordDigest": record["recordDigest"],
            "representativeAudienceClaimPerformed": False,
            "protectedTraitInferencePerformed": False,
            "providerParticipation": False,
            "avatarParticipation": "not-established",
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            not event
            or event["event_type"]
            != "reader-profile-governance.calibration-case-appended"
            or event["aggregate_type"] != "reader-profile-governance"
            or event["aggregate_id"] != record["profileId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["profileId"]
            or json_load(event["payload_json"], None) != expected
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "reader-profile calibration event binding drifted",
            )

    def _stored_calibration_case(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion",
            "storeVersion",
            "caseId",
            "sequence",
            "previousCaseId",
            "previousCaseRecordDigest",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "supersedesCaseId",
            "supersedesCaseRecordDigest",
            "caseKind",
            "preferenceIds",
            "prompt",
            "evidence",
            "expectedOutcome",
            "observedOutcome",
            "provenance",
            "recordState",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored calibration case escaped its closed contract",
            )
        try:
            request = validate_calibration_request(
                _calibration_request_from_record(record)
            )
            expected = self._calibration_record(request, int(record["sequence"]))
            calculated = _sealed_digest(record, "recordDigest")
        except (ReaderProfileGovernanceError, KeyError, TypeError, ValueError) as error:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored calibration case contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["case_id"] != record["caseId"]
            or row["profile_id"] != record["profileId"]
            or row["sequence"] != record["sequence"]
            or row["previous_case_id"] != record["previousCaseId"]
            or row["previous_case_record_digest"]
            != record["previousCaseRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["profile_revision_id"] != record["profileRevisionId"]
            or row["profile_record_digest"] != record["profileRecordDigest"]
            or row["supersedes_case_id"] != record["supersedesCaseId"]
            or row["supersedes_case_record_digest"]
            != record["supersedesCaseRecordDigest"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["recordState"] != "append-only-calibration-evidence"
            or record["authority"] != CALIBRATION_AUTHORITY
        ):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "stored calibration case failed closed replay",
            )
        self._calibration_bindings(request)
        self._validate_calibration_event(row, record)
        return record

    def _verified_calibration_cases(
        self, project_id: str, profile_id: str
    ) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM reader_profile_calibration_cases WHERE project_id=? AND profile_id=? ORDER BY sequence",
            (project_id, profile_id),
        )
        cases: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        superseded: set[str] = set()
        previous_id = None
        previous_digest = None
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_calibration_case(row)
            if (
                record["sequence"] != sequence
                or record["previousCaseId"] != previous_id
                or record["previousCaseRecordDigest"] != previous_digest
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_store_tampered",
                    "calibration-case append chain does not replay",
                )
            supersedes_id = record["supersedesCaseId"]
            if supersedes_id is not None:
                superseded_record = by_id.get(supersedes_id)
                if (
                    superseded_record is None
                    or supersedes_id in superseded
                    or superseded_record["recordDigest"]
                    != record["supersedesCaseRecordDigest"]
                ):
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_store_tampered",
                        "calibration correction does not bind one earlier unsuperseded case",
                    )
                superseded.add(supersedes_id)
            cases.append(record)
            by_id[record["caseId"]] = record
            previous_id = record["caseId"]
            previous_digest = record["recordDigest"]
        return cases

    def append_calibration_case(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_calibration_request(value)
        self._calibration_bindings(request)
        existing = self.db.one(
            "SELECT * FROM reader_profile_calibration_cases WHERE profile_id=? AND idempotency_key=?",
            (request["profileId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_idempotency_conflict",
                    "calibration-case idempotency key binds different material",
                )
            return {
                "case": _copy(self._stored_calibration_case(existing)),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        cases = self._verified_calibration_cases(request["projectId"], request["profileId"])
        if request["supersedesCaseId"] is not None:
            by_id = {item["caseId"]: item for item in cases}
            superseded_ids = {
                item["supersedesCaseId"]
                for item in cases
                if item["supersedesCaseId"] is not None
            }
            target = by_id.get(request["supersedesCaseId"])
            if (
                target is None
                or target["recordDigest"] != request["supersedesCaseRecordDigest"]
                or request["supersedesCaseId"] in superseded_ids
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_calibration_supersession_invalid",
                    "calibration correction must bind one earlier unsuperseded exact case",
                )
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM reader_profile_calibration_cases WHERE profile_id=? AND idempotency_key=?",
                (request["profileId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise ReaderProfileGovernanceError(
                        "reader_profile_governance_idempotency_conflict",
                        "calibration-case idempotency key binds different material",
                    )
                return {
                    "case": _copy(self._stored_calibration_case(idempotent)),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }
            tail = self._one(
                connection,
                "SELECT * FROM reader_profile_calibration_cases WHERE profile_id=? ORDER BY sequence DESC LIMIT 1",
                (request["profileId"],),
            )
            if tail:
                if (
                    request["expectedPreviousCaseId"] != tail["case_id"]
                    or request["expectedPreviousCaseRecordDigest"]
                    != tail["record_digest"]
                ):
                    raise StaleCalibrationCaseError()
                sequence = int(tail["sequence"]) + 1
            else:
                if (
                    request["expectedPreviousCaseId"] is not None
                    or request["expectedPreviousCaseRecordDigest"] is not None
                ):
                    raise StaleCalibrationCaseError()
                sequence = 1
            if self._one(
                connection,
                "SELECT case_id FROM reader_profile_calibration_cases WHERE case_id=?",
                (request["caseId"],),
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_duplicate_id",
                    "calibration-case ID is already immutable",
                )
            record = self._calibration_record(request, sequence)
            payload = {
                "projectId": record["projectId"],
                "profileRevisionId": record["profileRevisionId"],
                "caseId": record["caseId"],
                "sequence": record["sequence"],
                "previousCaseId": record["previousCaseId"],
                "supersedesCaseId": record["supersedesCaseId"],
                "caseKind": record["caseKind"],
                "preferenceCount": len(record["preferenceIds"]),
                "evidenceCount": len(record["evidence"]),
                "outcomeTruthStatus": record["observedOutcome"]["truthStatus"],
                "recordDigest": record["recordDigest"],
                "representativeAudienceClaimPerformed": False,
                "protectedTraitInferencePerformed": False,
                "providerParticipation": False,
                "avatarParticipation": "not-established",
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "reader-profile-governance.calibration-case-appended",
                "reader-profile-governance",
                request["profileId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["profileId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO reader_profile_calibration_cases(
                   case_id,profile_id,sequence,previous_case_id,previous_case_record_digest,
                   project_id,profile_revision_id,profile_record_digest,
                   supersedes_case_id,supersedes_case_record_digest,
                   request_id,idempotency_key,request_digest,record_json,record_digest,
                   event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["caseId"],
                    request["profileId"],
                    sequence,
                    request["expectedPreviousCaseId"],
                    request["expectedPreviousCaseRecordDigest"],
                    request["projectId"],
                    request["profileRevisionId"],
                    request["profileRecordDigest"],
                    request["supersedesCaseId"],
                    request["supersedesCaseRecordDigest"],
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
        return {"case": _copy(record), "eventId": event_id, "idempotentReplay": False}

    def list_calibration_cases(
        self, project_id: str, profile_id: str
    ) -> dict[str, Any]:
        self.get_profile(project_id, profile_id)
        cases = self._verified_calibration_cases(project_id, profile_id)
        superseded = {
            item["supersedesCaseId"]
            for item in cases
            if item["supersedesCaseId"] is not None
        }
        return {
            "projectId": project_id,
            "profileId": profile_id,
            "items": _copy(cases),
            "count": len(cases),
            "effectiveCaseIds": [
                item["caseId"] for item in cases if item["caseId"] not in superseded
            ],
        }

    def replay_profile(self, project_id: str, profile_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(profile_id, "profileId")
        identity = self.db.one(
            "SELECT * FROM reader_profile_governance_profiles WHERE id=? AND project_id=?",
            (profile_id, project_id),
        )
        if not identity:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_profile_missing",
                "reader-profile governance profile does not belong to the project",
                status=404,
            )
        rows = self.db.all(
            "SELECT * FROM reader_profile_governance_revisions WHERE project_id=? AND profile_id=? ORDER BY sequence",
            (project_id, profile_id),
        )
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        for sequence, row in enumerate(rows, start=1):
            record = self._stored_profile(row)
            if (
                record["sequence"] != sequence
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise ReaderProfileGovernanceError(
                    "reader_profile_governance_store_tampered",
                    "reader-profile revision chain does not replay",
                )
            revisions.append(
                {
                    "revisionId": record["revisionId"],
                    "sequence": sequence,
                    "parentRevisionId": record["parentRevisionId"],
                    "recordDigest": record["recordDigest"],
                    "baseAudienceProfileRevisionId": record[
                        "baseAudienceProfileRevisionId"
                    ],
                    "blindEvaluationBindingPresent": record[
                        "blindEvaluationProfileBinding"
                    ]
                    is not None,
                }
            )
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        if not revisions:
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_store_tampered",
                "reader-profile governance identity has no revisions",
            )
        decisions = self._verified_use_decisions(project_id, profile_id)
        active = self._derive_active_grants(decisions)
        cases = self._verified_calibration_cases(project_id, profile_id)
        superseded = {
            item["supersedesCaseId"]
            for item in cases
            if item["supersedesCaseId"] is not None
        }
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "profileId": profile_id,
            "baseAudienceProfileId": identity["base_audience_profile_id"],
            "revisionCount": len(revisions),
            "revisions": revisions,
            "headRevisionId": parent_id,
            "headRecordDigest": parent_digest,
            "useDecisionCount": len(decisions),
            "useDecisions": [
                {
                    "decisionId": item["decisionId"],
                    "sequence": item["sequence"],
                    "parentDecisionId": item["parentDecisionId"],
                    "profileRevisionId": item["profileRevisionId"],
                    "purpose": item["purpose"],
                    "decisionType": item["decisionType"],
                    "recordDigest": item["recordDigest"],
                }
                for item in decisions
            ],
            "activeGrants": [
                {
                    "profileRevisionId": revision_id,
                    "purpose": purpose,
                    "grantDecisionId": grant["decisionId"],
                    "grantDecisionRecordDigest": grant["recordDigest"],
                }
                for (revision_id, purpose), grant in sorted(active.items())
            ],
            "calibrationCaseCount": len(cases),
            "calibrationCases": [
                {
                    "caseId": item["caseId"],
                    "sequence": item["sequence"],
                    "previousCaseId": item["previousCaseId"],
                    "profileRevisionId": item["profileRevisionId"],
                    "caseKind": item["caseKind"],
                    "supersedesCaseId": item["supersedesCaseId"],
                    "recordDigest": item["recordDigest"],
                    "effective": item["caseId"] not in superseded,
                }
                for item in cases
            ],
            "healthy": True,
            "readOnly": True,
            "authority": {
                "profiles": _copy(PROFILE_AUTHORITY),
                "useDecisions": _copy(USE_AUTHORITY),
                "calibrationCases": _copy(CALIBRATION_AUTHORITY),
            },
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ReaderProfileGovernanceError(
                "reader_profile_governance_project_missing",
                "reader-profile governance project does not exist",
                status=404,
            )
        profiles = self.db.all(
            "SELECT id FROM reader_profile_governance_profiles WHERE project_id=? ORDER BY id",
            (project_id,),
        )
        reports = [self.replay_profile(project_id, row["id"]) for row in profiles]
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "profileCount": len(reports),
            "profileRevisionCount": sum(item["revisionCount"] for item in reports),
            "useDecisionCount": sum(item["useDecisionCount"] for item in reports),
            "activeGrantCount": sum(len(item["activeGrants"]) for item in reports),
            "calibrationCaseCount": sum(
                item["calibrationCaseCount"] for item in reports
            ),
            "profileIds": [item["profileId"] for item in reports],
            "healthy": all(item["healthy"] for item in reports),
            "readOnly": True,
            "authority": {
                "profiles": _copy(PROFILE_AUTHORITY),
                "useDecisions": _copy(USE_AUTHORITY),
                "calibrationCases": _copy(CALIBRATION_AUTHORITY),
            },
        }
