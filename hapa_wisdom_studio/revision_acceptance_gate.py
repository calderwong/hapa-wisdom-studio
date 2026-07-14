from __future__ import annotations

import copy
import difflib
import hashlib
import json
import math
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from .blind_evaluation import BlindEvaluationStore, REQUIRED_ROLES, SCORE_DIMENSIONS
from .branch_diff import BranchDiffError, BranchDiffStore
from .card_protocol import CardProtocolError, validate_card_protocol_run
from .continuity_engine import ContinuityEngineError, ContinuityEngineStore
from .db import Database, json_dump, json_load, new_id, utc_now
from .paired_card_measurement import (
    PAIRED_CARD_MEASUREMENT_SCHEMA_VERSION,
    PairedCardMeasurementError,
    PairedCardMeasurementExecutor,
    validate_paired_card_measurement,
    verify_paired_card_measurement_history,
)
from .reader_profile_governance import (
    STORE_VERSION as READER_PROFILE_STORE_VERSION,
    USE_AUTHORITY,
    USE_PROOF_SCHEMA_VERSION,
    ReaderProfileGovernanceError,
    ReaderProfileGovernanceStore,
)


STORE_VERSION = "hapa-revision-acceptance-gate-store/2.0.0"
REQUEST_SCHEMA_VERSION = "hapa.net-revision-value-evaluation-request.v2"
EVALUATION_SCHEMA_VERSION = "hapa.net-revision-value-evaluation.v2"
BLIND_BINDING_SCHEMA_VERSION = "hapa.net-revision-value-blind-binding.v1"
ROLE_INPUT_SCHEMA_VERSION = "hapa.net-revision-value-role-input.v1"
VERSION_BINDING_SCHEMA_VERSION = "hapa.net-revision-value-version-binding.v1"
REVISION_PROPOSAL_BINDING_SCHEMA_VERSION = "hapa.net-revision-value-revision-proposal-binding.v1"
READER_USE_BINDING_SCHEMA_VERSION = "hapa.net-revision-value-reader-use-binding.v1"
CONTINUITY_REVIEW_SCHEMA_VERSION = "hapa.net-revision-value-continuity-review.v1"
CONTINUITY_TICKET_SCHEMA_VERSION = "hapa.net-revision-value-continuity-ticket.v1"
CONSTITUTION_SNAPSHOT_SCHEMA_VERSION = "hapa.net-revision-value-constitution-snapshot.v1"
CONSTITUTION_CONSTRAINT_SCHEMA_VERSION = "hapa.net-revision-value-constitution-constraint.v1"
CONSTITUTION_CHECK_SCHEMA_VERSION = "hapa.net-revision-value-constitution-check.v1"
CARD_EVIDENCE_SCHEMA_VERSION = "hapa.net-revision-value-card-evidence.v1"
DECISION_REQUEST_SCHEMA_VERSION = "hapa.net-revision-value-decision-request.v1"
DECISION_SCHEMA_VERSION = "hapa.net-revision-value-decision.v1"
POLICY_MEMORY_SCHEMA_VERSION = "hapa.team-policy-memory-candidate.v1"
REPLAY_SCHEMA_VERSION = "hapa.net-revision-value-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.net-revision-value-recovery.v1"

CHANGE_SCALES = ("micro", "local", "meso", "macro")
CONTINUITY_SEVERITIES = ("critical", "high", "medium", "low")
CONTINUITY_CLASSES = ("contradiction", "uncertainty", "intentional-change")
CONTINUITY_STATUSES = (
    "open",
    "acknowledged",
    "resolved",
    "uncertain",
    "dismissed",
    "deferred",
)
CHECK_STATUSES = ("pass", "fail", "unknown")
RECOMMENDATION_ACTIONS = ("accept", "reject", "defer")
HUMAN_DECISION_ACTIONS = ("accept", "reject", "defer", "override")
OUTCOMES = (
    "accept",
    "accept-with-follow-up",
    "partial-merge",
    "revise-experiment",
    "reject-and-roll-back",
    "escalate-scope",
)
ACCEPT_OUTCOMES = ("accept", "accept-with-follow-up", "partial-merge")
REJECT_OUTCOMES = ("reject-and-roll-back",)
DEFER_OUTCOMES = ("revise-experiment", "escalate-scope")

ROLE_WEIGHTS = {
    "primary": 0.40,
    "companion": 0.20,
    "sentinel": 0.20,
    "holistic": 0.20,
}
NORMAL_CONFIDENCE_THRESHOLD = 0.65
MACRO_CONFIDENCE_THRESHOLD = 0.75
ACCEPT_LOWER_BOUND_THRESHOLD = 0.0
SENTINEL_TOLERANCE = -0.5

EVALUATION_AUTHORITY = {
    "scope": "computed-bounded-blind-candidate-scope-recommendation-only",
    "computedRecommendationIsHumanDecision": False,
    "humanDecisionRequired": True,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "constitutionMutationPerformed": False,
    "continuityMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "policyMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInvocationPerformed": False,
    "avatarParticipationClaimed": False,
}

DECISION_AUTHORITY = {
    "scope": "human-bounded-blind-candidate-scope-acceptance-record-only",
    "movesAcceptedHead": False,
    "appliesProse": False,
    "promotesCanon": False,
    "amendsConstitution": False,
    "resolvesContinuityTickets": False,
    "changesCardExperience": False,
    "changesAcceptancePolicy": False,
    "externalMutationPerformed": False,
}

CONTINUITY_AUTHORITY = {
    "scope": "candidate-scope-continuity-review-only",
    "canonStatus": "review-evidence-not-canon",
    "completeReviewClaimRequiresExplicitActor": True,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "continuityMutationPerformed": False,
    "automaticResolutionAllowed": False,
    "providerInvocationClaimed": False,
    "avatarParticipationClaimed": False,
}

POLICY_MEMORY_AUTHORITY = {
    "scope": "human-override-rationale-candidate-only",
    "candidateIsActivePolicy": False,
    "automaticWeightChangeAllowed": False,
    "automaticThresholdChangeAllowed": False,
    "automaticRoutingChangeAllowed": False,
    "humanPromotionRequired": True,
    "manuscriptMutationPerformed": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
}

TRUTH_BOUNDARY = (
    "A Net Revision Value record deterministically combines exact stored reader evidence, explicit human "
    "attestations, and a genuine paired Primary/Sentinel Card measurement over the immutable baseline and "
    "inert candidate scopes. The Card measurement remains a sealed provider-model hypothesis, not literary "
    "truth, reader-population truth, Avatar participation, whole-version acceptance, acceptance authority, "
    "canon promotion, prose application, or accepted-head mutation. Any recommendation applies only to the "
    "exact bounded blind candidate scope."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_TEXT = 12_000
MAX_ITEMS = 2_000


class RevisionAcceptanceGateError(ValueError):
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
            "details": _copy(self.details),
        }


class StaleAcceptanceDecisionError(RevisionAcceptanceGateError):
    def __init__(self, message: str = "acceptance decision parent is stale"):
        super().__init__("revision_acceptance_decision_stale", message)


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
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be a portable identifier",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    return None if value is None else _identifier(value, label)


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    return None if value is None else _digest(value, label)


def _text(value: Any, label: str, maximum: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be bounded non-empty text",
            status=400,
        )
    result = value.strip()
    if any(ord(character) < 32 and character not in "\t\n\r" for character in result):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} contains unsupported control characters",
            status=400,
        )
    return result


def _timestamp(value: Any, label: str) -> str:
    result = _text(value, label, 100)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be ISO-8601",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return result


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not minimum <= float(value) <= maximum
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be between {minimum} and {maximum}",
            status=400,
        )
    return round(float(value), 6)


def _positive_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be a positive integer",
            status=400,
        )
    return value


def _enum(value: Any, choices: Sequence[str], label: str) -> str:
    if value not in choices:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} is unsupported",
            status=400,
            details={"supported": list(choices)},
        )
    return str(value)


def _human_actor(value: Any, label: str) -> str:
    actor = _identifier(value, label)
    if actor != "human" and not actor.startswith("human:"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_human_authority_required",
            f"{label} requires an explicit human actor",
            status=403,
        )
    return actor


def _evaluator_actor(value: Any, label: str) -> str:
    actor = _identifier(value, label)
    if actor.startswith(("provider:", "avatar:", "role-template:")):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_participation_claim_forbidden",
            "acceptance evaluation cannot fabricate provider or Avatar participation",
            status=403,
        )
    if actor != "human" and not actor.startswith(("human:", "system:")):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_participation_claim_forbidden",
            "evaluation actor must be an explicit human or deterministic system identity",
            status=403,
        )
    return actor


def _ordered_unique_ids(value: Any, label: str, *, maximum: int = MAX_ITEMS) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be a bounded identifier array",
            status=400,
        )
    result = [_identifier(item, f"{label}[]") for item in value]
    if result != sorted(set(result)):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            f"{label} must be unique and ordered",
            status=400,
        )
    return result


def _validate_scores(value: Any, label: str) -> dict[str, float]:
    scores = _closed(value, set(SCORE_DIMENSIONS), label)
    return {
        dimension: _number(scores[dimension], f"{label}.{dimension}", 0, 4)
        for dimension in SCORE_DIMENSIONS
    }


def _seal(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = _copy(dict(value))
    result[field] = _digest_document(result)
    return result


def _validate_sealed(
    value: Mapping[str, Any],
    field: str,
    sealer: Any,
    label: str,
) -> dict[str, Any]:
    item = _copy(dict(value)) if isinstance(value, Mapping) else {}
    supplied = _digest(item.pop(field, None), f"{label}.{field}")
    rebuilt = sealer(item)
    if rebuilt[field] != supplied:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            f"{label} digest drifted",
        )
    return rebuilt


def seal_continuity_ticket(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "ticketId",
            "sourceKind",
            "sourceTicketId",
            "sourceTicketDigest",
            "sourceProjectionDigest",
            "findingClass",
            "severity",
            "currentStatus",
            "summary",
            "truthStatus",
        },
        "continuityTicket",
    )
    if item["schemaVersion"] != CONTINUITY_TICKET_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuityTicket.schemaVersion is unsupported",
            status=400,
        )
    item["ticketId"] = _identifier(item["ticketId"], "continuityTicket.ticketId")
    item["sourceKind"] = _enum(
        item["sourceKind"],
        ("continuity-engine-ticket", "human-candidate-scope-finding"),
        "continuityTicket.sourceKind",
    )
    item["sourceTicketId"] = _nullable_identifier(
        item["sourceTicketId"], "continuityTicket.sourceTicketId"
    )
    item["sourceTicketDigest"] = _nullable_digest(
        item["sourceTicketDigest"], "continuityTicket.sourceTicketDigest"
    )
    item["sourceProjectionDigest"] = _nullable_digest(
        item["sourceProjectionDigest"], "continuityTicket.sourceProjectionDigest"
    )
    item["findingClass"] = _enum(
        item["findingClass"], CONTINUITY_CLASSES, "continuityTicket.findingClass"
    )
    item["severity"] = _enum(
        item["severity"], CONTINUITY_SEVERITIES, "continuityTicket.severity"
    )
    item["currentStatus"] = _enum(
        item["currentStatus"], CONTINUITY_STATUSES, "continuityTicket.currentStatus"
    )
    item["summary"] = _text(item["summary"], "continuityTicket.summary", 2_000)
    expected_truth = (
        "deterministic-continuity-engine-projection-not-canon"
        if item["sourceKind"] == "continuity-engine-ticket"
        else "human-scoped-candidate-continuity-finding-not-canon"
    )
    if item["truthStatus"] != expected_truth:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "continuity ticket truth status does not match its source",
            status=400,
        )
    if item["sourceKind"] == "continuity-engine-ticket":
        if None in (
            item["sourceTicketId"],
            item["sourceTicketDigest"],
            item["sourceProjectionDigest"],
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "engine continuity tickets require exact ticket and projection bindings",
                status=400,
            )
    elif any(
        value is not None
        for value in (
            item["sourceTicketId"],
            item["sourceTicketDigest"],
            item["sourceProjectionDigest"],
        )
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "human candidate-scope findings cannot impersonate engine ticket bindings",
            status=400,
        )
    return _seal(item, "ticketDigest")


def validate_continuity_ticket(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(
        value,
        "ticketDigest",
        seal_continuity_ticket,
        "continuityTicket",
    )


def seal_continuity_review(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "reviewId",
            "projectId",
            "candidateVersionId",
            "candidateVersionDigest",
            "scopeLabel",
            "scopeStartOffset",
            "scopeEndOffset",
            "scopeExcerptDigest",
            "coverageStatus",
            "sourceKind",
            "engineBinding",
            "tickets",
            "rationale",
            "reviewerActorId",
            "reviewedAt",
            "truthStatus",
            "authority",
        },
        "continuityReview",
    )
    if item["schemaVersion"] != CONTINUITY_REVIEW_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuityReview.schemaVersion is unsupported",
            status=400,
        )
    for field in ("reviewId", "projectId", "candidateVersionId"):
        item[field] = _identifier(item[field], f"continuityReview.{field}")
    item["candidateVersionDigest"] = _digest(
        item["candidateVersionDigest"], "continuityReview.candidateVersionDigest"
    )
    item["scopeLabel"] = _text(item["scopeLabel"], "continuityReview.scopeLabel", 1_000)
    for field in ("scopeStartOffset", "scopeEndOffset"):
        if isinstance(item[field], bool) or not isinstance(item[field], int) or item[field] < 0:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                f"continuityReview.{field} must be a nonnegative integer",
                status=400,
            )
    if item["scopeEndOffset"] <= item["scopeStartOffset"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuity review scope must be non-empty",
            status=400,
        )
    item["scopeExcerptDigest"] = _digest(
        item["scopeExcerptDigest"], "continuityReview.scopeExcerptDigest"
    )
    item["coverageStatus"] = _enum(
        item["coverageStatus"],
        ("complete-for-blind-candidate-scope", "partial"),
        "continuityReview.coverageStatus",
    )
    item["sourceKind"] = _enum(
        item["sourceKind"],
        ("continuity-engine-revision", "human-reviewed-candidate-scope"),
        "continuityReview.sourceKind",
    )
    if item["engineBinding"] is None:
        engine = None
    else:
        engine = _closed(
            item["engineBinding"],
            {
                "modelId",
                "revisionId",
                "recordDigest",
                "bindingDigest",
                "manuscriptVersionId",
                "manuscriptDigest",
                "replayDigest",
            },
            "continuityReview.engineBinding",
        )
        for field in ("modelId", "revisionId", "manuscriptVersionId"):
            engine[field] = _identifier(
                engine[field], f"continuityReview.engineBinding.{field}"
            )
        for field in ("recordDigest", "bindingDigest", "manuscriptDigest", "replayDigest"):
            engine[field] = _digest(engine[field], f"continuityReview.engineBinding.{field}")
        if (
            engine["manuscriptVersionId"] != item["candidateVersionId"]
            or engine["manuscriptDigest"] != item["candidateVersionDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_cross_version_reference",
                "continuity engine binding must describe the exact candidate version",
                status=400,
            )
    if item["sourceKind"] == "continuity-engine-revision" and engine is None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "engine continuity review requires an exact engine binding",
            status=400,
        )
    if item["sourceKind"] == "human-reviewed-candidate-scope" and engine is not None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "human continuity review cannot impersonate an engine revision",
            status=400,
        )
    item["engineBinding"] = engine
    if not isinstance(item["tickets"], list) or len(item["tickets"]) > MAX_ITEMS:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuityReview.tickets must be bounded",
            status=400,
        )
    tickets = [validate_continuity_ticket(ticket) for ticket in item["tickets"]]
    ticket_ids = [ticket["ticketId"] for ticket in tickets]
    if ticket_ids != sorted(set(ticket_ids)):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuity review tickets must be unique and ordered",
            status=400,
        )
    expected_ticket_kind = (
        "continuity-engine-ticket"
        if item["sourceKind"] == "continuity-engine-revision"
        else "human-candidate-scope-finding"
    )
    if any(ticket["sourceKind"] != expected_ticket_kind for ticket in tickets):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "continuity review and ticket source kinds must agree",
            status=400,
        )
    item["tickets"] = tickets
    item["rationale"] = _text(item["rationale"], "continuityReview.rationale", 4_000)
    if item["sourceKind"] == "human-reviewed-candidate-scope":
        item["reviewerActorId"] = _human_actor(
            item["reviewerActorId"], "continuityReview.reviewerActorId"
        )
        expected_truth = "human-scoped-candidate-continuity-review-not-canon"
    else:
        item["reviewerActorId"] = _evaluator_actor(
            item["reviewerActorId"], "continuityReview.reviewerActorId"
        )
        if not item["reviewerActorId"].startswith("system:"):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "engine continuity snapshots require a deterministic system actor",
                status=400,
            )
        expected_truth = "deterministic-continuity-engine-replay-not-canon"
    item["reviewedAt"] = _timestamp(item["reviewedAt"], "continuityReview.reviewedAt")
    if item["truthStatus"] != expected_truth:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "continuity review truth status does not match its source",
            status=400,
        )
    if item["authority"] != CONTINUITY_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden",
            "continuity review cannot mutate story or claim automatic resolution",
            status=403,
        )
    return _seal(item, "reviewDigest")


def validate_continuity_review(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(
        value,
        "reviewDigest",
        seal_continuity_review,
        "continuityReview",
    )


def seal_constitution_check(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "checkId",
            "constraintId",
            "constraintDigest",
            "status",
            "rationale",
            "actorId",
            "checkedAt",
            "truthStatus",
        },
        "constitutionCheck",
    )
    if item["schemaVersion"] != CONSTITUTION_CHECK_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitutionCheck.schemaVersion is unsupported",
            status=400,
        )
    for field in ("checkId", "constraintId"):
        item[field] = _identifier(item[field], f"constitutionCheck.{field}")
    item["constraintDigest"] = _digest(
        item["constraintDigest"], "constitutionCheck.constraintDigest"
    )
    item["status"] = _enum(item["status"], CHECK_STATUSES, "constitutionCheck.status")
    item["rationale"] = _text(item["rationale"], "constitutionCheck.rationale", 4_000)
    item["actorId"] = _human_actor(item["actorId"], "constitutionCheck.actorId")
    item["checkedAt"] = _timestamp(item["checkedAt"], "constitutionCheck.checkedAt")
    if item["truthStatus"] != "human-constitution-compliance-attestation-not-canon":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "constitution checks must remain explicit human attestations",
            status=400,
        )
    return _seal(item, "checkDigest")


