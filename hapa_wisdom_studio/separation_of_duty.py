from __future__ import annotations

import copy
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .agent_registry import validate_resolved_actor_document
from .card_protocol import CARD_EXECUTOR_ID
from .cards import digest_text
from .db import json_dump, utc_now
from .parallel_advocates import validate_parallel_advocate_council


DUTY_CHAIN_VERSION = "hapa.writer-duty-chain.v1"
DUTY_CERTIFICATION_VERSION = "hapa.writer-duty-certification.v1"
COMPACT_DISCLOSURE_VERSION = "hapa.compact-duty-disclosure.v1"
DUTY_ROLES = ("diagnose", "architect", "implement", "evaluate")
DETERMINISTIC_DUTY_ACTOR_ID = "system:hapa-wisdom-deterministic"
HUMAN_AUTHORITY = "human-creative-director-only"
HEX_64 = re.compile(r"^[a-f0-9]{64}$")

ROLE_RESPONSIBILITIES = {
    "diagnose": "Apply selected Cards to source evidence and produce bounded hypotheses, never a literary verdict.",
    "architect": "Synthesize diagnoses into one reversible revision transaction without implementing or accepting it.",
    "implement": "Create a bounded branch proposal from the approved architecture without certifying the result.",
    "evaluate": "Blindly compare implementation evidence and may certify only another role's output.",
}

ROLE_AUTHORITIES = {
    "diagnose": "diagnose-proposal-only",
    "architect": "architecture-proposal-only",
    "implement": "branch-proposal-only",
    "evaluate": "independent-evaluation-only",
}

CHAIN_TRUTH_BOUNDARY = (
    "Assigned role, actor identity, and execution identity are separate facts. Diagnosis and architecture remain "
    "proposal-only; implementation and independent evaluation require separately recorded executions. Compact "
    "multi-role work must be disclosed and never waives the ban on self-certification. Manuscript or canon "
    "acceptance, especially macro acceptance, remains an explicit human Creative Director decision."
)


class SeparationOfDutyError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must match its closed contract", status=400)
    return value


def _text(value: Any, path: str, *, maximum: int = 1000, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must be a bounded non-empty string", status=400)
    return value


def _digest_value(value: Any, path: str, *, nullable: bool = False) -> str | None:
    text = _text(value, path, maximum=64, nullable=nullable)
    if text is None:
        return None
    if not HEX_64.fullmatch(text):
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must be a lowercase SHA-256 digest", status=400)
    return text


def _timestamp(value: Any, path: str) -> str:
    text = _text(value, path, maximum=80)
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError as error:
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must be an ISO date-time", status=400) from error
    if parsed.tzinfo is None:
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must include a timezone", status=400)
    return str(text)


def _string_array(value: Any, path: str, *, allowed: set[str] | None = None) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must be a string array", status=400)
    if len(value) != len(set(value)):
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} must not contain duplicates", status=400)
    if allowed is not None and any(item not in allowed for item in value):
        raise SeparationOfDutyError("duty_contract_invalid", f"{path} contains an unsupported value", status=400)
    return value


def _artifact(
    artifact_type: str,
    artifact_id: str,
    record_digest: str,
    authority: str,
) -> dict[str, Any]:
    return {
        "artifactType": artifact_type,
        "artifactId": artifact_id,
        "recordDigest": record_digest,
        "authority": authority,
    }


def _actor_identity(
    *,
    identity_id: str | None,
    identity_type: str,
    display_name: str,
    discovery_status: str,
    discovery_record_digest: str | None,
    participant_type: str,
    avatar_participation: str,
    truth_boundary: str,
) -> dict[str, Any]:
    return {
        "identityId": identity_id,
        "identityType": identity_type,
        "displayName": display_name,
        "discoveryStatus": discovery_status,
        "discoveryRecordDigest": discovery_record_digest,
        "participantType": participant_type,
        "avatarParticipation": avatar_participation,
        "truthBoundary": truth_boundary,
    }


def _execution_identity(
    *,
    execution_id: str | None,
    execution_type: str,
    state: str,
    provider_id: str | None = None,
    model_id: str | None = None,
    provider_invocation_id: str | None = None,
    executor_session_id: str | None = None,
    protocol_run_id: str | None = None,
    executor_proof_digest: str | None = None,
    truth_status: str,
    truth_boundary: str,
) -> dict[str, Any]:
    return {
        "executionId": execution_id,
        "executionType": execution_type,
        "state": state,
        "providerId": provider_id,
        "modelId": model_id,
        "providerInvocationId": provider_invocation_id,
        "executorSessionId": executor_session_id,
        "protocolRunId": protocol_run_id,
        "executorProofDigest": executor_proof_digest,
        "truthStatus": truth_status,
        "truthBoundary": truth_boundary,
    }


def _assignment(
    *,
    assignment_id: str,
    assigned_role: str,
    scope_ids: Sequence[str],
    actor_identity: Mapping[str, Any],
    execution_identity: Mapping[str, Any],
    combined_disclosure_id: str | None = None,
) -> dict[str, Any]:
    state = "executed" if execution_identity["state"] == "completed" else "planned-not-invoked"
    assignment = {
        "assignmentId": assignment_id,
        "assignedRole": assigned_role,
        "scopeIds": list(scope_ids),
        "state": state,
        "actorIdentity": copy.deepcopy(dict(actor_identity)),
        "executionIdentity": copy.deepcopy(dict(execution_identity)),
        "authority": ROLE_AUTHORITIES[assigned_role],
        "combinedRoleDisclosureId": combined_disclosure_id,
    }
    assignment["recordDigest"] = _digest(assignment)
    return assignment


