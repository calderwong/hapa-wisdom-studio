from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Mapping, Sequence

from .avatar_councils import AvatarCouncilError, AvatarCouncilStore
from .db import Database, json_dump, json_load, new_id, utc_now
from .tool_authority import ToolAuthorityError, authority_target


RETRY_REQUEST_SCHEMA_VERSION = "hapa.avatar-council-retry-request.v1"
RECOVERY_SCHEMA_VERSION = "hapa.avatar-council-recovery.v1"
RECOVERY_REPLAY_SCHEMA_VERSION = "hapa.avatar-council-recovery-replay.v1"
RECOVERY_RUN_SCHEMA_VERSION = "hapa.avatar-council-recovery-run.v1"
RECOVERY_STORE_VERSION = "hapa-avatar-council-recovery/1.0.0"

RECOVERY_TRUTH_BOUNDARY = (
    "Avatar Council recovery is a local append-only lineage operation over already-recorded executor jobs. "
    "It never provisions, probes, starts, refreshes, approves, cancels, or retries Hermes. A successor "
    "Council remains attempt-only until every replacement job independently proves verified execution and "
    "the successor receives its own aggregate seal. Prior attempts, partial outputs, result seals, failures, "
    "and dissent remain immutable. Recovery never writes Card Experience, story state, canon, or the accepted head."
)


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identifier(value: Any, path: str, *, maximum: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            f"{path} must be a non-empty bounded identifier.",
            status=400,
        )
    result = value.strip()
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:/-")
    if result[0] not in set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") or any(
        character not in allowed for character in result
    ):
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            f"{path} must be a stable identifier.",
            status=400,
        )
    return result


def _closed_retry_request(value: Mapping[str, Any], parent_council_id: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "Avatar Council retry requires one JSON object.",
            status=400,
        )
    expected = {
        "schemaVersion",
        "idempotencyKey",
        "expectedParentProjectionDigest",
        "replacements",
    }
    if set(value) != expected:
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "Avatar Council retry accepts only its closed recovery fields.",
            status=400,
            details={"unsupportedFields": sorted(set(value) - expected)},
        )
    if value.get("schemaVersion") != RETRY_REQUEST_SCHEMA_VERSION:
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "Avatar Council retry requires the current request schema.",
            status=400,
        )
    expected_digest = value.get("expectedParentProjectionDigest")
    if not isinstance(expected_digest, str) or len(expected_digest) != 64 or any(
        character not in "0123456789abcdef" for character in expected_digest
    ):
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "expectedParentProjectionDigest must be one lowercase SHA-256 digest.",
            status=400,
        )
    replacements_value = value.get("replacements")
    if not isinstance(replacements_value, list) or not 1 <= len(replacements_value) <= 3:
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "replacements must contain one to three exact seat/job bindings.",
            status=400,
        )
    replacements: list[dict[str, str]] = []
    for index, item in enumerate(replacements_value):
        if not isinstance(item, Mapping) or set(item) != {"seatId", "jobId"}:
            raise AvatarCouncilError(
                "avatar_council_recovery_contract_invalid",
                f"replacements[{index}] must contain only seatId and jobId.",
                status=400,
            )
        replacements.append(
            {
                "seatId": _identifier(item.get("seatId"), f"replacements[{index}].seatId"),
                "jobId": _identifier(item.get("jobId"), f"replacements[{index}].jobId"),
            }
        )
    if len({item["seatId"] for item in replacements}) != len(replacements):
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "Each retry replacement must identify a distinct Council seat.",
            status=400,
        )
    if len({item["jobId"] for item in replacements}) != len(replacements):
        raise AvatarCouncilError(
            "avatar_council_recovery_contract_invalid",
            "Each retry replacement must identify a distinct executor job.",
            status=400,
        )
    return {
        "schemaVersion": RETRY_REQUEST_SCHEMA_VERSION,
        "parentCouncilId": _identifier(parent_council_id, "parentCouncilId"),
        "idempotencyKey": _identifier(value.get("idempotencyKey"), "idempotencyKey", maximum=200),
        "expectedParentProjectionDigest": expected_digest,
        "replacements": replacements,
    }