def validate_constitution_check(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(
        value,
        "checkDigest",
        seal_constitution_check,
        "constitutionCheck",
    )


def _json_pointer_token(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def _constitution_constraints(constitution: Mapping[str, Any]) -> list[dict[str, Any]]:
    values: list[tuple[str, Any]] = []

    def visit(path: str, value: Any) -> None:
        if value is None or value == "" or value == [] or value == {}:
            return
        if isinstance(value, Mapping):
            for key in sorted(value):
                visit(f"{path}/{_json_pointer_token(str(key))}", value[key])
            return
        if isinstance(value, list):
            for index, child in enumerate(value):
                visit(f"{path}/{index}", child)
            return
        values.append((path, value))

    for key in sorted(constitution):
        if key == "finalAuthority":
            continue
        visit(f"/{_json_pointer_token(str(key))}", constitution[key])
    constraints: list[dict[str, Any]] = []
    for path, value in values:
        value_json = json_dump(value)
        value_digest = hashlib.sha256(value_json.encode("utf-8")).hexdigest()
        identity = {"path": path, "valueDigest": value_digest}
        constraint = {
            "schemaVersion": CONSTITUTION_CONSTRAINT_SCHEMA_VERSION,
            "constraintId": f"constitution-constraint-{_digest_document(identity)[:24]}",
            "path": path,
            "valueJson": value_json,
            "valueDigest": value_digest,
            "truthStatus": "exact-project-constitution-value",
            "constraintDigest": "",
        }
        constraint["constraintDigest"] = _sealed_digest(constraint, "constraintDigest")
        constraints.append(constraint)
    return sorted(constraints, key=lambda item: item["constraintId"])


def validate_constitution_constraint(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "constraintId",
            "path",
            "valueJson",
            "valueDigest",
            "truthStatus",
            "constraintDigest",
        },
        "constitutionConstraint",
    )
    if item["schemaVersion"] != CONSTITUTION_CONSTRAINT_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "constitution constraint schema is unsupported",
        )
    item["constraintId"] = _identifier(
        item["constraintId"], "constitutionConstraint.constraintId"
    )
    item["path"] = _text(item["path"], "constitutionConstraint.path", 1_000)
    if not item["path"].startswith("/"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution constraint path must be a JSON pointer",
            status=400,
        )
    item["valueJson"] = _text(
        item["valueJson"], "constitutionConstraint.valueJson", MAX_TEXT
    )
    try:
        parsed = json.loads(item["valueJson"])
    except json.JSONDecodeError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution constraint valueJson is invalid",
            status=400,
        ) from error
    if json_dump(parsed) != item["valueJson"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraint valueJson is not canonical",
        )
    item["valueDigest"] = _digest(
        item["valueDigest"], "constitutionConstraint.valueDigest"
    )
    if hashlib.sha256(item["valueJson"].encode("utf-8")).hexdigest() != item["valueDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraint value digest drifted",
        )
    if item["truthStatus"] != "exact-project-constitution-value":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "constitution constraint truth status drifted",
        )
    expected_id = f"constitution-constraint-{_digest_document({'path': item['path'], 'valueDigest': item['valueDigest']})[:24]}"
    if item["constraintId"] != expected_id:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraint identity drifted",
        )
    item["constraintDigest"] = _digest(
        item["constraintDigest"], "constitutionConstraint.constraintDigest"
    )
    if item["constraintDigest"] != _sealed_digest(item, "constraintDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraint record digest drifted",
        )
    return item


def seal_constitution_snapshot(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "projectId",
            "projectName",
            "projectKind",
            "projectStatus",
            "projectUpdatedAt",
            "canonicalJson",
            "constitutionDigest",
            "projectRecordDigest",
            "constraints",
            "finalAuthority",
            "capturedAt",
            "truthStatus",
        },
        "constitutionSnapshot",
    )
    if item["schemaVersion"] != CONSTITUTION_SNAPSHOT_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitutionSnapshot.schemaVersion is unsupported",
            status=400,
        )
    item["projectId"] = _identifier(item["projectId"], "constitutionSnapshot.projectId")
    item["projectName"] = _text(item["projectName"], "constitutionSnapshot.projectName", 500)
    item["projectKind"] = _text(item["projectKind"], "constitutionSnapshot.projectKind", 200)
    item["projectStatus"] = _text(item["projectStatus"], "constitutionSnapshot.projectStatus", 200)
    item["projectUpdatedAt"] = _timestamp(
        item["projectUpdatedAt"], "constitutionSnapshot.projectUpdatedAt"
    )
    item["canonicalJson"] = _text(
        item["canonicalJson"], "constitutionSnapshot.canonicalJson", 200_000
    )
    try:
        constitution = json.loads(item["canonicalJson"])
    except json.JSONDecodeError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution snapshot JSON is invalid",
            status=400,
        ) from error
    if not isinstance(constitution, Mapping) or json_dump(constitution) != item["canonicalJson"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution snapshot must be canonical object JSON",
        )
    item["constitutionDigest"] = _digest(
        item["constitutionDigest"], "constitutionSnapshot.constitutionDigest"
    )
    if _digest_document(constitution) != item["constitutionDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution snapshot digest drifted",
        )
    item["projectRecordDigest"] = _digest(
        item["projectRecordDigest"], "constitutionSnapshot.projectRecordDigest"
    )
    project_material = {
        "projectId": item["projectId"],
        "projectName": item["projectName"],
        "projectKind": item["projectKind"],
        "projectStatus": item["projectStatus"],
        "projectUpdatedAt": item["projectUpdatedAt"],
        "constitutionDigest": item["constitutionDigest"],
    }
    if _digest_document(project_material) != item["projectRecordDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "project snapshot record digest drifted",
        )
    if not isinstance(item["constraints"], list) or len(item["constraints"]) > MAX_ITEMS:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution constraints must be bounded",
            status=400,
        )
    constraints = [validate_constitution_constraint(value) for value in item["constraints"]]
    if [value["constraintId"] for value in constraints] != sorted(
        {value["constraintId"] for value in constraints}
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraints must be unique and ordered",
        )
    if constraints != _constitution_constraints(constitution):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution constraints do not replay from the full snapshot",
        )
    item["constraints"] = constraints
    authority = constitution.get("finalAuthority")
    if not isinstance(authority, Mapping):
        authority = {"type": None, "id": None}
    final_authority = _closed(
        item["finalAuthority"], {"type", "id"}, "constitutionSnapshot.finalAuthority"
    )
    for field in ("type", "id"):
        if final_authority[field] is not None:
            final_authority[field] = _text(
                final_authority[field], f"constitutionSnapshot.finalAuthority.{field}", 240
            )
    expected_authority = {"type": authority.get("type"), "id": authority.get("id")}
    if final_authority != expected_authority:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "constitution final authority does not match the full snapshot",
        )
    item["finalAuthority"] = final_authority
    item["capturedAt"] = _timestamp(item["capturedAt"], "constitutionSnapshot.capturedAt")
    if item["truthStatus"] != "exact-project-constitution-snapshot-not-compliance-judgment":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "constitution snapshot cannot claim compliance by itself",
            status=400,
        )
    return _seal(item, "snapshotDigest")


def validate_constitution_snapshot(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(
        value,
        "snapshotDigest",
        seal_constitution_snapshot,
        "constitutionSnapshot",
    )


def validate_version_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "versionRole",
            "manuscriptVersionId",
            "projectId",
            "parentVersionId",
            "sourceDocumentId",
            "branchName",
            "contentDigest",
            "wordCount",
            "changeSummary",
            "createdBy",
            "acceptedAtCapture",
            "createdAt",
            "recordDigest",
        },
        "versionBinding",
    )
    if item["schemaVersion"] != VERSION_BINDING_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "versionBinding.schemaVersion is unsupported",
            status=400,
        )
    item["versionRole"] = _enum(item["versionRole"], ("baseline", "candidate"), "versionBinding.versionRole")
    for field in ("manuscriptVersionId", "projectId"):
        item[field] = _identifier(item[field], f"versionBinding.{field}")
    item["parentVersionId"] = _nullable_identifier(
        item["parentVersionId"], "versionBinding.parentVersionId"
    )
    item["sourceDocumentId"] = _nullable_identifier(
        item["sourceDocumentId"], "versionBinding.sourceDocumentId"
    )
    item["branchName"] = _text(item["branchName"], "versionBinding.branchName", 500)
    item["contentDigest"] = _digest(item["contentDigest"], "versionBinding.contentDigest")
    if isinstance(item["wordCount"], bool) or not isinstance(item["wordCount"], int) or item["wordCount"] < 0:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "versionBinding.wordCount must be nonnegative",
            status=400,
        )
    item["changeSummary"] = _text(item["changeSummary"], "versionBinding.changeSummary", 4_000)
    item["createdBy"] = _identifier(item["createdBy"], "versionBinding.createdBy")
    if not isinstance(item["acceptedAtCapture"], bool):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "versionBinding.acceptedAtCapture must be boolean",
            status=400,
        )
    item["createdAt"] = _timestamp(item["createdAt"], "versionBinding.createdAt")
    item["recordDigest"] = _digest(item["recordDigest"], "versionBinding.recordDigest")
    if item["recordDigest"] != _sealed_digest(item, "recordDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "version binding record digest drifted",
        )
    return item


def seal_revision_proposal_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "projectId",
            "branchId",
            "branchRecordDigest",
            "diffId",
            "diffRecordDigest",
            "parentDiffId",
            "parentDiffDigest",
            "acceptedHeadVersionId",
            "acceptedHeadDigest",
            "baselineVersionId",
            "baselineDigest",
            "candidateVersionId",
            "candidateDigest",
            "offsetUnit",
            "changedSpans",
            "changedSpansDigest",
            "scopeDigest",
            "replayDocumentDigest",
        },
        "revisionProposalBinding",
    )
    if item["schemaVersion"] != REVISION_PROPOSAL_BINDING_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revisionProposalBinding.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "projectId",
        "branchId",
        "diffId",
        "acceptedHeadVersionId",
        "baselineVersionId",
        "candidateVersionId",
    ):
        item[field] = _identifier(item[field], f"revisionProposalBinding.{field}")
    item["parentDiffId"] = _nullable_identifier(
        item["parentDiffId"], "revisionProposalBinding.parentDiffId"
    )
    for field in (
        "branchRecordDigest",
        "diffRecordDigest",
        "acceptedHeadDigest",
        "baselineDigest",
        "candidateDigest",
        "changedSpansDigest",
        "scopeDigest",
        "replayDocumentDigest",
    ):
        item[field] = _digest(item[field], f"revisionProposalBinding.{field}")
    item["parentDiffDigest"] = _nullable_digest(
        item["parentDiffDigest"], "revisionProposalBinding.parentDiffDigest"
    )
    if (item["parentDiffId"] is None) != (item["parentDiffDigest"] is None):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revision proposal parent ID and digest must pair",
            status=400,
        )
    if item["parentDiffId"] is not None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_proposal_scope_unsupported",
            "acceptance v1 requires a root branch diff so every candidate change has one sealed containment proof",
            status=400,
        )
    if (
        item["acceptedHeadVersionId"] != item["baselineVersionId"]
        or item["acceptedHeadDigest"] != item["baselineDigest"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_binding_mismatch",
            "revision proposal baseline must be the exact accepted-head binding",
            status=400,
        )
    if item["candidateVersionId"] == item["baselineVersionId"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revision proposal candidate must differ from its accepted baseline",
            status=400,
        )
    if item["offsetUnit"] != "unicode-code-point":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revision proposal offsets must use Unicode code points",
            status=400,
        )
    if not isinstance(item["changedSpans"], list) or not 1 <= len(item["changedSpans"]) <= 512:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revision proposal must contain a bounded non-empty changed-span list",
            status=400,
        )
    spans: list[dict[str, Any]] = []
    for index, raw in enumerate(item["changedSpans"], start=1):
        span = _closed(
            raw,
            {
                "spanId",
                "ordinal",
                "operation",
                "baseStartOffset",
                "baseEndOffset",
                "targetStartOffset",
                "targetEndOffset",
                "beforeDigest",
                "afterDigest",
                "scopeIds",
            },
            "revisionProposalBinding.changedSpans[]",
        )
        span["spanId"] = _identifier(
            span["spanId"], "revisionProposalBinding.changedSpans[].spanId"
        )
        span["ordinal"] = _positive_integer(
            span["ordinal"], "revisionProposalBinding.changedSpans[].ordinal"
        )
        if span["ordinal"] != index:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "revision proposal changed spans must use contiguous canonical ordinals",
                status=400,
            )
        span["operation"] = _enum(
            span["operation"],
            ("insert", "delete", "replace"),
            "revisionProposalBinding.changedSpans[].operation",
        )
        for field in (
            "baseStartOffset",
            "baseEndOffset",
            "targetStartOffset",
            "targetEndOffset",
        ):
            if isinstance(span[field], bool) or not isinstance(span[field], int) or span[field] < 0:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_input_invalid",
                    f"revisionProposalBinding.changedSpans[].{field} must be nonnegative",
                    status=400,
                )
        if (
            span["baseEndOffset"] < span["baseStartOffset"]
            or span["targetEndOffset"] < span["targetStartOffset"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "revision proposal changed-span ranges are inverted",
                status=400,
            )
        for field in ("beforeDigest", "afterDigest"):
            span[field] = _digest(
                span[field], f"revisionProposalBinding.changedSpans[].{field}"
            )
        span["scopeIds"] = _ordered_unique_ids(
            span["scopeIds"], "revisionProposalBinding.changedSpans[].scopeIds", maximum=32
        )
        if not span["scopeIds"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "revision proposal changed spans require at least one declared scope",
                status=400,
            )
        spans.append(span)
    if len({span["spanId"] for span in spans}) != len(spans):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "revision proposal changed-span identities must be unique",
            status=400,
        )
    item["changedSpans"] = spans
    if _digest_document({"items": spans}) != item["changedSpansDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "revision proposal changed-span digest drifted",
        )
    return _seal(item, "bindingDigest")


def validate_revision_proposal_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_sealed(
        value,
        "bindingDigest",
        seal_revision_proposal_binding,
        "revisionProposalBinding",
    )


def validate_role_input(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "role",
            "resultId",
            "resultRecordDigest",
            "evaluatorId",
            "participantType",
            "preferredVersionRole",
            "confidence",
            "baselineScores",
            "candidateScores",
        },
        "roleInput",
    )
    if item["schemaVersion"] != ROLE_INPUT_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "roleInput.schemaVersion is unsupported",
            status=400,
        )
    item["role"] = _enum(item["role"], REQUIRED_ROLES, "roleInput.role")
    for field in ("resultId", "evaluatorId"):
        item[field] = _identifier(item[field], f"roleInput.{field}")
    item["resultRecordDigest"] = _digest(
        item["resultRecordDigest"], "roleInput.resultRecordDigest"
    )
    item["participantType"] = _enum(
        item["participantType"], ("human", "provider-model"), "roleInput.participantType"
    )
    item["preferredVersionRole"] = _enum(
        item["preferredVersionRole"],
        ("baseline", "candidate", "tie"),
        "roleInput.preferredVersionRole",
    )
    item["confidence"] = _number(item["confidence"], "roleInput.confidence", 0, 1)
    item["baselineScores"] = _validate_scores(item["baselineScores"], "roleInput.baselineScores")
    item["candidateScores"] = _validate_scores(item["candidateScores"], "roleInput.candidateScores")
    return item


def validate_blind_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "projectId",
            "sessionId",
            "publicRecordDigest",
            "secretMappingDigest",
            "audienceProfileRevisionId",
            "scopeLabel",
            "baseline",
            "candidate",
            "sealId",
            "sealDigest",
            "sealedAt",
            "sealOutcome",
            "roleInputs",
            "bindingDigest",
        },
        "blindBinding",
    )
    if item["schemaVersion"] != BLIND_BINDING_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "blindBinding.schemaVersion is unsupported",
            status=400,
        )
    for field in ("projectId", "sessionId", "audienceProfileRevisionId", "sealId"):
        item[field] = _identifier(item[field], f"blindBinding.{field}")
    for field in ("publicRecordDigest", "secretMappingDigest", "sealDigest", "bindingDigest"):
        item[field] = _digest(item[field], f"blindBinding.{field}")
    item["scopeLabel"] = _text(item["scopeLabel"], "blindBinding.scopeLabel", 1_000)
    mappings: dict[str, dict[str, Any]] = {}
    for role in ("baseline", "candidate"):
        mapping = _closed(
            item[role],
            {
                "manuscriptVersionId",
                "contentDigest",
                "startOffset",
                "endOffset",
                "excerptDigest",
            },
            f"blindBinding.{role}",
        )
        mapping["manuscriptVersionId"] = _identifier(
            mapping["manuscriptVersionId"], f"blindBinding.{role}.manuscriptVersionId"
        )
        for field in ("contentDigest", "excerptDigest"):
            mapping[field] = _digest(mapping[field], f"blindBinding.{role}.{field}")
        for field in ("startOffset", "endOffset"):
            if isinstance(mapping[field], bool) or not isinstance(mapping[field], int) or mapping[field] < 0:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_input_invalid",
                    f"blindBinding.{role}.{field} must be nonnegative",
                    status=400,
                )
        if mapping["endOffset"] <= mapping["startOffset"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                f"blindBinding.{role} scope must be non-empty",
                status=400,
            )
        mappings[role] = mapping
    if mappings["baseline"]["manuscriptVersionId"] == mappings["candidate"]["manuscriptVersionId"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "blind baseline and candidate must be distinct versions",
            status=400,
        )
    item.update(mappings)
    item["sealedAt"] = _timestamp(item["sealedAt"], "blindBinding.sealedAt")
    item["sealOutcome"] = _enum(
        item["sealOutcome"],
        ("candidate-preferred", "baseline-preferred", "tie", "no-consensus"),
        "blindBinding.sealOutcome",
    )
    if not isinstance(item["roleInputs"], list) or len(item["roleInputs"]) != len(REQUIRED_ROLES):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "blindBinding requires all four role inputs",
            status=400,
        )
    role_inputs = [validate_role_input(result) for result in item["roleInputs"]]
    if [result["role"] for result in role_inputs] != list(REQUIRED_ROLES):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "blind role inputs must use canonical role order",
            status=400,
        )
    item["roleInputs"] = role_inputs
    if item["bindingDigest"] != _sealed_digest(item, "bindingDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "blind evaluation binding digest drifted",
        )
    return item


def _validate_use_proof(value: Mapping[str, Any]) -> dict[str, Any]:
    proof = _closed(
        value,
        {
            "schemaVersion",
            "storeVersion",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "purpose",
            "approved",
            "grantDecisionId",
            "grantDecisionRecordDigest",
            "humanActorId",
            "decisionStatement",
            "decisionStatementDigest",
            "grantedAt",
            "truthBoundary",
            "authority",
        },
        "readerUseBinding.useProof",
    )
    if (
        proof["schemaVersion"] != USE_PROOF_SCHEMA_VERSION
        or proof["storeVersion"] != READER_PROFILE_STORE_VERSION
        or proof["purpose"] != "blind-evaluation"
        or proof["approved"] is not True
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_reader_use_invalid",
            "acceptance requires an approved blind-evaluation reader-profile use proof",
            status=403,
        )
    for field in (
        "projectId",
        "profileId",
        "profileRevisionId",
        "grantDecisionId",
        "humanActorId",
    ):
        proof[field] = _identifier(proof[field], f"readerUseBinding.useProof.{field}")
    if proof["humanActorId"] != "human" and not proof["humanActorId"].startswith("human:"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_reader_use_invalid",
            "reader-profile use proof must preserve explicit human authority",
            status=403,
        )
    for field in (
        "profileRecordDigest",
        "grantDecisionRecordDigest",
        "decisionStatementDigest",
    ):
        proof[field] = _digest(proof[field], f"readerUseBinding.useProof.{field}")
    proof["decisionStatement"] = _text(
        proof["decisionStatement"], "readerUseBinding.useProof.decisionStatement", 4_000
    )
    if hashlib.sha256(proof["decisionStatement"].encode("utf-8")).hexdigest() != proof["decisionStatementDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "reader-profile use statement digest drifted",
        )
    proof["grantedAt"] = _timestamp(proof["grantedAt"], "readerUseBinding.useProof.grantedAt")
    if proof["truthBoundary"] != "explicit-human-project-use-grant-not-representative-audience-truth":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "reader-profile use proof truth boundary drifted",
            status=400,
        )
    if proof["authority"] != USE_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden",
            "reader-profile use proof authority drifted",
            status=403,
        )
    return proof


