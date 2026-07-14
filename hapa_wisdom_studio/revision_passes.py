from __future__ import annotations

import copy
from datetime import datetime
import hashlib
import re
from typing import Any, Mapping, Sequence

from .db import json_dump


POLICY_SCHEMA_VERSION = "hapa.revision-pass-policy.v1"
REQUEST_SCHEMA_VERSION = "hapa.revision-pass-gate-request.v1"
EXCEPTION_SCHEMA_VERSION = "hapa.revision-pass-exception.v1"
DECISION_SCHEMA_VERSION = "hapa.revision-pass-decision.v1"
RESULT_SCHEMA_VERSION = "hapa.revision-pass-gate-result.v1"

TRUTH_BOUNDARY = (
    "Deterministic revision-pass policy only. Every outcome is proposal/defer/block metadata; "
    "no acceptance, canon promotion, accepted-head or manuscript mutation, external mutation, "
    "provider inference, or Avatar participation occurred."
)

HEX_64 = re.compile(r"^[a-f0-9]{64}$")
NON_HUMAN_ACTOR_PREFIXES = (
    "agent:",
    "avatar:",
    "model:",
    "provider:",
    "role-template:",
    "system:",
)

SHARED_OPERATIONS = ("propose", "branch", "annotate")

# This tuple is the policy. Its order is intentionally explicit and frozen so a
# caller cannot relabel a micro edit as macro work or silently skip a pass.
CANONICAL_PASSES: tuple[dict[str, Any], ...] = (
    {
        "passId": "macro-architecture",
        "ordinal": 1,
        "scale": "macro",
        "purpose": "Premise, governing contracts, whole-story arcs, and world systems.",
        "allowedTargetTypes": [
            "ProjectConstitution", "Manuscript", "Book", "PlotArc", "CharacterArc",
            "GenreContract", "WorldSystem",
        ],
        "allowedOperations": [
            *SHARED_OPERATIONS, "architecture-proposal", "resequence-proposal",
            "split-proposal", "merge-proposal",
        ],
    },
    {
        "passId": "story-sequence",
        "ordinal": 2,
        "scale": "meso",
        "purpose": "Part, chapter, sequence, plot-point, timeline, and promise ordering.",
        "allowedTargetTypes": [
            "Part", "Chapter", "Sequence", "PlotPoint", "TimelineEvent", "PromiseThread",
        ],
        "allowedOperations": [
            *SHARED_OPERATIONS, "sequence-proposal", "resequence-proposal",
            "split-proposal", "merge-proposal",
        ],
    },
    {
        "passId": "scene-design",
        "ordinal": 3,
        "scale": "local",
        "purpose": "Scene causality, choices, state changes, and relationship or knowledge state.",
        "allowedTargetTypes": ["Scene", "SceneCard", "CharacterState", "RelationshipState", "KnowledgeState"],
        "allowedOperations": [
            *SHARED_OPERATIONS, "scene-proposal", "resequence-proposal",
            "split-proposal", "merge-proposal",
        ],
    },
    {
        "passId": "beat-dynamics",
        "ordinal": 4,
        "scale": "local",
        "purpose": "Beat-level action, pressure, turn, decision, and residue.",
        "allowedTargetTypes": ["Beat"],
        "allowedOperations": [*SHARED_OPERATIONS, "beat-proposal", "modular-patch"],
    },
    {
        "passId": "prose-shaping",
        "ordinal": 5,
        "scale": "micro",
        "purpose": "Paragraph and bounded source-span flow, emphasis, clarity, and voice.",
        "allowedTargetTypes": ["Paragraph", "SourceSpan"],
        "allowedOperations": [*SHARED_OPERATIONS, "prose-proposal", "modular-patch"],
    },
    {
        "passId": "line-proof",
        "ordinal": 6,
        "scale": "micro",
        "purpose": "Sentence and phrase copyediting or proofing after higher-order choices settle.",
        "allowedTargetTypes": ["Sentence", "Phrase"],
        "allowedOperations": [
            *SHARED_OPERATIONS, "modular-patch", "copyedit-proposal", "proofread-proposal",
        ],
    },
)

