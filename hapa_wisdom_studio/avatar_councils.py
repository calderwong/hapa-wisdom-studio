from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .avatar_executor import ADAPTER_ID, HermesAvatarExecutor
from .db import Database, json_dump, json_load, new_id, utc_now
from .provider_contract import ProviderContractError, validate_provider_request, validate_provider_response
from .tool_authority import ToolAuthorityError, ToolAuthorityStore, authority_target


COUNCIL_SCHEMA_VERSION = "hapa.avatar-council.v1"
COUNCIL_LIST_SCHEMA_VERSION = "hapa.avatar-council-list.v1"
COUNCIL_REPLAY_SCHEMA_VERSION = "hapa.avatar-council-replay.v1"
COUNCIL_SEAL_SCHEMA_VERSION = "hapa.avatar-council-seal.v1"
STORE_VERSION = "hapa-avatar-council/1.0.0"

CARD_ROLES = ("primary", "companion", "sentinel")
TERMINAL_STATES = {"completed", "failed", "cancelled", "timed-out"}
FAILED_STATES = {"failed", "cancelled", "timed-out"}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")

TRUTH_BOUNDARY = (
    "This aggregate reports only exact append-only Hermes job evidence. A Registry identity or binding is not "
    "participation. Each completed seat requires its own valid executor replay, allowed Tool Authority start, "
    "closed provider response, and immutable output seal. Partial results remain visible but never become a "
    "Council verdict, manuscript change, canon decision, or accepted-head write."
)