def validate_reader_use_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "projectId",
            "profileId",
            "profileRevisionId",
            "profileRecordDigest",
            "blindProfileId",
            "blindProfileRevisionId",
            "blindProfilePayloadDigest",
            "useProof",
            "decisionTailId",
            "decisionTailRecordDigest",
            "decisionTailSequence",
            "bindingDigest",
        },
        "readerUseBinding",
    )
    if item["schemaVersion"] != READER_USE_BINDING_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "readerUseBinding.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "projectId",
        "profileId",
        "profileRevisionId",
        "blindProfileId",
        "blindProfileRevisionId",
        "decisionTailId",
    ):
        item[field] = _identifier(item[field], f"readerUseBinding.{field}")
    for field in (
        "profileRecordDigest",
        "blindProfilePayloadDigest",
        "decisionTailRecordDigest",
        "bindingDigest",
    ):
        item[field] = _digest(item[field], f"readerUseBinding.{field}")
    item["decisionTailSequence"] = _positive_integer(
        item["decisionTailSequence"], "readerUseBinding.decisionTailSequence"
    )
    proof = _validate_use_proof(item["useProof"])
    if (
        proof["projectId"] != item["projectId"]
        or proof["profileId"] != item["profileId"]
        or proof["profileRevisionId"] != item["profileRevisionId"]
        or proof["profileRecordDigest"] != item["profileRecordDigest"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_reader_use_invalid",
            "reader-profile use proof does not match its exact governance profile binding",
            status=400,
        )
    item["useProof"] = proof
    if item["bindingDigest"] != _sealed_digest(item, "bindingDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "reader-profile use binding digest drifted",
        )
    return item


def validate_card_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "cardRunRecordId",
            "protocolRunId",
            "analysisRunId",
            "projectId",
            "cardId",
            "cardRevisionId",
            "role",
            "manuscriptVersionId",
            "versionRole",
            "evaluationUnitId",
            "anchoredScore",
            "priorityScore",
            "confidence",
            "recordDigest",
            "participantType",
            "avatarParticipation",
            "truthStatus",
            "bindingDigest",
        },
        "cardEvidence",
    )
    if item["schemaVersion"] != CARD_EVIDENCE_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "cardEvidence.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "cardRunRecordId",
        "protocolRunId",
        "analysisRunId",
        "projectId",
        "cardId",
        "cardRevisionId",
        "role",
        "manuscriptVersionId",
        "evaluationUnitId",
        "participantType",
        "avatarParticipation",
        "truthStatus",
    ):
        item[field] = _identifier(item[field], f"cardEvidence.{field}")
    item["versionRole"] = _enum(
        item["versionRole"], ("baseline", "candidate"), "cardEvidence.versionRole"
    )
    if item["role"] not in ("primary", "companion", "sentinel"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "card evidence role is unsupported",
            status=400,
        )
    if item["anchoredScore"] not in (0, 2, 4) or isinstance(item["anchoredScore"], bool):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "card evidence anchoredScore must be 0, 2, or 4",
            status=400,
        )
    if isinstance(item["priorityScore"], bool) or not isinstance(item["priorityScore"], int) or not 0 <= item["priorityScore"] <= 100:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "card evidence priorityScore must be an integer from zero to 100",
            status=400,
        )
    item["confidence"] = _number(item["confidence"], "cardEvidence.confidence", 0, 1)
    for field in ("recordDigest", "bindingDigest"):
        item[field] = _digest(item[field], f"cardEvidence.{field}")
    if item["participantType"] != "provider-model" or item["avatarParticipation"] != "not-invoked":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_participation_claim_forbidden",
            "optional Card evidence must preserve its sealed provider-model, non-Avatar boundary",
            status=403,
        )
    if item["truthStatus"] not in ("agent-hypothesis", "synthetic-test"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "Card evidence remains a sealed hypothesis, not literary truth",
            status=400,
        )
    if item["bindingDigest"] != _sealed_digest(item, "bindingDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "Card evidence binding digest drifted",
        )
    return item