SAFE_OPERATIONS = frozenset(
    operation
    for pass_definition in CANONICAL_PASSES
    for operation in pass_definition["allowedOperations"]
)
NEVER_AUTHORIZED_OPERATIONS = frozenset(
    {
        "accept",
        "partially-accept",
        "apply",
        "merge-to-accepted-head",
        "overwrite",
        "delete-history",
        "promote-canon",
        "external-mutation",
        "invoke-avatar",
    }
)
KNOWN_OPERATIONS = SAFE_OPERATIONS | NEVER_AUTHORIZED_OPERATIONS

DEFERRAL_POLICY = {
    "finerPassSuggestions": "append-deferred-decision",
    "coarserPassSuggestions": "fail-closed",
    "neverSilentlyDiscard": True,
}
EXCEPTION_POLICY = {
    "crossPassRequiresHumanExperiment": True,
    "dangerousOperationsOverrideable": False,
    "acceptanceAuthorityGranted": False,
}


class RevisionPassPolicyError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _without_digest(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    return {key: _copy(item) for key, item in value.items() if key != field}


def _exact_object(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must match its closed schema",
            status=400,
        )
    return value


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must be a non-empty string",
            status=400,
        )
    if len(value) > 8_000:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} is too long",
            status=400,
        )
    return value


def _identifier(value: Any, path: str) -> str:
    result = _text(value, path)
    if len(result) > 300:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} is too long",
            status=400,
        )
    return result


def _sha256(value: Any, path: str) -> str:
    result = _text(value, path)
    if not HEX_64.fullmatch(result):
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must be a lowercase SHA-256 digest",
            status=400,
        )
    return result


def _optional_sha256(value: Any, path: str) -> str | None:
    if value is None:
        return None
    return _sha256(value, path)


def _timestamp(value: Any, path: str) -> tuple[str, datetime]:
    text = _text(value, path)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must be an ISO date-time",
            status=400,
        ) from error
    if parsed.tzinfo is None:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must include a timezone",
            status=400,
        )
    return text, parsed


def _strings(value: Any, path: str, *, minimum: int = 0) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must be an array with at least {minimum} item(s)",
            status=400,
        )
    result = [_text(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path} must not contain duplicates",
            status=400,
        )
    return result


def _policy_authority() -> dict[str, Any]:
    return {
        "truthStatus": "deterministic-policy",
        "proposalOnly": True,
        "acceptanceImplied": False,
        "canonMutationPerformed": False,
        "acceptedHeadMutationPerformed": False,
        "manuscriptMutationPerformed": False,
        "externalMutationPerformed": False,
        "providerInference": "not-invoked",
        "avatarParticipation": "not-invoked",
    }


def _decision_authority(status: str) -> dict[str, Any]:
    dispositions = {
        "eligible-proposal": "eligible-proposal-record",
        "deferred": "deferred-suggestion-record",
        "blocked": "blocked-policy-record",
        "exception-proposal": "bounded-experiment-proposal-record",
    }
    return {
        "disposition": dispositions[status],
        **_policy_authority(),
        "truthStatus": "deterministic-policy-decision",
    }


def build_revision_pass_policy(
    *,
    policy_id: str,
    project_id: str,
    base_version_id: str,
    base_version_digest: str,
) -> dict[str, Any]:
    policy = {
        "schemaVersion": POLICY_SCHEMA_VERSION,
        "policyId": _identifier(policy_id, "policyId"),
        "projectId": _identifier(project_id, "projectId"),
        "baseVersionId": _identifier(base_version_id, "baseVersionId"),
        "baseVersionDigest": _sha256(base_version_digest, "baseVersionDigest"),
        "passOrder": _copy(list(CANONICAL_PASSES)),
        "deferralPolicy": _copy(DEFERRAL_POLICY),
        "exceptionPolicy": _copy(EXCEPTION_POLICY),
        "authority": _policy_authority(),
    }
    policy["policyDigest"] = _digest(policy)
    return validate_revision_pass_policy(policy)