def _role_record(
    role: str,
    assignments: Sequence[Mapping[str, Any]],
    *,
    inputs: Sequence[Mapping[str, Any]],
    outputs: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    record = {
        "assignedRole": role,
        "order": DUTY_ROLES.index(role) + 1,
        "responsibility": ROLE_RESPONSIBILITIES[role],
        "state": "executed" if any(item["state"] == "executed" for item in assignments) else "planned-not-invoked",
        "assignments": [copy.deepcopy(dict(item)) for item in assignments],
        "inputArtifacts": [copy.deepcopy(dict(item)) for item in inputs],
        "outputArtifacts": [copy.deepcopy(dict(item)) for item in outputs],
        "certifiesRoles": ["implement"] if role == "evaluate" else [],
        "selfCertificationAllowed": False,
    }
    record["recordDigest"] = _digest(record)
    return record


def _compact_disclosure(
    *,
    disclosure_id: str,
    actor_identity_id: str,
    assigned_roles: Sequence[str],
    execution_identity_ids: Sequence[str],
    created_at: str,
) -> dict[str, Any]:
    disclosure = {
        "schemaVersion": COMPACT_DISCLOSURE_VERSION,
        "disclosureId": disclosure_id,
        "actorIdentityId": actor_identity_id,
        "assignedRoles": list(assigned_roles),
        "executionIdentityIds": list(execution_identity_ids),
        "reason": (
            "The built-in deterministic analysis path combines source-bounded diagnosis scaffolding and "
            "revision-transaction packaging in one system actor."
        ),
        "limitations": (
            "This compact actor may not implement, independently evaluate, certify, accept, or mutate its own output."
        ),
        "disclosedByIdentityId": DETERMINISTIC_DUTY_ACTOR_ID,
        "disclosedAt": created_at,
    }
    disclosure["recordDigest"] = _digest(disclosure)
    return disclosure


def _planned_actor(
    roster: Sequence[Mapping[str, Any]],
    resolutions: Sequence[Mapping[str, Any]],
    roster_role: str,
) -> dict[str, Any]:
    member: Mapping[str, Any] | None = None
    resolution: Mapping[str, Any] | None = None
    for candidate, candidate_resolution in zip(roster, resolutions):
        if candidate.get("role") == roster_role:
            member = candidate
            resolution = candidate_resolution
            break
    display = str((member or {}).get("displayName") or roster_role)
    if resolution and resolution.get("schemaVersion") == "hapa.resolved-actor.v1":
        checked = validate_resolved_actor_document(resolution)
        return _actor_identity(
            identity_id=checked["actorId"] if checked["resolved"] else None,
            identity_type="registry-actor" if checked["resolved"] else "unbound",
            display_name=display,
            discovery_status="resolved-eligible-not-invoked" if checked["resolved"] else "unresolved-not-participating",
            discovery_record_digest=_digest(checked),
            participant_type="registry-eligible-not-invoked" if checked["resolved"] else "role-template",
            avatar_participation="not-invoked",
            truth_boundary="Registry discovery identifies eligibility only; this duty has no executor proof or participation.",
        )
    if member is not None:
        return _actor_identity(
            identity_id=None,
            identity_type="role-template",
            display_name=display,
            discovery_status="role-template-only",
            discovery_record_digest=_digest(dict(resolution)) if isinstance(resolution, Mapping) else None,
            participant_type="role-template",
            avatar_participation="not-invoked",
            truth_boundary="A roster handle is an unexecuted logical role template, not an actor identity.",
        )
    return _actor_identity(
        identity_id=None,
        identity_type="unbound",
        display_name=display,
        discovery_status="unbound",
        discovery_record_digest=None,
        participant_type="role-template",
        avatar_participation="not-invoked",
        truth_boundary="No actor identity or execution is bound to this required duty.",
    )


def build_analysis_duty_chain(
    *,
    analysis_run_id: str,
    change_budget: str,
    transaction: Mapping[str, Any],
    card_records: Sequence[Mapping[str, Any]],
    route: Mapping[str, Any],
    advocate_council: Mapping[str, Any] | None,
    roster: Sequence[Mapping[str, Any]],
    actor_resolutions: Sequence[Mapping[str, Any]],
    created_at: str | None = None,
) -> dict[str, Any]:
    if change_budget not in {"micro", "local", "meso", "macro"}:
        raise SeparationOfDutyError("duty_change_budget_invalid", "change budget is unsupported", status=400)
    if not card_records:
        raise SeparationOfDutyError("duty_diagnosis_missing", "a duty chain requires at least one diagnosis record")
    now = created_at or utc_now()
    _timestamp(now, "createdAt")
    chain_id = f"duty-chain:{analysis_run_id}"
    diagnose_assignments: list[dict[str, Any]] = []
    disclosures: list[dict[str, Any]] = []

    if advocate_council is not None:
        council = validate_parallel_advocate_council(advocate_council)
        if council["state"] != "completed" or council["analysisRunId"] != analysis_run_id:
            raise SeparationOfDutyError("duty_council_unsealed", "diagnosis requires the complete matching Advocate council")
        diagnose_artifact = _artifact(
            "parallel-advocate-council",
            council["councilId"],
            council["recordDigest"],
            "proposal-only",
        )
        for index, (seat, record) in enumerate(zip(council["seats"], council["cardRuns"]), start=1):
            provenance = record["providerProvenance"]
            execution = provenance["executionProvenance"]
            resolution = seat["participant"]["registryResolution"]
            actor = _actor_identity(
                identity_id=CARD_EXECUTOR_ID,
                identity_type="provider-model-origin",
                display_name=f"{execution['providerId']} / {execution['modelId']} Card Advocate",
                discovery_status=(
                    "resolved-eligible-not-invoked"
                    if isinstance(resolution, Mapping) and resolution.get("resolved") is True
                    else "unresolved-not-participating"
                    if resolution is not None
                    else "no-registry-resolution"
                ),
                discovery_record_digest=_digest(dict(resolution)) if isinstance(resolution, Mapping) else None,
                participant_type="provider-model",
                avatar_participation="not-invoked",
                truth_boundary=(
                    "The provider-model performed this Card diagnosis. Registry discovery, if present, was not invoked "
                    "and supplies no Avatar executor proof."
                ),
            )
            execution_identity = _execution_identity(
                execution_id=record["protocolRunId"],
                execution_type="parallel-card-advocate",
                state="completed",
                provider_id=execution["providerId"],
                model_id=execution["modelId"],
                provider_invocation_id=provenance["invocationId"],
                executor_session_id=provenance["identity"]["executorSessionId"],
                protocol_run_id=record["protocolRunId"],
                executor_proof_digest=None,
                truth_status=record["truthStatus"],
                truth_boundary="One independently sealed provider Card invocation; proposal-only and not Avatar execution.",
            )
            diagnose_assignments.append(_assignment(
                assignment_id=f"{chain_id}:diagnose:{index}",
                assigned_role="diagnose",
                scope_ids=[record["cardId"], record["evaluationUnitId"]],
                actor_identity=actor,
                execution_identity=execution_identity,
            ))
        execution_mode = "separated"
    else:
        diagnosis_digest = _digest([dict(record) for record in card_records])
        diagnose_artifact = _artifact(
            "deterministic-card-diagnosis-batch",
            f"{analysis_run_id}:diagnosis",
            diagnosis_digest,
            "proposal-only",
        )
        disclosure_id = f"{chain_id}:compact-deterministic"
        diagnose_execution_ids: list[str] = []
        for index, record in enumerate(card_records, start=1):
            execution_id = f"{analysis_run_id}:diagnose:{index}"
            diagnose_execution_ids.append(execution_id)
            diagnose_assignments.append(_assignment(
                assignment_id=f"{chain_id}:diagnose:{index}",
                assigned_role="diagnose",
                scope_ids=[str(record["cardId"]), str(record["evaluationUnit"])],
                actor_identity=_actor_identity(
                    identity_id=DETERMINISTIC_DUTY_ACTOR_ID,
                    identity_type="deterministic-engine",
                    display_name="Hapa Wisdom deterministic engine",
                    discovery_status="not-applicable",
                    discovery_record_digest=None,
                    participant_type="deterministic-engine",
                    avatar_participation="not-invoked",
                    truth_boundary="Deterministic source matching is candidate scaffolding, not semantic or Avatar diagnosis.",
                ),
                execution_identity=_execution_identity(
                    execution_id=execution_id,
                    execution_type="deterministic-analysis",
                    state="completed",
                    truth_status="deterministic-candidate",
                    truth_boundary="Deterministic Card candidate extraction with no provider or Avatar invocation.",
                ),
                combined_disclosure_id=disclosure_id,
            ))
        disclosures.append(_compact_disclosure(
            disclosure_id=disclosure_id,
            actor_identity_id=DETERMINISTIC_DUTY_ACTOR_ID,
            assigned_roles=["diagnose", "architect"],
            execution_identity_ids=[*diagnose_execution_ids, str(transaction["transactionId"])],
            created_at=now,
        ))
        execution_mode = "compact-disclosed"

    transaction_digest = _digest(dict(transaction))
    architect_disclosure = disclosures[0]["disclosureId"] if disclosures else None
    architect_assignment = _assignment(
        assignment_id=f"{chain_id}:architect:1",
        assigned_role="architect",
        scope_ids=[str(transaction["transactionId"]), str(transaction["target"]["evaluationUnitId"])],
        actor_identity=_actor_identity(
            identity_id=DETERMINISTIC_DUTY_ACTOR_ID,
            identity_type="deterministic-engine",
            display_name="Hapa Wisdom revision transaction packager",
            discovery_status="not-applicable",
            discovery_record_digest=None,
            participant_type="deterministic-engine",
            avatar_participation="not-invoked",
            truth_boundary="The system packages a reversible proposal; it does not implement, certify, or accept it.",
        ),
        execution_identity=_execution_identity(
            execution_id=str(transaction["transactionId"]),
            execution_type="deterministic-architecture",
            state="completed",
            truth_status="deterministic-candidate",
            truth_boundary="Deterministic cross-Card transaction packaging, proposal-only.",
        ),
        combined_disclosure_id=architect_disclosure,
    )
    transaction_artifact = _artifact(
        "revision-transaction-proposal",
        str(transaction["transactionId"]),
        transaction_digest,
        "proposal-only",
    )

    implement_actor = _planned_actor(roster, actor_resolutions, "writer-implementer")
    evaluate_actor = _planned_actor(roster, actor_resolutions, "blind-evaluator")
    implement_assignment = _assignment(
        assignment_id=f"{chain_id}:implement:1",
        assigned_role="implement",
        scope_ids=[str(transaction["transactionId"])],
        actor_identity=implement_actor,
        execution_identity=_execution_identity(
            execution_id=None,
            execution_type="not-invoked",
            state="planned-not-invoked",
            truth_status="not-invoked",
            truth_boundary="No branch-writing execution or prose output exists in this analysis run.",
        ),
    )
    evaluate_assignment = _assignment(
        assignment_id=f"{chain_id}:evaluate:1",
        assigned_role="evaluate",
        scope_ids=[str(transaction["transactionId"])],
        actor_identity=evaluate_actor,
        execution_identity=_execution_identity(
            execution_id=None,
            execution_type="not-invoked",
            state="planned-not-invoked",
            truth_status="not-invoked",
            truth_boundary="No blind comparison or independent certification exists in this analysis run.",
        ),
    )

    roles = [
        _role_record("diagnose", diagnose_assignments, inputs=[_artifact(
            "semantic-card-route",
            str(route["routeId"]),
            str(route["recordDigest"]),
            "proposal-only",
        )], outputs=[diagnose_artifact]),
        _role_record("architect", [architect_assignment], inputs=[diagnose_artifact], outputs=[transaction_artifact]),
        _role_record("implement", [implement_assignment], inputs=[transaction_artifact], outputs=[]),
        _role_record("evaluate", [evaluate_assignment], inputs=[], outputs=[]),
    ]
    chain = {
        "schemaVersion": DUTY_CHAIN_VERSION,
        "chainId": chain_id,
        "analysisRunId": analysis_run_id,
        "changeBudget": change_budget,
        "executionMode": execution_mode,
        "roles": roles,
        "compactDisclosures": disclosures,
        "certificationPolicy": {
            "selfCertificationAllowed": False,
            "producerActorSeparationRequired": True,
            "producerExecutionSeparationRequired": True,
            "implementationCertifierRole": "evaluate",
            "independentCertificationRequiredBeforeManuscriptAcceptance": True,
            "uncertifiedOutputsRemain": "proposal-only",
        },
        "certifications": [],
        "acceptance": {
            "changeBudget": change_budget,
            "macroChange": change_budget == "macro",
            "authority": HUMAN_AUTHORITY,
            "requiredActorType": "human",
            "state": "not-eligible-pending-implementation-and-independent-evaluation",
            "decisionActorIdentityId": None,
            "independentCertificationPresent": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "truthBoundary": (
                "This run may propose an editorial plan only. Manuscript/canon acceptance requires independent "
                "evaluation and an explicit human Creative Director decision; macro work has no agent acceptance path."
            ),
        },
        "createdAt": now,
        "truthBoundary": CHAIN_TRUTH_BOUNDARY,
    }
    chain["recordDigest"] = _digest(chain)
    return validate_separation_of_duty_chain(chain)


def _validate_actor_identity(value: Any, path: str) -> dict[str, Any]:
    identity = _exact(value, path, {
        "identityId", "identityType", "displayName", "discoveryStatus", "discoveryRecordDigest",
        "participantType", "avatarParticipation", "truthBoundary",
    })
    if identity["identityId"] is not None:
        _text(identity["identityId"], f"{path}.identityId", maximum=300)
        if identity["identityId"] in DUTY_ROLES:
            raise SeparationOfDutyError(
                "duty_identity_role_conflation",
                "actor identity cannot be replaced by an assigned-role label",
                status=400,
            )
    if identity["identityType"] not in {
        "provider-model-origin", "deterministic-engine", "registry-actor", "human", "role-template", "unbound",
    }:
        raise SeparationOfDutyError("duty_identity_invalid", f"{path}.identityType is unsupported", status=400)
    _text(identity["displayName"], f"{path}.displayName", maximum=300)
    if identity["discoveryStatus"] not in {
        "resolved-eligible-not-invoked", "unresolved-not-participating", "no-registry-resolution",
        "role-template-only", "not-applicable", "unbound",
    }:
        raise SeparationOfDutyError("duty_identity_invalid", f"{path}.discoveryStatus is unsupported", status=400)
    _digest_value(identity["discoveryRecordDigest"], f"{path}.discoveryRecordDigest", nullable=True)
    if identity["participantType"] not in {
        "provider-model", "deterministic-engine", "registry-eligible-not-invoked", "avatar", "human", "role-template",
    }:
        raise SeparationOfDutyError("duty_identity_invalid", f"{path}.participantType is unsupported", status=400)
    if identity["avatarParticipation"] not in {"not-invoked", "verified-executed"}:
        raise SeparationOfDutyError("duty_identity_invalid", f"{path}.avatarParticipation is unsupported", status=400)
    _text(identity["truthBoundary"], f"{path}.truthBoundary", maximum=1200)
    if identity["identityType"] in {"role-template", "unbound"} and identity["identityId"] is not None:
        raise SeparationOfDutyError("duty_identity_invalid", "role templates and unbound duties cannot claim actor identity")
    if identity["identityType"] == "provider-model-origin" and (
        identity["participantType"] != "provider-model" or identity["avatarParticipation"] != "not-invoked"
    ):
        raise SeparationOfDutyError("duty_false_avatar_claim", "provider-model identity cannot claim Avatar participation")
    if identity["identityType"] == "deterministic-engine" and (
        identity["participantType"] != "deterministic-engine" or identity["avatarParticipation"] != "not-invoked"
    ):
        raise SeparationOfDutyError("duty_false_avatar_claim", "deterministic engine identity cannot claim Avatar participation")
    if identity["identityType"] in {"role-template", "unbound"} and (
        identity["participantType"] != "role-template" or identity["avatarParticipation"] != "not-invoked"
    ):
        raise SeparationOfDutyError("duty_false_avatar_claim", "unbound role templates cannot claim participation")
    if identity["identityType"] == "human" and identity["participantType"] != "human":
        raise SeparationOfDutyError("duty_identity_invalid", "human actor identity requires human participant type")
    if identity["identityType"] == "human" and identity["avatarParticipation"] != "not-invoked":
        raise SeparationOfDutyError("duty_false_avatar_claim", "human identity cannot claim Avatar execution")
    if identity["identityType"] == "registry-actor":
        expected_participant = (
            "avatar" if identity["avatarParticipation"] == "verified-executed"
            else "registry-eligible-not-invoked"
        )
        if identity["participantType"] != expected_participant:
            raise SeparationOfDutyError(
                "duty_false_avatar_claim",
                "Registry identity must distinguish discovery eligibility from verified Avatar participation",
            )
    return identity


def _validate_execution_identity(value: Any, path: str) -> dict[str, Any]:
    execution = _exact(value, path, {
        "executionId", "executionType", "state", "providerId", "modelId", "providerInvocationId",
        "executorSessionId", "protocolRunId", "executorProofDigest", "truthStatus", "truthBoundary",
    })
    if execution["executionType"] not in {
        "parallel-card-advocate", "deterministic-analysis", "deterministic-architecture",
        "hardened-avatar-job", "human-action", "not-invoked",
    }:
        raise SeparationOfDutyError("duty_execution_invalid", f"{path}.executionType is unsupported", status=400)
    if execution["state"] not in {"completed", "planned-not-invoked"}:
        raise SeparationOfDutyError("duty_execution_invalid", f"{path}.state is unsupported", status=400)
    for key in ("executionId", "providerId", "modelId", "providerInvocationId", "executorSessionId", "protocolRunId"):
        _text(execution[key], f"{path}.{key}", maximum=300, nullable=True)
    _digest_value(execution["executorProofDigest"], f"{path}.executorProofDigest", nullable=True)
    if execution["truthStatus"] not in {"synthetic-test", "agent-hypothesis", "deterministic-candidate", "human-decision", "not-invoked"}:
        raise SeparationOfDutyError("duty_execution_invalid", f"{path}.truthStatus is unsupported", status=400)
    _text(execution["truthBoundary"], f"{path}.truthBoundary", maximum=1200)
    if execution["state"] == "completed" and execution["executionId"] is None:
        raise SeparationOfDutyError("duty_execution_invalid", "completed duty execution requires an execution identity")
    if (execution["executionType"] == "not-invoked") is not (execution["state"] == "planned-not-invoked"):
        raise SeparationOfDutyError(
            "duty_execution_invalid",
            "not-invoked execution type and planned-not-invoked state must be recorded together",
        )
    if execution["state"] == "planned-not-invoked" and any(
        execution[key] is not None
        for key in ("executionId", "providerId", "modelId", "providerInvocationId", "executorSessionId", "protocolRunId", "executorProofDigest")
    ):
        raise SeparationOfDutyError("duty_execution_invalid", "uninvoked duty cannot claim execution provenance")
    if execution["executionType"] == "parallel-card-advocate" and any(
        execution[key] is None
        for key in ("providerId", "modelId", "providerInvocationId", "executorSessionId", "protocolRunId")
    ):
        raise SeparationOfDutyError("duty_execution_invalid", "parallel Card duty requires complete provider execution identity")
    return execution


def _validate_artifact(value: Any, path: str) -> dict[str, Any]:
    artifact = _exact(value, path, {"artifactType", "artifactId", "recordDigest", "authority"})
    if artifact["artifactType"] not in {
        "semantic-card-route", "parallel-advocate-council", "deterministic-card-diagnosis-batch",
        "revision-transaction-proposal", "branch-revision-proposal", "blind-evaluation-report",
    }:
        raise SeparationOfDutyError("duty_artifact_invalid", f"{path}.artifactType is unsupported", status=400)
    _text(artifact["artifactId"], f"{path}.artifactId", maximum=300)
    _digest_value(artifact["recordDigest"], f"{path}.recordDigest")
    if artifact["authority"] not in {"proposal-only", "evaluation-only"}:
        raise SeparationOfDutyError("duty_artifact_invalid", f"{path}.authority is unsupported", status=400)
    return artifact


def _validate_assignment(value: Any, path: str, role: str) -> dict[str, Any]:
    assignment = _exact(value, path, {
        "assignmentId", "assignedRole", "scopeIds", "state", "actorIdentity", "executionIdentity",
        "authority", "combinedRoleDisclosureId", "recordDigest",
    })
    _text(assignment["assignmentId"], f"{path}.assignmentId", maximum=300)
    if assignment["assignedRole"] != role:
        raise SeparationOfDutyError("duty_role_mismatch", "assignment role differs from its duty lane")
    _string_array(assignment["scopeIds"], f"{path}.scopeIds")
    if not assignment["scopeIds"]:
        raise SeparationOfDutyError("duty_scope_missing", "duty assignment requires a stable scope")
    if assignment["state"] not in {"executed", "planned-not-invoked"}:
        raise SeparationOfDutyError("duty_assignment_invalid", f"{path}.state is unsupported", status=400)
    actor = _validate_actor_identity(assignment["actorIdentity"], f"{path}.actorIdentity")
    execution = _validate_execution_identity(assignment["executionIdentity"], f"{path}.executionIdentity")
    expected_state = "executed" if execution["state"] == "completed" else "planned-not-invoked"
    if assignment["state"] != expected_state or assignment["authority"] != ROLE_AUTHORITIES[role]:
        raise SeparationOfDutyError("duty_assignment_invalid", "duty assignment state or authority is inconsistent")
    _text(assignment["combinedRoleDisclosureId"], f"{path}.combinedRoleDisclosureId", maximum=300, nullable=True)
    if assignment["state"] == "executed" and actor["identityId"] is None:
        raise SeparationOfDutyError("duty_actor_identity_missing", "executed duty requires a distinct actor identity fact")
    if execution["executionId"] in DUTY_ROLES or (
        execution["executionId"] is not None
        and actor["identityId"] == execution["executionId"]
    ):
        raise SeparationOfDutyError(
            "duty_identity_role_conflation",
            "assigned role, actor identity, and execution identity must remain distinct facts",
            status=400,
        )
    if actor["identityType"] == "registry-actor" and assignment["state"] == "executed":
        if execution["executionType"] != "hardened-avatar-job" or execution["executorProofDigest"] is None:
            raise SeparationOfDutyError("duty_avatar_proof_missing", "Registry actor execution requires hardened executor proof")
        if actor["avatarParticipation"] != "verified-executed":
            raise SeparationOfDutyError("duty_false_avatar_claim", "executed Registry actor must carry verified Avatar participation")
    expected = _digest({key: item for key, item in assignment.items() if key != "recordDigest"})
    if assignment["recordDigest"] != expected:
        raise SeparationOfDutyError("duty_digest_mismatch", "duty assignment digest mismatch", status=400)
    return assignment


def _validate_role(value: Any, path: str, role: str, order: int) -> dict[str, Any]:
    record = _exact(value, path, {
        "assignedRole", "order", "responsibility", "state", "assignments", "inputArtifacts",
        "outputArtifacts", "certifiesRoles", "selfCertificationAllowed", "recordDigest",
    })
    if record["assignedRole"] != role or record["order"] != order or record["responsibility"] != ROLE_RESPONSIBILITIES[role]:
        raise SeparationOfDutyError("duty_role_invalid", "duty lanes must preserve the canonical four-role order")
    if record["state"] not in {"executed", "planned-not-invoked"}:
        raise SeparationOfDutyError("duty_role_invalid", f"{path}.state is unsupported", status=400)
    if not isinstance(record["assignments"], list) or not record["assignments"]:
        raise SeparationOfDutyError("duty_role_invalid", "each duty lane requires at least one assignment")
    assignments = [_validate_assignment(item, f"{path}.assignments[{index}]", role) for index, item in enumerate(record["assignments"])]
    expected_state = "executed" if any(item["state"] == "executed" for item in assignments) else "planned-not-invoked"
    if record["state"] != expected_state:
        raise SeparationOfDutyError("duty_role_invalid", "duty lane state differs from its assignments")
    if not isinstance(record["inputArtifacts"], list) or not isinstance(record["outputArtifacts"], list):
        raise SeparationOfDutyError("duty_role_invalid", "duty artifacts must be arrays", status=400)
    for index, item in enumerate(record["inputArtifacts"]):
        _validate_artifact(item, f"{path}.inputArtifacts[{index}]")
    for index, item in enumerate(record["outputArtifacts"]):
        _validate_artifact(item, f"{path}.outputArtifacts[{index}]")
    expected_certifies = ["implement"] if role == "evaluate" else []
    if record["certifiesRoles"] != expected_certifies or record["selfCertificationAllowed"] is not False:
        raise SeparationOfDutyError("duty_self_certification_forbidden", "only evaluation may certify implementation, never itself")
    expected = _digest({key: item for key, item in record.items() if key != "recordDigest"})
    if record["recordDigest"] != expected:
        raise SeparationOfDutyError("duty_digest_mismatch", "duty role digest mismatch", status=400)
    return record


def validate_duty_certification(value: Mapping[str, Any]) -> dict[str, Any]:
    certification = copy.deepcopy(dict(value))
    item = _exact(certification, "dutyCertification", {
        "schemaVersion", "certificationId", "subjectRole", "subjectOutputDigest", "certifierRole",
        "certifierActorIdentityId", "certifierExecutionId", "verdict", "sealedAt", "recordDigest",
    })
    if item["schemaVersion"] != DUTY_CERTIFICATION_VERSION:
        raise SeparationOfDutyError("duty_certification_invalid", "certification schema version is unsupported", status=400)
    _text(item["certificationId"], "dutyCertification.certificationId", maximum=300)
    if item["subjectRole"] not in DUTY_ROLES or item["certifierRole"] not in DUTY_ROLES:
        raise SeparationOfDutyError("duty_certification_invalid", "certification roles are unsupported", status=400)
    if item["subjectRole"] == item["certifierRole"]:
        raise SeparationOfDutyError("duty_self_certification_forbidden", "a role cannot certify its own output")
    _digest_value(item["subjectOutputDigest"], "dutyCertification.subjectOutputDigest")
    _text(item["certifierActorIdentityId"], "dutyCertification.certifierActorIdentityId", maximum=300)
    _text(item["certifierExecutionId"], "dutyCertification.certifierExecutionId", maximum=300)
    if item["verdict"] not in {"pass", "fail", "needs-revision"}:
        raise SeparationOfDutyError("duty_certification_invalid", "certification verdict is unsupported", status=400)
    _timestamp(item["sealedAt"], "dutyCertification.sealedAt")
    expected = _digest({key: child for key, child in item.items() if key != "recordDigest"})
    if item["recordDigest"] != expected:
        raise SeparationOfDutyError("duty_digest_mismatch", "certification digest mismatch", status=400)
    return certification


def _validate_disclosure(value: Any, path: str) -> dict[str, Any]:
    disclosure = _exact(value, path, {
        "schemaVersion", "disclosureId", "actorIdentityId", "assignedRoles", "executionIdentityIds",
        "reason", "limitations", "disclosedByIdentityId", "disclosedAt", "recordDigest",
    })
    if disclosure["schemaVersion"] != COMPACT_DISCLOSURE_VERSION:
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosure schema version is unsupported", status=400)
    for key in ("disclosureId", "actorIdentityId", "disclosedByIdentityId"):
        _text(disclosure[key], f"{path}.{key}", maximum=300)
    roles = _string_array(disclosure["assignedRoles"], f"{path}.assignedRoles", allowed=set(DUTY_ROLES))
    if len(roles) < 2 or roles != sorted(roles, key=DUTY_ROLES.index):
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact roles must contain two or more canonical-order duties")
    executions = _string_array(disclosure["executionIdentityIds"], f"{path}.executionIdentityIds")
    if len(executions) < 2:
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosure must identify each combined execution")
    _text(disclosure["reason"], f"{path}.reason", maximum=1000)
    _text(disclosure["limitations"], f"{path}.limitations", maximum=1000)
    _timestamp(disclosure["disclosedAt"], f"{path}.disclosedAt")
    expected = _digest({key: child for key, child in disclosure.items() if key != "recordDigest"})
    if disclosure["recordDigest"] != expected:
        raise SeparationOfDutyError("duty_digest_mismatch", "compact disclosure digest mismatch", status=400)
    return disclosure


def validate_separation_of_duty_chain(value: Mapping[str, Any]) -> dict[str, Any]:
    chain = copy.deepcopy(dict(value))
    item = _exact(chain, "dutyChain", {
        "schemaVersion", "chainId", "analysisRunId", "changeBudget", "executionMode", "roles",
        "compactDisclosures", "certificationPolicy", "certifications", "acceptance", "createdAt",
        "truthBoundary", "recordDigest",
    })
    if item["schemaVersion"] != DUTY_CHAIN_VERSION:
        raise SeparationOfDutyError("duty_contract_invalid", "duty chain schema version is unsupported", status=400)
    _text(item["chainId"], "dutyChain.chainId", maximum=300)
    _text(item["analysisRunId"], "dutyChain.analysisRunId", maximum=300)
    if item["changeBudget"] not in {"micro", "local", "meso", "macro"}:
        raise SeparationOfDutyError("duty_contract_invalid", "duty change budget is unsupported", status=400)
    if item["executionMode"] not in {"separated", "compact-disclosed"}:
        raise SeparationOfDutyError("duty_contract_invalid", "duty execution mode is unsupported", status=400)
    if not isinstance(item["roles"], list) or len(item["roles"]) != len(DUTY_ROLES):
        raise SeparationOfDutyError("duty_role_invalid", "duty chain requires diagnose, architect, implement, and evaluate")
    roles = [
        _validate_role(record, f"dutyChain.roles[{index}]", role, index + 1)
        for index, (role, record) in enumerate(zip(DUTY_ROLES, item["roles"]))
    ]
    policy = _exact(item["certificationPolicy"], "dutyChain.certificationPolicy", {
        "selfCertificationAllowed", "producerActorSeparationRequired", "producerExecutionSeparationRequired",
        "implementationCertifierRole", "independentCertificationRequiredBeforeManuscriptAcceptance",
        "uncertifiedOutputsRemain",
    })
    if policy != {
        "selfCertificationAllowed": False,
        "producerActorSeparationRequired": True,
        "producerExecutionSeparationRequired": True,
        "implementationCertifierRole": "evaluate",
        "independentCertificationRequiredBeforeManuscriptAcceptance": True,
        "uncertifiedOutputsRemain": "proposal-only",
    }:
        raise SeparationOfDutyError("duty_certification_policy_invalid", "duty certification policy cannot be weakened")

    if not isinstance(item["compactDisclosures"], list):
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosures must be an array", status=400)
    disclosures = [_validate_disclosure(row, f"dutyChain.compactDisclosures[{index}]") for index, row in enumerate(item["compactDisclosures"])]
    disclosure_by_id = {row["disclosureId"]: row for row in disclosures}
    if len(disclosure_by_id) != len(disclosures):
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosure IDs must be unique")

    completed: list[tuple[str, dict[str, Any]]] = [
        (role["assignedRole"], assignment)
        for role in roles
        for assignment in role["assignments"]
        if assignment["state"] == "executed"
    ]
    actor_groups: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    execution_groups: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for role, assignment in completed:
        actor_groups[str(assignment["actorIdentity"]["identityId"])].append((role, assignment))
        execution_groups[str(assignment["executionIdentity"]["executionId"])].append((role, assignment))
    conflated_identity_ids = set(actor_groups).intersection(execution_groups)
    if conflated_identity_ids:
        raise SeparationOfDutyError(
            "duty_identity_role_conflation",
            "actor identities and execution identities must be globally distinct facts",
            status=400,
        )

    required_disclosures: set[str] = set()
    for actor_id, assignments in actor_groups.items():
        combined_roles = list(dict.fromkeys(role for role, _ in assignments))
        if len(combined_roles) < 2:
            continue
        disclosure_ids = {assignment["combinedRoleDisclosureId"] for _, assignment in assignments}
        if len(disclosure_ids) != 1 or None in disclosure_ids:
            raise SeparationOfDutyError(
                "duty_compact_disclosure_required",
                "one actor may execute multiple duties only with one explicit compact-role disclosure",
            )
        disclosure_id = next(iter(disclosure_ids))
        disclosure = disclosure_by_id.get(str(disclosure_id))
        execution_ids = [str(assignment["executionIdentity"]["executionId"]) for _, assignment in assignments]
        if (
            not disclosure
            or disclosure["actorIdentityId"] != actor_id
            or disclosure["assignedRoles"] != combined_roles
            or disclosure["executionIdentityIds"] != execution_ids
        ):
            raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosure does not match actual role executions")
        required_disclosures.add(str(disclosure_id))
    for execution_id, assignments in execution_groups.items():
        if len({role for role, _ in assignments}) > 1:
            raise SeparationOfDutyError(
                "duty_execution_identity_reused",
                f"execution identity {execution_id} cannot impersonate multiple duty executions",
            )
    if set(disclosure_by_id) != required_disclosures:
        raise SeparationOfDutyError("duty_compact_disclosure_invalid", "compact disclosures must correspond exactly to combined actors")
    expected_mode = "compact-disclosed" if required_disclosures else "separated"
    if item["executionMode"] != expected_mode:
        raise SeparationOfDutyError("duty_compact_disclosure_required", "execution mode does not disclose actual combined roles")

    if not isinstance(item["certifications"], list):
        raise SeparationOfDutyError("duty_certification_invalid", "certifications must be an array", status=400)
    certifications = [validate_duty_certification(row) for row in item["certifications"]]
    role_by_name = {role["assignedRole"]: role for role in roles}
    for certification in certifications:
        subject = role_by_name[certification["subjectRole"]]
        certifier = role_by_name[certification["certifierRole"]]
        if certification["subjectOutputDigest"] not in {row["recordDigest"] for row in subject["outputArtifacts"]}:
            raise SeparationOfDutyError("duty_certification_subject_missing", "certification subject is not a sealed producer output")
        matching = [
            assignment for assignment in certifier["assignments"]
            if assignment["state"] == "executed"
            and assignment["actorIdentity"]["identityId"] == certification["certifierActorIdentityId"]
            and assignment["executionIdentity"]["executionId"] == certification["certifierExecutionId"]
        ]
        if not matching:
            raise SeparationOfDutyError("duty_certifier_execution_missing", "certifier lacks a matching executed identity")
        producer_actor_ids = {
            assignment["actorIdentity"]["identityId"] for assignment in subject["assignments"] if assignment["state"] == "executed"
        }
        producer_execution_ids = {
            assignment["executionIdentity"]["executionId"] for assignment in subject["assignments"] if assignment["state"] == "executed"
        }
        if certification["certifierActorIdentityId"] in producer_actor_ids:
            raise SeparationOfDutyError("duty_self_certification_forbidden", "producer actor cannot certify its own output")
        if certification["certifierExecutionId"] in producer_execution_ids:
            raise SeparationOfDutyError("duty_self_certification_forbidden", "producer execution cannot certify its own output")
        if certification["subjectRole"] not in certifier["certifiesRoles"]:
            raise SeparationOfDutyError("duty_certifier_unauthorized", "assigned certifier role cannot certify this producer")

    acceptance = _exact(item["acceptance"], "dutyChain.acceptance", {
        "changeBudget", "macroChange", "authority", "requiredActorType", "state",
        "decisionActorIdentityId", "independentCertificationPresent", "acceptedHeadMutationPerformed",
        "canonMutationPerformed", "truthBoundary",
    })
    if (
        acceptance["changeBudget"] != item["changeBudget"]
        or acceptance["macroChange"] is not (item["changeBudget"] == "macro")
        or acceptance["authority"] != HUMAN_AUTHORITY
        or acceptance["requiredActorType"] != "human"
        or acceptance["state"] != "not-eligible-pending-implementation-and-independent-evaluation"
        or acceptance["decisionActorIdentityId"] is not None
        or acceptance["independentCertificationPresent"] is not False
        or acceptance["acceptedHeadMutationPerformed"] is not False
        or acceptance["canonMutationPerformed"] is not False
    ):
        raise SeparationOfDutyError("duty_human_acceptance_required", "analysis run cannot claim manuscript or macro acceptance")
    _text(acceptance["truthBoundary"], "dutyChain.acceptance.truthBoundary", maximum=1200)
    _timestamp(item["createdAt"], "dutyChain.createdAt")
    if item["truthBoundary"] != CHAIN_TRUTH_BOUNDARY:
        raise SeparationOfDutyError("duty_contract_invalid", "duty chain truth boundary is invalid", status=400)
    expected = _digest({key: child for key, child in item.items() if key != "recordDigest"})
    if item["recordDigest"] != expected:
        raise SeparationOfDutyError("duty_digest_mismatch", "duty chain digest mismatch", status=400)
    serialized = json_dump(item)
    if "/Users/" in serialized or "file://" in serialized:
        raise SeparationOfDutyError("duty_private_path_rejected", "duty chain cannot disclose private custody paths", status=400)
    return chain


def require_human_acceptance_actor(
    duty_chain: Mapping[str, Any],
    *,
    actor_identity_id: str,
    decision: str,
) -> dict[str, Any]:
    chain = validate_separation_of_duty_chain(duty_chain)
    actor = _text(actor_identity_id, "actorIdentityId", maximum=300)
    human_actor = actor == "human" or str(actor).startswith("human:")
    if decision == "accept" and not human_actor:
        raise SeparationOfDutyError(
            "duty_human_acceptance_required",
            "Only an explicit human Creative Director identity may accept this proposal; macro acceptance has no agent path.",
            status=403,
        )
    return {
        "chainId": chain["chainId"],
        "chainDigest": chain["recordDigest"],
        "decision": decision,
        "actorIdentityId": actor,
        "humanAuthorityVerified": human_actor,
        "acceptedHeadMutationAuthorized": False,
        "truthBoundary": "This verifies plan-decision authority only and never authorizes accepted-head or canon mutation.",
    }