def build_evaluation_request(
    *,
    request_id: str,
    idempotency_key: str,
    evaluation_id: str,
    project_id: str,
    change_scale: str,
    revision_proposal_binding: Mapping[str, Any],
    blind_binding: Mapping[str, Any],
    reader_use_binding: Mapping[str, Any],
    baseline_version: Mapping[str, Any],
    candidate_version: Mapping[str, Any],
    continuity_review: Mapping[str, Any],
    constitution_snapshot: Mapping[str, Any],
    constitution_checks: Sequence[Mapping[str, Any]],
    paired_card_measurement: Mapping[str, Any],
    card_evidence: Sequence[Mapping[str, Any]] = (),
    actor_id: str = "system:revision-acceptance-gate",
    created_at: str | None = None,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "evaluationId": evaluation_id,
        "projectId": project_id,
        "changeScale": change_scale,
        "revisionProposalBinding": _copy(dict(revision_proposal_binding)),
        "blindBinding": _copy(dict(blind_binding)),
        "readerUseBinding": _copy(dict(reader_use_binding)),
        "versions": {
            "baseline": _copy(dict(baseline_version)),
            "candidate": _copy(dict(candidate_version)),
        },
        "continuityReview": _copy(dict(continuity_review)),
        "constitutionSnapshot": _copy(dict(constitution_snapshot)),
        "constitutionChecks": [_copy(dict(value)) for value in constitution_checks],
        "pairedCardMeasurement": _copy(dict(paired_card_measurement)),
        "cardEvidence": [_copy(dict(value)) for value in card_evidence],
        "authority": _copy(EVALUATION_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at or utc_now(),
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_evaluation_request(request)


def validate_evaluation_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "evaluationId",
            "projectId",
            "changeScale",
            "revisionProposalBinding",
            "blindBinding",
            "readerUseBinding",
            "versions",
            "continuityReview",
            "constitutionSnapshot",
            "constitutionChecks",
            "pairedCardMeasurement",
            "cardEvidence",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "evaluationRequest",
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "evaluationRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in ("requestId", "idempotencyKey", "evaluationId", "projectId"):
        request[field] = _identifier(request[field], f"evaluationRequest.{field}")
    request["changeScale"] = _enum(
        request["changeScale"], CHANGE_SCALES, "evaluationRequest.changeScale"
    )
    proposal = validate_revision_proposal_binding(request["revisionProposalBinding"])
    blind = validate_blind_binding(request["blindBinding"])
    reader_use = validate_reader_use_binding(request["readerUseBinding"])
    versions = _closed(request["versions"], {"baseline", "candidate"}, "evaluationRequest.versions")
    versions = {role: validate_version_binding(versions[role]) for role in ("baseline", "candidate")}
    if any(versions[role]["versionRole"] != role for role in versions):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "version binding roles are inverted",
            status=400,
        )
    continuity = validate_continuity_review(request["continuityReview"])
    constitution = validate_constitution_snapshot(request["constitutionSnapshot"])
    try:
        paired_cards = validate_paired_card_measurement(
            request["pairedCardMeasurement"]
        )
    except PairedCardMeasurementError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_paired_card_invalid",
            str(error),
            status=error.status,
        ) from error
    if not isinstance(request["constitutionChecks"], list) or len(request["constitutionChecks"]) > MAX_ITEMS:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution checks must be bounded",
            status=400,
        )
    checks = [validate_constitution_check(check) for check in request["constitutionChecks"]]
    if [check["constraintId"] for check in checks] != sorted(
        {check["constraintId"] for check in checks}
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "constitution checks must be unique and ordered by constraintId",
            status=400,
        )
    expected_constraints = {
        item["constraintId"]: item["constraintDigest"] for item in constitution["constraints"]
    }
    if {check["constraintId"]: check["constraintDigest"] for check in checks} != expected_constraints:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_constitution_coverage_incomplete",
            "constitution checks must cover every exact snapshot constraint once",
            status=400,
        )
    final_authority = constitution["finalAuthority"]
    if final_authority["type"] != "human" or final_authority["id"] is None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_final_authority_required",
            "the exact constitution snapshot must name an explicit human final authority",
            status=403,
        )
    try:
        final_authority_id = _human_actor(
            final_authority["id"],
            "evaluationRequest.constitutionSnapshot.finalAuthority.id",
        )
    except RevisionAcceptanceGateError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_final_authority_required",
            "the constitution final-authority ID must be an explicit human identity",
            status=403,
        ) from error
    if any(check["actorId"] != final_authority_id for check in checks):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_final_authority_required",
            "every constitution check must be made by the exact human final authority",
            status=403,
        )
    if not isinstance(request["cardEvidence"], list) or len(request["cardEvidence"]) > 24:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "optional Card evidence must be bounded",
            status=400,
        )
    card_evidence = [validate_card_evidence(binding) for binding in request["cardEvidence"]]
    if [item["protocolRunId"] for item in card_evidence] != sorted(
        {item["protocolRunId"] for item in card_evidence}
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "Card evidence must be unique and ordered by protocolRunId",
            status=400,
        )
    if any(
        item["manuscriptVersionId"] != versions[item["versionRole"]]["manuscriptVersionId"]
        for item in card_evidence
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_cross_version_reference",
            "Card evidence must bind the exact baseline or candidate version",
            status=400,
        )
    project_id = request["projectId"]
    if any(
        value != project_id
        for value in (
            blind["projectId"],
            proposal["projectId"],
            reader_use["projectId"],
            versions["baseline"]["projectId"],
            versions["candidate"]["projectId"],
            continuity["projectId"],
            constitution["projectId"],
            paired_cards["projectId"],
            *(item["projectId"] for item in card_evidence),
        )
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_cross_project_reference",
            "all acceptance bindings must belong to one project",
            status=400,
        )
    for role in ("baseline", "candidate"):
        if (
            blind[role]["manuscriptVersionId"] != versions[role]["manuscriptVersionId"]
            or blind[role]["contentDigest"] != versions[role]["contentDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_cross_version_reference",
                "version bindings must match the exact sealed blind comparison",
                status=400,
            )
    if (
        proposal["baselineVersionId"] != versions["baseline"]["manuscriptVersionId"]
        or proposal["baselineDigest"] != versions["baseline"]["contentDigest"]
        or proposal["candidateVersionId"] != versions["candidate"]["manuscriptVersionId"]
        or proposal["candidateDigest"] != versions["candidate"]["contentDigest"]
        or versions["baseline"]["acceptedAtCapture"] is not True
        or versions["candidate"]["acceptedAtCapture"] is not False
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_binding_mismatch",
            "exact versions must be the accepted baseline and inert candidate from the sealed root branch diff",
            status=400,
        )
    if (
        paired_cards["branchId"] != proposal["branchId"]
        or paired_cards["branchDiffId"] != proposal["diffId"]
        or paired_cards["branchDiffRecordDigest"] != proposal["diffRecordDigest"]
        or paired_cards["revisionProposalBindingDigest"] != proposal["bindingDigest"]
        or paired_cards["blindSessionId"] != blind["sessionId"]
        or paired_cards["blindSealDigest"] != blind["sealDigest"]
        or paired_cards["blindBindingDigest"] != blind["bindingDigest"]
        or paired_cards["constitutionSnapshotDigest"] != constitution["snapshotDigest"]
        or paired_cards["policy"]["changeScale"] != request["changeScale"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_paired_card_binding_mismatch",
            "paired Primary/Sentinel Card measurement must bind the exact BranchDiff, blind seal, constitution snapshot, and change scale",
            status=400,
        )
    for role in ("baseline", "candidate"):
        source = paired_cards["sources"][role]
        if (
            source["manuscriptVersionId"] != versions[role]["manuscriptVersionId"]
            or source["contentDigest"] != versions[role]["contentDigest"]
            or source["scopeStartOffset"] != blind[role]["startOffset"]
            or source["scopeEndOffset"] != blind[role]["endOffset"]
            or source["excerptDigest"] != blind[role]["excerptDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_paired_card_binding_mismatch",
                "paired Card source bindings must match the exact baseline and candidate blind scopes",
                status=400,
            )
    baseline_scope = blind["baseline"]
    candidate_scope = blind["candidate"]
    for span in proposal["changedSpans"]:
        if (
            span["baseStartOffset"] < baseline_scope["startOffset"]
            or span["baseEndOffset"] > baseline_scope["endOffset"]
            or span["targetStartOffset"] < candidate_scope["startOffset"]
            or span["targetEndOffset"] > candidate_scope["endOffset"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_scope_incomplete",
                "every changed span must be contained in both sealed blind comparison scopes",
                status=400,
                details={"outsideSpanId": span["spanId"]},
            )
    if (
        reader_use["blindProfileRevisionId"] != blind["audienceProfileRevisionId"]
        or continuity["candidateVersionId"] != versions["candidate"]["manuscriptVersionId"]
        or continuity["candidateVersionDigest"] != versions["candidate"]["contentDigest"]
        or continuity["scopeLabel"] != blind["scopeLabel"]
        or continuity["scopeStartOffset"] != blind["candidate"]["startOffset"]
        or continuity["scopeEndOffset"] != blind["candidate"]["endOffset"]
        or continuity["scopeExcerptDigest"] != blind["candidate"]["excerptDigest"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_binding_mismatch",
            "reader-use or continuity scope does not match the sealed blind evaluation",
            status=400,
        )
    if request["authority"] != EVALUATION_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden",
            "evaluation request cannot gain story, acceptance, or policy authority",
            status=403,
        )
    request["actorId"] = _evaluator_actor(request["actorId"], "evaluationRequest.actorId")
    request["createdAt"] = _timestamp(request["createdAt"], "evaluationRequest.createdAt")
    request["requestDigest"] = _digest(request["requestDigest"], "evaluationRequest.requestDigest")
    request.update(
        {
            "blindBinding": blind,
            "revisionProposalBinding": proposal,
            "readerUseBinding": reader_use,
            "versions": versions,
            "continuityReview": continuity,
            "constitutionSnapshot": constitution,
            "constitutionChecks": checks,
            "pairedCardMeasurement": paired_cards,
            "cardEvidence": card_evidence,
        }
    )
    if request["requestDigest"] != _sealed_digest(request, "requestDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift",
            "evaluation request digest drifted",
        )
    return request


def _role_metrics(blind: Mapping[str, Any]) -> list[dict[str, Any]]:
    metrics: list[dict[str, Any]] = []
    for result in blind["roleInputs"]:
        dimensions = []
        for dimension in SCORE_DIMENSIONS:
            baseline = float(result["baselineScores"][dimension])
            candidate = float(result["candidateScores"][dimension])
            dimensions.append(
                {
                    "dimension": dimension,
                    "baseline": round(baseline, 6),
                    "candidate": round(candidate, 6),
                    "delta": round(candidate - baseline, 6),
                }
            )
        baseline_mean = sum(value["baseline"] for value in dimensions) / len(dimensions)
        candidate_mean = sum(value["candidate"] for value in dimensions) / len(dimensions)
        mean_delta = candidate_mean - baseline_mean
        metrics.append(
            {
                "role": result["role"],
                "resultId": result["resultId"],
                "resultRecordDigest": result["resultRecordDigest"],
                "evaluatorId": result["evaluatorId"],
                "participantType": result["participantType"],
                "preferredVersionRole": result["preferredVersionRole"],
                "confidence": result["confidence"],
                "dimensions": dimensions,
                "baselineMean": round(baseline_mean, 6),
                "candidateMean": round(candidate_mean, 6),
                "meanDelta": round(mean_delta, 6),
                "normalizedDelta": round(mean_delta / 4 * 100, 6),
            }
        )
    return metrics


def _metric_by_role(metrics: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(item["role"]): item for item in metrics}


def _dimension_delta(metric: Mapping[str, Any], dimension: str) -> float:
    return float(next(item["delta"] for item in metric["dimensions"] if item["dimension"] == dimension))


def _blocking_continuity_tickets(review: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        _copy(ticket)
        for ticket in review["tickets"]
        if ticket["severity"] in ("critical", "high")
        and ticket["currentStatus"] not in ("resolved", "dismissed")
    ]


def _compute_gates(
    request: Mapping[str, Any], metrics: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    by_role = _metric_by_role(metrics)
    primary = by_role["primary"]
    sentinel = by_role["sentinel"]
    primary_pass = (
        primary["preferredVersionRole"] == "candidate"
        and float(primary["meanDelta"]) > 0
    )
    candidate_votes = sum(
        item["preferredVersionRole"] == "candidate" for item in metrics
    )
    baseline_votes = sum(
        item["preferredVersionRole"] == "baseline" for item in metrics
    )
    audience_pass = candidate_votes >= 2 and candidate_votes > baseline_votes
    continuity_delta = _dimension_delta(sentinel, "continuity")
    voice_delta = _dimension_delta(sentinel, "voicePreservation")
    sentinel_pass = (
        sentinel["preferredVersionRole"] != "baseline"
        and continuity_delta >= SENTINEL_TOLERANCE
        and voice_delta >= SENTINEL_TOLERANCE
    )
    blocking = _blocking_continuity_tickets(request["continuityReview"])
    continuity_pass = (
        request["continuityReview"]["coverageStatus"]
        == "complete-for-blind-candidate-scope"
        and not blocking
    )
    failed_checks = [
        check for check in request["constitutionChecks"] if check["status"] != "pass"
    ]
    authority = request["constitutionSnapshot"]["finalAuthority"]
    authority_human = (
        authority["type"] == "human"
        and isinstance(authority["id"], str)
        and (authority["id"] == "human" or authority["id"].startswith("human:"))
    )
    constitution_pass = authority_human and not failed_checks
    confidence = sum(
        ROLE_WEIGHTS[item["role"]] * float(item["confidence"]) for item in metrics
    )
    threshold = (
        MACRO_CONFIDENCE_THRESHOLD
        if request["changeScale"] == "macro"
        else NORMAL_CONFIDENCE_THRESHOLD
    )
    confidence_pass = confidence >= threshold
    paired_cards = request["pairedCardMeasurement"]
    primary_card = paired_cards["cardPairs"]["primary"]
    sentinel_card = paired_cards["cardPairs"]["sentinel"]
    primary_card_comparison = primary_card["comparison"]
    sentinel_card_comparison = sentinel_card["comparison"]

    def gate(
        gate_id: str,
        passed: bool,
        summary: str,
        evidence: Sequence[str],
    ) -> dict[str, Any]:
        return {
            "gateId": gate_id,
            "hard": True,
            "status": "pass" if passed else "fail",
            "summary": summary,
            "evidenceReferences": sorted(set(evidence)),
        }

    return [
        gate(
            "primary-reader-outcome",
            primary_pass,
            (
                "Primary reader preferred the candidate and its five-dimension mean improved."
                if primary_pass
                else "Primary reader preference and positive mean improvement were not both established."
            ),
            [primary["resultId"], primary["resultRecordDigest"]],
        ),
        gate(
            "primary-card-improvement",
            bool(primary_card_comparison["passed"]),
            (
                f"Primary Card {primary_card['cardBinding']['cardId']} outcome="
                f"{primary_card_comparison['policyOutcome']}; score delta="
                f"{primary_card_comparison['scoreDelta']}; quality-band gain="
                f"{primary_card_comparison['qualityBandGain']}; priority reduction="
                f"{primary_card_comparison['priorityReduction']}."
            ),
            [
                primary_card["cardBinding"]["cardRevisionId"],
                primary_card["cardBinding"]["outputContractDigest"],
                primary_card["baselineRun"]["recordDigest"],
                primary_card["candidateRun"]["recordDigest"],
                primary_card_comparison["comparisonDigest"],
            ],
        ),
        gate(
            "audience-matched-preference",
            audience_pass,
            f"Candidate votes={candidate_votes}; baseline votes={baseline_votes}; ties={len(metrics)-candidate_votes-baseline_votes}.",
            [request["blindBinding"]["sealId"], request["blindBinding"]["sealDigest"]],
        ),
        gate(
            "sentinel-regression",
            sentinel_pass,
            (
                f"Sentinel preference={sentinel['preferredVersionRole']}; continuity delta={continuity_delta:.3f}; "
                f"voice-preservation delta={voice_delta:.3f}; tolerance={SENTINEL_TOLERANCE:.1f}."
            ),
            [sentinel["resultId"], sentinel["resultRecordDigest"]],
        ),
        gate(
            "sentinel-card-regression",
            bool(sentinel_card_comparison["passed"]),
            (
                f"Sentinel Card {sentinel_card['cardBinding']['cardId']} outcome="
                f"{sentinel_card_comparison['policyOutcome']}; score delta="
                f"{sentinel_card_comparison['scoreDelta']}; allowed regression="
                f"{paired_cards['policy']['maximumUnapprovedSentinelRegression']}."
            ),
            [
                sentinel_card["cardBinding"]["cardRevisionId"],
                sentinel_card["cardBinding"]["outputContractDigest"],
                sentinel_card["baselineRun"]["recordDigest"],
                sentinel_card["candidateRun"]["recordDigest"],
                sentinel_card_comparison["comparisonDigest"],
            ],
        ),
        gate(
            "continuity",
            continuity_pass,
            (
                f"Coverage={request['continuityReview']['coverageStatus']}; "
                f"blocking critical/high tickets={len(blocking)}."
            ),
            [
                request["continuityReview"]["reviewId"],
                request["continuityReview"]["reviewDigest"],
                *(ticket["ticketId"] for ticket in blocking),
            ],
        ),
        gate(
            "project-constitution",
            constitution_pass,
            (
                f"Human final authority={authority_human}; failed or unknown exact constraints={len(failed_checks)}."
            ),
            [
                request["constitutionSnapshot"]["snapshotDigest"],
                *(check["checkId"] for check in failed_checks),
            ],
        ),
        gate(
            "evidence-confidence",
            confidence_pass,
            f"Weighted confidence={confidence:.3f}; required={threshold:.2f} for {request['changeScale']} scale.",
            [item["resultRecordDigest"] for item in metrics],
        ),
    ]


def _change_cost(baseline: str, candidate: str) -> dict[str, Any]:
    similarity = difflib.SequenceMatcher(None, baseline, candidate, autojunk=False).ratio()
    changed_ratio = 1.0 - similarity
    score = min(25.0, changed_ratio * 25.0)
    record = {
        "schemaVersion": "hapa.net-revision-value-change-cost.v1",
        "algorithm": "python-sequence-matcher-autojunk-false.v1",
        "similarityRatio": round(similarity, 6),
        "changedRatio": round(changed_ratio, 6),
        "costScore": round(score, 6),
        "interpretation": "Deterministic text-change cost proxy; not labor, money, or literary value.",
        "measurementDigest": "",
    }
    record["measurementDigest"] = _sealed_digest(record, "measurementDigest")
    return record


def _compute_nrv(
    request: Mapping[str, Any],
    metrics: Sequence[Mapping[str, Any]],
    change_cost: Mapping[str, Any],
) -> dict[str, Any]:
    by_role = _metric_by_role(metrics)
    quality_delta = (
        0.40 * float(by_role["companion"]["normalizedDelta"])
        + 0.60 * float(by_role["holistic"]["normalizedDelta"])
    )
    quality_contribution = 0.35 * quality_delta
    reader_effect_gain = 0.65 * float(by_role["primary"]["normalizedDelta"])
    sentinel_negative = [
        min(0.0, float(item["delta"])) for item in by_role["sentinel"]["dimensions"]
    ]
    regression_penalty = abs(sum(sentinel_negative) / len(sentinel_negative)) / 4 * 100
    continuity_weights = {"critical": 25.0, "high": 15.0, "medium": 5.0, "low": 2.0}
    continuity_penalty = min(
        100.0,
        sum(
            continuity_weights[ticket["severity"]]
            for ticket in request["continuityReview"]["tickets"]
            if ticket["currentStatus"] not in ("resolved", "dismissed")
        ),
    )
    constitution_penalty = min(
        50.0,
        10.0
        * sum(check["status"] != "pass" for check in request["constitutionChecks"]),
    )
    paired_cards = request["pairedCardMeasurement"]
    primary_card = paired_cards["cardPairs"]["primary"]["comparison"]
    sentinel_card = paired_cards["cardPairs"]["sentinel"]["comparison"]
    primary_card_gain = 0.20 * (
        float(primary_card["scoreDelta"]) / 4 * 100
    )
    primary_card_priority_gain = 0.05 * float(primary_card["priorityReduction"])
    sentinel_excess_regression = max(
        0.0,
        -float(sentinel_card["scoreDelta"])
        - float(paired_cards["policy"]["maximumUnapprovedSentinelRegression"]),
    )
    sentinel_card_regression_penalty = 0.25 * (
        sentinel_excess_regression / 4 * 100
    )
    raw_score = (
        quality_contribution
        + reader_effect_gain
        + primary_card_gain
        + primary_card_priority_gain
        - regression_penalty
        - sentinel_card_regression_penalty
        - continuity_penalty
        - constitution_penalty
        - float(change_cost["costScore"])
    )
    score = max(-100.0, min(100.0, raw_score))
    reader_weighted_confidence = sum(
        ROLE_WEIGHTS[item["role"]] * float(item["confidence"]) for item in metrics
    )
    weighted_confidence = (
        0.80 * reader_weighted_confidence
        + 0.10 * float(primary_card["minimumConfidence"])
        + 0.10 * float(sentinel_card["minimumConfidence"])
    )
    uncertainty = 1.0 - weighted_confidence
    radius = uncertainty * 25.0
    return {
        "schemaVersion": "hapa.net-revision-value-score.v1",
        "formulaVersion": "hapa-continuous-improvement-framework-nrv.deterministic-v2-paired-cards",
        "components": {
            "authorPriorityQualityDelta": round(quality_contribution, 6),
            "readerEffectGain": round(reader_effect_gain, 6),
            "primaryCardGain": round(primary_card_gain, 6),
            "primaryCardPriorityGain": round(primary_card_priority_gain, 6),
            "regressionPenalties": round(regression_penalty, 6),
            "sentinelCardRegressionPenalties": round(
                sentinel_card_regression_penalty, 6
            ),
            "continuityPenalties": round(continuity_penalty, 6),
            "constitutionPenalties": round(constitution_penalty, 6),
            "changeCost": round(float(change_cost["costScore"]), 6),
        },
        "score": round(score, 6),
        "weightedConfidence": round(weighted_confidence, 6),
        "uncertainty": round(uncertainty, 6),
        "lowerBound": round(max(-100.0, score - radius), 6),
        "upperBound": round(min(100.0, score + radius), 6),
        "rounding": "binary floats are rounded half-even by Python round to six decimal places",
        "cardEvidenceIncludedInScore": False,
        "pairedCardMeasurementIncludedInScore": True,
    }


def _computed_recommendation(
    request: Mapping[str, Any],
    metrics: Sequence[Mapping[str, Any]],
    gates: Sequence[Mapping[str, Any]],
    nrv: Mapping[str, Any],
) -> dict[str, Any]:
    failed = [gate for gate in gates if gate["hard"] and gate["status"] == "fail"]
    failed_ids = [gate["gateId"] for gate in failed]
    unresolved_followups = [
        ticket
        for ticket in request["continuityReview"]["tickets"]
        if ticket["severity"] in ("medium", "low")
        and ticket["currentStatus"] not in ("resolved", "dismissed")
    ]
    collateral = any(
        float(dimension["delta"]) < SENTINEL_TOLERANCE
        for role in ("companion", "holistic")
        for dimension in _metric_by_role(metrics)[role]["dimensions"]
    )
    if not failed and float(nrv["lowerBound"]) > ACCEPT_LOWER_BOUND_THRESHOLD:
        action = "accept"
        if collateral:
            outcome = "partial-merge"
            rationale = "All hard gates pass, but collateral reader-role regression favors preserving only the successful bounded portion."
        elif unresolved_followups:
            outcome = "accept-with-follow-up"
            rationale = "All hard gates pass and NRV is positive, with bounded medium/low continuity follow-up retained."
        else:
            outcome = "accept"
            rationale = "All hard gates pass and the uncertainty-bounded Net Revision Value is positive."
    elif failed:
        critical = any(
            ticket["severity"] == "critical"
            and ticket["currentStatus"] not in ("resolved", "dismissed")
            for ticket in request["continuityReview"]["tickets"]
        )
        if critical or len(failed) >= 3:
            action = "defer"
            outcome = "escalate-scope"
            rationale = "Critical or multiple hard-gate failures indicate an upstream or larger-scope problem."
        elif (
            "primary-reader-outcome" in failed_ids
            or "primary-card-improvement" in failed_ids
        ) and float(nrv["score"]) >= 0:
            action = "defer"
            outcome = "revise-experiment"
            rationale = "The implementation may have value, but it did not establish both the stated Primary reader improvement and the exact Primary Card output-contract threshold; the Card repair remains prioritized."
        else:
            action = "reject"
            outcome = "reject-and-roll-back"
            rationale = "A hard safety, continuity, constitution, audience, or confidence gate failed."
    elif float(nrv["score"]) < 0:
        action = "reject"
        outcome = "reject-and-roll-back"
        rationale = "No hard gate failed, but deterministic Net Revision Value is negative."
    else:
        action = "defer"
        outcome = "revise-experiment"
        rationale = "The comparison is nonnegative but its uncertainty-bounded value is not positive."
    if action == "accept" and (
        "primary-reader-outcome" in failed_ids
        or "primary-card-improvement" in failed_ids
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "an accept recommendation cannot exist without Primary reader and Primary Card improvement",
        )
    return {
        "schemaVersion": "hapa.net-revision-value-computed-recommendation.v1",
        "action": action,
        "outcome": outcome,
        "failedHardGateIds": sorted(failed_ids),
        "rationale": rationale,
        "recommendationScope": "bounded-blind-candidate-scope-only",
        "wholeCandidateVersionAcceptanceClaimed": False,
        "humanDecisionRequired": True,
        "computedRecommendationIsAcceptance": False,
    }


def _evaluation_record(
    request: Mapping[str, Any], baseline_content: str, candidate_content: str
) -> dict[str, Any]:
    metrics = _role_metrics(request["blindBinding"])
    gates = _compute_gates(request, metrics)
    change_cost = _change_cost(baseline_content, candidate_content)
    nrv = _compute_nrv(request, metrics, change_cost)
    recommendation = _computed_recommendation(request, metrics, gates, nrv)
    record = {
        "schemaVersion": EVALUATION_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "evaluationId": request["evaluationId"],
        "projectId": request["projectId"],
        "changeScale": request["changeScale"],
        "revisionProposalBinding": _copy(request["revisionProposalBinding"]),
        "blindBinding": _copy(request["blindBinding"]),
        "readerUseBinding": _copy(request["readerUseBinding"]),
        "versions": _copy(request["versions"]),
        "continuityReview": _copy(request["continuityReview"]),
        "constitutionSnapshot": _copy(request["constitutionSnapshot"]),
        "constitutionChecks": _copy(request["constitutionChecks"]),
        "pairedCardMeasurement": _copy(request["pairedCardMeasurement"]),
        "cardEvidence": _copy(request["cardEvidence"]),
        "cardEvidenceInterpretation": (
            "The required paired Primary/Sentinel measurement is scored and hard-gated. Optional legacy Card runs remain advisory lineage only and are excluded from the score."
        ),
        "roleMetrics": metrics,
        "changeCost": change_cost,
        "netRevisionValue": nrv,
        "gates": gates,
        "computedRecommendation": recommendation,
        "request": {
            "schemaVersion": request["schemaVersion"],
            "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"],
            "requestDigest": request["requestDigest"],
        },
        "truthBoundary": TRUTH_BOUNDARY,
        "authority": _copy(EVALUATION_AUTHORITY),
        "actorId": request["actorId"],
        "createdAt": request["createdAt"],
        "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_evaluation_record(record)


def validate_evaluation_record(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "storeVersion",
            "evaluationId",
            "projectId",
            "changeScale",
            "revisionProposalBinding",
            "blindBinding",
            "readerUseBinding",
            "versions",
            "continuityReview",
            "constitutionSnapshot",
            "constitutionChecks",
            "pairedCardMeasurement",
            "cardEvidence",
            "cardEvidenceInterpretation",
            "roleMetrics",
            "changeCost",
            "netRevisionValue",
            "gates",
            "computedRecommendation",
            "request",
            "truthBoundary",
            "authority",
            "actorId",
            "createdAt",
            "recordDigest",
        },
        "evaluation",
    )
    if item["schemaVersion"] != EVALUATION_SCHEMA_VERSION or item["storeVersion"] != STORE_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "evaluation schema or store version is unsupported",
        )
    for field in ("evaluationId", "projectId"):
        item[field] = _identifier(item[field], f"evaluation.{field}")
    item["changeScale"] = _enum(item["changeScale"], CHANGE_SCALES, "evaluation.changeScale")
    item["revisionProposalBinding"] = validate_revision_proposal_binding(
        item["revisionProposalBinding"]
    )
    item["blindBinding"] = validate_blind_binding(item["blindBinding"])
    item["readerUseBinding"] = validate_reader_use_binding(item["readerUseBinding"])
    versions = _closed(item["versions"], {"baseline", "candidate"}, "evaluation.versions")
    item["versions"] = {
        role: validate_version_binding(versions[role]) for role in ("baseline", "candidate")
    }
    item["continuityReview"] = validate_continuity_review(item["continuityReview"])
    item["constitutionSnapshot"] = validate_constitution_snapshot(item["constitutionSnapshot"])
    item["constitutionChecks"] = [
        validate_constitution_check(check) for check in item["constitutionChecks"]
    ]
    try:
        item["pairedCardMeasurement"] = validate_paired_card_measurement(
            item["pairedCardMeasurement"]
        )
    except PairedCardMeasurementError as error:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", str(error)
        ) from error
    item["cardEvidence"] = [validate_card_evidence(binding) for binding in item["cardEvidence"]]
    proposal = item["revisionProposalBinding"]
    if (
        proposal["projectId"] != item["projectId"]
        or proposal["baselineVersionId"]
        != item["versions"]["baseline"]["manuscriptVersionId"]
        or proposal["baselineDigest"] != item["versions"]["baseline"]["contentDigest"]
        or proposal["candidateVersionId"]
        != item["versions"]["candidate"]["manuscriptVersionId"]
        or proposal["candidateDigest"] != item["versions"]["candidate"]["contentDigest"]
        or item["versions"]["baseline"]["acceptedAtCapture"] is not True
        or item["versions"]["candidate"]["acceptedAtCapture"] is not False
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "evaluation revision-proposal binding drifted from its exact versions",
        )
    paired_cards = item["pairedCardMeasurement"]
    if (
        paired_cards["projectId"] != item["projectId"]
        or paired_cards["branchId"] != proposal["branchId"]
        or paired_cards["branchDiffId"] != proposal["diffId"]
        or paired_cards["branchDiffRecordDigest"] != proposal["diffRecordDigest"]
        or paired_cards["revisionProposalBindingDigest"] != proposal["bindingDigest"]
        or paired_cards["blindSessionId"] != item["blindBinding"]["sessionId"]
        or paired_cards["blindSealDigest"] != item["blindBinding"]["sealDigest"]
        or paired_cards["blindBindingDigest"] != item["blindBinding"]["bindingDigest"]
        or paired_cards["constitutionSnapshotDigest"]
        != item["constitutionSnapshot"]["snapshotDigest"]
        or paired_cards["policy"]["changeScale"] != item["changeScale"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "evaluation paired Card binding drifted from its exact upstream records",
        )
    for role in ("baseline", "candidate"):
        source = paired_cards["sources"][role]
        blind_scope = item["blindBinding"][role]
        version = item["versions"][role]
        if (
            source["manuscriptVersionId"] != version["manuscriptVersionId"]
            or source["contentDigest"] != version["contentDigest"]
            or source["scopeStartOffset"] != blind_scope["startOffset"]
            or source["scopeEndOffset"] != blind_scope["endOffset"]
            or source["excerptDigest"] != blind_scope["excerptDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered",
                "evaluation paired Card source drifted from blind scope",
            )
    for span in proposal["changedSpans"]:
        if (
            span["baseStartOffset"] < item["blindBinding"]["baseline"]["startOffset"]
            or span["baseEndOffset"] > item["blindBinding"]["baseline"]["endOffset"]
            or span["targetStartOffset"] < item["blindBinding"]["candidate"]["startOffset"]
            or span["targetEndOffset"] > item["blindBinding"]["candidate"]["endOffset"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered",
                "evaluation changed-span containment drifted",
            )
    item["cardEvidenceInterpretation"] = _text(
        item["cardEvidenceInterpretation"], "evaluation.cardEvidenceInterpretation", 4_000
    )
    if not isinstance(item["roleMetrics"], list) or len(item["roleMetrics"]) != 4:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "evaluation role metrics are incomplete"
        )
    if item["roleMetrics"] != _role_metrics(item["blindBinding"]):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "evaluation role metrics drifted"
        )
    change_cost = _closed(
        item["changeCost"],
        {
            "schemaVersion",
            "algorithm",
            "similarityRatio",
            "changedRatio",
            "costScore",
            "interpretation",
            "measurementDigest",
        },
        "evaluation.changeCost",
    )
    if change_cost["schemaVersion"] != "hapa.net-revision-value-change-cost.v1" or change_cost["algorithm"] != "python-sequence-matcher-autojunk-false.v1":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "change-cost policy drifted"
        )
    for field in ("similarityRatio", "changedRatio"):
        change_cost[field] = _number(change_cost[field], f"evaluation.changeCost.{field}", 0, 1)
    change_cost["costScore"] = _number(change_cost["costScore"], "evaluation.changeCost.costScore", 0, 25)
    if round(change_cost["similarityRatio"] + change_cost["changedRatio"], 6) != 1.0:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "change-cost ratios do not sum to one"
        )
    change_cost["interpretation"] = _text(change_cost["interpretation"], "evaluation.changeCost.interpretation")
    change_cost["measurementDigest"] = _digest(change_cost["measurementDigest"], "evaluation.changeCost.measurementDigest")
    if change_cost["measurementDigest"] != _sealed_digest(change_cost, "measurementDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "change-cost measurement digest drifted"
        )
    item["changeCost"] = change_cost
    if item["gates"] != _compute_gates(
        {
            "changeScale": item["changeScale"],
            "blindBinding": item["blindBinding"],
            "continuityReview": item["continuityReview"],
            "constitutionSnapshot": item["constitutionSnapshot"],
            "constitutionChecks": item["constitutionChecks"],
            "pairedCardMeasurement": item["pairedCardMeasurement"],
        },
        item["roleMetrics"],
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "hard gate results drifted"
        )
    expected_nrv = _compute_nrv(
        {
            "continuityReview": item["continuityReview"],
            "constitutionChecks": item["constitutionChecks"],
            "pairedCardMeasurement": item["pairedCardMeasurement"],
        },
        item["roleMetrics"],
        item["changeCost"],
    )
    if item["netRevisionValue"] != expected_nrv:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "Net Revision Value computation drifted"
        )
    if item["computedRecommendation"] != _computed_recommendation(
        {
            "continuityReview": item["continuityReview"],
        },
        item["roleMetrics"],
        item["gates"],
        item["netRevisionValue"],
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "computed recommendation drifted"
        )
    request_identity = _closed(
        item["request"],
        {"schemaVersion", "requestId", "idempotencyKey", "requestDigest"},
        "evaluation.request",
    )
    if request_identity["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "evaluation request version drifted"
        )
    for field in ("requestId", "idempotencyKey"):
        request_identity[field] = _identifier(request_identity[field], f"evaluation.request.{field}")
    request_identity["requestDigest"] = _digest(request_identity["requestDigest"], "evaluation.request.requestDigest")
    item["request"] = request_identity
    if item["truthBoundary"] != TRUTH_BOUNDARY or item["authority"] != EVALUATION_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden",
            "evaluation truth or authority boundary drifted",
            status=403,
        )
    item["actorId"] = _evaluator_actor(item["actorId"], "evaluation.actorId")
    item["createdAt"] = _timestamp(item["createdAt"], "evaluation.createdAt")
    item["recordDigest"] = _digest(item["recordDigest"], "evaluation.recordDigest")
    if item["recordDigest"] != _sealed_digest(item, "recordDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "evaluation record digest drifted"
        )
    return item


