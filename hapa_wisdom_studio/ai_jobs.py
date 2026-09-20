from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import math
import time
import re
import threading
from typing import Any, Callable, Mapping, Protocol, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now


JOB_SCHEMA_VERSION = "hapa.ai-job.v1"
SUBMIT_REQUEST_SCHEMA_VERSION = "hapa.ai-job-submit-request.v1"
ACTION_REQUEST_SCHEMA_VERSION = "hapa.ai-job-action-request.v1"
PLAN_SCHEMA_VERSION = "hapa.ai-job-plan.v1"
UNIT_SCHEMA_VERSION = "hapa.ai-job-unit.v1"
ATTEMPT_SCHEMA_VERSION = "hapa.ai-job-attempt.v1"
CHECKPOINT_SCHEMA_VERSION = "hapa.ai-job-checkpoint.v1"
OUTPUT_SCHEMA_VERSION = "hapa.ai-job-output.v1"
EVENT_SCHEMA_VERSION = "hapa.ai-job-event.v1"
REPLAY_SCHEMA_VERSION = "hapa.ai-job-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.ai-job-recovery.v1"
LEASE_SCHEMA_VERSION = "hapa.ai-job-lease.v1"
HEARTBEAT_SCHEMA_VERSION = "hapa.ai-job-heartbeat.v1"
STORE_VERSION = "hapa-ai-job-store/1.1.0"

JOB_KINDS = (
    "semantic-distillation",
    "card-answers",
    "card-council",
    "storyboard-generation",
    "rewrite-generation",
    "memory-import",
    "memory-compaction",
    "memory-role-inference",
    "memory-benchmark",
    "memory-history-pilot",
    "creative-actor",
    "scene-work",
)
JOB_STATES = (
    "queued",
    "running",
    "partial",
    "failed",
    "completed",
    "cancelled",
    "retry",
)
RESUMABLE_STATES = {"partial", "failed", "cancelled"}
ACTIVE_STATES = {"queued", "running", "retry"}
ATTEMPT_TRIGGERS = {"initial", "retry", "resume-recovery"}
MAX_UNITS = 20_000
DEFAULT_LEASE_SECONDS = 120

AUTHORITY = {
    "scope": "durable-ai-work-coordination-only",
    "jobIsCreativeParticipant": False,
    "providerParticipationClaimedByJob": False,
    "avatarParticipation": "not-claimed-by-job-orchestrator",
    "implicitManuscriptMutationAllowed": False,
    "implicitAcceptedHeadMutationAllowed": False,
    "implicitCanonMutationAllowed": False,
    "implicitCardExperienceMutationAllowed": False,
    "humanAcceptanceRequiredSeparately": True,
}

TRUTH_BOUNDARY = (
    "The durable job ledger records requested work, exact affected units, attempts, checkpoints, "
    "cancellation requests, retry lineage, and handler-returned output references. It is coordination "
    "evidence, not proof that an Avatar or provider participated. Participation remains attributable only "
    "inside a separately validated execution result. A completed job does not accept prose, move the "
    "accepted manuscript head, promote canon, or append Card Experience unless a separate authorized "
    "domain workflow explicitly does so."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class AIJobError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        retryable: bool = False,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.retryable = retryable
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "retryable": self.retryable,
            "details": copy.deepcopy(self.details),
        }


class AIJobHandler(Protocol):
    kind: str

    def plan(
        self,
        project_id: str,
        job_input: Mapping[str, Any],
    ) -> tuple[Sequence[Mapping[str, Any]], Mapping[str, Any]]: ...

    def execute_unit(
        self,
        job: Mapping[str, Any],
        unit: Mapping[str, Any],
        handler_state: Mapping[str, Any],
        cancellation_requested: Callable[[], bool],
    ) -> Mapping[str, Any]: ...

    def finalize(
        self,
        job: Mapping[str, Any],
        handler_state: Mapping[str, Any],
        completed_outputs: Sequence[Mapping[str, Any]],
    ) -> Mapping[str, Any]: ...

    def public_checkpoint(
        self,
        unit: Mapping[str, Any],
        output: Mapping[str, Any],
    ) -> Mapping[str, Any]: ...

    def public_output(self, output: Mapping[str, Any]) -> Mapping[str, Any]: ...


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    return _digest({key: item for key, item in value.items() if key != field})


def _closed(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must match its closed contract",
            status=400,
        )
    return _copy(dict(value))


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must be a bounded identifier",
            status=400,
        )
    return value


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must be non-empty text no longer than {maximum} characters",
            status=400,
        )
    return value


def _digest_value(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _timestamp(value: Any, path: str) -> str:
    text = _text(value, path, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must be an ISO date-time",
            status=400,
        ) from error
    if parsed.tzinfo is None:
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{path} must include a timezone",
            status=400,
        )
    return text


def _future_timestamp(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace(
        "+00:00", "Z"
    )


def _timestamp_is_future(value: str) -> bool:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) > datetime.now(timezone.utc)


def validate_submit_request(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "jobId",
            "projectId",
            "kind",
            "idempotencyKey",
            "input",
        },
        "jobSubmitRequest",
    )
    if item["schemaVersion"] != SUBMIT_REQUEST_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobSubmitRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in ("jobId", "projectId", "idempotencyKey"):
        item[field] = _identifier(item[field], f"jobSubmitRequest.{field}")
    if item["kind"] not in JOB_KINDS:
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobSubmitRequest.kind is unsupported",
            status=400,
        )
    if not isinstance(item["input"], Mapping):
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobSubmitRequest.input must be an object",
            status=400,
        )
    item["input"] = _copy(dict(item["input"]))
    return item


def build_submit_request(
    *,
    project_id: str,
    kind: str,
    idempotency_key: str,
    job_input: Mapping[str, Any],
    job_id: str | None = None,
) -> dict[str, Any]:
    return validate_submit_request(
        {
            "schemaVersion": SUBMIT_REQUEST_SCHEMA_VERSION,
            "jobId": job_id or new_id("ai-job"),
            "projectId": project_id,
            "kind": kind,
            "idempotencyKey": idempotency_key,
            "input": _copy(dict(job_input)),
        }
    )


def validate_action_request(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "action", "idempotencyKey", "reason"},
        "jobActionRequest",
    )
    if item["schemaVersion"] != ACTION_REQUEST_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobActionRequest.schemaVersion is unsupported",
            status=400,
        )
    if item["action"] not in {"cancel", "resume"}:
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobActionRequest.action must be cancel or resume",
            status=400,
        )
    item["idempotencyKey"] = _identifier(
        item["idempotencyKey"], "jobActionRequest.idempotencyKey"
    )
    item["reason"] = _text(item["reason"], "jobActionRequest.reason", 2_000)
    return item


def build_action_request(
    action: str,
    *,
    idempotency_key: str,
    reason: str,
) -> dict[str, Any]:
    return validate_action_request(
        {
            "schemaVersion": ACTION_REQUEST_SCHEMA_VERSION,
            "action": action,
            "idempotencyKey": idempotency_key,
            "reason": reason,
        }
    )


def _validate_unit(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "unitId",
            "unitType",
            "sequence",
            "affectedUnitIds",
            "inputDigest",
            "label",
        },
        "jobUnit",
    )
    if item["schemaVersion"] != UNIT_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid", "jobUnit schema is unsupported", status=400
        )
    item["unitId"] = _identifier(item["unitId"], "jobUnit.unitId")
    item["unitType"] = _identifier(item["unitType"], "jobUnit.unitType")
    if (
        isinstance(item["sequence"], bool)
        or not isinstance(item["sequence"], int)
        or item["sequence"] < 1
    ):
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobUnit.sequence must be positive",
            status=400,
        )
    affected = item["affectedUnitIds"]
    if (
        not isinstance(affected, list)
        or not affected
        or len(affected) > MAX_UNITS
        or len(affected) != len(set(affected))
    ):
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobUnit.affectedUnitIds must be a bounded unique non-empty list",
            status=400,
        )
    item["affectedUnitIds"] = [
        _identifier(unit_id, "jobUnit.affectedUnitIds[]") for unit_id in affected
    ]
    item["inputDigest"] = _digest_value(item["inputDigest"], "jobUnit.inputDigest")
    item["label"] = _text(item["label"], "jobUnit.label", 1_000)
    return item