def validate_revision_pass_policy(value: Mapping[str, Any]) -> dict[str, Any]:
    policy = _copy(value)
    _exact_object(
        policy,
        "revision-pass policy",
        {
            "schemaVersion", "policyId", "projectId", "baseVersionId", "baseVersionDigest",
            "passOrder", "deferralPolicy", "exceptionPolicy", "authority", "policyDigest",
        },
    )
    if policy["schemaVersion"] != POLICY_SCHEMA_VERSION:
        raise RevisionPassPolicyError("revision_pass_input_invalid", "revision-pass policy schemaVersion is unsupported", status=400)
    for field in ("policyId", "projectId", "baseVersionId"):
        _identifier(policy[field], field)
    _sha256(policy["baseVersionDigest"], "baseVersionDigest")
    _sha256(policy["policyDigest"], "policyDigest")
    if policy["passOrder"] != list(CANONICAL_PASSES):
        raise RevisionPassPolicyError("revision_pass_policy_drift", "revision-pass order, scopes, or operations drifted", status=409)
    if policy["deferralPolicy"] != DEFERRAL_POLICY or policy["exceptionPolicy"] != EXCEPTION_POLICY:
        raise RevisionPassPolicyError("revision_pass_policy_drift", "revision-pass safety policy drifted", status=409)
    if policy["authority"] != _policy_authority():
        raise RevisionPassPolicyError("revision_pass_policy_drift", "revision-pass authority boundary drifted", status=409)
    if _digest(_without_digest(policy, "policyDigest")) != policy["policyDigest"]:
        raise RevisionPassPolicyError("revision_pass_digest_mismatch", "revision-pass policy digest does not replay", status=409)
    return policy