def build_decision_request(
    *,
    request_id: str,
    idempotency_key: str,
    decision_id: str,
    evaluation: Mapping[str, Any],
    action: str,
    outcome: str,
    rationale: str,
    overridden_gate_ids: Sequence[str] = (),
    expected_parent_decision_id: str | None = None,
    expected_parent_decision_record_digest: str | None = None,
    actor_id: str = "human:author",
    created_at: str | None = None,
) -> dict[str, Any]:
    checked_evaluation = validate_evaluation_record(evaluation)
    request = {
        "schemaVersion": DECISION_REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "decisionId": decision_id,
        "projectId": checked_evaluation["projectId"],
        "evaluationId": checked_evaluation["evaluationId"],
        "evaluationRecordDigest": checked_evaluation["recordDigest"],
        "expectedParentDecisionId": expected_parent_decision_id,
        "expectedParentDecisionRecordDigest": expected_parent_decision_record_digest,
        "action": action,
        "outcome": outcome,
        "overriddenGateIds": sorted(set(overridden_gate_ids)),
        "rationale": rationale,
        "authority": _copy(DECISION_AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at or utc_now(),
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_decision_request(request)


def validate_decision_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "decisionId",
            "projectId",
            "evaluationId",
            "evaluationRecordDigest",
            "expectedParentDecisionId",
            "expectedParentDecisionRecordDigest",
            "action",
            "outcome",
            "overriddenGateIds",
            "rationale",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "decisionRequest",
    )
    if request["schemaVersion"] != DECISION_REQUEST_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "decisionRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in ("requestId", "idempotencyKey", "decisionId", "projectId", "evaluationId"):
        request[field] = _identifier(request[field], f"decisionRequest.{field}")
    request["evaluationRecordDigest"] = _digest(
        request["evaluationRecordDigest"], "decisionRequest.evaluationRecordDigest"
    )
    request["expectedParentDecisionId"] = _nullable_identifier(
        request["expectedParentDecisionId"], "decisionRequest.expectedParentDecisionId"
    )
    request["expectedParentDecisionRecordDigest"] = _nullable_digest(
        request["expectedParentDecisionRecordDigest"],
        "decisionRequest.expectedParentDecisionRecordDigest",
    )
    if (request["expectedParentDecisionId"] is None) != (
        request["expectedParentDecisionRecordDigest"] is None
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_input_invalid",
            "decision parent ID and digest must both be null or both be present",
            status=400,
        )
    request["action"] = _enum(
        request["action"], HUMAN_DECISION_ACTIONS, "decisionRequest.action"
    )
    request["outcome"] = _enum(request["outcome"], OUTCOMES, "decisionRequest.outcome")
    request["overriddenGateIds"] = _ordered_unique_ids(
        request["overriddenGateIds"], "decisionRequest.overriddenGateIds", maximum=32
    )
    request["rationale"] = _text(request["rationale"], "decisionRequest.rationale", 8_000)
    if request["authority"] != DECISION_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden",
            "human acceptance records cannot apply prose or move accepted head",
            status=403,
        )
    request["actorId"] = _human_actor(request["actorId"], "decisionRequest.actorId")
    request["createdAt"] = _timestamp(request["createdAt"], "decisionRequest.createdAt")
    request["requestDigest"] = _digest(request["requestDigest"], "decisionRequest.requestDigest")
    if request["requestDigest"] != _sealed_digest(request, "requestDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "decision request digest drifted"
        )
    return request


def _validate_decision_against_evaluation(
    request: Mapping[str, Any], evaluation: Mapping[str, Any]
) -> None:
    recommendation = evaluation["computedRecommendation"]
    failed_gate_ids = set(recommendation["failedHardGateIds"])
    named_gate_ids = {gate["gateId"] for gate in evaluation["gates"]}
    final_authority_id = evaluation["constitutionSnapshot"]["finalAuthority"]["id"]
    if request["actorId"] != final_authority_id:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_final_authority_required",
            "only the exact human final authority in the sealed constitution snapshot may decide",
            status=403,
        )
    if not set(request["overriddenGateIds"]).issubset(named_gate_ids):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_override_scope_invalid",
            "override names a gate outside this exact evaluation",
            status=400,
        )
    if not set(request["overriddenGateIds"]).issubset(failed_gate_ids):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_override_scope_invalid",
            "override may name only hard gates that actually failed",
            status=400,
        )
    normal_outcomes = {
        "accept": ACCEPT_OUTCOMES,
        "reject": REJECT_OUTCOMES,
        "defer": DEFER_OUTCOMES,
    }
    if request["action"] != "override":
        if request["outcome"] not in normal_outcomes[request["action"]]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_decision_invalid",
                "human decision action and six-outcome disposition disagree",
                status=400,
            )
        if (
            request["action"] != recommendation["action"]
            or request["outcome"] != recommendation["outcome"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_override_required",
                "a decision that differs from the computed recommendation must be an explicit override",
                status=400,
            )
        if request["overriddenGateIds"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_override_scope_invalid",
                "non-override decisions cannot name overridden gates",
                status=400,
            )
        return
    if request["outcome"] == recommendation["outcome"] and not request["overriddenGateIds"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_override_scope_invalid",
            "override must change the recommendation or explicitly scope a failed hard gate",
            status=400,
        )
    if request["outcome"] in ACCEPT_OUTCOMES and failed_gate_ids - set(
        request["overriddenGateIds"]
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_override_scope_invalid",
            "an accepting override must name every failed hard gate it bypasses",
            status=400,
            details={"missingGateIds": sorted(failed_gate_ids - set(request["overriddenGateIds"]))},
        )


def _decision_record(
    request: Mapping[str, Any], evaluation: Mapping[str, Any], sequence: int
) -> dict[str, Any]:
    policy_candidate_id = None
    if request["action"] == "override":
        identity = {
            "evaluationId": request["evaluationId"],
            "decisionId": request["decisionId"],
        }
        policy_candidate_id = f"policy-memory-{_digest_document(identity)[:24]}"
    record = {
        "schemaVersion": DECISION_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "decisionId": request["decisionId"],
        "sequence": sequence,
        "projectId": request["projectId"],
        "evaluationId": request["evaluationId"],
        "evaluationRecordDigest": request["evaluationRecordDigest"],
        "parentDecisionId": request["expectedParentDecisionId"],
        "parentDecisionRecordDigest": request["expectedParentDecisionRecordDigest"],
        "computedRecommendation": _copy(evaluation["computedRecommendation"]),
        "action": request["action"],
        "outcome": request["outcome"],
        "overriddenGateIds": _copy(request["overriddenGateIds"]),
        "rationale": request["rationale"],
        "rationaleDigest": hashlib.sha256(request["rationale"].encode("utf-8")).hexdigest(),
        "policyMemoryCandidateId": policy_candidate_id,
        "request": {
            "schemaVersion": request["schemaVersion"],
            "requestId": request["requestId"],
            "idempotencyKey": request["idempotencyKey"],
            "requestDigest": request["requestDigest"],
        },
        "authority": _copy(DECISION_AUTHORITY),
        "actorId": request["actorId"],
        "createdAt": request["createdAt"],
        "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_decision_record(record)


def validate_decision_record(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "storeVersion",
            "decisionId",
            "sequence",
            "projectId",
            "evaluationId",
            "evaluationRecordDigest",
            "parentDecisionId",
            "parentDecisionRecordDigest",
            "computedRecommendation",
            "action",
            "outcome",
            "overriddenGateIds",
            "rationale",
            "rationaleDigest",
            "policyMemoryCandidateId",
            "request",
            "authority",
            "actorId",
            "createdAt",
            "recordDigest",
        },
        "decision",
    )
    if item["schemaVersion"] != DECISION_SCHEMA_VERSION or item["storeVersion"] != STORE_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "decision schema or store version is unsupported"
        )
    for field in ("decisionId", "projectId", "evaluationId"):
        item[field] = _identifier(item[field], f"decision.{field}")
    item["sequence"] = _positive_integer(item["sequence"], "decision.sequence")
    item["evaluationRecordDigest"] = _digest(
        item["evaluationRecordDigest"], "decision.evaluationRecordDigest"
    )
    item["parentDecisionId"] = _nullable_identifier(item["parentDecisionId"], "decision.parentDecisionId")
    item["parentDecisionRecordDigest"] = _nullable_digest(
        item["parentDecisionRecordDigest"], "decision.parentDecisionRecordDigest"
    )
    if (item["parentDecisionId"] is None) != (item["parentDecisionRecordDigest"] is None):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "decision parent binding is incomplete"
        )
    recommendation = _closed(
        item["computedRecommendation"],
        {
            "schemaVersion",
            "action",
            "outcome",
            "failedHardGateIds",
            "rationale",
            "recommendationScope",
            "wholeCandidateVersionAcceptanceClaimed",
            "humanDecisionRequired",
            "computedRecommendationIsAcceptance",
        },
        "decision.computedRecommendation",
    )
    recommendation["action"] = _enum(
        recommendation["action"], RECOMMENDATION_ACTIONS, "decision.computedRecommendation.action"
    )
    recommendation["outcome"] = _enum(
        recommendation["outcome"], OUTCOMES, "decision.computedRecommendation.outcome"
    )
    recommendation["failedHardGateIds"] = _ordered_unique_ids(
        recommendation["failedHardGateIds"], "decision.computedRecommendation.failedHardGateIds", maximum=32
    )
    recommendation["rationale"] = _text(
        recommendation["rationale"], "decision.computedRecommendation.rationale", 4_000
    )
    if (
        recommendation["schemaVersion"]
        != "hapa.net-revision-value-computed-recommendation.v1"
        or recommendation["recommendationScope"]
        != "bounded-blind-candidate-scope-only"
        or recommendation["wholeCandidateVersionAcceptanceClaimed"] is not False
        or recommendation["humanDecisionRequired"] is not True
        or recommendation["computedRecommendationIsAcceptance"] is not False
    ):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "computed recommendation authority drifted"
        )
    item["computedRecommendation"] = recommendation
    item["action"] = _enum(item["action"], HUMAN_DECISION_ACTIONS, "decision.action")
    item["outcome"] = _enum(item["outcome"], OUTCOMES, "decision.outcome")
    item["overriddenGateIds"] = _ordered_unique_ids(
        item["overriddenGateIds"], "decision.overriddenGateIds", maximum=32
    )
    item["rationale"] = _text(item["rationale"], "decision.rationale", 8_000)
    item["rationaleDigest"] = _digest(item["rationaleDigest"], "decision.rationaleDigest")
    if hashlib.sha256(item["rationale"].encode("utf-8")).hexdigest() != item["rationaleDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "decision rationale digest drifted"
        )
    item["policyMemoryCandidateId"] = _nullable_identifier(
        item["policyMemoryCandidateId"], "decision.policyMemoryCandidateId"
    )
    if (item["action"] == "override") != (item["policyMemoryCandidateId"] is not None):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "override policy-memory linkage drifted"
        )
    request_identity = _closed(
        item["request"],
        {"schemaVersion", "requestId", "idempotencyKey", "requestDigest"},
        "decision.request",
    )
    if request_identity["schemaVersion"] != DECISION_REQUEST_SCHEMA_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "decision request version drifted"
        )
    for field in ("requestId", "idempotencyKey"):
        request_identity[field] = _identifier(request_identity[field], f"decision.request.{field}")
    request_identity["requestDigest"] = _digest(request_identity["requestDigest"], "decision.request.requestDigest")
    item["request"] = request_identity
    if item["authority"] != DECISION_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden", "decision authority drifted", status=403
        )
    item["actorId"] = _human_actor(item["actorId"], "decision.actorId")
    item["createdAt"] = _timestamp(item["createdAt"], "decision.createdAt")
    item["recordDigest"] = _digest(item["recordDigest"], "decision.recordDigest")
    if item["recordDigest"] != _sealed_digest(item, "recordDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "decision record digest drifted"
        )
    return item


def _policy_memory_record(
    decision: Mapping[str, Any], evaluation: Mapping[str, Any], sequence: int,
    parent: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if decision["action"] != "override" or decision["policyMemoryCandidateId"] is None:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "policy memory requires an override decision"
        )
    record = {
        "schemaVersion": POLICY_MEMORY_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "candidateId": decision["policyMemoryCandidateId"],
        "sequence": sequence,
        "parentCandidateId": parent["candidateId"] if parent else None,
        "parentCandidateRecordDigest": parent["recordDigest"] if parent else None,
        "projectId": decision["projectId"],
        "evaluationId": decision["evaluationId"],
        "evaluationRecordDigest": decision["evaluationRecordDigest"],
        "decisionId": decision["decisionId"],
        "decisionRecordDigest": decision["recordDigest"],
        "computedAction": decision["computedRecommendation"]["action"],
        "computedOutcome": decision["computedRecommendation"]["outcome"],
        "humanOutcome": decision["outcome"],
        "overriddenGateIds": _copy(decision["overriddenGateIds"]),
        "rationale": decision["rationale"],
        "rationaleDigest": decision["rationaleDigest"],
        "applicabilityScope": {
            "projectId": decision["projectId"],
            "changeScale": evaluation["changeScale"],
            "branchId": evaluation["revisionProposalBinding"]["branchId"],
            "branchRecordDigest": evaluation["revisionProposalBinding"]["branchRecordDigest"],
            "diffId": evaluation["revisionProposalBinding"]["diffId"],
            "diffRecordDigest": evaluation["revisionProposalBinding"]["diffRecordDigest"],
            "baselineVersionId": evaluation["versions"]["baseline"]["manuscriptVersionId"],
            "baselineVersionDigest": evaluation["versions"]["baseline"]["contentDigest"],
            "candidateVersionId": evaluation["versions"]["candidate"]["manuscriptVersionId"],
            "candidateVersionDigest": evaluation["versions"]["candidate"]["contentDigest"],
            "blindSessionId": evaluation["blindBinding"]["sessionId"],
            "scopeLabel": evaluation["blindBinding"]["scopeLabel"],
            "scopeStartOffset": evaluation["blindBinding"]["candidate"]["startOffset"],
            "scopeEndOffset": evaluation["blindBinding"]["candidate"]["endOffset"],
            "scopeExcerptDigest": evaluation["blindBinding"]["candidate"]["excerptDigest"],
            "readerProfileRevisionId": evaluation["readerUseBinding"]["profileRevisionId"],
            "pairedCardMeasurementId": evaluation["pairedCardMeasurement"]["measurementId"],
            "pairedCardMeasurementDigest": evaluation["pairedCardMeasurement"]["recordDigest"],
            "primaryCardId": evaluation["pairedCardMeasurement"]["cardPairs"]["primary"]["cardBinding"]["cardId"],
            "primaryCardRevisionId": evaluation["pairedCardMeasurement"]["cardPairs"]["primary"]["cardBinding"]["cardRevisionId"],
            "primaryOutputContractDigest": evaluation["pairedCardMeasurement"]["cardPairs"]["primary"]["cardBinding"]["outputContractDigest"],
            "primaryComparisonDigest": evaluation["pairedCardMeasurement"]["cardPairs"]["primary"]["comparison"]["comparisonDigest"],
            "sentinelCardId": evaluation["pairedCardMeasurement"]["cardPairs"]["sentinel"]["cardBinding"]["cardId"],
            "sentinelCardRevisionId": evaluation["pairedCardMeasurement"]["cardPairs"]["sentinel"]["cardBinding"]["cardRevisionId"],
            "sentinelOutputContractDigest": evaluation["pairedCardMeasurement"]["cardPairs"]["sentinel"]["cardBinding"]["outputContractDigest"],
            "sentinelComparisonDigest": evaluation["pairedCardMeasurement"]["cardPairs"]["sentinel"]["comparison"]["comparisonDigest"],
        },
        "truthStatus": "human-decision-not-general-policy",
        "promotionStatus": "candidate-unreviewed",
        "authority": _copy(POLICY_MEMORY_AUTHORITY),
        "actorId": decision["actorId"],
        "createdAt": decision["createdAt"],
        "recordDigest": "",
    }
    record["recordDigest"] = _sealed_digest(record, "recordDigest")
    return validate_policy_memory_record(record)