def build_plan(units: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    prepared: list[dict[str, Any]] = []
    for sequence, raw in enumerate(units, start=1):
        item = {
            "schemaVersion": UNIT_SCHEMA_VERSION,
            "unitId": raw["unitId"],
            "unitType": raw["unitType"],
            "sequence": sequence,
            "affectedUnitIds": list(raw["affectedUnitIds"]),
            "inputDigest": raw["inputDigest"],
            "label": raw["label"],
        }
        prepared.append(_validate_unit(item))
    if not prepared or len(prepared) > MAX_UNITS:
        raise AIJobError(
            "ai_job_plan_empty",
            "a durable job must plan at least one bounded work unit",
            status=400,
        )
    if len({item["unitId"] for item in prepared}) != len(prepared):
        raise AIJobError(
            "ai_job_contract_invalid", "job plan unit IDs must be unique", status=400
        )
    plan = {
        "schemaVersion": PLAN_SCHEMA_VERSION,
        "unitCount": len(prepared),
        "units": prepared,
        "planDigest": "",
    }
    plan["planDigest"] = _sealed_digest(plan, "planDigest")
    return validate_plan(plan)


def validate_plan(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "unitCount", "units", "planDigest"},
        "jobPlan",
    )
    if item["schemaVersion"] != PLAN_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid", "jobPlan schema is unsupported", status=400
        )
    if not isinstance(item["units"], list) or not 1 <= len(item["units"]) <= MAX_UNITS:
        raise AIJobError(
            "ai_job_contract_invalid", "jobPlan units are invalid", status=400
        )
    item["units"] = [_validate_unit(unit) for unit in item["units"]]
    if (
        item["unitCount"] != len(item["units"])
        or [unit["sequence"] for unit in item["units"]]
        != list(range(1, len(item["units"]) + 1))
        or len({unit["unitId"] for unit in item["units"]}) != len(item["units"])
    ):
        raise AIJobError(
            "ai_job_contract_invalid",
            "jobPlan unit count, order, or identity drifted",
            status=400,
        )
    item["planDigest"] = _digest_value(item["planDigest"], "jobPlan.planDigest")
    if item["planDigest"] != _sealed_digest(item, "planDigest"):
        raise AIJobError("ai_job_digest_drift", "job plan digest drifted")
    return item


def _safe_failure(error: BaseException) -> dict[str, Any]:
    if isinstance(error, AIJobError):
        return {
            "code": error.code,
            "message": str(error)[:1_000],
            "retryable": error.retryable,
        }
    code = getattr(error, "code", "ai_job_handler_failed")
    retryable = bool(getattr(error, "retryable", True))
    return {
        "code": str(code)[:200],
        "message": str(error)[:1_000] or error.__class__.__name__,
        "retryable": retryable,
    }


@dataclass(frozen=True)
class _Projection:
    state: str
    cancel_requested: bool
    cancel_request: dict[str, Any] | None
    events: list[dict[str, Any]]