class AvatarCouncilError(RuntimeError):
    """A stable, public-safe Avatar Council contract failure."""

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
        self.details = _copy(details or {})
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": _copy(self.details),
        }


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _text(value: Any, path: str, *, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise AvatarCouncilError(
            "avatar_council_contract_invalid",
            f"{path} must be a non-empty bounded string.",
            status=400,
        )
    return value.strip()


def _identifier(value: Any, path: str) -> str:
    result = _text(value, path, maximum=300)
    if not _IDENTIFIER.fullmatch(result):
        raise AvatarCouncilError(
            "avatar_council_contract_invalid",
            f"{path} must be a stable identifier.",
            status=400,
        )
    return result


def _parse_time(value: Any) -> datetime:
    text = _text(value, "date-time", maximum=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise AvatarCouncilError(
            "avatar_council_integrity_failed",
            "Stored Avatar Council time evidence is invalid.",
        ) from error
    if parsed.tzinfo is None:
        raise AvatarCouncilError(
            "avatar_council_integrity_failed",
            "Stored Avatar Council time evidence has no timezone.",
        )
    return parsed.astimezone(timezone.utc)


def _duration_ms(started_at: str, completed_at: str) -> int:
    delta = _parse_time(completed_at) - _parse_time(started_at)
    return max(0, int(delta.total_seconds() * 1000))


def _safe_failure(value: Any, state: str) -> dict[str, Any] | None:
    if state not in FAILED_STATES:
        return None
    item = value if isinstance(value, Mapping) else {}
    code = item.get("code") if isinstance(item.get("code"), str) else f"avatar_seat_{state}"
    message = item.get("message") if isinstance(item.get("message"), str) else (
        "The Avatar seat ended without a trusted sealed result."
    )
    retryable = item.get("retryable") if isinstance(item.get("retryable"), bool) else False
    return {
        "code": code[:120],
        "message": message[:500],
        "retryable": retryable,
    }


class AvatarCouncilStore:
    """Append-only roster and Council seal over independently executed Avatar jobs.

    The store never starts, probes, refreshes, cancels, or approves Hermes work. It
    only binds already-created executor jobs and projects their append-only truth.
    """

    def __init__(
        self,
        db: Database,
        *,
        executor: HermesAvatarExecutor | None = None,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.executor = executor or HermesAvatarExecutor(db)
        self.tool_authority = authority_store or self.executor.tool_authority
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS avatar_councils (
              id TEXT PRIMARY KEY,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL UNIQUE,
              project_id TEXT,
              mode TEXT NOT NULL,
              requested_by TEXT NOT NULL,
              tool_authority_record_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS avatar_council_seals (
              id TEXT PRIMARY KEY,
              council_id TEXT NOT NULL UNIQUE REFERENCES avatar_councils(id),
              seal_json TEXT NOT NULL,
              seal_digest TEXT NOT NULL,
              sealed_by TEXT NOT NULL,
              sealed_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS avatar_councils_no_update
            BEFORE UPDATE ON avatar_councils
            BEGIN SELECT RAISE(ABORT, 'Avatar Councils are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_councils_no_delete
            BEFORE DELETE ON avatar_councils
            BEGIN SELECT RAISE(ABORT, 'Avatar Councils are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_council_seals_no_update
            BEFORE UPDATE ON avatar_council_seals
            BEGIN SELECT RAISE(ABORT, 'Avatar Council seals are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_council_seals_no_delete
            BEFORE DELETE ON avatar_council_seals
            BEGIN SELECT RAISE(ABORT, 'Avatar Council seals are immutable'); END;
            """
        )
        self.db.connection.commit()

    def _job_request(self, job_id: str) -> tuple[dict[str, Any], str]:
        row = self.db.one(
            "SELECT provider_request_json,provider_request_digest FROM avatar_execution_jobs WHERE id=?",
            (job_id,),
        )
        if row is None:
            raise AvatarCouncilError(
                "avatar_council_job_missing",
                "Every Avatar Council seat must reference an existing executor job.",
                status=404,
                details={"jobId": job_id},
            )
        try:
            request = validate_provider_request(json_load(row["provider_request_json"], {}))
        except Exception as error:
            raise AvatarCouncilError(
                "avatar_council_job_request_invalid",
                "An Avatar Council seat has an invalid stored provider request.",
            ) from error
        request_digest = _digest(request)
        if row["provider_request_digest"] != request_digest:
            raise AvatarCouncilError(
                "avatar_council_job_request_invalid",
                "An Avatar Council seat provider request failed digest verification.",
            )
        return request, request_digest

    def _definition(self, job_ids: Sequence[str]) -> dict[str, Any]:
        if not isinstance(job_ids, Sequence) or isinstance(job_ids, (str, bytes)):
            raise AvatarCouncilError(
                "avatar_council_contract_invalid",
                "jobIds must be an ordered list of one to three executor jobs.",
                status=400,
            )
        normalized = [_identifier(value, f"jobIds[{index}]") for index, value in enumerate(job_ids)]
        if not 1 <= len(normalized) <= 3:
            raise AvatarCouncilError(
                "avatar_council_seat_limit",
                "An Avatar Council requires one to three seats.",
                status=400,
            )
        if len(set(normalized)) != len(normalized):
            raise AvatarCouncilError(
                "avatar_council_duplicate_job",
                "Each Avatar Council seat requires a distinct executor job.",
                status=400,
            )

        seats: list[dict[str, Any]] = []
        requests: list[dict[str, Any]] = []
        for ordinal, job_id in enumerate(normalized, start=1):
            request, request_digest = self._job_request(job_id)
            job = self.executor.get_job(job_id, include_events=False)
            identity = request["identity"]
            card = request["card"]
            seat = {
                "seatId": f"avatar-seat-{_digest({'jobId': job_id, 'ordinal': ordinal})[:24]}",
                "ordinal": ordinal,
                "jobId": job_id,
                "invocationId": request["invocationId"],
                "providerRequestDigest": request_digest,
                "cardId": card["cardId"],
                "cardRevisionId": card["cardRevisionId"],
                "cardRole": card["role"],
                "registryAgentId": identity["registryAgentId"],
                "displayName": identity.get("displayName"),
                "logicalRole": identity["role"],
                "bindingId": job["binding"]["bindingId"],
                "registryBinding": _copy(identity["registryBinding"]),
                "executorProfileId": identity["executorProfileId"],
            }
            seats.append(seat)
            requests.append(request)

        expected_roles = list(CARD_ROLES[: len(seats)])
        if [seat["cardRole"] for seat in seats] != expected_roles:
            raise AvatarCouncilError(
                "avatar_council_role_order_invalid",
                "Council seats must be ordered primary, companion, then sentinel.",
                status=400,
            )
        if len({seat["cardId"] for seat in seats}) != len(seats):
            raise AvatarCouncilError(
                "avatar_council_duplicate_card",
                "Each Avatar Council seat must use a different Card.",
                status=400,
            )
        if len({seat["registryAgentId"] for seat in seats}) != len(seats):
            raise AvatarCouncilError(
                "avatar_council_actor_separation_required",
                "Independent Avatar Council seats require distinct Registry actors.",
                status=400,
            )
        if any(
            seat["registryAgentId"] == seat["logicalRole"]
            or seat["registryAgentId"].startswith("role-template:")
            for seat in seats
        ):
            raise AvatarCouncilError(
                "avatar_council_actor_role_conflated",
                "Avatar actor identity must remain distinct from its logical role.",
                status=400,
            )
        if len({seat["invocationId"] for seat in seats}) != len(seats):
            raise AvatarCouncilError(
                "avatar_council_execution_separation_required",
                "Independent Avatar Council seats require distinct invocation identities.",
                status=400,
            )

        base_state = requests[0]["baseState"]
        context_digest = _digest(requests[0]["contextPacket"])
        mode = requests[0]["mode"]
        for request in requests[1:]:
            if request["baseState"] != base_state or _digest(request["contextPacket"]) != context_digest:
                raise AvatarCouncilError(
                    "avatar_council_context_mismatch",
                    "Every Avatar Council seat must evaluate the same immutable context and base state.",
                    status=400,
                )
            if request["mode"] != mode:
                raise AvatarCouncilError(
                    "avatar_council_mode_mismatch",
                    "Every Avatar Council seat must use the same bounded mode.",
                    status=400,
                )

        return {
            "schemaVersion": "hapa.avatar-council-definition.v1",
            "mode": mode,
            "projectId": base_state.get("projectId"),
            "baseVersionId": base_state.get("baseVersionId"),
            "acceptedHeadDigest": base_state["acceptedHeadDigest"],
            "evaluationUnitDigest": base_state["evaluationUnitDigest"],
            "contextPacketDigest": context_digest,
            "seatCount": len(seats),
            "seats": seats,
            "roleSeparation": {
                "onePrimary": seats[0]["cardRole"] == "primary",
                "uniqueCardRoles": len({seat["cardRole"] for seat in seats}) == len(seats),
                "uniqueRegistryActors": len({seat["registryAgentId"] for seat in seats}) == len(seats),
                "distinctActorAndLogicalRole": all(
                    seat["registryAgentId"] != seat["logicalRole"] for seat in seats
                ),
                "distinctExecutionIdentities": len({seat["invocationId"] for seat in seats}) == len(seats),
            },
        }

    def _authorize_proposal(
        self,
        *,
        council_id: str,
        definition: Mapping[str, Any],
        operation: str,
        actor_id: str,
        expected_state_digest: str,
    ) -> dict[str, Any]:
        target = authority_target(
            project_id=definition.get("projectId"),
            resource_type="avatar-execution",
            resource_id=council_id,
            subject_id=definition["acceptedHeadDigest"],
            operation=operation,
            expected_state_digest=expected_state_digest,
            request_binding={
                "definitionDigest": _digest(definition),
                "orderedJobIds": [seat["jobId"] for seat in definition["seats"]],
                "orderedProviderRequestDigests": [
                    seat["providerRequestDigest"] for seat in definition["seats"]
                ],
                "seatCount": definition["seatCount"],
                "operation": operation,
            },
        )
        key = f"avatar-council-{operation}-{_digest({'actorId': actor_id, 'target': target})[:32]}"
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action="propose",
                scope="avatar-execution",
                target=target,
                idempotency_key=key,
            )
        except ToolAuthorityError as error:
            raise AvatarCouncilError(
                "avatar_council_tool_authority_denied",
                "Tool Authority denied this exact Avatar Council proposal operation.",
                status=error.status,
                details={
                    "auditRecordId": error.audit_record.get("recordId") if error.audit_record else None,
                    "reasonCode": error.audit_record.get("reasonCode") if error.audit_record else None,
                },
            ) from error

    def create(
        self,
        job_ids: Sequence[str],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        actor = _identifier(actor_id, "actorId")
        definition = self._definition(job_ids)
        request_digest = _digest(definition)
        existing = self.db.one(
            "SELECT id FROM avatar_councils WHERE request_digest=?",
            (request_digest,),
        )
        if existing is not None:
            return self.get(existing["id"])
        council_id = f"avatarcouncil-{request_digest[:24]}"
        authority = self._authorize_proposal(
            council_id=council_id,
            definition=definition,
            operation="create",
            actor_id=actor,
            expected_state_digest=definition["acceptedHeadDigest"],
        )
        created_at = utc_now()
        with self.db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO avatar_councils(
                  id,request_json,request_digest,project_id,mode,requested_by,
                  tool_authority_record_id,created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    council_id,
                    json_dump(definition),
                    request_digest,
                    definition["projectId"],
                    definition["mode"],
                    actor,
                    authority["recordId"],
                    created_at,
                ),
            )
            self.db.append_event(
                "avatar-council.created",
                "avatar-council",
                council_id,
                {
                    "requestDigest": request_digest,
                    "seatCount": definition["seatCount"],
                    "orderedJobIds": [seat["jobId"] for seat in definition["seats"]],
                    "toolAuthorityRecordId": authority["recordId"],
                },
                actor,
                connection=connection,
            )
        return self.get(council_id)

    def _row(self, council_id: str) -> dict[str, Any]:
        council_id = _identifier(council_id, "councilId")
        row = self.db.one("SELECT * FROM avatar_councils WHERE id=?", (council_id,))
        if row is None:
            raise AvatarCouncilError(
                "avatar_council_missing",
                "The requested Avatar Council does not exist.",
                status=404,
                details={"councilId": council_id},
            )
        return row

    def _start_authority(
        self,
        job: Mapping[str, Any],
        request: Mapping[str, Any],
        request_digest: str,
    ) -> dict[str, Any]:
        allowed_events = [
            event
            for event in job.get("events", [])
            if event["eventType"] == "avatar-execution.tool-authority-allowed"
            and event["payload"].get("operation") == "start"
        ]
        allowed_event = allowed_events[0] if len(allowed_events) == 1 else None
        record_id = allowed_event["payload"].get("toolAuthorityRecordId") if allowed_event else None
        try:
            record = self.tool_authority.get(record_id) if isinstance(record_id, str) else None
        except ToolAuthorityError:
            record = None
        identity = request["identity"]
        base_state = request["baseState"]
        binding = job["binding"]
        executor = binding["executor"]
        session_material = {
            "registryAgentId": identity["registryAgentId"],
            "projectId": base_state.get("projectId"),
            "baseVersionId": base_state.get("baseVersionId"),
            "mode": request["mode"],
            "role": identity["role"],
        }
        session_id = f"hws_{_digest(session_material)[:40]}"
        expected_target = authority_target(
            project_id=base_state.get("projectId"),
            resource_type="avatar-execution",
            resource_id=job["invocationId"],
            subject_id=job["jobId"],
            operation="start",
            expected_state_digest=base_state["acceptedHeadDigest"],
            request_binding={
                "providerRequestDigest": request_digest,
                "bindingId": binding["bindingId"],
                "profileId": executor["profileId"],
                "sessionId": session_id,
                "remoteMethod": "POST",
                "remotePathDigest": _digest("/v1/runs"),
            },
            target_role=binding["role"],
            registry_agent_id=binding["registryAgentId"],
            external_node_id="hermes-" + _digest(
                {
                    "endpoint": executor["endpoint"],
                    "profileId": executor["profileId"],
                    "adapterId": ADAPTER_ID,
                }
            )[:24],
            external_origin_digest=_digest(executor["endpoint"]),
        )
        valid = bool(
            record
            and record["decision"] == "allow"
            and record["action"] == "external-mutation"
            and record["scope"] == "avatar-execution"
            and record["actorId"] == job["createdBy"]
            and record["exactTarget"] == expected_target
            and record["targetDigest"] == _digest(expected_target)
            and allowed_event["payload"].get("action") == "external-mutation"
            and allowed_event["payload"].get("toolAuthorityTargetDigest")
            == record["targetDigest"]
            and allowed_event["payload"].get("externalMutationPerformed") is False
        )
        return {
            "decision": "allow" if valid else "missing-or-invalid",
            "recordId": record_id,
            "valid": valid,
            "action": "external-mutation",
            "scope": "avatar-execution",
            "operation": "start",
            "externalMutationPerformedByAudit": False,
        }

    def _seat(self, definition_seat: Mapping[str, Any]) -> dict[str, Any]:
        job = self.executor.get_job(definition_seat["jobId"], include_events=True)
        request, request_digest = self._job_request(definition_seat["jobId"])
        replay = self.executor.replay(definition_seat["jobId"])
        start_authority = self._start_authority(job, request, request_digest)
        output = job.get("sealedOutput")
        response = output.get("response") if isinstance(output, Mapping) else None
        response_valid = False
        if isinstance(response, Mapping):
            try:
                checked = validate_provider_response(response, request)
                response_valid = checked == response
            except ProviderContractError:
                response_valid = False
        sealed_result = None
        if (
            isinstance(output, Mapping)
            and response_valid
            and replay["valid"]
            and replay["sealedOutput"]
        ):
            result = response.get("result") if isinstance(response, Mapping) else None
            sealed_result = {
                "outputId": output["outputId"],
                "responseDigest": output["responseDigest"],
                "resultDigest": _digest(result) if isinstance(result, Mapping) else None,
                "sealedBy": output["sealedBy"],
                "sealedAt": output["sealedAt"],
                "result": _copy(result) if isinstance(result, Mapping) else None,
            }

        events = job.get("events", [])
        completed_at = (
            output["sealedAt"]
            if isinstance(output, Mapping)
            else events[-1]["createdAt"] if events else job["createdAt"]
        )
        provider = {
            "providerId": "hermes-agent",
            "providerVersion": job["binding"]["executor"]["providerVersion"],
            "adapterId": "hapa-wisdom-hermes-runs",
            "modelId": job["binding"]["executor"]["expectedModelId"],
            "modelVersion": job["binding"]["executor"]["modelVersion"],
        }
        if isinstance(response, Mapping) and response_valid:
            provenance = response.get("executionProvenance") or {}
            provider = {
                key: provenance.get(key)
                for key in ("providerId", "providerVersion", "adapterId", "modelId", "modelVersion")
            }

        verified = bool(
            job["state"] == "completed"
            and output
            and replay["valid"]
            and replay["sealedOutput"]
            and response_valid
            and start_authority["valid"]
            and request_digest == definition_seat["providerRequestDigest"]
            and job["invocationId"] == definition_seat["invocationId"]
        )
        rejected = any(
            event["payload"].get("avatarParticipation") == "invoked-output-rejected"
            for event in events
        )
        participation = (
            "verified-executed"
            if verified
            else "invoked-output-rejected"
            if rejected
            else "invoked-incomplete"
            if job["state"] in {"running", "waiting-for-approval", "cancel-requested", *FAILED_STATES}
            else "not-invoked"
        )
        return {
            "seatId": definition_seat["seatId"],
            "ordinal": definition_seat["ordinal"],
            "card": {
                "cardId": definition_seat["cardId"],
                "cardRevisionId": definition_seat["cardRevisionId"],
                "role": definition_seat["cardRole"],
            },
            "participant": {
                "actorId": definition_seat["registryAgentId"],
                "displayName": definition_seat.get("displayName"),
                "logicalRole": definition_seat["logicalRole"],
                "avatarParticipation": participation,
                "registryBinding": _copy(definition_seat["registryBinding"]),
                "executorProfileId": definition_seat["executorProfileId"],
            },
            "provider": provider,
            "capability": _copy(definition_seat["registryBinding"]["capability"]),
            "status": job["state"],
            "terminal": job["terminal"],
            "startedAt": job["createdAt"],
            "completedAt": completed_at if job["terminal"] else None,
            "durationMs": _duration_ms(job["createdAt"], completed_at),
            "jobId": job["jobId"],
            "invocationId": job["invocationId"],
            "executorSessionId": job["executorSessionId"],
            "toolAuthority": start_authority,
            "independentOutputSeal": {
                "valid": verified,
                "jobReplayValid": replay["valid"],
                "providerResponseValid": response_valid,
                "responseDigest": output.get("responseDigest") if isinstance(output, Mapping) else None,
                "outputId": output.get("outputId") if isinstance(output, Mapping) else None,
            },
            "sealedResult": sealed_result,
            "failure": _safe_failure(job.get("error"), job["state"]),
        }

    @staticmethod
    def _dissent(seats: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        positions: list[dict[str, Any]] = []
        for seat in seats:
            sealed = seat.get("sealedResult") or {}
            result = sealed.get("result") if isinstance(sealed, Mapping) else None
            if not isinstance(result, Mapping):
                continue
            guardrail_risks = [
                item.get("guardrail")
                for item in result.get("guardrailChecks", [])
                if isinstance(item, Mapping) and item.get("status") == "risk"
            ]
            positions.append(
                {
                    "seatId": seat["seatId"],
                    "actorId": seat["participant"]["actorId"],
                    "cardId": seat["card"]["cardId"],
                    "applicable": result.get("applicable"),
                    "score": (result.get("score") or {}).get("value"),
                    "confidence": result.get("confidence"),
                    "diagnosis": result.get("diagnosis"),
                    "action": _copy(result.get("action")),
                    "preserve": _copy(result.get("preserve", [])),
                    "successTest": _copy(result.get("successTest")),
                    "guardrailRisks": guardrail_risks,
                }
            )

        dimensions: list[dict[str, Any]] = []
        comparisons = {
            "applicability": lambda position: position["applicable"],
            "score": lambda position: position["score"],
            "action-kind": lambda position: (position["action"] or {}).get("kind"),
            "action-target": lambda position: (position["action"] or {}).get("target"),
            "guardrail-risk": lambda position: position["guardrailRisks"],
        }
        for name, getter in comparisons.items():
            values = [{"seatId": position["seatId"], "value": getter(position)} for position in positions]
            if len({_digest(value["value"]) for value in values}) > 1:
                dimensions.append({"dimension": name, "positions": values})
        all_complete = len(positions) == len(seats) and all(
            seat["status"] == "completed" for seat in seats
        )
        return {
            "state": "complete" if all_complete else "partial-visible-no-verdict",
            "present": bool(dimensions),
            "positions": positions,
            "differences": dimensions,
            "humanDecisionRequired": bool(dimensions) or not all_complete,
            "noPreferenceSelected": True,
            "partialResultsAccepted": False,
        }

    def _seal_document(self, row: Mapping[str, Any]) -> dict[str, Any] | None:
        seal_row = self.db.one("SELECT * FROM avatar_council_seals WHERE council_id=?", (row["id"],))
        if seal_row is None:
            return None
        seal = json_load(seal_row["seal_json"], {})
        if seal_row["seal_digest"] != _digest(seal):
            raise AvatarCouncilError(
                "avatar_council_seal_invalid",
                "The immutable Avatar Council seal failed digest verification.",
            )
        return seal

    def get(self, council_id: str) -> dict[str, Any]:
        row = self._row(council_id)
        definition = json_load(row["request_json"], {})
        if row["request_digest"] != _digest(definition):
            raise AvatarCouncilError(
                "avatar_council_definition_invalid",
                "The immutable Avatar Council definition failed digest verification.",
            )
        seats = [self._seat(item) for item in definition["seats"]]
        counts = {state: sum(seat["status"] == state for seat in seats) for state in (
            "queued", "running", "waiting-for-approval", "cancel-requested",
            "completed", "failed", "cancelled", "timed-out",
        )}
        verified = sum(
            seat["participant"]["avatarParticipation"] == "verified-executed"
            for seat in seats
        )
        if all(seat["status"] == "completed" for seat in seats):
            state = "completed"
        elif any(seat["status"] in FAILED_STATES for seat in seats):
            state = "failed"
        elif any(seat["status"] in {"running", "waiting-for-approval", "cancel-requested"} for seat in seats):
            state = "running"
        else:
            state = "queued"
        response_digests = [
            seat["independentOutputSeal"]["responseDigest"]
            for seat in seats
            if seat["independentOutputSeal"]["responseDigest"] is not None
        ]
        independent = (
            verified == len(seats)
            and len(response_digests) == len(set(response_digests)) == len(seats)
        )
        for seat in seats:
            digest = seat["independentOutputSeal"]["responseDigest"]
            seat["independentOutputSeal"]["uniqueWithinCouncil"] = bool(
                digest and response_digests.count(digest) == 1
            )
            seat["independentOutputSeal"]["valid"] = bool(
                seat["independentOutputSeal"]["valid"]
                and seat["independentOutputSeal"]["uniqueWithinCouncil"]
            )
        dissent = self._dissent(seats)
        failed_seat_ids = [seat["seatId"] for seat in seats if seat["status"] != "completed"]
        seal = self._seal_document(row)
        result = {
            "schemaVersion": COUNCIL_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "councilId": row["id"],
            "projectId": row["project_id"],
            "mode": row["mode"],
            "state": state,
            "terminal": all(seat["terminal"] for seat in seats),
            "requestDigest": row["request_digest"],
            "requestedBy": row["requested_by"],
            "createdAt": row["created_at"],
            "seatCount": len(seats),
            "completion": {
                "requested": len(seats),
                "verifiedExecuted": verified,
                **counts,
                "allVerifiedExecuted": verified == len(seats),
            },
            "roleSeparation": _copy(definition["roleSeparation"]),
            "seats": seats,
            "independentOutputSeals": independent,
            "dissent": dissent,
            "councilFailure": (
                {
                    "code": "avatar_council_incomplete",
                    "message": "One or more Avatar seats ended without a trusted sealed result.",
                    "seatIds": failed_seat_ids,
                }
                if failed_seat_ids and all(seat["terminal"] for seat in seats)
                else None
            ),
            "seal": seal,
            "toolAuthority": {
                "createRecordId": row["tool_authority_record_id"],
                "allSeatStartsAllowed": all(seat["toolAuthority"]["valid"] for seat in seats),
                "acceptedHeadWriteAllowed": False,
                "canonWriteAllowed": False,
                "externalMutationAllowedByCouncil": False,
            },
            "truthStatus": (
                "verified-avatar-hypotheses"
                if seal is not None
                else "attempt-only-no-council-verdict"
            ),
            "truthBoundary": TRUTH_BOUNDARY,
            "projectionDigest": "",
        }
        result["projectionDigest"] = _digest({key: value for key, value in result.items() if key != "projectionDigest"})
        return result

    def list(self, *, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise AvatarCouncilError(
                "avatar_council_contract_invalid",
                "limit must be between 1 and 500.",
                status=400,
            )
        params: list[Any] = []
        where = ""
        normalized_project_id = None
        if project_id is not None:
            project = _identifier(project_id, "projectId")
            normalized_project_id = project
            where = " WHERE project_id=?"
            params.append(project)
        rows = self.db.all(
            f"SELECT id FROM avatar_councils{where} ORDER BY created_at DESC,id DESC LIMIT ?",
            (*params, limit),
        )
        items = [self.get(row["id"]) for row in rows]
        return {
            "schemaVersion": COUNCIL_LIST_SCHEMA_VERSION,
            "projectId": normalized_project_id,
            "count": len(items),
            "items": items,
            "writePerformed": False,
        }

    def _assert_current_head(self, definition: Mapping[str, Any]) -> None:
        project_id = definition.get("projectId")
        if project_id is None:
            return
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        )
        version = (
            self.db.one(
                "SELECT content_digest FROM manuscript_versions WHERE id=?",
                (project["current_manuscript_version_id"],),
            )
            if project and project.get("current_manuscript_version_id")
            else None
        )
        if not version or version["content_digest"] != definition["acceptedHeadDigest"]:
            raise AvatarCouncilError(
                "avatar_council_head_drift",
                "The accepted manuscript head changed before the Council could be sealed.",
            )

    def seal(
        self,
        council_id: str,
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        row = self._row(council_id)
        existing = self._seal_document(row)
        if existing is not None:
            return self.get(council_id)
        current = self.get(council_id)
        definition = json_load(row["request_json"], {})
        self._assert_current_head(definition)
        if (
            current["state"] != "completed"
            or not current["completion"]["allVerifiedExecuted"]
            or not current["independentOutputSeals"]
            or not current["toolAuthority"]["allSeatStartsAllowed"]
        ):
            raise AvatarCouncilError(
                "avatar_council_not_sealable",
                "A Council seal requires every independent Avatar seat to complete with valid authority and output seals.",
                details={
                    "state": current["state"],
                    "verifiedExecuted": current["completion"]["verifiedExecuted"],
                    "seatCount": current["seatCount"],
                },
            )
        actor = _identifier(actor_id, "actorId")
        state_digest = _digest(
            {
                "requestDigest": current["requestDigest"],
                "orderedResponseDigests": [
                    seat["independentOutputSeal"]["responseDigest"] for seat in current["seats"]
                ],
                "dissent": current["dissent"],
            }
        )
        authority = self._authorize_proposal(
            council_id=council_id,
            definition=definition,
            operation="revise",
            actor_id=actor,
            expected_state_digest=state_digest,
        )
        sealed_at = utc_now()
        seal = {
            "schemaVersion": COUNCIL_SEAL_SCHEMA_VERSION,
            "councilId": council_id,
            "requestDigest": current["requestDigest"],
            "seatCount": current["seatCount"],
            "orderedSeatIds": [seat["seatId"] for seat in current["seats"]],
            "orderedJobIds": [seat["jobId"] for seat in current["seats"]],
            "orderedInvocationIds": [seat["invocationId"] for seat in current["seats"]],
            "orderedResponseDigests": [
                seat["independentOutputSeal"]["responseDigest"] for seat in current["seats"]
            ],
            "independentOutputSeals": True,
            "allSeatsVerifiedExecuted": True,
            "partialResultsAccepted": False,
            "dissentDigest": _digest(current["dissent"]),
            "toolAuthorityRecordId": authority["recordId"],
            "sealedBy": actor,
            "sealedAt": sealed_at,
        }
        seal_digest = _digest(seal)
        with self.db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO avatar_council_seals(
                  id,council_id,seal_json,seal_digest,sealed_by,sealed_at
                ) VALUES(?,?,?,?,?,?)
                """,
                (new_id("avatarcouncilseal"), council_id, json_dump(seal), seal_digest, actor, sealed_at),
            )
            self.db.append_event(
                "avatar-council.sealed",
                "avatar-council",
                council_id,
                {
                    "requestDigest": current["requestDigest"],
                    "seatCount": current["seatCount"],
                    "orderedResponseDigests": seal["orderedResponseDigests"],
                    "dissentDigest": seal["dissentDigest"],
                    "sealDigest": seal_digest,
                    "toolAuthorityRecordId": authority["recordId"],
                    "partialResultsAccepted": False,
                },
                actor,
                connection=connection,
            )
        return self.get(council_id)

    def replay(self, council_id: str) -> dict[str, Any]:
        row = self._row(council_id)
        errors: list[str] = []
        definition = json_load(row["request_json"], {})
        if _digest(definition) != row["request_digest"]:
            errors.append("definition digest mismatch")
        job_replays: list[dict[str, Any]] = []
        for seat in definition.get("seats", []):
            try:
                replay = self.executor.replay(seat["jobId"])
                job_replays.append(
                    {
                        "seatId": seat["seatId"],
                        "jobId": seat["jobId"],
                        "valid": replay["valid"],
                        "sealedOutput": replay["sealedOutput"],
                        "lastEventDigest": replay["lastEventDigest"],
                    }
                )
                if not replay["valid"]:
                    errors.append(f"seat {seat['seatId']} job replay failed")
            except Exception:
                job_replays.append(
                    {
                        "seatId": seat.get("seatId"),
                        "jobId": seat.get("jobId"),
                        "valid": False,
                        "sealedOutput": False,
                        "lastEventDigest": None,
                    }
                )
                errors.append("a referenced Avatar job is missing or invalid")
        seal_valid = True
        seal_row = self.db.one("SELECT * FROM avatar_council_seals WHERE council_id=?", (row["id"],))
        if seal_row is not None:
            seal = json_load(seal_row["seal_json"], {})
            seal_valid = seal_row["seal_digest"] == _digest(seal)
            if not seal_valid:
                errors.append("Council seal digest mismatch")
        return {
            "schemaVersion": COUNCIL_REPLAY_SCHEMA_VERSION,
            "councilId": row["id"],
            "valid": not errors,
            "requestDigest": row["request_digest"],
            "jobReplays": job_replays,
            "sealPresent": seal_row is not None,
            "sealValid": seal_valid,
            "errors": errors,
            "writePerformed": False,
        }