def validate_policy_memory_record(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "storeVersion",
            "candidateId",
            "sequence",
            "parentCandidateId",
            "parentCandidateRecordDigest",
            "projectId",
            "evaluationId",
            "evaluationRecordDigest",
            "decisionId",
            "decisionRecordDigest",
            "computedAction",
            "computedOutcome",
            "humanOutcome",
            "overriddenGateIds",
            "rationale",
            "rationaleDigest",
            "applicabilityScope",
            "truthStatus",
            "promotionStatus",
            "authority",
            "actorId",
            "createdAt",
            "recordDigest",
        },
        "policyMemoryCandidate",
    )
    if item["schemaVersion"] != POLICY_MEMORY_SCHEMA_VERSION or item["storeVersion"] != STORE_VERSION:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "policy-memory schema or store version is unsupported"
        )
    for field in ("candidateId", "projectId", "evaluationId", "decisionId"):
        item[field] = _identifier(item[field], f"policyMemoryCandidate.{field}")
    item["sequence"] = _positive_integer(item["sequence"], "policyMemoryCandidate.sequence")
    item["parentCandidateId"] = _nullable_identifier(
        item["parentCandidateId"], "policyMemoryCandidate.parentCandidateId"
    )
    item["parentCandidateRecordDigest"] = _nullable_digest(
        item["parentCandidateRecordDigest"], "policyMemoryCandidate.parentCandidateRecordDigest"
    )
    if (item["parentCandidateId"] is None) != (item["parentCandidateRecordDigest"] is None):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered", "policy-memory parent binding is incomplete"
        )
    for field in ("evaluationRecordDigest", "decisionRecordDigest", "rationaleDigest"):
        item[field] = _digest(item[field], f"policyMemoryCandidate.{field}")
    item["computedAction"] = _enum(
        item["computedAction"], RECOMMENDATION_ACTIONS, "policyMemoryCandidate.computedAction"
    )
    item["computedOutcome"] = _enum(
        item["computedOutcome"], OUTCOMES, "policyMemoryCandidate.computedOutcome"
    )
    item["humanOutcome"] = _enum(item["humanOutcome"], OUTCOMES, "policyMemoryCandidate.humanOutcome")
    item["overriddenGateIds"] = _ordered_unique_ids(
        item["overriddenGateIds"], "policyMemoryCandidate.overriddenGateIds", maximum=32
    )
    item["rationale"] = _text(item["rationale"], "policyMemoryCandidate.rationale", 8_000)
    if hashlib.sha256(item["rationale"].encode("utf-8")).hexdigest() != item["rationaleDigest"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "policy-memory rationale digest drifted"
        )
    scope = _closed(
        item["applicabilityScope"],
        {
            "projectId",
            "changeScale",
            "branchId",
            "branchRecordDigest",
            "diffId",
            "diffRecordDigest",
            "baselineVersionId",
            "baselineVersionDigest",
            "candidateVersionId",
            "candidateVersionDigest",
            "blindSessionId",
            "scopeLabel",
            "scopeStartOffset",
            "scopeEndOffset",
            "scopeExcerptDigest",
            "readerProfileRevisionId",
            "pairedCardMeasurementId",
            "pairedCardMeasurementDigest",
            "primaryCardId",
            "primaryCardRevisionId",
            "primaryOutputContractDigest",
            "primaryComparisonDigest",
            "sentinelCardId",
            "sentinelCardRevisionId",
            "sentinelOutputContractDigest",
            "sentinelComparisonDigest",
        },
        "policyMemoryCandidate.applicabilityScope",
    )
    for field in (
        "projectId",
        "branchId",
        "diffId",
        "baselineVersionId",
        "candidateVersionId",
        "blindSessionId",
        "readerProfileRevisionId",
        "pairedCardMeasurementId",
        "primaryCardId",
        "primaryCardRevisionId",
        "sentinelCardId",
        "sentinelCardRevisionId",
    ):
        scope[field] = _identifier(scope[field], f"policyMemoryCandidate.applicabilityScope.{field}")
    scope["changeScale"] = _enum(
        scope["changeScale"], CHANGE_SCALES, "policyMemoryCandidate.applicabilityScope.changeScale"
    )
    scope["scopeLabel"] = _text(
        scope["scopeLabel"], "policyMemoryCandidate.applicabilityScope.scopeLabel", 1_000
    )
    for field in ("scopeStartOffset", "scopeEndOffset"):
        if isinstance(scope[field], bool) or not isinstance(scope[field], int) or scope[field] < 0:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered",
                f"policyMemoryCandidate.applicabilityScope.{field} is invalid",
            )
    if scope["scopeEndOffset"] <= scope["scopeStartOffset"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_store_tampered",
            "policy-memory candidate scope must be non-empty",
        )
    for field in (
        "branchRecordDigest",
        "diffRecordDigest",
        "baselineVersionDigest",
        "candidateVersionDigest",
        "scopeExcerptDigest",
        "pairedCardMeasurementDigest",
        "primaryOutputContractDigest",
        "primaryComparisonDigest",
        "sentinelOutputContractDigest",
        "sentinelComparisonDigest",
    ):
        scope[field] = _digest(scope[field], f"policyMemoryCandidate.applicabilityScope.{field}")
    if scope["projectId"] != item["projectId"]:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_cross_project_reference", "policy-memory scope escaped its project"
        )
    item["applicabilityScope"] = scope
    if item["truthStatus"] != "human-decision-not-general-policy" or item["promotionStatus"] != "candidate-unreviewed":
        raise RevisionAcceptanceGateError(
            "revision_acceptance_truth_overclaim_forbidden",
            "override memory remains an unreviewed human policy candidate",
            status=400,
        )
    if item["authority"] != POLICY_MEMORY_AUTHORITY:
        raise RevisionAcceptanceGateError(
            "revision_acceptance_authority_forbidden", "policy-memory authority drifted", status=403
        )
    item["actorId"] = _human_actor(item["actorId"], "policyMemoryCandidate.actorId")
    item["createdAt"] = _timestamp(item["createdAt"], "policyMemoryCandidate.createdAt")
    item["recordDigest"] = _digest(item["recordDigest"], "policyMemoryCandidate.recordDigest")
    if item["recordDigest"] != _sealed_digest(item, "recordDigest"):
        raise RevisionAcceptanceGateError(
            "revision_acceptance_digest_drift", "policy-memory record digest drifted"
        )
    return item