def _pass_maps(policy: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_id = {item["passId"]: item for item in policy["passOrder"]}
    by_target: dict[str, dict[str, Any]] = {}
    for item in policy["passOrder"]:
        for target_type in item["allowedTargetTypes"]:
            if target_type in by_target:
                raise RevisionPassPolicyError("revision_pass_policy_drift", f"target type {target_type} belongs to more than one pass")
            by_target[target_type] = item
    return by_id, by_target


def _validate_target(value: Any, path: str, target_types: set[str]) -> dict[str, Any]:
    target = _exact_object(value, path, {"targetType", "targetId", "targetDigest"})
    if target["targetType"] not in target_types:
        raise RevisionPassPolicyError(
            "revision_pass_input_invalid",
            f"{path}.targetType is unsupported",
            status=400,
        )
    _identifier(target["targetId"], f"{path}.targetId")
    _sha256(target["targetDigest"], f"{path}.targetDigest")
    return target


def _validate_exception(
    value: Any,
    path: str,
    *,
    action: Mapping[str, Any],
    evaluated_at: datetime,
    target_types: set[str],
) -> dict[str, Any] | None:
    if value is None:
        return None
    exception = _exact_object(
        value,
        path,
        {
            "schemaVersion", "exceptionId", "experimentId", "hypothesis", "boundedTarget",
            "operation", "expiresAt", "stopRule", "authorizedBy", "authorizedAt",
        },
    )
    if exception["schemaVersion"] != EXCEPTION_SCHEMA_VERSION:
        raise RevisionPassPolicyError("revision_pass_exception_invalid", f"{path}.schemaVersion is unsupported", status=400)
    for field in ("exceptionId", "experimentId"):
        _identifier(exception[field], f"{path}.{field}")
    _text(exception["hypothesis"], f"{path}.hypothesis")
    _text(exception["stopRule"], f"{path}.stopRule")
    target = _validate_target(exception["boundedTarget"], f"{path}.boundedTarget", target_types)
    if target != action["target"]:
        raise RevisionPassPolicyError("revision_pass_exception_invalid", f"{path} is not bounded to the requested target", status=409)
    if exception["operation"] != action["operation"]:
        raise RevisionPassPolicyError("revision_pass_exception_invalid", f"{path} does not authorize the requested operation", status=409)
    authorized = _exact_object(exception["authorizedBy"], f"{path}.authorizedBy", {"actorId", "actorType"})
    actor_id = _identifier(authorized["actorId"], f"{path}.authorizedBy.actorId")
    if authorized["actorType"] != "human" or actor_id.lower().startswith(NON_HUMAN_ACTOR_PREFIXES):
        raise RevisionPassPolicyError("revision_pass_exception_invalid", f"{path} requires an explicit human actor", status=403)
    _, authorized_at = _timestamp(exception["authorizedAt"], f"{path}.authorizedAt")
    _, expires_at = _timestamp(exception["expiresAt"], f"{path}.expiresAt")
    if authorized_at > evaluated_at:
        raise RevisionPassPolicyError("revision_pass_exception_invalid", f"{path} was authorized after this evaluation", status=409)
    if expires_at <= evaluated_at or expires_at <= authorized_at:
        raise RevisionPassPolicyError("revision_pass_exception_expired", f"{path} is expired or has no valid window", status=409)
    return exception


def _validate_suggestion(
    value: Any,
    path: str,
    *,
    evaluated_at: datetime,
    target_types: set[str],
) -> dict[str, Any]:
    suggestion = _exact_object(value, path, {"actionId", "target", "operation", "summary", "exception"})
    _identifier(suggestion["actionId"], f"{path}.actionId")
    _validate_target(suggestion["target"], f"{path}.target", target_types)
    if suggestion["operation"] not in KNOWN_OPERATIONS:
        raise RevisionPassPolicyError("revision_pass_input_invalid", f"{path}.operation is unsupported", status=400)
    _text(suggestion["summary"], f"{path}.summary")
    _validate_exception(
        suggestion["exception"],
        f"{path}.exception",
        action=suggestion,
        evaluated_at=evaluated_at,
        target_types=target_types,
    )
    return suggestion


def validate_revision_pass_request(
    value: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    policy = validate_revision_pass_policy(policy)
    request = _copy(value)
    _exact_object(
        request,
        "revision-pass request",
        {
            "schemaVersion", "evaluationId", "transactionId", "projectId", "baseVersionId",
            "baseVersionDigest", "policyDigest", "currentPassId", "boundedAction",
            "allowedOperations", "protectedInvariants", "rollbackReference", "owner", "status",
            "evaluatedAt", "previousDecisionDigest", "suggestions",
        },
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise RevisionPassPolicyError("revision_pass_input_invalid", "revision-pass request schemaVersion is unsupported", status=400)
    for field in ("evaluationId", "transactionId", "projectId", "baseVersionId", "rollbackReference", "owner"):
        _identifier(request[field], field)
    _text(request["boundedAction"], "boundedAction")
    _sha256(request["baseVersionDigest"], "baseVersionDigest")
    _sha256(request["policyDigest"], "policyDigest")
    _optional_sha256(request["previousDecisionDigest"], "previousDecisionDigest")
    if request["status"] != "proposed":
        raise RevisionPassPolicyError(
            "revision_pass_authority_exceeded",
            "revision-pass evaluation accepts only proposal-state transactions",
            status=409,
        )
    allowed_operations = _strings(request["allowedOperations"], "allowedOperations", minimum=1)
    if any(item not in KNOWN_OPERATIONS for item in allowed_operations):
        raise RevisionPassPolicyError("revision_pass_input_invalid", "allowedOperations contains an unsupported operation", status=400)
    _strings(request["protectedInvariants"], "protectedInvariants", minimum=1)
    _, evaluated_at = _timestamp(request["evaluatedAt"], "evaluatedAt")
    by_id, by_target = _pass_maps(policy)
    if request["currentPassId"] not in by_id:
        raise RevisionPassPolicyError("revision_pass_input_invalid", "currentPassId is unsupported", status=400)
    suggestions = request["suggestions"]
    if not isinstance(suggestions, list) or not 1 <= len(suggestions) <= 100:
        raise RevisionPassPolicyError("revision_pass_input_invalid", "suggestions must contain from 1 to 100 items", status=400)
    for index, suggestion in enumerate(suggestions):
        _validate_suggestion(
            suggestion,
            f"suggestions[{index}]",
            evaluated_at=evaluated_at,
            target_types=set(by_target),
        )
    action_ids = [item["actionId"] for item in suggestions]
    if len(action_ids) != len(set(action_ids)):
        raise RevisionPassPolicyError("revision_pass_input_invalid", "suggestion action IDs must be unique", status=400)
    return request


def _validate_current_head(value: Mapping[str, Any]) -> dict[str, Any]:
    head = _copy(value)
    _exact_object(head, "current accepted head", {"projectId", "versionId", "digest"})
    _identifier(head["projectId"], "current accepted head.projectId")
    _identifier(head["versionId"], "current accepted head.versionId")
    _sha256(head["digest"], "current accepted head.digest")
    return head


def _decision_id(evaluation_id: str, action_id: str, previous_digest: str | None) -> str:
    seed = {"evaluationId": evaluation_id, "actionId": action_id, "previousDecisionDigest": previous_digest}
    return f"revision-pass-decision-{_digest(seed)[:24]}"


def _classify(
    suggestion: Mapping[str, Any],
    *,
    current_pass: Mapping[str, Any],
    target_pass: Mapping[str, Any],
    transaction_operations: set[str],
) -> tuple[str, list[str], str | None]:
    operation = suggestion["operation"]
    exception = suggestion["exception"]
    if operation in NEVER_AUTHORIZED_OPERATIONS:
        return "blocked", ["operation-never-authorized"], None

    operation_in_transaction = operation in transaction_operations
    if exception is not None and operation_in_transaction:
        reasons = ["human-bounded-exception", "experiment-proposal-only"]
        if target_pass["ordinal"] != current_pass["ordinal"]:
            reasons.append("cross-pass-experiment")
        elif operation not in current_pass["allowedOperations"]:
            reasons.append("operation-exception")
        else:
            reasons.append("exception-recorded")
        return "exception-proposal", reasons, None

    if target_pass["ordinal"] > current_pass["ordinal"]:
        reasons = ["future-finer-pass", "suggestion-preserved"]
        if operation not in target_pass["allowedOperations"]:
            reasons.append("operation-not-native-to-target-pass")
        if not operation_in_transaction:
            reasons.append("requires-future-transaction-authorization")
        return "deferred", reasons, target_pass["passId"]

    if target_pass["ordinal"] < current_pass["ordinal"]:
        reasons = ["coarser-pass-closed", "cross-pass-fails-closed"]
        if exception is not None and not operation_in_transaction:
            reasons.append("exception-cannot-expand-transaction")
        return "blocked", reasons, None

    if not operation_in_transaction:
        reasons = ["operation-outside-revision-transaction"]
        if exception is not None:
            reasons.append("exception-cannot-expand-transaction")
        return "blocked", reasons, None
    if operation not in current_pass["allowedOperations"]:
        return "blocked", ["operation-outside-current-pass", "cross-pass-fails-closed"], None
    if exception is not None:
        return "exception-proposal", ["human-bounded-exception", "experiment-proposal-only", "exception-recorded"], None
    return "eligible-proposal", ["within-current-pass", "proposal-authority-only"], None


def validate_revision_pass_decision(value: Mapping[str, Any], *, expected_previous_digest: str | None = None) -> dict[str, Any]:
    decision = _copy(value)
    _exact_object(
        decision,
        "revision-pass decision",
        {
            "schemaVersion", "decisionId", "evaluationId", "transactionId", "projectId",
            "baseVersionId", "policyDigest", "currentPassId", "currentPassOrdinal", "actionId",
            "target", "operation", "summary", "status", "reasonCodes", "scheduledPassId",
            "preservedSuggestion", "exceptionId", "truthBoundary", "authority",
            "previousDecisionDigest", "decidedAt", "recordDigest",
        },
    )
    if decision["schemaVersion"] != DECISION_SCHEMA_VERSION:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "revision-pass decision schemaVersion is unsupported", status=400)
    for field in (
        "decisionId", "evaluationId", "transactionId", "projectId", "baseVersionId",
        "currentPassId", "actionId", "operation", "summary",
    ):
        _identifier(decision[field], field) if field not in {"summary"} else _text(decision[field], field)
    _sha256(decision["policyDigest"], "policyDigest")
    _sha256(decision["recordDigest"], "recordDigest")
    previous = _optional_sha256(decision["previousDecisionDigest"], "previousDecisionDigest")
    if expected_previous_digest is not None and previous != expected_previous_digest:
        raise RevisionPassPolicyError("revision_pass_history_stale", "revision-pass decision chain is stale", status=409)
    if isinstance(decision["currentPassOrdinal"], bool) or not isinstance(decision["currentPassOrdinal"], int) or not 1 <= decision["currentPassOrdinal"] <= len(CANONICAL_PASSES):
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "currentPassOrdinal is invalid", status=400)
    if decision["status"] not in {"eligible-proposal", "deferred", "blocked", "exception-proposal"}:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "revision-pass decision status is unsupported", status=400)
    reasons = _strings(decision["reasonCodes"], "reasonCodes", minimum=1)
    if decision["status"] == "deferred":
        _identifier(decision["scheduledPassId"], "scheduledPassId")
        if "future-finer-pass" not in reasons or "suggestion-preserved" not in reasons:
            raise RevisionPassPolicyError("revision_pass_decision_invalid", "deferred decision did not preserve its finer-pass reason", status=409)
    elif decision["scheduledPassId"] is not None:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "only deferred decisions may schedule a pass", status=400)
    if decision["operation"] not in KNOWN_OPERATIONS:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "decision operation is unsupported", status=400)
    target_types = {target for item in CANONICAL_PASSES for target in item["allowedTargetTypes"]}
    target = _validate_target(decision["target"], "target", target_types)
    _, decided_at = _timestamp(decision["decidedAt"], "decidedAt")
    preserved = _validate_suggestion(
        decision["preservedSuggestion"],
        "preservedSuggestion",
        evaluated_at=decided_at,
        target_types=target_types,
    )
    if (decision["actionId"], target, decision["operation"], decision["summary"]) != (
        preserved["actionId"], preserved["target"], preserved["operation"], preserved["summary"],
    ):
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "decision does not preserve the exact suggestion", status=409)
    expected_exception_id = preserved["exception"]["exceptionId"] if preserved["exception"] is not None else None
    if decision["exceptionId"] != expected_exception_id:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "decision exception identity drifted", status=409)
    if decision["truthBoundary"] != TRUTH_BOUNDARY or decision["authority"] != _decision_authority(decision["status"]):
        raise RevisionPassPolicyError("revision_pass_authority_exceeded", "decision authority boundary drifted", status=409)
    expected_id = _decision_id(decision["evaluationId"], decision["actionId"], previous)
    if decision["decisionId"] != expected_id:
        raise RevisionPassPolicyError("revision_pass_decision_invalid", "decision identity does not replay", status=409)
    if _digest(_without_digest(decision, "recordDigest")) != decision["recordDigest"]:
        raise RevisionPassPolicyError("revision_pass_digest_mismatch", "revision-pass decision digest does not replay", status=409)
    return decision