class AIJobStore:
    """Append-only durable AI job, attempt, checkpoint, and output ledger."""

    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _migrate_job_kind_check(self) -> None:
        row = self.db.connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='ai_jobs'"
        ).fetchone()
        if row is None or "memory-history-pilot" in (row[0] or ""):
            return
        connection = self.db.connection
        connection.commit()
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("PRAGMA legacy_alter_table=ON")
        try:
            connection.executescript(
                """
                DROP TRIGGER IF EXISTS ai_jobs_no_update;
                DROP TRIGGER IF EXISTS ai_jobs_no_delete;
                ALTER TABLE ai_jobs RENAME TO ai_jobs_legacy_v1;
                CREATE TABLE ai_jobs (
                  job_id TEXT PRIMARY KEY,
                  project_id TEXT NOT NULL REFERENCES projects(id),
                  kind TEXT NOT NULL CHECK(kind IN (
                    'semantic-distillation','card-answers','card-council',
                    'storyboard-generation','rewrite-generation','memory-import',
                    'memory-compaction','memory-role-inference','memory-benchmark',
                    'memory-history-pilot',
                    'creative-actor','scene-work'
                  )),
                  idempotency_key TEXT NOT NULL,
                  request_json TEXT NOT NULL,
                  request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
                  plan_json TEXT NOT NULL,
                  plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
                  handler_state_json TEXT NOT NULL,
                  handler_state_digest TEXT NOT NULL CHECK(length(handler_state_digest)=64),
                  actor_id TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  UNIQUE(project_id,idempotency_key)
                );
                INSERT INTO ai_jobs SELECT * FROM ai_jobs_legacy_v1;
                DROP TABLE ai_jobs_legacy_v1;
                """
            )
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise AIJobError(
                    "ai_job_migration_invalid",
                    "AI job kind migration violated foreign-key custody",
                )
            connection.commit()
        finally:
            connection.execute("PRAGMA legacy_alter_table=OFF")
            connection.execute("PRAGMA foreign_keys=ON")

    def _init_schema(self) -> None:
        self._migrate_job_kind_check()
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS ai_jobs (
              job_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              kind TEXT NOT NULL CHECK(kind IN (
                'semantic-distillation','card-answers','card-council',
                'storyboard-generation','rewrite-generation','memory-import',
                'memory-compaction','memory-role-inference','memory-benchmark',
                'memory-history-pilot',
                'creative-actor','scene-work'
              )),
              idempotency_key TEXT NOT NULL,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              plan_json TEXT NOT NULL,
              plan_digest TEXT NOT NULL CHECK(length(plan_digest)=64),
              handler_state_json TEXT NOT NULL,
              handler_state_digest TEXT NOT NULL CHECK(length(handler_state_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_ai_jobs_project
              ON ai_jobs(project_id,created_at,job_id);

            CREATE TABLE IF NOT EXISTS ai_job_attempts (
              attempt_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL REFERENCES ai_jobs(job_id),
              attempt_number INTEGER NOT NULL CHECK(attempt_number > 0),
              parent_attempt_id TEXT REFERENCES ai_job_attempts(attempt_id),
              trigger TEXT NOT NULL CHECK(trigger IN ('initial','retry','resume-recovery')),
              idempotency_key TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(job_id,attempt_number),
              UNIQUE(job_id,idempotency_key),
              UNIQUE(parent_attempt_id)
            );

            CREATE TABLE IF NOT EXISTS ai_job_events (
              event_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL REFERENCES ai_jobs(job_id),
              attempt_id TEXT REFERENCES ai_job_attempts(attempt_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              event_key TEXT NOT NULL,
              event_type TEXT NOT NULL,
              state TEXT CHECK(state IN (
                'queued','running','partial','failed','completed','cancelled','retry'
              )),
              payload_json TEXT NOT NULL,
              parent_digest TEXT,
              event_digest TEXT NOT NULL CHECK(length(event_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(job_id,sequence),
              UNIQUE(job_id,event_key)
            );

            CREATE TABLE IF NOT EXISTS ai_job_checkpoints (
              checkpoint_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL REFERENCES ai_jobs(job_id),
              attempt_id TEXT NOT NULL REFERENCES ai_job_attempts(attempt_id),
              unit_id TEXT NOT NULL,
              status TEXT NOT NULL CHECK(status IN ('completed','failed')),
              public_json TEXT NOT NULL,
              output_json TEXT,
              output_digest TEXT,
              error_json TEXT,
              error_digest TEXT,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(attempt_id,unit_id)
            );
            CREATE INDEX IF NOT EXISTS idx_ai_job_checkpoints_job
              ON ai_job_checkpoints(job_id,unit_id,created_at);

            CREATE TABLE IF NOT EXISTS ai_job_outputs (
              output_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL UNIQUE REFERENCES ai_jobs(job_id),
              attempt_id TEXT NOT NULL REFERENCES ai_job_attempts(attempt_id),
              public_json TEXT NOT NULL,
              output_json TEXT NOT NULL,
              output_digest TEXT NOT NULL CHECK(length(output_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ai_job_leases (
              lease_id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL REFERENCES ai_jobs(job_id),
              attempt_id TEXT NOT NULL UNIQUE REFERENCES ai_job_attempts(attempt_id),
              worker_actor_id TEXT NOT NULL,
              acquired_at TEXT NOT NULL,
              initial_expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ai_job_leases_job
              ON ai_job_leases(job_id,acquired_at);

            CREATE TABLE IF NOT EXISTS ai_job_heartbeats (
              heartbeat_id TEXT PRIMARY KEY,
              lease_id TEXT NOT NULL REFERENCES ai_job_leases(lease_id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              expires_at TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(lease_id,sequence)
            );

            CREATE TABLE IF NOT EXISTS ai_job_lease_releases (
              release_id TEXT PRIMARY KEY,
              lease_id TEXT NOT NULL UNIQUE REFERENCES ai_job_leases(lease_id),
              disposition TEXT NOT NULL CHECK(disposition IN (
                'completed','failed','partial','cancelled','expired-recovery'
              )),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS ai_jobs_no_update
            BEFORE UPDATE ON ai_jobs
            BEGIN SELECT RAISE(ABORT, 'AI jobs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_jobs_no_delete
            BEFORE DELETE ON ai_jobs
            BEGIN SELECT RAISE(ABORT, 'AI jobs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_attempts_no_update
            BEFORE UPDATE ON ai_job_attempts
            BEGIN SELECT RAISE(ABORT, 'AI job attempts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_attempts_no_delete
            BEFORE DELETE ON ai_job_attempts
            BEGIN SELECT RAISE(ABORT, 'AI job attempts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_events_no_update
            BEFORE UPDATE ON ai_job_events
            BEGIN SELECT RAISE(ABORT, 'AI job events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_events_no_delete
            BEFORE DELETE ON ai_job_events
            BEGIN SELECT RAISE(ABORT, 'AI job events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_checkpoints_no_update
            BEFORE UPDATE ON ai_job_checkpoints
            BEGIN SELECT RAISE(ABORT, 'AI job checkpoints are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_checkpoints_no_delete
            BEFORE DELETE ON ai_job_checkpoints
            BEGIN SELECT RAISE(ABORT, 'AI job checkpoints are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_outputs_no_update
            BEFORE UPDATE ON ai_job_outputs
            BEGIN SELECT RAISE(ABORT, 'AI job outputs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_outputs_no_delete
            BEFORE DELETE ON ai_job_outputs
            BEGIN SELECT RAISE(ABORT, 'AI job outputs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_leases_no_update
            BEFORE UPDATE ON ai_job_leases
            BEGIN SELECT RAISE(ABORT, 'AI job leases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_leases_no_delete
            BEFORE DELETE ON ai_job_leases
            BEGIN SELECT RAISE(ABORT, 'AI job leases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_heartbeats_no_update
            BEFORE UPDATE ON ai_job_heartbeats
            BEGIN SELECT RAISE(ABORT, 'AI job heartbeats are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_heartbeats_no_delete
            BEFORE DELETE ON ai_job_heartbeats
            BEGIN SELECT RAISE(ABORT, 'AI job heartbeats are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_lease_releases_no_update
            BEFORE UPDATE ON ai_job_lease_releases
            BEGIN SELECT RAISE(ABORT, 'AI job lease releases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ai_job_lease_releases_no_delete
            BEFORE DELETE ON ai_job_lease_releases
            BEGIN SELECT RAISE(ABORT, 'AI job lease releases are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _append_event(
        self,
        connection: Any,
        *,
        job_id: str,
        attempt_id: str | None,
        event_key: str,
        event_type: str,
        state: str | None,
        payload: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        existing = connection.execute(
            "SELECT * FROM ai_job_events WHERE job_id=? AND event_key=?",
            (job_id, event_key),
        ).fetchone()
        if existing is not None:
            return dict(existing)
        previous = connection.execute(
            "SELECT sequence,event_digest FROM ai_job_events WHERE job_id=? ORDER BY sequence DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        sequence = int(previous["sequence"]) + 1 if previous else 1
        parent_digest = previous["event_digest"] if previous else None
        created_at = utc_now()
        material = {
            "jobId": job_id,
            "attemptId": attempt_id,
            "sequence": sequence,
            "eventType": event_type,
            "state": state,
            "payload": _copy(dict(payload)),
            "parentDigest": parent_digest,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        event_digest = _digest(material)
        event_id = new_id("ai-job-event")
        connection.execute(
            """INSERT INTO ai_job_events(
               event_id,job_id,attempt_id,sequence,event_key,event_type,state,payload_json,
               parent_digest,event_digest,actor_id,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                event_id,
                job_id,
                attempt_id,
                sequence,
                event_key,
                event_type,
                state,
                json_dump(material["payload"]),
                parent_digest,
                event_digest,
                actor_id,
                created_at,
            ),
        )
        self.db.append_event(
            event_type,
            "ai-job",
            job_id,
            {
                "attemptId": attempt_id,
                "sequence": sequence,
                "state": state,
                "eventDigest": event_digest,
                "bodyFree": True,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                **{
                    key: value
                    for key, value in material["payload"].items()
                    if key
                    in {
                        "unitId",
                        "checkpointId",
                        "completedUnitCount",
                        "failedUnitCount",
                        "totalUnitCount",
                        "reasonCode",
                        "outputId",
                    }
                },
            },
            actor_id=actor_id,
            correlation_id=job_id,
            connection=connection,
        )
        return dict(
            connection.execute(
                "SELECT * FROM ai_job_events WHERE event_id=?", (event_id,)
            ).fetchone()
        )

    @staticmethod
    def _event_document(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": EVENT_SCHEMA_VERSION,
            "eventId": row["event_id"],
            "jobId": row["job_id"],
            "attemptId": row["attempt_id"],
            "sequence": row["sequence"],
            "eventType": row["event_type"],
            "state": row["state"],
            "payload": json_load(row["payload_json"], {}),
            "parentDigest": row["parent_digest"],
            "eventDigest": row["event_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def _projection(self, job_id: str) -> _Projection:
        rows = self.db.all(
            "SELECT * FROM ai_job_events WHERE job_id=? ORDER BY sequence", (job_id,)
        )
        if not rows:
            raise AIJobError("ai_job_store_tampered", "AI job has no event history")
        events = [self._event_document(row) for row in rows]
        state = "queued"
        cancel_requested = False
        cancel_request = None
        for event in events:
            if event["state"] is not None:
                state = event["state"]
            if event["eventType"] == "ai-job.cancel-requested":
                cancel_requested = True
                cancel_request = _copy(event["payload"])
            if event["eventType"] in {
                "ai-job.cancelled",
                "ai-job.retry-requested",
                "ai-job.completed",
            }:
                cancel_requested = False
                cancel_request = None
        return _Projection(state, cancel_requested, cancel_request, events)

    def submit(
        self,
        request_value: Mapping[str, Any],
        *,
        plan: Mapping[str, Any],
        handler_state: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        request = validate_submit_request(request_value)
        plan = validate_plan(plan)
        actor_id = _identifier(actor_id, "actorId")
        if not isinstance(handler_state, Mapping):
            raise AIJobError(
                "ai_job_contract_invalid", "handler state must be an object", status=400
            )
        if self.db.one("SELECT id FROM projects WHERE id=?", (request["projectId"],)) is None:
            raise AIJobError("ai_job_project_missing", "project does not exist", status=404)
        request_digest = _digest(request)
        handler_state_copy = _copy(dict(handler_state))
        handler_state_digest = _digest(handler_state_copy)
        existing = self.db.one(
            "SELECT * FROM ai_jobs WHERE project_id=? AND idempotency_key=?",
            (request["projectId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if (
                existing["request_digest"] != request_digest
                or existing["plan_digest"] != plan["planDigest"]
                or existing["handler_state_digest"] != handler_state_digest
            ):
                raise AIJobError(
                    "ai_job_idempotency_conflict",
                    "job idempotency key is already bound to different immutable work",
                )
            return {"job": self.get(existing["job_id"]), "idempotentReplay": True}
        if self.db.one("SELECT job_id FROM ai_jobs WHERE job_id=?", (request["jobId"],)):
            raise AIJobError("ai_job_duplicate_id", "jobId already exists")
        created_at = utc_now()
        attempt_id = f"{request['jobId']}:attempt:1"
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO ai_jobs(
                   job_id,project_id,kind,idempotency_key,request_json,request_digest,
                   plan_json,plan_digest,handler_state_json,handler_state_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["jobId"],
                    request["projectId"],
                    request["kind"],
                    request["idempotencyKey"],
                    json_dump(request),
                    request_digest,
                    json_dump(plan),
                    plan["planDigest"],
                    json_dump(handler_state_copy),
                    handler_state_digest,
                    actor_id,
                    created_at,
                ),
            )
            connection.execute(
                """INSERT INTO ai_job_attempts(
                   attempt_id,job_id,attempt_number,parent_attempt_id,trigger,idempotency_key,
                   actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    attempt_id,
                    request["jobId"],
                    1,
                    None,
                    "initial",
                    request["idempotencyKey"],
                    actor_id,
                    created_at,
                ),
            )
            self._append_event(
                connection,
                job_id=request["jobId"],
                attempt_id=attempt_id,
                event_key="job-submitted",
                event_type="ai-job.queued",
                state="queued",
                payload={
                    "totalUnitCount": plan["unitCount"],
                    "requestDigest": request_digest,
                    "planDigest": plan["planDigest"],
                },
                actor_id=actor_id,
            )
        return {"job": self.get(request["jobId"]), "idempotentReplay": False}

    def submission_replay(
        self,
        request_value: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Return an exact existing submission before a handler replans work.

        Some domain plans bind a freshly verified provider invocation identity.
        Re-running those planners merely to recognize an HTTP/CLI retry would
        manufacture different immutable work. The submission request is the
        idempotency boundary, so an exact request can replay the stored job
        without probing or invoking a provider again.
        """

        request = validate_submit_request(request_value)
        row = self.db.one(
            "SELECT job_id,request_digest FROM ai_jobs WHERE project_id=? AND idempotency_key=?",
            (request["projectId"], request["idempotencyKey"]),
        )
        if row is None:
            return None
        if row["request_digest"] != _digest(request):
            raise AIJobError(
                "ai_job_idempotency_conflict",
                "job idempotency key is already bound to a different immutable request",
            )
        return {"job": self.get(row["job_id"]), "idempotentReplay": True}

    def _job_row(self, job_id: str) -> dict[str, Any]:
        job_id = _identifier(job_id, "jobId")
        row = self.db.one("SELECT * FROM ai_jobs WHERE job_id=?", (job_id,))
        if row is None:
            raise AIJobError("ai_job_missing", "AI job does not exist", status=404)
        return row

    def handler_state(self, job_id: str) -> dict[str, Any]:
        row = self._job_row(job_id)
        state = json_load(row["handler_state_json"], {})
        if not isinstance(state, dict) or _digest(state) != row["handler_state_digest"]:
            raise AIJobError("ai_job_store_tampered", "handler state digest drifted")
        return state

    def _attempts(self, job_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM ai_job_attempts WHERE job_id=? ORDER BY attempt_number",
            (job_id,),
        )
        return [
            {
                "schemaVersion": ATTEMPT_SCHEMA_VERSION,
                "attemptId": row["attempt_id"],
                "attemptNumber": row["attempt_number"],
                "parentAttemptId": row["parent_attempt_id"],
                "trigger": row["trigger"],
                "idempotencyKey": row["idempotency_key"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            }
            for row in rows
        ]

    def _checkpoints(
        self, job_id: str, *, include_private: bool = False
    ) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT c.*,a.attempt_number FROM ai_job_checkpoints c
               JOIN ai_job_attempts a ON a.attempt_id=c.attempt_id
               WHERE c.job_id=? ORDER BY a.attempt_number,c.created_at,c.checkpoint_id""",
            (job_id,),
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            item = {
                "schemaVersion": CHECKPOINT_SCHEMA_VERSION,
                "checkpointId": row["checkpoint_id"],
                "jobId": row["job_id"],
                "attemptId": row["attempt_id"],
                "attemptNumber": row["attempt_number"],
                "unitId": row["unit_id"],
                "status": row["status"],
                "publicResult": json_load(row["public_json"], {}),
                "outputDigest": row["output_digest"],
                "error": json_load(row["error_json"], None),
                "errorDigest": row["error_digest"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            }
            if include_private:
                item["output"] = json_load(row["output_json"], None)
            result.append(item)
        return result

    def _completed_by_unit(
        self, job_id: str, *, include_private: bool = False
    ) -> dict[str, dict[str, Any]]:
        completed: dict[str, dict[str, Any]] = {}
        for checkpoint in self._checkpoints(job_id, include_private=include_private):
            if checkpoint["status"] == "completed" and checkpoint["unitId"] not in completed:
                completed[checkpoint["unitId"]] = checkpoint
        return completed

    def _leases(self, job_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT l.*,r.disposition,r.created_at AS released_at
               FROM ai_job_leases l
               LEFT JOIN ai_job_lease_releases r ON r.lease_id=l.lease_id
               WHERE l.job_id=? ORDER BY l.acquired_at,l.lease_id""",
            (job_id,),
        )
        leases: list[dict[str, Any]] = []
        for row in rows:
            heartbeats = self.db.all(
                "SELECT * FROM ai_job_heartbeats WHERE lease_id=? ORDER BY sequence",
                (row["lease_id"],),
            )
            latest_expiry = (
                heartbeats[-1]["expires_at"] if heartbeats else row["initial_expires_at"]
            )
            lease = {
                "schemaVersion": LEASE_SCHEMA_VERSION,
                "leaseId": row["lease_id"],
                "jobId": row["job_id"],
                "attemptId": row["attempt_id"],
                "workerActorId": row["worker_actor_id"],
                "acquiredAt": row["acquired_at"],
                "expiresAt": latest_expiry,
                "releasedAt": row["released_at"],
                "disposition": row["disposition"],
                "active": row["released_at"] is None,
                "heartbeatCount": len(heartbeats),
                "heartbeats": [
                    {
                        "schemaVersion": HEARTBEAT_SCHEMA_VERSION,
                        "heartbeatId": item["heartbeat_id"],
                        "leaseId": item["lease_id"],
                        "sequence": item["sequence"],
                        "expiresAt": item["expires_at"],
                        "actorId": item["actor_id"],
                        "createdAt": item["created_at"],
                    }
                    for item in heartbeats
                ],
            }
            leases.append(lease)
        return leases

    def heartbeat(
        self,
        job_id: str,
        *,
        actor_id: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        actor_id = _identifier(actor_id, "actorId")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
            raise AIJobError(
                "ai_job_contract_invalid",
                "lease seconds must be an integer between 5 and 3600",
                status=400,
            )
        job = self.get(job_id)
        attempt_id = job["currentAttempt"]["attemptId"]
        with self.db.transaction() as connection:
            lease = connection.execute(
                "SELECT * FROM ai_job_leases WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone()
            if lease is None:
                raise AIJobError("ai_job_lease_missing", "active attempt has no durable lease")
            if lease["worker_actor_id"] != actor_id:
                raise AIJobError("ai_job_lease_owner_mismatch", "worker does not own the durable lease")
            released = connection.execute(
                "SELECT 1 FROM ai_job_lease_releases WHERE lease_id=?",
                (lease["lease_id"],),
            ).fetchone()
            if released is not None:
                raise AIJobError("ai_job_lease_released", "durable lease is already released")
            latest = connection.execute(
                "SELECT expires_at FROM ai_job_heartbeats WHERE lease_id=? ORDER BY sequence DESC LIMIT 1",
                (lease["lease_id"],),
            ).fetchone()
            if latest is None or not _timestamp_is_future(latest["expires_at"]):
                raise AIJobError(
                    "ai_job_lease_expired",
                    "durable lease expired before the worker heartbeat",
                    retryable=True,
                )
            previous = connection.execute(
                "SELECT COALESCE(MAX(sequence),0) AS sequence FROM ai_job_heartbeats WHERE lease_id=?",
                (lease["lease_id"],),
            ).fetchone()
            sequence = int(previous["sequence"]) + 1
            heartbeat_id = f"{lease['lease_id']}:heartbeat:{sequence}"
            created_at = utc_now()
            expires_at = _future_timestamp(lease_seconds)
            connection.execute(
                "INSERT INTO ai_job_heartbeats VALUES(?,?,?,?,?,?)",
                (heartbeat_id, lease["lease_id"], sequence, expires_at, actor_id, created_at),
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=attempt_id,
                event_key=f"heartbeat:{lease['lease_id']}:{sequence}",
                event_type="ai-job.heartbeat",
                state=None,
                payload={"leaseId": lease["lease_id"], "sequence": sequence, "expiresAt": expires_at},
                actor_id=actor_id,
            )
        return self._leases(job_id)[-1]["heartbeats"][-1]

    def _release_lease(
        self,
        connection: Any,
        *,
        job_id: str,
        attempt_id: str,
        disposition: str,
        actor_id: str,
    ) -> None:
        lease = connection.execute(
            "SELECT lease_id FROM ai_job_leases WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        if lease is None:
            return
        existing = connection.execute(
            "SELECT disposition FROM ai_job_lease_releases WHERE lease_id=?",
            (lease["lease_id"],),
        ).fetchone()
        if existing is not None:
            return
        created_at = utc_now()
        connection.execute(
            "INSERT INTO ai_job_lease_releases VALUES(?,?,?,?,?)",
            (new_id("ai-job-lease-release"), lease["lease_id"], disposition, actor_id, created_at),
        )
        self._append_event(
            connection,
            job_id=job_id,
            attempt_id=attempt_id,
            event_key=f"lease-release:{lease['lease_id']}",
            event_type="ai-job.lease-released",
            state=None,
            payload={"leaseId": lease["lease_id"], "disposition": disposition},
            actor_id=actor_id,
        )

    @staticmethod
    def _attempt_lease_expired(connection: Any, attempt_id: str) -> bool:
        row = connection.execute(
            """SELECT h.expires_at,r.release_id
               FROM ai_job_leases l
               LEFT JOIN ai_job_heartbeats h ON h.lease_id=l.lease_id
               LEFT JOIN ai_job_lease_releases r ON r.lease_id=l.lease_id
               WHERE l.attempt_id=?
               ORDER BY h.sequence DESC LIMIT 1""",
            (attempt_id,),
        ).fetchone()
        if row is None or row["release_id"] is not None:
            return True
        return not _timestamp_is_future(row["expires_at"])

    def get(self, job_id: str, *, include_events: bool = False) -> dict[str, Any]:
        row = self._job_row(job_id)
        request = validate_submit_request(json_load(row["request_json"], {}))
        plan = validate_plan(json_load(row["plan_json"], {}))
        handler_state = json_load(row["handler_state_json"], None)
        if (
            _digest(request) != row["request_digest"]
            or plan["planDigest"] != row["plan_digest"]
            or not isinstance(handler_state, dict)
            or _digest(handler_state) != row["handler_state_digest"]
        ):
            raise AIJobError(
                "ai_job_store_tampered",
                "job request, plan, or handler-state digest drifted",
            )
        projection = self._projection(job_id)
        attempts = self._attempts(job_id)
        checkpoints = self._checkpoints(job_id)
        leases = self._leases(job_id)
        completed = self._completed_by_unit(job_id)
        failed_units = {
            checkpoint["unitId"]
            for checkpoint in checkpoints
            if checkpoint["status"] == "failed"
            and checkpoint["unitId"] not in completed
        }
        output_row = self.db.one(
            "SELECT * FROM ai_job_outputs WHERE job_id=?", (job_id,)
        )
        output = None
        if output_row is not None:
            private = json_load(output_row["output_json"], {})
            if _digest(private) != output_row["output_digest"]:
                raise AIJobError("ai_job_store_tampered", "job output digest drifted")
            output = {
                "schemaVersion": OUTPUT_SCHEMA_VERSION,
                "outputId": output_row["output_id"],
                "attemptId": output_row["attempt_id"],
                "publicResult": json_load(output_row["public_json"], {}),
                "outputDigest": output_row["output_digest"],
                "actorId": output_row["actor_id"],
                "createdAt": output_row["created_at"],
            }
        current_attempt = attempts[-1]
        total = plan["unitCount"]
        progress = {
            "totalUnitCount": total,
            "completedUnitCount": len(completed),
            "failedUnitCount": len(failed_units),
            "pendingUnitCount": max(0, total - len(completed)),
            "percent": round((len(completed) / total) * 100, 3),
            "completedUnitIds": [
                unit["unitId"] for unit in plan["units"] if unit["unitId"] in completed
            ],
            "failedUnitIds": sorted(failed_units),
        }
        document = {
            "schemaVersion": JOB_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "jobId": row["job_id"],
            "projectId": row["project_id"],
            "kind": row["kind"],
            "state": projection.state,
            "active": projection.state in ACTIVE_STATES,
            "terminal": projection.state in {"partial", "failed", "completed", "cancelled"},
            "resumable": projection.state in RESUMABLE_STATES,
            "cancelRequested": projection.cancel_requested,
            "cancelRequest": projection.cancel_request,
            "request": request,
            "requestDigest": row["request_digest"],
            "plan": plan,
            "handlerStateDigest": row["handler_state_digest"],
            "attemptCount": len(attempts),
            "currentAttempt": current_attempt,
            "attempts": attempts,
            "progress": progress,
            "checkpoints": checkpoints,
            "leases": leases,
            "activeLease": next((item for item in reversed(leases) if item["active"]), None),
            "output": output,
            "lastEventSequence": projection.events[-1]["sequence"],
            "lastEventDigest": projection.events[-1]["eventDigest"],
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "createdBy": row["actor_id"],
            "createdAt": row["created_at"],
            "recordDigest": "",
        }
        document["recordDigest"] = _sealed_digest(document, "recordDigest")
        if include_events:
            # Expanded event history is a read representation, not part of
            # the stable job-record identity returned by every surface.
            document["events"] = projection.events
        return document

    def list(
        self,
        project_id: str,
        *,
        state: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise AIJobError(
                "ai_job_project_missing", "project does not exist", status=404
            )
        if state is not None and state not in JOB_STATES:
            raise AIJobError("ai_job_contract_invalid", "state filter is unsupported", status=400)
        if kind is not None and kind not in JOB_KINDS:
            raise AIJobError("ai_job_contract_invalid", "kind filter is unsupported", status=400)
        rows = self.db.all(
            "SELECT job_id FROM ai_jobs WHERE project_id=? ORDER BY created_at DESC,job_id DESC",
            (project_id,),
        )
        items = [self.get(row["job_id"]) for row in rows]
        if state is not None:
            items = [item for item in items if item["state"] == state]
        if kind is not None:
            items = [item for item in items if item["kind"] == kind]
        return {
            "schemaVersion": "hapa.ai-job-list.v1",
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "authority": _copy(AUTHORITY),
        }

    def _append_checkpoint(
        self,
        *,
        job_id: str,
        attempt_id: str,
        unit_id: str,
        status: str,
        public_result: Mapping[str, Any],
        output: Mapping[str, Any] | None,
        error: Mapping[str, Any] | None,
        actor_id: str,
    ) -> dict[str, Any]:
        if status not in {"completed", "failed"}:
            raise AIJobError("ai_job_contract_invalid", "checkpoint status is invalid")
        public = _copy(dict(public_result))
        private = _copy(dict(output)) if output is not None else None
        failure = _copy(dict(error)) if error is not None else None
        output_digest = _digest(private) if private is not None else None
        error_digest = _digest(failure) if failure is not None else None
        checkpoint_id = new_id("ai-job-checkpoint")
        created_at = utc_now()
        with self.db.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM ai_job_checkpoints WHERE attempt_id=? AND unit_id=?",
                (attempt_id, unit_id),
            ).fetchone()
            if existing is not None:
                if (
                    existing["status"] != status
                    or existing["output_digest"] != output_digest
                    or existing["error_digest"] != error_digest
                    or json_load(existing["public_json"], {}) != public
                ):
                    raise AIJobError(
                        "ai_job_checkpoint_conflict",
                        "attempt unit checkpoint is already bound to another outcome",
                    )
                return dict(existing)
            connection.execute(
                """INSERT INTO ai_job_checkpoints(
                   checkpoint_id,job_id,attempt_id,unit_id,status,public_json,output_json,
                   output_digest,error_json,error_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    checkpoint_id,
                    job_id,
                    attempt_id,
                    unit_id,
                    status,
                    json_dump(public),
                    json_dump(private) if private is not None else None,
                    output_digest,
                    json_dump(failure) if failure is not None else None,
                    error_digest,
                    actor_id,
                    created_at,
                ),
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=attempt_id,
                event_key=f"checkpoint:{attempt_id}:{unit_id}",
                event_type=f"ai-job.unit-{status}",
                state=None,
                payload={
                    "checkpointId": checkpoint_id,
                    "unitId": unit_id,
                    "outputDigest": output_digest,
                    "errorDigest": error_digest,
                },
                actor_id=actor_id,
            )
        row = self.db.one(
            "SELECT * FROM ai_job_checkpoints WHERE checkpoint_id=?", (checkpoint_id,)
        )
        assert row is not None
        return row

    def claim(
        self,
        job_id: str,
        *,
        actor_id: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        actor_id = _identifier(actor_id, "actorId")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
            raise AIJobError("ai_job_contract_invalid", "lease seconds must be between 5 and 3600", status=400)
        with self.db.transaction() as connection:
            row = connection.execute(
                "SELECT job_id FROM ai_jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise AIJobError("ai_job_missing", "AI job does not exist", status=404)
            projection = self._projection(job_id)
            if projection.state not in {"queued", "retry"}:
                raise AIJobError(
                    "ai_job_not_runnable",
                    f"AI job is {projection.state}, not queued for execution",
                )
            attempt = connection.execute(
                "SELECT * FROM ai_job_attempts WHERE job_id=? ORDER BY attempt_number DESC LIMIT 1",
                (job_id,),
            ).fetchone()
            assert attempt is not None
            existing_lease = connection.execute(
                "SELECT lease_id FROM ai_job_leases WHERE attempt_id=?",
                (attempt["attempt_id"],),
            ).fetchone()
            if existing_lease is not None:
                raise AIJobError("ai_job_lease_conflict", "attempt is already bound to a durable lease")
            lease_id = f"{attempt['attempt_id']}:lease"
            acquired_at = utc_now()
            expires_at = _future_timestamp(lease_seconds)
            connection.execute(
                "INSERT INTO ai_job_leases VALUES(?,?,?,?,?,?)",
                (lease_id, job_id, attempt["attempt_id"], actor_id, acquired_at, expires_at),
            )
            connection.execute(
                "INSERT INTO ai_job_heartbeats VALUES(?,?,?,?,?,?)",
                (f"{lease_id}:heartbeat:1", lease_id, 1, expires_at, actor_id, acquired_at),
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=attempt["attempt_id"],
                event_key=f"attempt-start:{attempt['attempt_id']}",
                event_type="ai-job.running",
                state="running",
                payload={
                    "attemptNumber": attempt["attempt_number"],
                    "leaseId": lease_id,
                    "leaseExpiresAt": expires_at,
                },
                actor_id=actor_id,
            )
        return self.get(job_id)

    def cancellation_requested(self, job_id: str) -> bool:
        return self._projection(job_id).cancel_requested

    def cancel(
        self,
        job_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        request = validate_action_request(request_value)
        if request["action"] != "cancel":
            raise AIJobError("ai_job_contract_invalid", "cancel requires a cancel action", status=400)
        actor_id = _identifier(actor_id, "actorId")
        job = self.get(job_id)
        if job["state"] == "completed":
            raise AIJobError("ai_job_already_completed", "completed AI jobs cannot be cancelled")
        if job["state"] == "cancelled":
            return {"job": job, "idempotentReplay": True}
        attempt_id = job["currentAttempt"]["attemptId"]
        with self.db.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM ai_job_events WHERE job_id=? AND event_key=?",
                (job_id, f"cancel:{request['idempotencyKey']}"),
            ).fetchone()
            if existing is not None:
                return {"job": self.get(job_id), "idempotentReplay": True}
            running = job["state"] == "running"
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=attempt_id,
                event_key=f"cancel:{request['idempotencyKey']}",
                event_type=("ai-job.cancel-requested" if running else "ai-job.cancelled"),
                state=(None if running else "cancelled"),
                payload={
                    "reasonCode": "human-cancel-request",
                    "reasonDigest": _digest({"reason": request["reason"]}),
                    "remoteStopClaimed": False,
                },
                actor_id=actor_id,
            )
        return {"job": self.get(job_id), "idempotentReplay": False}

    def _finish_cancelled(
        self,
        job_id: str,
        *,
        actor_id: str,
        require_expired_lease: bool = False,
    ) -> dict[str, Any]:
        job = self.get(job_id)
        if job["state"] == "cancelled":
            return job
        with self.db.transaction() as connection:
            if require_expired_lease and not self._attempt_lease_expired(
                connection, job["currentAttempt"]["attemptId"]
            ):
                return job
            self._release_lease(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                disposition="cancelled",
                actor_id=actor_id,
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                event_key=f"cancelled:{job['currentAttempt']['attemptId']}",
                event_type="ai-job.cancelled",
                state="cancelled",
                payload={
                    "completedUnitCount": job["progress"]["completedUnitCount"],
                    "totalUnitCount": job["progress"]["totalUnitCount"],
                    "remoteStopClaimed": False,
                },
                actor_id=actor_id,
            )
        return self.get(job_id)

    def _finish_failed(
        self,
        job_id: str,
        *,
        failure: Mapping[str, Any],
        actor_id: str,
        require_expired_lease: bool = False,
    ) -> dict[str, Any]:
        job = self.get(job_id)
        state = "partial" if job["progress"]["completedUnitCount"] else "failed"
        with self.db.transaction() as connection:
            if require_expired_lease and not self._attempt_lease_expired(
                connection, job["currentAttempt"]["attemptId"]
            ):
                return job
            self._release_lease(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                disposition=state,
                actor_id=actor_id,
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                event_key=f"attempt-terminal:{job['currentAttempt']['attemptId']}",
                event_type=f"ai-job.{state}",
                state=state,
                payload={
                    "reasonCode": failure.get("code", "ai_job_handler_failed"),
                    "failureDigest": _digest(dict(failure)),
                    "completedUnitCount": job["progress"]["completedUnitCount"],
                    "failedUnitCount": job["progress"]["failedUnitCount"],
                    "totalUnitCount": job["progress"]["totalUnitCount"],
                },
                actor_id=actor_id,
            )
        return self.get(job_id)

    def _finish_completed(
        self,
        job_id: str,
        *,
        private_output: Mapping[str, Any],
        public_output: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        job = self.get(job_id)
        if job["progress"]["completedUnitCount"] != job["progress"]["totalUnitCount"]:
            raise AIJobError(
                "ai_job_incomplete",
                "job cannot complete before every exact work unit has a successful checkpoint",
            )
        private = _copy(dict(private_output))
        public = _copy(dict(public_output))
        output_digest = _digest(private)
        output_id = f"{job_id}:output"
        created_at = utc_now()
        with self.db.transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM ai_job_outputs WHERE job_id=?", (job_id,)
            ).fetchone()
            if existing is not None:
                if (
                    existing["output_digest"] != output_digest
                    or json_load(existing["public_json"], {}) != public
                ):
                    raise AIJobError(
                        "ai_job_output_conflict",
                        "completed job output is already bound to different content",
                    )
            else:
                connection.execute(
                    """INSERT INTO ai_job_outputs(
                       output_id,job_id,attempt_id,public_json,output_json,output_digest,
                       actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        output_id,
                        job_id,
                        job["currentAttempt"]["attemptId"],
                        json_dump(public),
                        json_dump(private),
                        output_digest,
                        actor_id,
                        created_at,
                    ),
                )
            self._release_lease(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                disposition="completed",
                actor_id=actor_id,
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=job["currentAttempt"]["attemptId"],
                event_key="job-completed",
                event_type="ai-job.completed",
                state="completed",
                payload={
                    "outputId": output_id,
                    "outputDigest": output_digest,
                    "completedUnitCount": job["progress"]["completedUnitCount"],
                    "totalUnitCount": job["progress"]["totalUnitCount"],
                },
                actor_id=actor_id,
            )
        return self.get(job_id)

    def resume(
        self,
        job_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
        trigger: str = "retry",
    ) -> dict[str, Any]:
        request = validate_action_request(request_value)
        if request["action"] != "resume":
            raise AIJobError("ai_job_contract_invalid", "resume requires a resume action", status=400)
        if trigger not in ATTEMPT_TRIGGERS - {"initial"}:
            raise AIJobError("ai_job_contract_invalid", "resume trigger is unsupported", status=400)
        actor_id = _identifier(actor_id, "actorId")
        job = self.get(job_id)
        existing = self.db.one(
            """SELECT attempt_id,trigger FROM ai_job_attempts
               WHERE job_id=? AND idempotency_key=?""",
            (job_id, request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["trigger"] == "initial":
                raise AIJobError(
                    "ai_job_idempotency_conflict",
                    "resume idempotency key is already bound to the initial submission",
                )
            return {"job": self.get(job_id), "idempotentReplay": True}
        if job["state"] not in RESUMABLE_STATES:
            raise AIJobError(
                "ai_job_not_resumable", f"AI job in {job['state']} state cannot resume"
            )
        parent = job["currentAttempt"]
        attempt_number = int(parent["attemptNumber"]) + 1
        attempt_id = f"{job_id}:attempt:{attempt_number}"
        created_at = utc_now()
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO ai_job_attempts(
                   attempt_id,job_id,attempt_number,parent_attempt_id,trigger,idempotency_key,
                   actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    attempt_id,
                    job_id,
                    attempt_number,
                    parent["attemptId"],
                    trigger,
                    request["idempotencyKey"],
                    actor_id,
                    created_at,
                ),
            )
            self._append_event(
                connection,
                job_id=job_id,
                attempt_id=attempt_id,
                event_key=f"resume:{request['idempotencyKey']}",
                event_type="ai-job.retry-requested",
                state="retry",
                payload={
                    "reasonCode": "explicit-resume",
                    "reasonDigest": _digest({"reason": request["reason"]}),
                    "parentAttemptId": parent["attemptId"],
                    "completedUnitCount": job["progress"]["completedUnitCount"],
                    "totalUnitCount": job["progress"]["totalUnitCount"],
                },
                actor_id=actor_id,
            )
        return {"job": self.get(job_id), "idempotentReplay": False}

    def recover_interrupted(
        self,
        *,
        project_id: str | None = None,
        actor_id: str = "system:ai-job-recovery",
        exclude_job_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        actor_id = _identifier(actor_id, "actorId")
        excluded = set(exclude_job_ids or set())
        params: tuple[Any, ...] = ()
        where = ""
        if project_id is not None:
            project_id = _identifier(project_id, "projectId")
            if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
                raise AIJobError(
                    "ai_job_project_missing", "project does not exist", status=404
                )
            where = " WHERE project_id=?"
            params = (project_id,)
        rows = self.db.all(
            f"SELECT job_id FROM ai_jobs{where} ORDER BY created_at,job_id", params
        )
        recovered: list[str] = []
        unchanged: list[str] = []
        for row in rows:
            job = self.get(row["job_id"])
            if job["state"] != "running" or job["jobId"] in excluded:
                unchanged.append(job["jobId"])
                continue
            active_lease = job["activeLease"]
            if active_lease is not None and _timestamp_is_future(active_lease["expiresAt"]):
                unchanged.append(job["jobId"])
                continue
            if job["cancelRequested"]:
                result = self._finish_cancelled(
                    job["jobId"], actor_id=actor_id, require_expired_lease=True
                )
            else:
                failure = {
                    "code": "ai_job_process_interrupted",
                    "message": "The process stopped before the active attempt reached a terminal event.",
                    "retryable": True,
                }
                result = self._finish_failed(
                    job["jobId"],
                    failure=failure,
                    actor_id=actor_id,
                    require_expired_lease=True,
                )
            if result["state"] == "running":
                unchanged.append(job["jobId"])
            else:
                recovered.append(job["jobId"])
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "inspectedJobCount": len(rows),
            "recoveredJobIds": recovered,
            "unchangedJobIds": unchanged,
            "appendOnlyRecovery": True,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "recoveryDigest": "",
        }
        result["recoveryDigest"] = _sealed_digest(result, "recoveryDigest")
        return result

    def replay(self, job_id: str) -> dict[str, Any]:
        job = self.get(job_id, include_events=True)
        errors: list[str] = []
        parent = None
        for expected, event in enumerate(job["events"], start=1):
            material = {
                "jobId": event["jobId"],
                "attemptId": event["attemptId"],
                "sequence": event["sequence"],
                "eventType": event["eventType"],
                "state": event["state"],
                "payload": event["payload"],
                "parentDigest": event["parentDigest"],
                "actorId": event["actorId"],
                "createdAt": event["createdAt"],
            }
            if event["sequence"] != expected:
                errors.append("event sequence drifted")
            if event["parentDigest"] != parent:
                errors.append("event parent digest drifted")
            if event["eventDigest"] != _digest(material):
                errors.append("event digest drifted")
            parent = event["eventDigest"]
        attempts = job["attempts"]
        for index, attempt in enumerate(attempts):
            if attempt["attemptNumber"] != index + 1:
                errors.append("attempt order drifted")
            expected_parent = attempts[index - 1]["attemptId"] if index else None
            if attempt["parentAttemptId"] != expected_parent:
                errors.append("attempt parent drifted")
        attempt_ids = {attempt["attemptId"] for attempt in attempts}
        lease_attempt_ids: set[str] = set()
        for lease in job["leases"]:
            if lease["attemptId"] not in attempt_ids:
                errors.append("lease references an unknown attempt")
            if lease["attemptId"] in lease_attempt_ids:
                errors.append("attempt has multiple leases")
            lease_attempt_ids.add(lease["attemptId"])
            if lease["heartbeatCount"] != len(lease["heartbeats"]):
                errors.append("lease heartbeat count drifted")
            for expected_sequence, heartbeat in enumerate(lease["heartbeats"], start=1):
                if heartbeat["sequence"] != expected_sequence:
                    errors.append("heartbeat sequence drifted")
                if heartbeat["leaseId"] != lease["leaseId"]:
                    errors.append("heartbeat lease reference drifted")
        unit_ids = {unit["unitId"] for unit in job["plan"]["units"]}
        for checkpoint in self._checkpoints(job_id, include_private=True):
            if checkpoint["unitId"] not in unit_ids:
                errors.append("checkpoint references an unplanned unit")
            output = checkpoint.get("output")
            if output is not None and _digest(output) != checkpoint["outputDigest"]:
                errors.append("checkpoint output digest drifted")
            if checkpoint["error"] is not None and _digest(checkpoint["error"]) != checkpoint["errorDigest"]:
                errors.append("checkpoint error digest drifted")
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "jobId": job_id,
            "projectId": job["projectId"],
            "state": job["state"],
            "attemptCount": job["attemptCount"],
            "checkpointCount": len(job["checkpoints"]),
            "lastEventDigest": parent,
            "valid": not errors,
            "errors": sorted(set(errors)),
            "writePerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result


class AIJobOrchestrator:
    """Execute registered handlers one exact planned unit at a time."""

    def __init__(
        self,
        db: Database,
        handlers: Mapping[str, AIJobHandler],
        *,
        worker_actor_id: str = "system:ai-job-worker",
        heartbeat_interval_seconds: float = 30.0,
    ):
        self.db = db
        self.store = AIJobStore(db)
        self.handlers = dict(handlers)
        self.worker_actor_id = _identifier(worker_actor_id, "workerActorId")
        self.heartbeat_interval_seconds = max(0.01, float(heartbeat_interval_seconds))

    def _run_with_heartbeats(self, job_id: str, operation: Callable[[], Any]) -> Any:
        stop = threading.Event()
        failures: list[Exception] = []

        def pulse() -> None:
            while not stop.wait(self.heartbeat_interval_seconds):
                try:
                    with Database(self.db.path) as lease_db:
                        AIJobStore(lease_db).heartbeat(
                            job_id,
                            actor_id=self.worker_actor_id,
                            lease_seconds=DEFAULT_LEASE_SECONDS,
                        )
                except Exception as error:
                    failures.append(error)
                    stop.set()

        thread = threading.Thread(
            target=pulse,
            name=f"hapa-ai-job-heartbeat-{job_id[-20:]}",
            daemon=True,
        )
        thread.start()
        try:
            result = operation()
        finally:
            stop.set()
            thread.join(timeout=min(5.0, self.heartbeat_interval_seconds + 1.0))
        if failures:
            raise AIJobError(
                "ai_job_heartbeat_failed",
                f"durable worker heartbeat failed ({type(failures[0]).__name__})",
                retryable=True,
            ) from failures[0]
        return result

    def submit(
        self,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        request = validate_submit_request(request_value)
        replay = self.store.submission_replay(request)
        if replay is not None:
            return replay
        handler = self.handlers.get(request["kind"])
        if handler is None:
            raise AIJobError(
                "ai_job_handler_unavailable",
                f"no durable handler is configured for {request['kind']}",
                status=409,
            )
        if handler.kind != request["kind"]:
            raise AIJobError(
                "ai_job_handler_invalid", "configured handler kind drifted", status=500
            )
        units, handler_state = handler.plan(request["projectId"], request["input"])
        plan = build_plan(units)
        return self.store.submit(
            request,
            plan=plan,
            handler_state=handler_state,
            actor_id=actor_id,
        )

    def run(self, job_id: str) -> dict[str, Any]:
        job = self.store.claim(job_id, actor_id=self.worker_actor_id)
        handler = self.handlers.get(job["kind"])
        if handler is None:
            failure = {
                "code": "ai_job_handler_unavailable",
                "message": f"no durable handler is configured for {job['kind']}",
                "retryable": True,
            }
            return self.store._finish_failed(
                job_id, failure=failure, actor_id=self.worker_actor_id
            )
        handler_state = self.store.handler_state(job_id)
        completed = self.store._completed_by_unit(job_id, include_private=True)
        attempt_id = job["currentAttempt"]["attemptId"]
        for unit in job["plan"]["units"]:
            if unit["unitId"] in completed:
                continue
            if self.store.cancellation_requested(job_id):
                return self.store._finish_cancelled(
                    job_id, actor_id=self.worker_actor_id
                )
            try:
                self.store.heartbeat(job_id, actor_id=self.worker_actor_id)
                raw_output = self._run_with_heartbeats(
                    job_id,
                    lambda: handler.execute_unit(
                        job,
                        unit,
                        handler_state,
                        lambda: self.store.cancellation_requested(job_id),
                    ),
                )
                if not isinstance(raw_output, Mapping):
                    raise AIJobError(
                        "ai_job_handler_invalid",
                        "job handler returned a non-object unit output",
                        retryable=False,
                    )
                output = _copy(dict(raw_output))
                self.store.heartbeat(job_id, actor_id=self.worker_actor_id)
                public = handler.public_checkpoint(unit, output)
                if not isinstance(public, Mapping):
                    raise AIJobError(
                        "ai_job_handler_invalid",
                        "job handler returned a non-object public checkpoint",
                        retryable=False,
                    )
                self.store._append_checkpoint(
                    job_id=job_id,
                    attempt_id=attempt_id,
                    unit_id=unit["unitId"],
                    status="completed",
                    public_result=public,
                    output=output,
                    error=None,
                    actor_id=self.worker_actor_id,
                )
                completed[unit["unitId"]] = self.store._completed_by_unit(
                    job_id, include_private=True
                )[unit["unitId"]]
            except Exception as error:
                if self.store.cancellation_requested(job_id):
                    return self.store._finish_cancelled(
                        job_id, actor_id=self.worker_actor_id
                    )
                failure = _safe_failure(error)
                self.store._append_checkpoint(
                    job_id=job_id,
                    attempt_id=attempt_id,
                    unit_id=unit["unitId"],
                    status="failed",
                    public_result={
                        "failureCode": failure["code"],
                        "quarantined": True,
                        "outputCommitted": False,
                    },
                    output=None,
                    error=failure,
                    actor_id=self.worker_actor_id,
                )
                return self.store._finish_failed(
                    job_id, failure=failure, actor_id=self.worker_actor_id
                )
        if self.store.cancellation_requested(job_id):
            return self.store._finish_cancelled(job_id, actor_id=self.worker_actor_id)
        refreshed = self.store.get(job_id)
        ordered = self.store._completed_by_unit(job_id, include_private=True)
        completed_outputs = [
            ordered[unit["unitId"]]["output"] for unit in refreshed["plan"]["units"]
        ]
        try:
            self.store.heartbeat(job_id, actor_id=self.worker_actor_id)
            private = self._run_with_heartbeats(
                job_id,
                lambda: handler.finalize(refreshed, handler_state, completed_outputs),
            )
            if not isinstance(private, Mapping):
                raise AIJobError(
                    "ai_job_handler_invalid",
                    "job handler returned a non-object final output",
                    retryable=False,
                )
            public = handler.public_output(private)
            if not isinstance(public, Mapping):
                raise AIJobError(
                    "ai_job_handler_invalid",
                    "job handler returned a non-object public output",
                    retryable=False,
                )
            return self.store._finish_completed(
                job_id,
                private_output=private,
                public_output=public,
                actor_id=self.worker_actor_id,
            )
        except Exception as error:
            failure = _safe_failure(error)
            return self.store._finish_failed(
                job_id, failure=failure, actor_id=self.worker_actor_id
            )

    def wait(
        self,
        job_id: str,
        *,
        timeout_seconds: float = 30.0,
        poll_seconds: float = 0.05,
    ) -> dict[str, Any]:
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(float(timeout_seconds))
            or timeout_seconds < 0
            or timeout_seconds > 3_600
        ):
            raise AIJobError(
                "ai_job_contract_invalid",
                "wait timeout must be between zero and 3600 seconds",
                status=400,
            )
        deadline = time.monotonic() + timeout_seconds
        while True:
            job = self.store.get(job_id)
            if job["terminal"]:
                return {"job": job, "timedOut": False}
            if time.monotonic() >= deadline:
                return {"job": job, "timedOut": True}
            time.sleep(max(0.01, min(1.0, poll_seconds)))