class RevisionAcceptanceGateStore:
    """Append-only Net Revision Value, decision, and override-memory domain.

    The store consumes exact upstream records and produces a recommendation plus
    a separate human decision ledger. It never applies prose or moves a head.
    """

    def __init__(
        self,
        db: Database,
        *,
        branch_diffs: BranchDiffStore | None = None,
        paired_cards: PairedCardMeasurementExecutor | None = None,
    ):
        self.db = db
        self.blind = BlindEvaluationStore(db)
        self.branch_diffs = branch_diffs or BranchDiffStore(db)
        self.reader_profiles = ReaderProfileGovernanceStore(db)
        self.continuity = ContinuityEngineStore(db)
        self.paired_cards = paired_cards
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS net_revision_value_evaluations (
              evaluation_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              blind_session_id TEXT NOT NULL REFERENCES blind_evaluation_sessions(id),
              reader_profile_id TEXT NOT NULL,
              reader_profile_revision_id TEXT NOT NULL,
              baseline_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              candidate_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              recommendation_action TEXT NOT NULL CHECK(recommendation_action IN ('accept','reject','defer')),
              recommendation_outcome TEXT NOT NULL CHECK(recommendation_outcome IN (
                'accept','accept-with-follow-up','partial-merge','revise-experiment',
                'reject-and-roll-back','escalate-scope'
              )),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_nrv_evaluations_project
              ON net_revision_value_evaluations(project_id,created_at,evaluation_id);

            CREATE TABLE IF NOT EXISTS net_revision_value_decisions (
              decision_id TEXT PRIMARY KEY,
              evaluation_id TEXT NOT NULL REFERENCES net_revision_value_evaluations(evaluation_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_decision_id TEXT REFERENCES net_revision_value_decisions(decision_id),
              parent_decision_record_digest TEXT,
              action TEXT NOT NULL CHECK(action IN ('accept','reject','defer','override')),
              outcome TEXT NOT NULL CHECK(outcome IN (
                'accept','accept-with-follow-up','partial-merge','revise-experiment',
                'reject-and-roll-back','escalate-scope'
              )),
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(evaluation_id,sequence),
              UNIQUE(evaluation_id,idempotency_key),
              UNIQUE(parent_decision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_nrv_decisions_evaluation
              ON net_revision_value_decisions(evaluation_id,sequence);

            CREATE TABLE IF NOT EXISTS acceptance_policy_memory_candidates (
              candidate_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_candidate_id TEXT REFERENCES acceptance_policy_memory_candidates(candidate_id),
              parent_candidate_record_digest TEXT,
              evaluation_id TEXT NOT NULL REFERENCES net_revision_value_evaluations(evaluation_id),
              decision_id TEXT NOT NULL UNIQUE REFERENCES net_revision_value_decisions(decision_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,sequence),
              UNIQUE(parent_candidate_id)
            );
            CREATE INDEX IF NOT EXISTS idx_acceptance_policy_memory_project
              ON acceptance_policy_memory_candidates(project_id,sequence);

            CREATE TRIGGER IF NOT EXISTS nrv_evaluations_no_update
            BEFORE UPDATE ON net_revision_value_evaluations
            BEGIN SELECT RAISE(ABORT, 'Net Revision Value evaluations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS nrv_evaluations_no_delete
            BEFORE DELETE ON net_revision_value_evaluations
            BEGIN SELECT RAISE(ABORT, 'Net Revision Value evaluations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS nrv_decisions_no_update
            BEFORE UPDATE ON net_revision_value_decisions
            BEGIN SELECT RAISE(ABORT, 'acceptance decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS nrv_decisions_no_delete
            BEFORE DELETE ON net_revision_value_decisions
            BEGIN SELECT RAISE(ABORT, 'acceptance decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS acceptance_policy_memory_no_update
            BEFORE UPDATE ON acceptance_policy_memory_candidates
            BEGIN SELECT RAISE(ABORT, 'acceptance policy memory is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS acceptance_policy_memory_no_delete
            BEFORE DELETE ON acceptance_policy_memory_candidates
            BEGIN SELECT RAISE(ABORT, 'acceptance policy memory is append-only'); END;
            """
        )
        self.db.connection.commit()

    def _revision_proposal_binding(
        self,
        project_id: str,
        diff_id: str,
        *,
        require_current_head: bool,
    ) -> dict[str, Any]:
        try:
            diff = self.branch_diffs.get_diff(project_id, diff_id)
            if diff is None:
                raise KeyError(diff_id)
            branch = self.branch_diffs.get_branch(
                project_id, diff["branchId"], include_diffs=False
            )
            if branch is None:
                raise KeyError(diff["branchId"])
            replay = self.branch_diffs.replay_diff(project_id, diff_id)
        except (BranchDiffError, KeyError) as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_proposal_invalid",
                "the inert branch diff does not replay for this project",
                status=409,
            ) from error
        if diff["parentDiffId"] is not None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_proposal_scope_unsupported",
                "acceptance v1 requires one root branch diff with complete changed-span containment",
                status=400,
            )
        branch_head = {
            "manuscriptVersionId": branch["baseline"]["manuscriptVersionId"],
            "manuscriptDigest": branch["baseline"]["manuscriptDigest"],
        }
        if diff["acceptedHeadBinding"] != branch_head or diff["baseline"] != branch["baseline"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_proposal_invalid",
                "root branch diff baseline drifted from its exact accepted-head binding",
            )
        candidate = self.db.one(
            "SELECT accepted,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (diff["target"]["manuscriptVersionId"], project_id),
        )
        if (
            candidate is None
            or bool(candidate["accepted"])
            or candidate["content_digest"] != diff["target"]["manuscriptDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_proposal_invalid",
                "revision proposal target must remain the exact inert candidate materialization",
            )
        if require_current_head:
            head = self.db.one(
                """SELECT p.current_manuscript_version_id AS version_id,m.content_digest AS digest,
                          m.accepted AS accepted
                   FROM projects p JOIN manuscript_versions m
                     ON m.id=p.current_manuscript_version_id WHERE p.id=?""",
                (project_id,),
            )
            if (
                head is None
                or not bool(head["accepted"])
                or head["version_id"] != branch["baseline"]["manuscriptVersionId"]
                or head["digest"] != branch["baseline"]["manuscriptDigest"]
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_accepted_head_stale",
                    "the branch baseline is no longer the current accepted manuscript head",
                )
        return seal_revision_proposal_binding(
            {
                "schemaVersion": REVISION_PROPOSAL_BINDING_SCHEMA_VERSION,
                "projectId": project_id,
                "branchId": branch["branchId"],
                "branchRecordDigest": branch["recordDigest"],
                "diffId": diff["diffId"],
                "diffRecordDigest": diff["recordDigest"],
                "parentDiffId": diff["parentDiffId"],
                "parentDiffDigest": diff["parentDiffDigest"],
                "acceptedHeadVersionId": diff["acceptedHeadBinding"]["manuscriptVersionId"],
                "acceptedHeadDigest": diff["acceptedHeadBinding"]["manuscriptDigest"],
                "baselineVersionId": diff["baseline"]["manuscriptVersionId"],
                "baselineDigest": diff["baseline"]["manuscriptDigest"],
                "candidateVersionId": diff["target"]["manuscriptVersionId"],
                "candidateDigest": diff["target"]["manuscriptDigest"],
                "offsetUnit": diff["offsetUnit"],
                "changedSpans": _copy(diff["changedSpans"]),
                "changedSpansDigest": _digest_document({"items": diff["changedSpans"]}),
                "scopeDigest": _digest_document({"items": diff["scope"]}),
                "replayDocumentDigest": _digest_document(replay),
            }
        )

    def constitution_snapshot(
        self, project_id: str, *, captured_at: str | None = None
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        row = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if row is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_project_missing", "project does not exist", status=404
            )
        constitution = json_load(row["constitution_json"], {})
        if not isinstance(constitution, Mapping):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered", "project constitution is not an object"
            )
        canonical = json_dump(constitution)
        constitution_digest = _digest_document(constitution)
        project_material = {
            "projectId": row["id"],
            "projectName": row["name"],
            "projectKind": row["kind"],
            "projectStatus": row["status"],
            "projectUpdatedAt": row["updated_at"],
            "constitutionDigest": constitution_digest,
        }
        authority = constitution.get("finalAuthority")
        if not isinstance(authority, Mapping):
            authority = {}
        return seal_constitution_snapshot(
            {
                "schemaVersion": CONSTITUTION_SNAPSHOT_SCHEMA_VERSION,
                "projectId": row["id"],
                "projectName": row["name"],
                "projectKind": row["kind"],
                "projectStatus": row["status"],
                "projectUpdatedAt": row["updated_at"],
                "canonicalJson": canonical,
                "constitutionDigest": constitution_digest,
                "projectRecordDigest": _digest_document(project_material),
                "constraints": _constitution_constraints(constitution),
                "finalAuthority": {"type": authority.get("type"), "id": authority.get("id")},
                "capturedAt": captured_at or utc_now(),
                "truthStatus": "exact-project-constitution-snapshot-not-compliance-judgment",
            }
        )

    def build_constitution_checks(
        self,
        snapshot: Mapping[str, Any],
        *,
        statuses: Mapping[str, str] | None = None,
        rationales: Mapping[str, str] | None = None,
        actor_id: str = "human:author",
        checked_at: str | None = None,
    ) -> list[dict[str, Any]]:
        checked = validate_constitution_snapshot(snapshot)
        if statuses is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_constitution_coverage_incomplete",
                "constitution check statuses must be supplied explicitly",
                status=400,
            )
        statuses = dict(statuses)
        rationales = dict(rationales or {})
        constraint_ids = {
            item["constraintId"] for item in checked["constraints"]
        }
        unknown = sorted((set(statuses) | set(rationales)) - constraint_ids)
        if unknown:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_input_invalid",
                "constitution check input names constraints outside the snapshot",
                status=400,
                details={"unknownConstraintIds": unknown},
            )
        missing = sorted(constraint_ids - set(statuses))
        if missing:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_constitution_coverage_incomplete",
                "every exact constitution constraint requires an explicit human check status",
                status=400,
                details={"missingConstraintIds": missing},
            )
        now = checked_at or utc_now()
        result = []
        for constraint in checked["constraints"]:
            constraint_id = constraint["constraintId"]
            status = statuses[constraint_id]
            rationale = rationales.get(
                constraint_id,
                "The human reviewer checked this exact constitution value against the bounded candidate scope.",
            )
            result.append(
                seal_constitution_check(
                    {
                        "schemaVersion": CONSTITUTION_CHECK_SCHEMA_VERSION,
                        "checkId": f"constitution-check-{_digest_document({'constraintId': constraint_id, 'actorId': actor_id, 'checkedAt': now})[:24]}",
                        "constraintId": constraint_id,
                        "constraintDigest": constraint["constraintDigest"],
                        "status": status,
                        "rationale": rationale,
                        "actorId": actor_id,
                        "checkedAt": now,
                        "truthStatus": "human-constitution-compliance-attestation-not-canon",
                    }
                )
            )
        return result

    def _version_binding(
        self, project_id: str, version_id: str, role: str
    ) -> tuple[dict[str, Any], str]:
        row = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if row is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_version_missing",
                f"{role} manuscript version does not exist in the project",
                status=404,
            )
        binding = {
            "schemaVersion": VERSION_BINDING_SCHEMA_VERSION,
            "versionRole": role,
            "manuscriptVersionId": row["id"],
            "projectId": row["project_id"],
            "parentVersionId": row["parent_version_id"],
            "sourceDocumentId": row["source_document_id"],
            "branchName": row["branch_name"],
            "contentDigest": row["content_digest"],
            "wordCount": int(row["word_count"]),
            "changeSummary": row["change_summary"],
            "createdBy": row["created_by"],
            "acceptedAtCapture": bool(row["accepted"]),
            "createdAt": row["created_at"],
            "recordDigest": "",
        }
        binding["recordDigest"] = _sealed_digest(binding, "recordDigest")
        return validate_version_binding(binding), str(row["content"])

    def _blind_binding(self, project_id: str, session_id: str) -> dict[str, Any]:
        session = self.blind.get_session(session_id)
        if session is None or session.get("projectId") != project_id:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_blind_session_missing",
                "blind evaluation session does not exist in the project",
                status=404,
            )
        seal = session.get("seal")
        if not isinstance(seal, Mapping):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_blind_session_unsealed",
                "Net Revision Value requires a sealed blind evaluation",
                status=409,
            )
        replay = self.blind.replay(session_id)
        if not replay.get("healthy"):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_blind_integrity_failed",
                "sealed blind evaluation did not replay cleanly",
            )
        revealed = list(seal["revealedMapping"].values())
        mappings = {
            role: next(item for item in revealed if item["versionRole"] == role)
            for role in ("baseline", "candidate")
        }
        role_outcomes = {item["role"]: item for item in seal["roleOutcomes"]}
        role_inputs = []
        for role in REQUIRED_ROLES:
            result = next(item for item in session["results"] if item["role"] == role)
            assessments = {item["slot"]: item for item in result["assessments"]}
            scores_by_role: dict[str, Any] = {}
            for version_role in ("baseline", "candidate"):
                slot = next(
                    slot_name
                    for slot_name, mapping in seal["revealedMapping"].items()
                    if mapping["versionRole"] == version_role
                )
                scores_by_role[version_role] = assessments[slot]["scores"]
            outcome = role_outcomes[role]
            if (
                outcome["resultId"] != result["resultId"]
                or outcome["recordDigest"] != result["recordDigest"]
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_blind_integrity_failed",
                    "blind role result and seal outcome binding drifted",
                )
            role_inputs.append(
                validate_role_input(
                    {
                        "schemaVersion": ROLE_INPUT_SCHEMA_VERSION,
                        "role": role,
                        "resultId": result["resultId"],
                        "resultRecordDigest": result["recordDigest"],
                        "evaluatorId": result["participant"]["actorId"],
                        "participantType": result["participant"]["participantType"],
                        "preferredVersionRole": outcome["preferredVersionRole"],
                        "confidence": result["confidence"],
                        "baselineScores": scores_by_role["baseline"],
                        "candidateScores": scores_by_role["candidate"],
                    }
                )
            )
        binding = {
            "schemaVersion": BLIND_BINDING_SCHEMA_VERSION,
            "projectId": project_id,
            "sessionId": session_id,
            "publicRecordDigest": session["publicRecordDigest"],
            "secretMappingDigest": seal["secretMappingDigest"],
            "audienceProfileRevisionId": session["audienceProfileRevisionId"],
            "scopeLabel": session["scopeLabel"],
            "baseline": {
                key: mappings["baseline"][key]
                for key in (
                    "manuscriptVersionId",
                    "contentDigest",
                    "startOffset",
                    "endOffset",
                    "excerptDigest",
                )
            },
            "candidate": {
                key: mappings["candidate"][key]
                for key in (
                    "manuscriptVersionId",
                    "contentDigest",
                    "startOffset",
                    "endOffset",
                    "excerptDigest",
                )
            },
            "sealId": seal["sealId"],
            "sealDigest": seal["sealDigest"],
            "sealedAt": seal["sealedAt"],
            "sealOutcome": seal["outcome"],
            "roleInputs": role_inputs,
            "bindingDigest": "",
        }
        binding["bindingDigest"] = _sealed_digest(binding, "bindingDigest")
        return validate_blind_binding(binding)

    def _reader_use_binding(
        self, project_id: str, profile_id: str, profile_revision_id: str
    ) -> dict[str, Any]:
        try:
            proof = self.reader_profiles.require_project_use(
                project_id, profile_id, profile_revision_id, "blind-evaluation"
            )
            profile = self.reader_profiles.get_profile(
                project_id, profile_id, profile_revision_id
            )
            decision_projection = self.reader_profiles.list_use_decisions(
                project_id, profile_id
            )
        except ReaderProfileGovernanceError as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid", str(error), status=error.status
            ) from error
        blind = profile["blindEvaluationProfileBinding"]
        if blind is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid",
                "governed reader profile lacks an exact blind-evaluation profile binding",
            )
        decisions = decision_projection["items"]
        if not decisions:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid", "reader-profile use decision tail is missing"
            )
        tail = decisions[-1]
        binding = {
            "schemaVersion": READER_USE_BINDING_SCHEMA_VERSION,
            "projectId": project_id,
            "profileId": profile_id,
            "profileRevisionId": profile_revision_id,
            "profileRecordDigest": profile["recordDigest"],
            "blindProfileId": blind["profileId"],
            "blindProfileRevisionId": blind["revisionId"],
            "blindProfilePayloadDigest": blind["payloadDigest"],
            "useProof": proof,
            "decisionTailId": tail["decisionId"],
            "decisionTailRecordDigest": tail["recordDigest"],
            "decisionTailSequence": int(tail["sequence"]),
            "bindingDigest": "",
        }
        binding["bindingDigest"] = _sealed_digest(binding, "bindingDigest")
        return validate_reader_use_binding(binding)

    def build_human_continuity_review(
        self,
        project_id: str,
        blind_session_id: str,
        *,
        review_id: str | None = None,
        tickets: Sequence[Mapping[str, Any]] = (),
        coverage_status: str | None = None,
        rationale: str,
        reviewer_actor_id: str = "human:author",
        reviewed_at: str | None = None,
    ) -> dict[str, Any]:
        if coverage_status is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_continuity_coverage_required",
                "human continuity coverage status must be supplied explicitly",
                status=400,
            )
        blind = self._blind_binding(project_id, blind_session_id)
        return seal_continuity_review(
            {
                "schemaVersion": CONTINUITY_REVIEW_SCHEMA_VERSION,
                "reviewId": review_id or new_id("continuity-review"),
                "projectId": project_id,
                "candidateVersionId": blind["candidate"]["manuscriptVersionId"],
                "candidateVersionDigest": blind["candidate"]["contentDigest"],
                "scopeLabel": blind["scopeLabel"],
                "scopeStartOffset": blind["candidate"]["startOffset"],
                "scopeEndOffset": blind["candidate"]["endOffset"],
                "scopeExcerptDigest": blind["candidate"]["excerptDigest"],
                "coverageStatus": coverage_status,
                "sourceKind": "human-reviewed-candidate-scope",
                "engineBinding": None,
                "tickets": sorted(
                    [validate_continuity_ticket(ticket) for ticket in tickets],
                    key=lambda item: item["ticketId"],
                ),
                "rationale": rationale,
                "reviewerActorId": reviewer_actor_id,
                "reviewedAt": reviewed_at or utc_now(),
                "truthStatus": "human-scoped-candidate-continuity-review-not-canon",
                "authority": _copy(CONTINUITY_AUTHORITY),
            }
        )

    def build_engine_continuity_review(
        self,
        project_id: str,
        blind_session_id: str,
        model_id: str,
        revision_id: str,
        *,
        review_id: str | None = None,
        reviewed_at: str | None = None,
    ) -> dict[str, Any]:
        blind = self._blind_binding(project_id, blind_session_id)
        try:
            model = self.continuity.get(project_id, model_id, revision_id)
            replay = self.continuity.replay(project_id, model_id)
        except (ContinuityEngineError, KeyError) as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_continuity_invalid",
                "continuity engine revision did not replay",
            ) from error
        if (
            model["manuscriptVersionId"] != blind["candidate"]["manuscriptVersionId"]
            or model["manuscriptDigest"] != blind["candidate"]["contentDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_cross_version_reference",
                "continuity engine revision must bind the exact blind candidate",
                status=400,
            )
        tickets = []
        for ticket in model["tickets"]:
            projection = self.continuity.ticket_projection(ticket["ticketId"])
            tickets.append(
                seal_continuity_ticket(
                    {
                        "schemaVersion": CONTINUITY_TICKET_SCHEMA_VERSION,
                        "ticketId": ticket["ticketId"],
                        "sourceKind": "continuity-engine-ticket",
                        "sourceTicketId": ticket["ticketId"],
                        "sourceTicketDigest": ticket["ticketDigest"],
                        "sourceProjectionDigest": projection["projectionDigest"],
                        "findingClass": ticket["findingClass"],
                        "severity": ticket["severity"],
                        "currentStatus": projection["currentStatus"],
                        "summary": ticket["impact"]["summary"],
                        "truthStatus": "deterministic-continuity-engine-projection-not-canon",
                    }
                )
            )
        engine_binding = {
            "modelId": model["modelId"],
            "revisionId": model["revisionId"],
            "recordDigest": model["recordDigest"],
            "bindingDigest": model["bindingBundle"]["bindingDigest"],
            "manuscriptVersionId": model["manuscriptVersionId"],
            "manuscriptDigest": model["manuscriptDigest"],
            "replayDigest": replay["replayDigest"],
        }
        return seal_continuity_review(
            {
                "schemaVersion": CONTINUITY_REVIEW_SCHEMA_VERSION,
                "reviewId": review_id or new_id("continuity-review"),
                "projectId": project_id,
                "candidateVersionId": blind["candidate"]["manuscriptVersionId"],
                "candidateVersionDigest": blind["candidate"]["contentDigest"],
                "scopeLabel": blind["scopeLabel"],
                "scopeStartOffset": blind["candidate"]["startOffset"],
                "scopeEndOffset": blind["candidate"]["endOffset"],
                "scopeExcerptDigest": blind["candidate"]["excerptDigest"],
                "coverageStatus": "complete-for-blind-candidate-scope",
                "sourceKind": "continuity-engine-revision",
                "engineBinding": engine_binding,
                "tickets": sorted(tickets, key=lambda item: item["ticketId"]),
                "rationale": "Deterministically projected the exact continuity revision and current immutable ticket-review tails.",
                "reviewerActorId": "system:continuity-engine-replay",
                "reviewedAt": reviewed_at or utc_now(),
                "truthStatus": "deterministic-continuity-engine-replay-not-canon",
                "authority": _copy(CONTINUITY_AUTHORITY),
            }
        )

    def _card_evidence_bindings(
        self,
        project_id: str,
        protocol_run_ids: Sequence[str],
        versions: Mapping[str, Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        run_ids = sorted(set(_identifier(value, "protocolRunId") for value in protocol_run_ids))
        bindings = []
        for protocol_run_id in run_ids:
            row = self.db.one(
                """SELECT c.id AS card_run_record_id,c.run_id,c.record_json,a.project_id
                   FROM card_run_records c JOIN analysis_runs a ON a.id=c.run_id
                   WHERE c.id=?""",
                (protocol_run_id,),
            )
            if row is None:
                # Protocol run IDs normally equal card_run_records.id, but retain
                # a safe fallback for imported records that use another row ID.
                candidates = self.db.all(
                    """SELECT c.id AS card_run_record_id,c.run_id,c.record_json,a.project_id
                       FROM card_run_records c JOIN analysis_runs a ON a.id=c.run_id
                       WHERE a.project_id=?""",
                    (project_id,),
                )
                row = next(
                    (
                        candidate
                        for candidate in candidates
                        if json_load(candidate["record_json"], {}).get("protocolRunId")
                        == protocol_run_id
                    ),
                    None,
                )
            if row is None or row["project_id"] != project_id:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_card_evidence_missing",
                    "Card protocol run does not exist in the project",
                    status=404,
                )
            try:
                record = validate_card_protocol_run(json_load(row["record_json"], {}))
            except CardProtocolError as error:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_card_evidence_invalid", str(error)
                ) from error
            version_role = next(
                (
                    role
                    for role in ("baseline", "candidate")
                    if versions[role]["manuscriptVersionId"] == record["manuscriptVersionId"]
                ),
                None,
            )
            if version_role is None:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_cross_version_reference",
                    "Card evidence does not bind the exact baseline or candidate",
                    status=400,
                )
            binding = {
                "schemaVersion": CARD_EVIDENCE_SCHEMA_VERSION,
                "cardRunRecordId": row["card_run_record_id"],
                "protocolRunId": record["protocolRunId"],
                "analysisRunId": record["analysisRunId"],
                "projectId": project_id,
                "cardId": record["cardId"],
                "cardRevisionId": record["cardRevisionId"],
                "role": record["role"],
                "manuscriptVersionId": record["manuscriptVersionId"],
                "versionRole": version_role,
                "evaluationUnitId": record["evaluationUnitId"],
                "anchoredScore": record["anchoredScore"]["value"],
                "priorityScore": record["priorityScore"],
                "confidence": record["confidence"],
                "recordDigest": record["recordDigest"],
                "participantType": record["participantType"],
                "avatarParticipation": record["avatarParticipation"],
                "truthStatus": record["truthStatus"],
                "bindingDigest": "",
            }
            binding["bindingDigest"] = _sealed_digest(binding, "bindingDigest")
            bindings.append(validate_card_evidence(binding))
        return sorted(bindings, key=lambda item: item["protocolRunId"])

    def prepare_evaluation_request(
        self,
        project_id: str,
        branch_diff_id: str,
        blind_session_id: str,
        reader_profile_id: str,
        reader_profile_revision_id: str,
        continuity_review: Mapping[str, Any],
        constitution_checks: Sequence[Mapping[str, Any]],
        primary_card_id: str,
        sentinel_card_id: str,
        *,
        request_id: str | None = None,
        idempotency_key: str | None = None,
        evaluation_id: str | None = None,
        change_scale: str = "local",
        card_protocol_run_ids: Sequence[str] = (),
        actor_id: str = "system:revision-acceptance-gate",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        now = created_at or utc_now()
        resolved_evaluation_id = evaluation_id or new_id("nrv-evaluation")
        proposal = self._revision_proposal_binding(
            project_id, branch_diff_id, require_current_head=True
        )
        blind = self._blind_binding(project_id, blind_session_id)
        baseline, baseline_content = self._version_binding(
            project_id, blind["baseline"]["manuscriptVersionId"], "baseline"
        )
        candidate, candidate_content = self._version_binding(
            project_id, blind["candidate"]["manuscriptVersionId"], "candidate"
        )
        reader = self._reader_use_binding(
            project_id, reader_profile_id, reader_profile_revision_id
        )
        snapshot = self.constitution_snapshot(project_id, captured_at=now)
        versions = {"baseline": baseline, "candidate": candidate}
        if self.paired_cards is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_paired_card_unavailable",
                "candidate-capable paired Primary/Sentinel Card reasoning is not configured",
                status=409,
            )
        try:
            paired_card_measurement = self.paired_cards.execute(
                revision_proposal_binding=proposal,
                blind_binding=blind,
                versions=versions,
                contents={
                    "baseline": baseline_content,
                    "candidate": candidate_content,
                },
                constitution_snapshot=snapshot,
                primary_card_id=primary_card_id,
                sentinel_card_id=sentinel_card_id,
                change_scale=change_scale,
                requester_actor_id=snapshot["finalAuthority"]["id"],
                measurement_id=f"paired-card-{resolved_evaluation_id}",
            )
        except PairedCardMeasurementError as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_paired_card_unavailable",
                str(error),
                status=error.status,
            ) from error
        card_evidence = self._card_evidence_bindings(
            project_id, card_protocol_run_ids, versions
        )
        return build_evaluation_request(
            request_id=request_id or new_id("nrv-request"),
            idempotency_key=idempotency_key or new_id("nrv-idempotency"),
            evaluation_id=resolved_evaluation_id,
            project_id=project_id,
            change_scale=change_scale,
            revision_proposal_binding=proposal,
            blind_binding=blind,
            reader_use_binding=reader,
            baseline_version=baseline,
            candidate_version=candidate,
            continuity_review=continuity_review,
            constitution_snapshot=snapshot,
            constitution_checks=constitution_checks,
            paired_card_measurement=paired_card_measurement,
            card_evidence=card_evidence,
            actor_id=actor_id,
            created_at=now,
        )

    def _verify_reader_use_history(self, binding: Mapping[str, Any]) -> None:
        profile = self.reader_profiles.get_profile(
            binding["projectId"], binding["profileId"], binding["profileRevisionId"]
        )
        if profile["recordDigest"] != binding["profileRecordDigest"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid",
                "governed reader-profile revision digest drifted",
            )
        blind = profile["blindEvaluationProfileBinding"]
        if blind is None or (
            blind["profileId"], blind["revisionId"], blind["payloadDigest"]
        ) != (
            binding["blindProfileId"],
            binding["blindProfileRevisionId"],
            binding["blindProfilePayloadDigest"],
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid",
                "historical blind-profile binding drifted",
            )
        decisions = self.reader_profiles.list_use_decisions(
            binding["projectId"], binding["profileId"]
        )["items"]
        if len(decisions) < binding["decisionTailSequence"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid", "historical use-decision tail is missing"
            )
        tail = decisions[binding["decisionTailSequence"] - 1]
        if (
            tail["sequence"] != binding["decisionTailSequence"]
            or tail["decisionId"] != binding["decisionTailId"]
            or tail["recordDigest"] != binding["decisionTailRecordDigest"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid", "historical use-decision tail drifted"
            )
        proof = binding["useProof"]
        grant = next(
            (
                decision
                for decision in decisions[: binding["decisionTailSequence"]]
                if decision["decisionId"] == proof["grantDecisionId"]
            ),
            None,
        )
        if (
            grant is None
            or grant["recordDigest"] != proof["grantDecisionRecordDigest"]
            or grant["decisionType"] != "grant"
            or grant["profileRevisionId"] != binding["profileRevisionId"]
            or grant["purpose"] != "blind-evaluation"
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid", "historical use grant drifted"
            )
        revoked = any(
            decision["decisionType"] == "revoke"
            and decision["revokesGrantDecisionId"] == grant["decisionId"]
            for decision in decisions[: binding["decisionTailSequence"]]
        )
        if revoked:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_reader_use_invalid",
                "reader-profile use was already revoked at the bound decision tail",
            )

    def _verify_card_evidence_binding(self, binding: Mapping[str, Any]) -> None:
        row = self.db.one(
            """SELECT c.record_json,a.project_id FROM card_run_records c
               JOIN analysis_runs a ON a.id=c.run_id WHERE c.id=?""",
            (binding["cardRunRecordId"],),
        )
        if row is None or row["project_id"] != binding["projectId"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_card_evidence_missing", "sealed Card evidence row is missing"
            )
        try:
            record = validate_card_protocol_run(json_load(row["record_json"], {}))
        except CardProtocolError as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_card_evidence_invalid", str(error)
            ) from error
        expected = {
            "schemaVersion": CARD_EVIDENCE_SCHEMA_VERSION,
            "cardRunRecordId": binding["cardRunRecordId"],
            "protocolRunId": record["protocolRunId"],
            "analysisRunId": record["analysisRunId"],
            "projectId": binding["projectId"],
            "cardId": record["cardId"],
            "cardRevisionId": record["cardRevisionId"],
            "role": record["role"],
            "manuscriptVersionId": record["manuscriptVersionId"],
            "versionRole": binding["versionRole"],
            "evaluationUnitId": record["evaluationUnitId"],
            "anchoredScore": record["anchoredScore"]["value"],
            "priorityScore": record["priorityScore"],
            "confidence": record["confidence"],
            "recordDigest": record["recordDigest"],
            "participantType": record["participantType"],
            "avatarParticipation": record["avatarParticipation"],
            "truthStatus": record["truthStatus"],
            "bindingDigest": "",
        }
        expected["bindingDigest"] = _sealed_digest(expected, "bindingDigest")
        if validate_card_evidence(expected) != binding:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_card_evidence_invalid", "sealed Card evidence binding drifted"
            )

    def _verify_engine_review(
        self,
        review: Mapping[str, Any],
        blind_session_id: str,
        *,
        require_current_projection: bool,
    ) -> None:
        if review["sourceKind"] != "continuity-engine-revision":
            return
        engine = review["engineBinding"]
        if require_current_projection:
            rebuilt = self.build_engine_continuity_review(
                review["projectId"],
                blind_session_id,
                engine["modelId"],
                engine["revisionId"],
                review_id=review["reviewId"],
                reviewed_at=review["reviewedAt"],
            )
            if rebuilt != review:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_continuity_invalid",
                    "continuity engine review binding drifted before evaluation append",
                )
            return
        try:
            model = self.continuity.get(
                review["projectId"], engine["modelId"], engine["revisionId"]
            )
            replay = self.continuity.replay(review["projectId"], engine["modelId"])
        except (ContinuityEngineError, KeyError) as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_continuity_invalid",
                "historical continuity engine revision no longer replays",
            ) from error
        expected_engine = {
            "modelId": model["modelId"],
            "revisionId": model["revisionId"],
            "recordDigest": model["recordDigest"],
            "bindingDigest": model["bindingBundle"]["bindingDigest"],
            "manuscriptVersionId": model["manuscriptVersionId"],
            "manuscriptDigest": model["manuscriptDigest"],
            "replayDigest": replay["replayDigest"],
        }
        if engine != expected_engine:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_continuity_invalid",
                "historical continuity engine identity or immutable revision drifted",
            )
        model_tickets = {ticket["ticketId"]: ticket for ticket in model["tickets"]}
        if set(model_tickets) != {ticket["ticketId"] for ticket in review["tickets"]}:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_continuity_invalid",
                "historical continuity ticket coverage drifted",
            )
        for captured in review["tickets"]:
            ticket = model_tickets[captured["ticketId"]]
            if (
                captured["sourceTicketId"] != ticket["ticketId"]
                or captured["sourceTicketDigest"] != ticket["ticketDigest"]
                or captured["findingClass"] != ticket["findingClass"]
                or captured["severity"] != ticket["severity"]
                or captured["summary"] != ticket["impact"]["summary"]
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_continuity_invalid",
                    "historical continuity ticket identity drifted",
                )

    def _verify_request_bindings(
        self, request: Mapping[str, Any], *, require_current_use: bool
    ) -> tuple[str, str]:
        proposal = self._revision_proposal_binding(
            request["projectId"],
            request["revisionProposalBinding"]["diffId"],
            require_current_head=require_current_use,
        )
        if proposal != request["revisionProposalBinding"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_proposal_invalid",
                "sealed revision-proposal binding drifted",
            )
        blind = self._blind_binding(request["projectId"], request["blindBinding"]["sessionId"])
        if blind != request["blindBinding"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_blind_integrity_failed", "sealed blind binding drifted"
            )
        contents: dict[str, str] = {}
        for role in ("baseline", "candidate"):
            current, content = self._version_binding(
                request["projectId"], request["versions"][role]["manuscriptVersionId"], role
            )
            historical = request["versions"][role]
            # acceptedAtCapture is a historical observation; every immutable
            # identity/content field must still match even if a later workflow
            # changes accepted status.
            for field in set(current) - {"acceptedAtCapture", "recordDigest"}:
                if current[field] != historical[field]:
                    raise RevisionAcceptanceGateError(
                        "revision_acceptance_version_drift",
                        f"{role} manuscript binding drifted",
                    )
            contents[role] = content
        if require_current_use:
            current_reader = self._reader_use_binding(
                request["projectId"],
                request["readerUseBinding"]["profileId"],
                request["readerUseBinding"]["profileRevisionId"],
            )
            if current_reader != request["readerUseBinding"]:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_reader_use_invalid",
                    "reader-profile use decision tail changed before evaluation append",
                )
        else:
            self._verify_reader_use_history(request["readerUseBinding"])
        if require_current_use:
            current_constitution = self.constitution_snapshot(
                request["projectId"],
                captured_at=request["constitutionSnapshot"]["capturedAt"],
            )
            if current_constitution != request["constitutionSnapshot"]:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_constitution_stale",
                    "project constitution changed before evaluation append",
                )
        self._verify_engine_review(
            request["continuityReview"],
            request["blindBinding"]["sessionId"],
            require_current_projection=require_current_use,
        )
        for binding in request["cardEvidence"]:
            self._verify_card_evidence_binding(binding)
        try:
            verify_paired_card_measurement_history(
                self.db,
                request["pairedCardMeasurement"],
                revision_proposal_binding=request["revisionProposalBinding"],
                blind_binding=request["blindBinding"],
                versions=request["versions"],
                constitution_snapshot=request["constitutionSnapshot"],
                contents=contents,
            )
            if require_current_use:
                if self.paired_cards is None:
                    raise PairedCardMeasurementError(
                        "paired_card_candidate_reasoning_unavailable",
                        "candidate-capable paired Card verifier is unavailable before append",
                    )
                self.paired_cards.verify_current(request["pairedCardMeasurement"])
        except PairedCardMeasurementError as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_paired_card_invalid",
                str(error),
                status=error.status,
            ) from error
        return contents["baseline"], contents["candidate"]

    def append_evaluation(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_evaluation_request(value)
        existing = self.db.one(
            "SELECT * FROM net_revision_value_evaluations WHERE project_id=? AND idempotency_key=?",
            (request["projectId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_idempotency_conflict",
                    "evaluation idempotency key is bound to another request",
                )
            return {
                "evaluation": validate_evaluation_record(json_load(existing["record_json"], {})),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        if self.db.one(
            "SELECT evaluation_id FROM net_revision_value_evaluations WHERE evaluation_id=?",
            (request["evaluationId"],),
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_duplicate_id", "evaluationId already exists"
            )
        try:
            with self.db.transaction() as connection:
                locked_existing = connection.execute(
                    "SELECT * FROM net_revision_value_evaluations WHERE project_id=? AND idempotency_key=?",
                    (request["projectId"], request["idempotencyKey"]),
                ).fetchone()
                if locked_existing is not None:
                    if locked_existing["request_digest"] != request["requestDigest"]:
                        raise RevisionAcceptanceGateError(
                            "revision_acceptance_idempotency_conflict",
                            "evaluation idempotency key is bound to another request",
                        )
                    return {
                        "evaluation": validate_evaluation_record(
                            json_load(locked_existing["record_json"], {})
                        ),
                        "eventId": locked_existing["event_id"],
                        "idempotentReplay": True,
                    }
                if connection.execute(
                    "SELECT evaluation_id FROM net_revision_value_evaluations WHERE evaluation_id=?",
                    (request["evaluationId"],),
                ).fetchone():
                    raise RevisionAcceptanceGateError(
                        "revision_acceptance_duplicate_id", "evaluationId already exists"
                    )
                baseline_content, candidate_content = self._verify_request_bindings(
                    request, require_current_use=True
                )
                record = _evaluation_record(request, baseline_content, candidate_content)
                event_id = self.db.append_event(
                    "revision-acceptance.evaluation-appended",
                    "net-revision-value-evaluation",
                    record["evaluationId"],
                    {
                        "recordDigest": record["recordDigest"],
                        "recommendationAction": record["computedRecommendation"]["action"],
                        "recommendationOutcome": record["computedRecommendation"]["outcome"],
                        "failedHardGateIds": record["computedRecommendation"]["failedHardGateIds"],
                        "acceptedHeadMutationPerformed": False,
                        "manuscriptMutationPerformed": False,
                        "policyMutationPerformed": False,
                    },
                    actor_id=record["actorId"],
                    correlation_id=record["projectId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO net_revision_value_evaluations(
                       evaluation_id,project_id,branch_diff_id,blind_session_id,reader_profile_id,
                       reader_profile_revision_id,baseline_version_id,candidate_version_id,
                       request_id,idempotency_key,request_json,request_digest,
                       recommendation_action,recommendation_outcome,record_json,record_digest,
                       event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["evaluationId"],
                        record["projectId"],
                        record["revisionProposalBinding"]["diffId"],
                        record["blindBinding"]["sessionId"],
                        record["readerUseBinding"]["profileId"],
                        record["readerUseBinding"]["profileRevisionId"],
                        record["versions"]["baseline"]["manuscriptVersionId"],
                        record["versions"]["candidate"]["manuscriptVersionId"],
                        request["requestId"],
                        request["idempotencyKey"],
                        json_dump(request),
                        request["requestDigest"],
                        record["computedRecommendation"]["action"],
                        record["computedRecommendation"]["outcome"],
                        json_dump(record),
                        record["recordDigest"],
                        event_id,
                        record["actorId"],
                        record["createdAt"],
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_append_race",
                "evaluation append lost an optimistic concurrency race",
            ) from error
        return {"evaluation": _copy(record), "eventId": event_id, "idempotentReplay": False}

    def get_evaluation(self, project_id: str, evaluation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM net_revision_value_evaluations WHERE project_id=? AND evaluation_id=?",
            (_identifier(project_id, "projectId"), _identifier(evaluation_id, "evaluationId")),
        )
        if row is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_evaluation_missing", "evaluation does not exist", status=404
            )
        return validate_evaluation_record(json_load(row["record_json"], {}))

    def list_evaluations(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_project_missing", "project does not exist", status=404
            )
        items = [
            validate_evaluation_record(json_load(row["record_json"], {}))
            for row in self.db.all(
                "SELECT record_json FROM net_revision_value_evaluations WHERE project_id=? ORDER BY created_at,evaluation_id",
                (project_id,),
            )
        ]
        return {"projectId": project_id, "count": len(items), "items": items}

    @staticmethod
    def _decision_request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": record["request"]["schemaVersion"],
            "requestId": record["request"]["requestId"],
            "idempotencyKey": record["request"]["idempotencyKey"],
            "decisionId": record["decisionId"],
            "projectId": record["projectId"],
            "evaluationId": record["evaluationId"],
            "evaluationRecordDigest": record["evaluationRecordDigest"],
            "expectedParentDecisionId": record["parentDecisionId"],
            "expectedParentDecisionRecordDigest": record["parentDecisionRecordDigest"],
            "action": record["action"],
            "outcome": record["outcome"],
            "overriddenGateIds": _copy(record["overriddenGateIds"]),
            "rationale": record["rationale"],
            "authority": _copy(record["authority"]),
            "actorId": record["actorId"],
            "createdAt": record["createdAt"],
            "requestDigest": record["request"]["requestDigest"],
        }

    def append_decision(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_decision_request(value)
        evaluation = self.get_evaluation(request["projectId"], request["evaluationId"])
        if evaluation["recordDigest"] != request["evaluationRecordDigest"]:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_decision_stale",
                "decision does not bind the exact evaluation record",
            )
        _validate_decision_against_evaluation(request, evaluation)
        existing = self.db.one(
            "SELECT * FROM net_revision_value_decisions WHERE evaluation_id=? AND idempotency_key=?",
            (request["evaluationId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request["requestDigest"]:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_idempotency_conflict",
                    "decision idempotency key is bound to another request",
                )
            decision = validate_decision_record(json_load(existing["record_json"], {}))
            memory_row = self.db.one(
                "SELECT record_json FROM acceptance_policy_memory_candidates WHERE decision_id=?",
                (decision["decisionId"],),
            )
            memory = (
                validate_policy_memory_record(json_load(memory_row["record_json"], {}))
                if memory_row
                else None
            )
            return {
                "decision": decision,
                "policyMemoryCandidate": memory,
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }
        try:
            with self.db.transaction() as connection:
                tail_row = connection.execute(
                    "SELECT * FROM net_revision_value_decisions WHERE evaluation_id=? ORDER BY sequence DESC LIMIT 1",
                    (request["evaluationId"],),
                ).fetchone()
                expected_parent = (
                    (tail_row["decision_id"], tail_row["record_digest"])
                    if tail_row
                    else (None, None)
                )
                if (
                    request["expectedParentDecisionId"],
                    request["expectedParentDecisionRecordDigest"],
                ) != expected_parent:
                    raise StaleAcceptanceDecisionError()
                sequence = int(tail_row["sequence"]) + 1 if tail_row else 1
                decision = _decision_record(request, evaluation, sequence)
                event_id = self.db.append_event(
                    "revision-acceptance.human-decision-appended",
                    "net-revision-value-evaluation",
                    decision["evaluationId"],
                    {
                        "decisionId": decision["decisionId"],
                        "sequence": sequence,
                        "action": decision["action"],
                        "outcome": decision["outcome"],
                        "recordDigest": decision["recordDigest"],
                        "policyMemoryCandidateId": decision["policyMemoryCandidateId"],
                        "acceptedHeadMutationPerformed": False,
                        "manuscriptMutationPerformed": False,
                    },
                    actor_id=decision["actorId"],
                    causation_id=decision["parentDecisionId"],
                    correlation_id=decision["projectId"],
                    connection=connection,
                )
                connection.execute(
                    """INSERT INTO net_revision_value_decisions(
                       decision_id,evaluation_id,project_id,sequence,parent_decision_id,
                       parent_decision_record_digest,action,outcome,idempotency_key,
                       request_digest,record_json,record_digest,event_id,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        decision["decisionId"],
                        decision["evaluationId"],
                        decision["projectId"],
                        decision["sequence"],
                        decision["parentDecisionId"],
                        decision["parentDecisionRecordDigest"],
                        decision["action"],
                        decision["outcome"],
                        request["idempotencyKey"],
                        request["requestDigest"],
                        json_dump(decision),
                        decision["recordDigest"],
                        event_id,
                        decision["actorId"],
                        decision["createdAt"],
                    ),
                )
                memory = None
                if decision["action"] == "override":
                    memory_tail_row = connection.execute(
                        "SELECT record_json FROM acceptance_policy_memory_candidates WHERE project_id=? ORDER BY sequence DESC LIMIT 1",
                        (decision["projectId"],),
                    ).fetchone()
                    memory_parent = (
                        validate_policy_memory_record(json_load(memory_tail_row["record_json"], {}))
                        if memory_tail_row
                        else None
                    )
                    memory_sequence = memory_parent["sequence"] + 1 if memory_parent else 1
                    memory = _policy_memory_record(
                        decision, evaluation, memory_sequence, memory_parent
                    )
                    memory_event_id = self.db.append_event(
                        "revision-acceptance.policy-memory-candidate-appended",
                        "team-policy-memory-candidate",
                        memory["candidateId"],
                        {
                            "evaluationId": memory["evaluationId"],
                            "decisionId": memory["decisionId"],
                            "recordDigest": memory["recordDigest"],
                            "truthStatus": memory["truthStatus"],
                            "activePolicyMutationPerformed": False,
                        },
                        actor_id=memory["actorId"],
                        causation_id=memory["decisionId"],
                        correlation_id=memory["projectId"],
                        connection=connection,
                    )
                    connection.execute(
                        """INSERT INTO acceptance_policy_memory_candidates(
                           candidate_id,project_id,sequence,parent_candidate_id,
                           parent_candidate_record_digest,evaluation_id,decision_id,
                           record_json,record_digest,event_id,actor_id,created_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            memory["candidateId"],
                            memory["projectId"],
                            memory["sequence"],
                            memory["parentCandidateId"],
                            memory["parentCandidateRecordDigest"],
                            memory["evaluationId"],
                            memory["decisionId"],
                            json_dump(memory),
                            memory["recordDigest"],
                            memory_event_id,
                            memory["actorId"],
                            memory["createdAt"],
                        ),
                    )
        except sqlite3.IntegrityError as error:
            raise StaleAcceptanceDecisionError(
                "acceptance decision or policy-memory append lost a concurrency race"
            ) from error
        return {
            "decision": _copy(decision),
            "policyMemoryCandidate": _copy(memory),
            "eventId": event_id,
            "idempotentReplay": False,
        }

    def list_decisions(self, project_id: str, evaluation_id: str) -> dict[str, Any]:
        evaluation = self.get_evaluation(project_id, evaluation_id)
        items = [
            validate_decision_record(json_load(row["record_json"], {}))
            for row in self.db.all(
                "SELECT record_json FROM net_revision_value_decisions WHERE evaluation_id=? ORDER BY sequence",
                (evaluation_id,),
            )
        ]
        return {
            "projectId": project_id,
            "evaluationId": evaluation_id,
            "count": len(items),
            "items": items,
            "effectiveDecision": _copy(items[-1]) if items else None,
            "computedRecommendation": _copy(evaluation["computedRecommendation"]),
        }

    def list_policy_memory(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        items = [
            validate_policy_memory_record(json_load(row["record_json"], {}))
            for row in self.db.all(
                "SELECT record_json FROM acceptance_policy_memory_candidates WHERE project_id=? ORDER BY sequence",
                (project_id,),
            )
        ]
        return {
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "activePolicyChanges": 0,
            "truthBoundary": "append-only-human-override-rationales-await-separate-policy-review",
        }

    def replay(self, project_id: str, evaluation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM net_revision_value_evaluations WHERE project_id=? AND evaluation_id=?",
            (_identifier(project_id, "projectId"), _identifier(evaluation_id, "evaluationId")),
        )
        if row is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_evaluation_missing", "evaluation does not exist", status=404
            )
        request = validate_evaluation_request(json_load(row["request_json"], {}))
        stored = validate_evaluation_record(json_load(row["record_json"], {}))
        if (
            row["request_digest"] != request["requestDigest"]
            or row["record_digest"] != stored["recordDigest"]
            or row["branch_diff_id"] != stored["revisionProposalBinding"]["diffId"]
            or row["baseline_version_id"]
            != stored["revisionProposalBinding"]["baselineVersionId"]
            or row["candidate_version_id"]
            != stored["revisionProposalBinding"]["candidateVersionId"]
        ):
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered", "evaluation row digest columns drifted"
            )
        baseline_content, candidate_content = self._verify_request_bindings(
            request, require_current_use=False
        )
        rebuilt = _evaluation_record(request, baseline_content, candidate_content)
        if rebuilt != stored:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_store_tampered", "evaluation deterministic replay drifted"
            )
        decision_rows = self.db.all(
            "SELECT * FROM net_revision_value_decisions WHERE evaluation_id=? ORDER BY sequence",
            (evaluation_id,),
        )
        decisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        policy_ids = []
        for expected_sequence, decision_row in enumerate(decision_rows, start=1):
            decision = validate_decision_record(json_load(decision_row["record_json"], {}))
            if (
                decision_row["record_digest"] != decision["recordDigest"]
                or decision["sequence"] != expected_sequence
                or (decision["parentDecisionId"], decision["parentDecisionRecordDigest"])
                != (parent_id, parent_digest)
                or decision["computedRecommendation"] != stored["computedRecommendation"]
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_store_tampered", "human decision chain drifted"
                )
            decision_request = validate_decision_request(
                self._decision_request_from_record(decision)
            )
            _validate_decision_against_evaluation(decision_request, stored)
            if _decision_record(decision_request, stored, expected_sequence) != decision:
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_store_tampered", "human decision replay drifted"
                )
            if decision["policyMemoryCandidateId"]:
                memory_row = self.db.one(
                    "SELECT * FROM acceptance_policy_memory_candidates WHERE candidate_id=? AND decision_id=?",
                    (decision["policyMemoryCandidateId"], decision["decisionId"]),
                )
                if memory_row is None:
                    raise RevisionAcceptanceGateError(
                        "revision_acceptance_store_tampered", "override rationale memory is missing"
                    )
                memory = validate_policy_memory_record(json_load(memory_row["record_json"], {}))
                parent = None
                if memory["parentCandidateId"]:
                    parent_row = self.db.one(
                        "SELECT record_json FROM acceptance_policy_memory_candidates WHERE candidate_id=?",
                        (memory["parentCandidateId"],),
                    )
                    if parent_row is None:
                        raise RevisionAcceptanceGateError(
                            "revision_acceptance_store_tampered", "policy-memory parent is missing"
                        )
                    parent = validate_policy_memory_record(json_load(parent_row["record_json"], {}))
                if _policy_memory_record(decision, stored, memory["sequence"], parent) != memory:
                    raise RevisionAcceptanceGateError(
                        "revision_acceptance_store_tampered", "override policy-memory replay drifted"
                    )
                policy_ids.append(memory["candidateId"])
            elif self.db.one(
                "SELECT candidate_id FROM acceptance_policy_memory_candidates WHERE decision_id=?",
                (decision["decisionId"],),
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_store_tampered", "non-override decision has policy memory"
                )
            parent_id, parent_digest = decision["decisionId"], decision["recordDigest"]
            decisions.append(decision)
        replay = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "evaluationId": evaluation_id,
            "evaluationRecordDigest": stored["recordDigest"],
            "computedRecommendation": _copy(stored["computedRecommendation"]),
            "decisionCount": len(decisions),
            "decisionRecordDigests": [item["recordDigest"] for item in decisions],
            "effectiveDecisionId": decisions[-1]["decisionId"] if decisions else None,
            "effectiveOutcome": decisions[-1]["outcome"] if decisions else None,
            "policyMemoryCandidateIds": sorted(policy_ids),
            "deterministic": True,
            "ledgerRowsChanged": 0,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "policyMutationPerformed": False,
            "replayDigest": "",
        }
        replay["replayDigest"] = _sealed_digest(replay, "replayDigest")
        return replay

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise RevisionAcceptanceGateError(
                "revision_acceptance_project_missing", "project does not exist", status=404
            )
        evaluations = self.db.all(
            "SELECT evaluation_id FROM net_revision_value_evaluations WHERE project_id=? ORDER BY created_at,evaluation_id",
            (project_id,),
        )
        replays = [self.replay(project_id, row["evaluation_id"]) for row in evaluations]
        memory_rows = self.db.all(
            "SELECT record_json FROM acceptance_policy_memory_candidates WHERE project_id=? ORDER BY sequence",
            (project_id,),
        )
        parent_id = None
        parent_digest = None
        memories = []
        for expected_sequence, row in enumerate(memory_rows, start=1):
            memory = validate_policy_memory_record(json_load(row["record_json"], {}))
            if (
                memory["sequence"] != expected_sequence
                or (memory["parentCandidateId"], memory["parentCandidateRecordDigest"])
                != (parent_id, parent_digest)
            ):
                raise RevisionAcceptanceGateError(
                    "revision_acceptance_store_tampered", "project policy-memory chain drifted"
                )
            parent_id, parent_digest = memory["candidateId"], memory["recordDigest"]
            memories.append(memory)
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "evaluationCount": len(replays),
            "evaluationReplayDigests": [item["replayDigest"] for item in replays],
            "decisionCount": sum(item["decisionCount"] for item in replays),
            "policyMemoryCandidateCount": len(memories),
            "policyMemoryHeadId": memories[-1]["candidateId"] if memories else None,
            "policyMemoryHeadRecordDigest": memories[-1]["recordDigest"] if memories else None,
            "deterministic": True,
            "repairRequired": False,
            "ledgerRowsChanged": 0,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "policyMutationPerformed": False,
            "recoveryDigest": "",
        }
        result["recoveryDigest"] = _sealed_digest(result, "recoveryDigest")
        return result