def validate_revision_pass_history(decisions: Sequence[Mapping[str, Any]]) -> str | None:
    if not isinstance(decisions, Sequence) or isinstance(decisions, (str, bytes)):
        raise RevisionPassPolicyError("revision_pass_history_invalid", "revision-pass history must be an array", status=400)
    previous: str | None = None
    seen_ids: set[str] = set()
    for index, raw in enumerate(decisions):
        decision = validate_revision_pass_decision(raw, expected_previous_digest=previous) if previous is not None else validate_revision_pass_decision(raw)
        if index == 0 and decision["previousDecisionDigest"] is not None:
            raise RevisionPassPolicyError("revision_pass_history_stale", "revision-pass history does not begin at its chain root", status=409)
        if decision["decisionId"] in seen_ids:
            raise RevisionPassPolicyError("revision_pass_history_invalid", "revision-pass history repeats a decision identity", status=409)
        seen_ids.add(decision["decisionId"])
        previous = decision["recordDigest"]
    return previous


def evaluate_revision_pass_gate(
    policy: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    current_accepted_head: Mapping[str, Any],
    previous_decisions: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    policy = validate_revision_pass_policy(policy)
    request = validate_revision_pass_request(request, policy)
    head = _validate_current_head(current_accepted_head)
    previous_digest = validate_revision_pass_history(previous_decisions)

    if request["previousDecisionDigest"] != previous_digest:
        raise RevisionPassPolicyError("revision_pass_history_stale", "request does not append to the current decision tail", status=409)
    if any(
        decision["projectId"] != request["projectId"]
        or decision["baseVersionId"] != request["baseVersionId"]
        or decision["policyDigest"] != request["policyDigest"]
        for decision in previous_decisions
    ):
        raise RevisionPassPolicyError("revision_pass_history_stale", "decision history belongs to another policy or base", status=409)
    if request["policyDigest"] != policy["policyDigest"]:
        raise RevisionPassPolicyError("revision_pass_policy_stale", "request does not name the current pass policy", status=409)
    expected_base = (policy["projectId"], policy["baseVersionId"], policy["baseVersionDigest"])
    requested_base = (request["projectId"], request["baseVersionId"], request["baseVersionDigest"])
    current_base = (head["projectId"], head["versionId"], head["digest"])
    if requested_base != expected_base or current_base != expected_base:
        raise RevisionPassPolicyError(
            "revision_pass_base_stale",
            "revision-pass policy/request base is not the current accepted head",
            status=409,
        )

    by_id, by_target = _pass_maps(policy)
    current_pass = by_id[request["currentPassId"]]
    transaction_operations = set(request["allowedOperations"])
    decisions: list[dict[str, Any]] = []
    chain_tail = previous_digest
    for suggestion in request["suggestions"]:
        target_pass = by_target[suggestion["target"]["targetType"]]
        status, reasons, scheduled_pass_id = _classify(
            suggestion,
            current_pass=current_pass,
            target_pass=target_pass,
            transaction_operations=transaction_operations,
        )
        decision = {
            "schemaVersion": DECISION_SCHEMA_VERSION,
            "decisionId": _decision_id(request["evaluationId"], suggestion["actionId"], chain_tail),
            "evaluationId": request["evaluationId"],
            "transactionId": request["transactionId"],
            "projectId": request["projectId"],
            "baseVersionId": request["baseVersionId"],
            "policyDigest": request["policyDigest"],
            "currentPassId": current_pass["passId"],
            "currentPassOrdinal": current_pass["ordinal"],
            "actionId": suggestion["actionId"],
            "target": _copy(suggestion["target"]),
            "operation": suggestion["operation"],
            "summary": suggestion["summary"],
            "status": status,
            "reasonCodes": reasons,
            "scheduledPassId": scheduled_pass_id,
            "preservedSuggestion": _copy(suggestion),
            "exceptionId": suggestion["exception"]["exceptionId"] if suggestion["exception"] else None,
            "truthBoundary": TRUTH_BOUNDARY,
            "authority": _decision_authority(status),
            "previousDecisionDigest": chain_tail,
            "decidedAt": request["evaluatedAt"],
        }
        decision["recordDigest"] = _digest(decision)
        decision = validate_revision_pass_decision(decision, expected_previous_digest=chain_tail) if chain_tail is not None else validate_revision_pass_decision(decision)
        decisions.append(decision)
        chain_tail = decision["recordDigest"]

    counts = {status: sum(1 for item in decisions if item["status"] == status) for status in (
        "eligible-proposal", "deferred", "blocked", "exception-proposal",
    )}
    result = {
        "schemaVersion": RESULT_SCHEMA_VERSION,
        "evaluationId": request["evaluationId"],
        "transactionId": request["transactionId"],
        "projectId": request["projectId"],
        "baseVersionId": request["baseVersionId"],
        "baseVersionDigest": request["baseVersionDigest"],
        "policyDigest": request["policyDigest"],
        "currentPassId": request["currentPassId"],
        "evaluatedAt": request["evaluatedAt"],
        "decisionCount": len(decisions),
        "counts": counts,
        "decisions": decisions,
        "previousDecisionDigest": previous_digest,
        "terminalDecisionDigest": chain_tail,
        "truthBoundary": TRUTH_BOUNDARY,
        "authority": _policy_authority(),
    }
    result["resultDigest"] = _digest(result)
    return validate_revision_pass_result(result)


def validate_revision_pass_result(value: Mapping[str, Any]) -> dict[str, Any]:
    result = _copy(value)
    _exact_object(
        result,
        "revision-pass result",
        {
            "schemaVersion", "evaluationId", "transactionId", "projectId", "baseVersionId",
            "baseVersionDigest", "policyDigest", "currentPassId", "evaluatedAt", "decisionCount",
            "counts", "decisions", "previousDecisionDigest", "terminalDecisionDigest",
            "truthBoundary", "authority", "resultDigest",
        },
    )
    if result["schemaVersion"] != RESULT_SCHEMA_VERSION:
        raise RevisionPassPolicyError("revision_pass_result_invalid", "revision-pass result schemaVersion is unsupported", status=400)
    for field in ("evaluationId", "transactionId", "projectId", "baseVersionId", "currentPassId"):
        _identifier(result[field], field)
    _sha256(result["baseVersionDigest"], "baseVersionDigest")
    _sha256(result["policyDigest"], "policyDigest")
    _sha256(result["resultDigest"], "resultDigest")
    previous = _optional_sha256(result["previousDecisionDigest"], "previousDecisionDigest")
    terminal = _optional_sha256(result["terminalDecisionDigest"], "terminalDecisionDigest")
    _timestamp(result["evaluatedAt"], "evaluatedAt")
    if not isinstance(result["decisions"], list) or isinstance(result["decisionCount"], bool) or result["decisionCount"] != len(result["decisions"]):
        raise RevisionPassPolicyError("revision_pass_result_invalid", "decisionCount does not match decisions", status=400)
    counts = _exact_object(result["counts"], "counts", {"eligible-proposal", "deferred", "blocked", "exception-proposal"})
    chain_tail = previous
    for raw in result["decisions"]:
        decision = validate_revision_pass_decision(raw, expected_previous_digest=chain_tail) if chain_tail is not None else validate_revision_pass_decision(raw)
        if decision["previousDecisionDigest"] != chain_tail:
            raise RevisionPassPolicyError("revision_pass_history_stale", "result decision chain is stale", status=409)
        if (
            decision["evaluationId"] != result["evaluationId"]
            or decision["transactionId"] != result["transactionId"]
            or decision["projectId"] != result["projectId"]
            or decision["baseVersionId"] != result["baseVersionId"]
            or decision["policyDigest"] != result["policyDigest"]
            or decision["currentPassId"] != result["currentPassId"]
            or decision["decidedAt"] != result["evaluatedAt"]
        ):
            raise RevisionPassPolicyError("revision_pass_result_invalid", "decision/result lineage drifted", status=409)
        chain_tail = decision["recordDigest"]
    expected_counts = {status: sum(1 for item in result["decisions"] if item["status"] == status) for status in counts}
    if counts != expected_counts or terminal != chain_tail:
        raise RevisionPassPolicyError("revision_pass_result_invalid", "result summary does not replay", status=409)
    if result["truthBoundary"] != TRUTH_BOUNDARY or result["authority"] != _policy_authority():
        raise RevisionPassPolicyError("revision_pass_authority_exceeded", "result authority boundary drifted", status=409)
    if _digest(_without_digest(result, "resultDigest")) != result["resultDigest"]:
        raise RevisionPassPolicyError("revision_pass_digest_mismatch", "revision-pass result digest does not replay", status=409)
    return result


def replay_revision_pass_result(
    policy: Mapping[str, Any],
    request: Mapping[str, Any],
    stored_result: Mapping[str, Any],
    *,
    current_accepted_head: Mapping[str, Any],
    previous_decisions: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    stored = validate_revision_pass_result(stored_result)
    replayed = evaluate_revision_pass_gate(
        policy,
        request,
        current_accepted_head=current_accepted_head,
        previous_decisions=previous_decisions,
    )
    if stored != replayed:
        raise RevisionPassPolicyError("revision_pass_replay_mismatch", "stored revision-pass result does not exactly replay", status=409)
    return {
        "ok": True,
        "resultDigest": stored["resultDigest"],
        "terminalDecisionDigest": stored["terminalDecisionDigest"],
        "decisionCount": stored["decisionCount"],
        "acceptedHeadMutationPerformed": False,
        "avatarParticipation": "not-invoked",
    }