class AvatarCouncilRecoveryStore:
    """Append-only retry lineage for local Council composition.

    A retry command binds terminal incomplete seats to executor jobs that already
    exist in the Studio ledger. Materialization creates only a successor Council;
    it cannot contact an external node or mutate prior attempts.
    """

    def __init__(
        self,
        db: Database,
        *,
        councils: AvatarCouncilStore | None = None,
    ):
        self.db = db
        self.councils = councils or AvatarCouncilStore(db)
        self.tool_authority = self.councils.tool_authority
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS avatar_council_recovery_commands (
              id TEXT PRIMARY KEY,
              parent_council_id TEXT NOT NULL UNIQUE REFERENCES avatar_councils(id),
              idempotency_key TEXT NOT NULL,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL,
              planned_child_council_id TEXT NOT NULL UNIQUE,
              requested_by TEXT NOT NULL,
              tool_authority_record_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(parent_council_id, idempotency_key)
            );

            CREATE TABLE IF NOT EXISTS avatar_council_recovery_materializations (
              id TEXT PRIMARY KEY,
              recovery_command_id TEXT NOT NULL UNIQUE REFERENCES avatar_council_recovery_commands(id),
              child_council_id TEXT NOT NULL UNIQUE REFERENCES avatar_councils(id),
              materialization_json TEXT NOT NULL,
              materialization_digest TEXT NOT NULL,
              materialized_by TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS avatar_council_recovery_commands_no_update
            BEFORE UPDATE ON avatar_council_recovery_commands
            BEGIN SELECT RAISE(ABORT, 'Avatar Council recovery commands are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_council_recovery_commands_no_delete
            BEFORE DELETE ON avatar_council_recovery_commands
            BEGIN SELECT RAISE(ABORT, 'Avatar Council recovery commands are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_council_recovery_materializations_no_update
            BEFORE UPDATE ON avatar_council_recovery_materializations
            BEGIN SELECT RAISE(ABORT, 'Avatar Council recovery materializations are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_council_recovery_materializations_no_delete
            BEFORE DELETE ON avatar_council_recovery_materializations
            BEGIN SELECT RAISE(ABORT, 'Avatar Council recovery materializations are immutable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _incomplete_seats(council: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [
            _copy(seat)
            for seat in council.get("seats", [])
            if seat.get("participant", {}).get("avatarParticipation") != "verified-executed"
            or not seat.get("independentOutputSeal", {}).get("valid")
        ]

    def _definition(self, council_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT request_json,request_digest FROM avatar_councils WHERE id=?", (council_id,))
        if row is None:
            raise AvatarCouncilError(
                "avatar_council_missing",
                "The requested Avatar Council does not exist.",
                status=404,
                details={"councilId": council_id},
            )
        definition = json_load(row["request_json"], {})
        if row["request_digest"] != _digest(definition):
            raise AvatarCouncilError(
                "avatar_council_definition_invalid",
                "The immutable Avatar Council definition failed digest verification.",
            )
        return definition

    def _job_retry_identity(self, job_id: str) -> dict[str, Any]:
        request, request_digest = self.councils._job_request(job_id)
        identity = request["identity"]
        registry_binding = identity["registryBinding"]
        return {
            "providerRequestDigest": request_digest,
            "mode": request["mode"],
            "contextPacketDigest": _digest(request["contextPacket"]),
            "baseState": _copy(request["baseState"]),
            "card": _copy(request["card"]),
            "registryAgentId": identity["registryAgentId"],
            "logicalRole": identity["role"],
            "capability": _copy(registry_binding["capability"]),
            "invocationId": request["invocationId"],
        }

    @staticmethod
    def _same_retry_seat(original: Mapping[str, Any], replacement: Mapping[str, Any]) -> bool:
        keys = (
            "mode",
            "contextPacketDigest",
            "baseState",
            "card",
            "registryAgentId",
            "logicalRole",
            "capability",
        )
        return all(original.get(key) == replacement.get(key) for key in keys)

    def _lineage_rows(self, council_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """
            SELECT command.*,materialization.child_council_id,
                   materialization.materialization_json,materialization.materialization_digest,
                   materialization.materialized_by,materialization.created_at AS materialized_at
              FROM avatar_council_recovery_commands command
              LEFT JOIN avatar_council_recovery_materializations materialization
                ON materialization.recovery_command_id=command.id
             ORDER BY command.created_at,command.id
            """
        )
        by_parent = {row["parent_council_id"]: row for row in rows}
        by_child = {row["child_council_id"]: row for row in rows if row.get("child_council_id")}
        root = council_id
        visited: set[str] = set()
        while root in by_child:
            if root in visited:
                raise AvatarCouncilError(
                    "avatar_council_recovery_lineage_invalid",
                    "Avatar Council recovery ancestry contains a cycle.",
                )
            visited.add(root)
            root = by_child[root]["parent_council_id"]
        lineage: list[dict[str, Any]] = []
        current = root
        visited.clear()
        while current in by_parent:
            if current in visited:
                raise AvatarCouncilError(
                    "avatar_council_recovery_lineage_invalid",
                    "Avatar Council recovery descendants contain a cycle.",
                )
            visited.add(current)
            row = by_parent[current]
            lineage.append(row)
            if not row.get("child_council_id"):
                break
            current = row["child_council_id"]
        return lineage

    def _ancestor_job_ids(self, council_id: str) -> set[str]:
        rows = self._lineage_rows(council_id)
        parent_by_child = {
            row["child_council_id"]: row["parent_council_id"]
            for row in rows
            if row.get("child_council_id")
        }
        current: str | None = council_id
        ids: set[str] = set()
        visited: set[str] = set()
        while current is not None:
            if current in visited:
                raise AvatarCouncilError(
                    "avatar_council_recovery_lineage_invalid",
                    "Avatar Council recovery ancestry contains a cycle.",
                )
            visited.add(current)
            definition = self._definition(current)
            ids.update(seat["jobId"] for seat in definition.get("seats", []))
            current = parent_by_child.get(current)
        return ids

    def _councils_referencing_jobs(self, job_ids: Sequence[str]) -> dict[str, set[str]]:
        references = {job_id: set() for job_id in job_ids}
        for row in self.db.all("SELECT id,request_json,request_digest FROM avatar_councils"):
            definition = json_load(row["request_json"], {})
            if row["request_digest"] != _digest(definition):
                raise AvatarCouncilError(
                    "avatar_council_definition_invalid",
                    "An immutable Avatar Council definition failed digest verification.",
                )
            for seat in definition.get("seats", []):
                job_id = seat.get("jobId")
                if job_id in references:
                    references[job_id].add(row["id"])
        return references

    def _authorize(
        self,
        *,
        parent: Mapping[str, Any],
        request: Mapping[str, Any],
        planned_child_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        target = authority_target(
            project_id=parent.get("projectId"),
            resource_type="avatar-execution",
            resource_id=parent["councilId"],
            subject_id=planned_child_id,
            operation="revise",
            expected_state_digest=request["expectedParentProjectionDigest"],
            request_binding={
                "recoveryRequestDigest": _digest(request),
                "orderedReplacementSeatIds": [item["seatId"] for item in request["replacements"]],
                "orderedReplacementJobIds": [item["jobId"] for item in request["replacements"]],
                "plannedChildCouncilId": planned_child_id,
                "externalMutationRequested": False,
                "experienceMutationRequested": False,
            },
        )
        authority_key = "avatar-council-recovery-" + _digest(
            {"actorId": actor_id, "target": target}
        )[:32]
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action="propose",
                scope="avatar-execution",
                target=target,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            raise AvatarCouncilError(
                "avatar_council_recovery_authority_denied",
                "Tool Authority denied this exact local Avatar Council retry lineage operation.",
                status=error.status,
                details={
                    "auditRecordId": error.audit_record.get("recordId") if error.audit_record else None,
                    "reasonCode": error.audit_record.get("reasonCode") if error.audit_record else None,
                },
            ) from error

    def _plan_retry(
        self,
        parent_council_id: str,
        request_value: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[str]]:
        if set(request_value) == {
            "schemaVersion",
            "parentCouncilId",
            "idempotencyKey",
            "expectedParentProjectionDigest",
            "replacements",
        }:
            if request_value.get("parentCouncilId") != parent_council_id:
                raise AvatarCouncilError(
                    "avatar_council_recovery_contract_invalid",
                    "The retry request parent does not match the recovery route.",
                    status=400,
                )
            request = _copy(request_value)
        else:
            request = _closed_retry_request(request_value, parent_council_id)
        parent = self.councils.get(parent_council_id)
        if request["expectedParentProjectionDigest"] != parent["projectionDigest"]:
            raise AvatarCouncilError(
                "avatar_council_recovery_parent_drift",
                "The parent Council projection changed before retry lineage could be appended.",
            )
        if parent["seal"] is not None or parent["truthStatus"] == "verified-avatar-hypotheses":
            raise AvatarCouncilError(
                "avatar_council_recovery_not_allowed",
                "A sealed complete Council cannot be retried.",
            )
        if not parent["terminal"]:
            raise AvatarCouncilError(
                "avatar_council_recovery_not_terminal",
                "Wait for every Council seat to reach a terminal state before linking replacement attempts.",
            )
        incomplete = self._incomplete_seats(parent)
        if not incomplete:
            raise AvatarCouncilError(
                "avatar_council_recovery_not_required",
                "This Council has no incomplete or untrusted seat to replace.",
            )
        candidate_ids = [seat["seatId"] for seat in incomplete]
        replacement_ids = [item["seatId"] for item in request["replacements"]]
        if replacement_ids != candidate_ids:
            raise AvatarCouncilError(
                "avatar_council_recovery_coverage_invalid",
                "Retry replacements must cover every incomplete seat once in original seat order.",
                status=400,
                details={"expectedSeatIds": candidate_ids},
            )
        definition = self._definition(parent_council_id)
        original_by_seat = {
            seat["seatId"]: self._job_retry_identity(seat["jobId"])
            for seat in definition["seats"]
        }
        replacements_by_seat = {item["seatId"]: item["jobId"] for item in request["replacements"]}
        prior_job_ids = self._ancestor_job_ids(parent_council_id)
        ordered_job_ids: list[str] = []
        for seat in definition["seats"]:
            replacement_job_id = replacements_by_seat.get(seat["seatId"])
            if replacement_job_id is None:
                ordered_job_ids.append(seat["jobId"])
                continue
            if replacement_job_id in prior_job_ids:
                raise AvatarCouncilError(
                    "avatar_council_recovery_attempt_reused",
                    "A replacement must be a new executor job, not a prior Council attempt.",
                    status=400,
                    details={"seatId": seat["seatId"], "jobId": replacement_job_id},
                )
            replacement_identity = self._job_retry_identity(replacement_job_id)
            if not self._same_retry_seat(original_by_seat[seat["seatId"]], replacement_identity):
                raise AvatarCouncilError(
                    "avatar_council_recovery_seat_mismatch",
                    "A replacement job changed the seat's Card, actor, capability, Context, mode, or accepted base.",
                    status=400,
                    details={"seatId": seat["seatId"], "jobId": replacement_job_id},
                )
            if replacement_identity["invocationId"] == original_by_seat[seat["seatId"]]["invocationId"]:
                raise AvatarCouncilError(
                    "avatar_council_recovery_invocation_reused",
                    "A replacement executor job requires a distinct invocation identity.",
                    status=400,
                )
            ordered_job_ids.append(replacement_job_id)
        child_definition = self.councils._definition(ordered_job_ids)
        planned_child_id = f"avatarcouncil-{_digest(child_definition)[:24]}"
        references = self._councils_referencing_jobs(
            [item["jobId"] for item in request["replacements"]]
        )
        for item in request["replacements"]:
            unrelated = references[item["jobId"]] - {planned_child_id}
            if unrelated:
                raise AvatarCouncilError(
                    "avatar_council_recovery_attempt_reused",
                    "A replacement executor job is already bound to a different Council attempt.",
                    status=400,
                    details={
                        "seatId": item["seatId"],
                        "jobId": item["jobId"],
                        "councilIds": sorted(unrelated),
                    },
                )
        return request, parent, child_definition, ordered_job_ids

    def request_retry(
        self,
        parent_council_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        parent_council_id = _identifier(parent_council_id, "parentCouncilId")
        actor = _identifier(actor_id, "actorId")
        request = _closed_retry_request(request_value, parent_council_id)
        request_digest = _digest(request)
        existing = self.db.one(
            "SELECT * FROM avatar_council_recovery_commands WHERE parent_council_id=?",
            (parent_council_id,),
        )
        if existing is not None:
            if existing["request_digest"] != request_digest:
                raise AvatarCouncilError(
                    "avatar_council_recovery_idempotency_conflict",
                    "This parent Council already has a different append-only successor command.",
                )
            self._materialize(existing)
            return self.get(parent_council_id)

        request, parent, child_definition, ordered_job_ids = self._plan_retry(
            parent_council_id,
            request,
        )
        planned_child_id = f"avatarcouncil-{_digest(child_definition)[:24]}"
        authority = self._authorize(
            parent=parent,
            request=request,
            planned_child_id=planned_child_id,
            actor_id=actor,
        )
        command_id = f"avatarcouncilrecovery-{_digest({'request': request, 'actorId': actor})[:24]}"
        created_at = utc_now()
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO avatar_council_recovery_commands(
                      id,parent_council_id,idempotency_key,request_json,request_digest,
                      planned_child_council_id,requested_by,tool_authority_record_id,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        command_id,
                        parent_council_id,
                        request["idempotencyKey"],
                        json_dump(request),
                        _digest(request),
                        planned_child_id,
                        actor,
                        authority["recordId"],
                        created_at,
                    ),
                )
                self.db.append_event(
                    "avatar-council.recovery-requested",
                    "avatar-council-recovery",
                    command_id,
                    {
                        "parentCouncilId": parent_council_id,
                        "plannedChildCouncilId": planned_child_id,
                        "requestDigest": _digest(request),
                        "replacementSeatIds": [item["seatId"] for item in request["replacements"]],
                        "replacementJobIds": [item["jobId"] for item in request["replacements"]],
                        "orderedSuccessorJobIds": ordered_job_ids,
                        "toolAuthorityRecordId": authority["recordId"],
                        "externalMutationPerformed": False,
                        "experienceMutationPerformed": False,
                    },
                    actor,
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            concurrent = self.db.one(
                "SELECT * FROM avatar_council_recovery_commands WHERE parent_council_id=?",
                (parent_council_id,),
            )
            if concurrent is None or concurrent["request_digest"] != _digest(request):
                raise AvatarCouncilError(
                    "avatar_council_recovery_idempotency_conflict",
                    "This parent Council already has a different append-only successor command.",
                ) from error
            self._materialize(concurrent)
            return self.get(parent_council_id)
        command = self.db.one("SELECT * FROM avatar_council_recovery_commands WHERE id=?", (command_id,))
        assert command is not None
        self._materialize(command)
        return self.get(parent_council_id)

    def _checked_command(self, row: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
        request = json_load(row["request_json"], {})
        if row["request_digest"] != _digest(request):
            raise AvatarCouncilError(
                "avatar_council_recovery_command_invalid",
                "An immutable Avatar Council recovery command failed digest verification.",
            )
        request, _parent, child_definition, ordered_job_ids = self._plan_retry(
            row["parent_council_id"],
            request,
        )
        planned_child_id = f"avatarcouncil-{_digest(child_definition)[:24]}"
        if planned_child_id != row["planned_child_council_id"]:
            raise AvatarCouncilError(
                "avatar_council_recovery_command_invalid",
                "An immutable Avatar Council recovery command changed its planned child identity.",
            )
        return request, ordered_job_ids

    def _materialize(self, row: Mapping[str, Any]) -> dict[str, Any]:
        existing = self.db.one(
            "SELECT * FROM avatar_council_recovery_materializations WHERE recovery_command_id=?",
            (row["id"],),
        )
        if existing is not None:
            return existing
        request, ordered_job_ids = self._checked_command(row)
        child = self.councils.create(ordered_job_ids, actor_id=row["requested_by"])
        if child["councilId"] != row["planned_child_council_id"]:
            raise AvatarCouncilError(
                "avatar_council_recovery_materialization_invalid",
                "The successor Council identity did not match the sealed recovery plan.",
            )
        materialized_at = utc_now()
        materialization = {
            "schemaVersion": "hapa.avatar-council-recovery-materialization.v1",
            "recoveryCommandId": row["id"],
            "parentCouncilId": row["parent_council_id"],
            "childCouncilId": child["councilId"],
            "requestDigest": row["request_digest"],
            "orderedSuccessorJobIds": ordered_job_ids,
            "replacementSeatIds": [item["seatId"] for item in request["replacements"]],
            "replacementJobIds": [item["jobId"] for item in request["replacements"]],
            "externalMutationPerformed": False,
            "experienceMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "storyStateMutationPerformed": False,
            "materializedAt": materialized_at,
        }
        materialization_digest = _digest(materialization)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT * FROM avatar_council_recovery_materializations WHERE recovery_command_id=?",
                (row["id"],),
            ).fetchone()
            if prior is not None:
                return dict(prior)
            materialization_id = new_id("avatarcouncilrecoverymaterialization")
            connection.execute(
                """
                INSERT INTO avatar_council_recovery_materializations(
                  id,recovery_command_id,child_council_id,materialization_json,
                  materialization_digest,materialized_by,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    materialization_id,
                    row["id"],
                    child["councilId"],
                    json_dump(materialization),
                    materialization_digest,
                    row["requested_by"],
                    materialized_at,
                ),
            )
            self.db.append_event(
                "avatar-council.recovery-materialized",
                "avatar-council-recovery",
                row["id"],
                {
                    "parentCouncilId": row["parent_council_id"],
                    "childCouncilId": child["councilId"],
                    "materializationDigest": materialization_digest,
                    "externalMutationPerformed": False,
                    "experienceMutationPerformed": False,
                },
                row["requested_by"],
                connection=connection,
            )
        result = self.db.one(
            "SELECT * FROM avatar_council_recovery_materializations WHERE recovery_command_id=?",
            (row["id"],),
        )
        assert result is not None
        return result

    def _attempt_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        request = json_load(row["request_json"], {})
        materialization = (
            json_load(row["materialization_json"], {})
            if row.get("materialization_json") is not None
            else None
        )
        if row["request_digest"] != _digest(request):
            raise AvatarCouncilError(
                "avatar_council_recovery_command_invalid",
                "An immutable Avatar Council recovery command failed digest verification.",
            )
        if materialization is not None and row["materialization_digest"] != _digest(materialization):
            raise AvatarCouncilError(
                "avatar_council_recovery_materialization_invalid",
                "An immutable Avatar Council recovery materialization failed digest verification.",
            )
        parent_definition = self._definition(row["parent_council_id"])
        original_by_seat = {seat["seatId"]: seat for seat in parent_definition["seats"]}
        return {
            "recoveryCommandId": row["id"],
            "parentCouncilId": row["parent_council_id"],
            "childCouncilId": row.get("child_council_id"),
            "state": "successor-created" if row.get("child_council_id") else "materialization-pending",
            "requestDigest": row["request_digest"],
            "idempotencyKey": row["idempotency_key"],
            "expectedParentProjectionDigest": request["expectedParentProjectionDigest"],
            "replacements": [
                {
                    "seatId": item["seatId"],
                    "priorJobId": original_by_seat[item["seatId"]]["jobId"],
                    "replacementJobId": item["jobId"],
                }
                for item in request["replacements"]
            ],
            "toolAuthorityRecordId": row["tool_authority_record_id"],
            "requestedBy": row["requested_by"],
            "createdAt": row["created_at"],
            "materializationDigest": row.get("materialization_digest"),
            "materializedAt": row.get("materialized_at"),
        }

    @staticmethod
    def _evidence_document(council: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "councilId": council["councilId"],
            "state": council["state"],
            "truthStatus": council["truthStatus"],
            "councilSealPresent": council["seal"] is not None,
            "seats": [
                {
                    "seatId": seat["seatId"],
                    "jobId": seat["jobId"],
                    "invocationId": seat["invocationId"],
                    "status": seat["status"],
                    "avatarParticipation": seat["participant"]["avatarParticipation"],
                    "outputId": seat["independentOutputSeal"]["outputId"],
                    "responseDigest": seat["independentOutputSeal"]["responseDigest"],
                    "resultSealValid": seat["independentOutputSeal"]["valid"],
                    "failureCode": seat["failure"]["code"] if seat["failure"] else None,
                }
                for seat in council["seats"]
            ],
        }

    def get(self, council_id: str) -> dict[str, Any]:
        council_id = _identifier(council_id, "councilId")
        current = self.councils.get(council_id)
        rows = self._lineage_rows(council_id)
        attempts = [self._attempt_document(row) for row in rows]
        lineage_ids: list[str] = []
        if rows:
            lineage_ids.append(rows[0]["parent_council_id"])
            lineage_ids.extend(row["child_council_id"] for row in rows if row.get("child_council_id"))
        else:
            lineage_ids.append(council_id)
        if council_id not in lineage_ids:
            lineage_ids.append(council_id)
        evidence = [self._evidence_document(self.councils.get(item)) for item in lineage_ids]
        incomplete = self._incomplete_seats(current)
        outgoing = next((item for item in attempts if item["parentCouncilId"] == council_id), None)
        active = any(
            seat["status"] in {"queued", "running", "waiting-for-approval", "cancel-requested"}
            for seat in current["seats"]
        )
        retry_available = bool(
            current["terminal"]
            and incomplete
            and current["seal"] is None
            and outgoing is None
        )
        choices = [
            {
                "choice": "preserve-partial-audit-only",
                "available": bool(incomplete),
                "performsWrite": False,
                "externalMutationPerformed": False,
                "reason": "Prior attempts, partial outputs, failures, and result seals remain immutable and non-verdict evidence.",
            },
            {
                "choice": "wait-for-terminal-seats",
                "available": active,
                "performsWrite": False,
                "externalMutationPerformed": False,
                "reason": "Replacement lineage cannot be appended while any original seat remains active.",
            },
            {
                "choice": "request-executor-cancellation-separately",
                "available": active,
                "performsWrite": False,
                "externalMutationPerformed": False,
                "reason": "This recovery plane cannot cancel Hermes; use the separately authorized executor cancellation workflow.",
            },
            {
                "choice": "link-existing-replacement-jobs",
                "available": retry_available,
                "performsWrite": retry_available,
                "externalMutationPerformed": False,
                "reason": "Create one append-only successor from already-recorded jobs that preserve each failed seat's exact contract.",
            },
            {
                "choice": "continue-from-successor",
                "available": bool(outgoing and outgoing["childCouncilId"]),
                "performsWrite": False,
                "externalMutationPerformed": False,
                "reason": "Inspect the successor; if it also fails, recover from that child without rewriting this attempt.",
            },
        ]
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": RECOVERY_STORE_VERSION,
            "councilId": council_id,
            "projectId": current["projectId"],
            "state": (
                "successor-created"
                if outgoing and outgoing["childCouncilId"]
                else "materialization-pending"
                if outgoing
                else "retry-eligible"
                if retry_available
                else "awaiting-terminal-seats"
                if active
                else "no-recovery-needed"
            ),
            "retryEligible": retry_available,
            "incompleteSeatIds": [seat["seatId"] for seat in incomplete],
            "successorCouncilId": outgoing["childCouncilId"] if outgoing else None,
            "choices": choices,
            "lineage": {
                "rootCouncilId": lineage_ids[0],
                "councilIds": lineage_ids,
                "recoveryCommandIds": [item["recoveryCommandId"] for item in attempts],
                "attemptCount": len(evidence),
            },
            "attempts": attempts,
            "preservedEvidence": evidence,
            "authority": {
                "localSuccessorProposalOnly": True,
                "externalMutationAllowed": False,
                "experienceMutationAllowed": False,
                "acceptedHeadWriteAllowed": False,
                "canonWriteAllowed": False,
                "storyStateWriteAllowed": False,
            },
            "experienceMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "storyStateMutationPerformed": False,
            "externalMutationPerformed": False,
            "truthBoundary": RECOVERY_TRUTH_BOUNDARY,
            "projectionDigest": "",
        }
        result["projectionDigest"] = _digest(
            {key: value for key, value in result.items() if key != "projectionDigest"}
        )
        return result

    def replay(self, council_id: str) -> dict[str, Any]:
        council_id = _identifier(council_id, "councilId")
        errors: list[str] = []
        rows = self._lineage_rows(council_id)
        checked_council_ids: list[str] = []
        command_ids: list[str] = []
        for row in rows:
            command_ids.append(row["id"])
            try:
                _request, ordered_job_ids = self._checked_command(row)
            except AvatarCouncilError:
                errors.append(f"recovery command {row['id']} failed its immutable contract")
                continue
            checked_council_ids.append(row["parent_council_id"])
            if row.get("child_council_id"):
                materialization = json_load(row["materialization_json"], {})
                if row["materialization_digest"] != _digest(materialization):
                    errors.append(f"recovery command {row['id']} materialization digest mismatch")
                if row["child_council_id"] != row["planned_child_council_id"]:
                    errors.append(f"recovery command {row['id']} child identity mismatch")
                child_definition = self._definition(row["child_council_id"])
                if [seat["jobId"] for seat in child_definition["seats"]] != ordered_job_ids:
                    errors.append(f"recovery command {row['id']} successor jobs mismatch")
                checked_council_ids.append(row["child_council_id"])
        checked_council_ids.append(council_id)
        checked_council_ids = list(dict.fromkeys(checked_council_ids))
        council_replays = []
        for item in checked_council_ids:
            try:
                replay = self.councils.replay(item)
                council_replays.append(
                    {"councilId": item, "valid": replay["valid"], "sealPresent": replay["sealPresent"]}
                )
                if not replay["valid"]:
                    errors.append(f"Council {item} replay failed")
            except Exception:
                council_replays.append({"councilId": item, "valid": False, "sealPresent": False})
                errors.append(f"Council {item} is missing or invalid")
        result = {
            "schemaVersion": RECOVERY_REPLAY_SCHEMA_VERSION,
            "storeVersion": RECOVERY_STORE_VERSION,
            "councilId": council_id,
            "valid": not errors,
            "recoveryCommandIds": command_ids,
            "councilReplays": council_replays,
            "errors": errors,
            "writePerformed": False,
            "experienceMutationPerformed": False,
            "externalMutationPerformed": False,
            "replayDigest": "",
        }
        result["replayDigest"] = _digest({key: value for key, value in result.items() if key != "replayDigest"})
        return result

    def recover(
        self,
        council_id: str,
        *,
        actor_id: str = "system:avatar-council-recovery",
    ) -> dict[str, Any]:
        council_id = _identifier(council_id, "councilId")
        _identifier(actor_id, "actorId")
        rows = self._lineage_rows(council_id)
        recovered: list[str] = []
        unchanged: list[str] = []
        failed: list[dict[str, str]] = []
        for row in rows:
            if row.get("child_council_id"):
                unchanged.append(row["id"])
                continue
            try:
                self._materialize(row)
                recovered.append(row["id"])
            except AvatarCouncilError as error:
                failed.append({"recoveryCommandId": row["id"], "code": error.code})
            except Exception:
                failed.append(
                    {"recoveryCommandId": row["id"], "code": "avatar_council_recovery_materialization_failed"}
                )
        result = {
            "schemaVersion": RECOVERY_RUN_SCHEMA_VERSION,
            "storeVersion": RECOVERY_STORE_VERSION,
            "councilId": council_id,
            "inspectedCommandCount": len(rows),
            "recoveredCommandIds": recovered,
            "unchangedCommandIds": unchanged,
            "failedCommands": failed,
            "appendOnlyRecovery": True,
            "experienceMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "storyStateMutationPerformed": False,
            "externalMutationPerformed": False,
            "recoveryDigest": "",
        }
        result["recoveryDigest"] = _digest(
            {key: value for key, value in result.items() if key != "recoveryDigest"}
        )
        return result


__all__ = [
    "AvatarCouncilRecoveryStore",
    "RECOVERY_REPLAY_SCHEMA_VERSION",
    "RECOVERY_RUN_SCHEMA_VERSION",
    "RECOVERY_SCHEMA_VERSION",
    "RECOVERY_STORE_VERSION",
    "RETRY_REQUEST_SCHEMA_VERSION",
]
