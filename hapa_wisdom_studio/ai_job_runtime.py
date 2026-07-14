from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any, Mapping

from .ai_job_handlers import build_default_ai_job_handlers
from .ai_jobs import (
    ACTION_REQUEST_SCHEMA_VERSION,
    SUBMIT_REQUEST_SCHEMA_VERSION,
    AIJobError,
    AIJobOrchestrator,
    AIJobStore,
    build_action_request,
    build_submit_request,
)
from .db import Database
from .providers import ProviderRegistry


RUNTIME_VERSION = "hapa-ai-job-runtime/1.0.0"


def prepare_job_submission(
    project_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    """Close the ergonomic API/CLI body into the standard request envelope."""

    if not isinstance(value, Mapping):
        raise AIJobError("ai_job_contract_invalid", "job submission must be an object", status=400)
    allowed = {"schemaVersion", "jobId", "projectId", "kind", "idempotencyKey", "input"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise AIJobError(
            "ai_job_contract_invalid",
            "job submission contains unsupported fields",
            status=400,
            details={"unsupportedFields": unknown},
        )
    if value.get("projectId", project_id) != project_id:
        raise AIJobError(
            "ai_job_cross_project",
            "job request projectId does not match the route project",
            status=404,
        )
    if value.get("schemaVersion", SUBMIT_REQUEST_SCHEMA_VERSION) != SUBMIT_REQUEST_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid", "job submission schemaVersion is unsupported", status=400
        )
    if "kind" not in value or "idempotencyKey" not in value or "input" not in value:
        raise AIJobError(
            "ai_job_contract_invalid",
            "job submission requires kind, idempotencyKey, and input",
            status=400,
        )
    idempotency_key = value["idempotencyKey"]
    if not isinstance(idempotency_key, str):
        raise AIJobError(
            "ai_job_contract_invalid", "job submission idempotencyKey must be text", status=400
        )
    job_id = value.get("jobId")
    if not job_id:
        # Ergonomic API/CLI retries that omit jobId must still close into the
        # exact same immutable submission envelope. Project-scoped derivation
        # makes the idempotency key authoritative without a database read.
        suffix = hashlib.sha256(
            f"{project_id}\x00{idempotency_key}".encode("utf-8")
        ).hexdigest()[:24]
        job_id = f"ai-job-{suffix}"
    return build_submit_request(
        project_id=project_id,
        kind=value["kind"],
        idempotency_key=idempotency_key,
        job_input=value["input"],
        job_id=job_id,
    )


def prepare_job_action(
    action: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AIJobError("ai_job_contract_invalid", "job action must be an object", status=400)
    allowed = {"schemaVersion", "action", "idempotencyKey", "reason"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise AIJobError(
            "ai_job_contract_invalid",
            "job action contains unsupported fields",
            status=400,
            details={"unsupportedFields": unknown},
        )
    if value.get("schemaVersion", ACTION_REQUEST_SCHEMA_VERSION) != ACTION_REQUEST_SCHEMA_VERSION:
        raise AIJobError(
            "ai_job_contract_invalid", "job action schemaVersion is unsupported", status=400
        )
    if value.get("action", action) != action:
        raise AIJobError(
            "ai_job_contract_invalid", "job action does not match the route", status=400
        )
    if "idempotencyKey" not in value or "reason" not in value:
        raise AIJobError(
            "ai_job_contract_invalid", "job action requires idempotencyKey and reason", status=400
        )
    return build_action_request(
        action,
        idempotency_key=value["idempotencyKey"],
        reason=value["reason"],
    )


class AIJobRuntime:
    """Process-local worker launcher over the durable, process-independent ledger."""

    def __init__(
        self,
        db_path: str | Path | None,
        providers: ProviderRegistry,
        *,
        recover_interrupted: bool = True,
    ):
        with Database(db_path) as db:
            self.db_path = db.path
            store = AIJobStore(db)
            self.startup_recovery = (
                store.recover_interrupted(actor_id="system:ai-job-startup-recovery")
                if recover_interrupted
                else None
            )
        self.providers = providers
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    def _orchestrator(self, db: Database) -> AIJobOrchestrator:
        return AIJobOrchestrator(db, build_default_ai_job_handlers(db, self.providers))

    def _worker(self, job_id: str) -> None:
        try:
            with Database(self.db_path) as db:
                orchestrator = self._orchestrator(db)
                try:
                    orchestrator.run(job_id)
                except Exception:
                    # The orchestrator closes ordinary handler failures. An
                    # exception escaping it may be a losing cross-process
                    # claim race, so this worker must not close a `running`
                    # attempt that another worker owns. Startup or explicit
                    # recovery safely closes a genuinely abandoned attempt.
                    pass
        finally:
            with self._lock:
                self._threads.pop(job_id, None)

    def launch(self, job_id: str) -> bool:
        with Database(self.db_path) as db:
            job = AIJobStore(db).get(job_id)
        if job["state"] not in {"queued", "retry"}:
            return False
        with self._lock:
            current = self._threads.get(job_id)
            if current is not None and current.is_alive():
                return False
            thread = threading.Thread(
                target=self._worker,
                args=(job_id,),
                name=f"hapa-ai-job-{job_id[-24:]}",
                daemon=True,
            )
            self._threads[job_id] = thread
            thread.start()
            return True

    def submit(self, request: Mapping[str, Any], *, actor_id: str) -> dict[str, Any]:
        with Database(self.db_path) as db:
            result = self._orchestrator(db).submit(request, actor_id=actor_id)
        launched = self.launch(result["job"]["jobId"])
        with Database(self.db_path) as db:
            job = AIJobStore(db).get(result["job"]["jobId"])
        return {**result, "job": job, "workerLaunchRequested": launched}

    def get(self, job_id: str, *, include_events: bool = False) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return AIJobStore(db).get(job_id, include_events=include_events)

    def list(
        self,
        project_id: str,
        *,
        state: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return AIJobStore(db).list(project_id, state=state, kind=kind)

    def cancel(
        self,
        job_id: str,
        request: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return AIJobStore(db).cancel(job_id, request, actor_id=actor_id)

    def resume(
        self,
        job_id: str,
        request: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        with Database(self.db_path) as db:
            result = AIJobStore(db).resume(job_id, request, actor_id=actor_id)
        launched = self.launch(job_id)
        with Database(self.db_path) as db:
            job = AIJobStore(db).get(job_id)
        return {**result, "job": job, "workerLaunchRequested": launched}

    def wait(self, job_id: str, *, timeout_seconds: float) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return self._orchestrator(db).wait(job_id, timeout_seconds=timeout_seconds)

    def replay(self, job_id: str) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return AIJobStore(db).replay(job_id)

    def recover(self, project_id: str | None = None) -> dict[str, Any]:
        with Database(self.db_path) as db:
            return AIJobStore(db).recover_interrupted(
                project_id=project_id,
                exclude_job_ids=set(self.active_job_ids()),
            )

    def active_job_ids(self) -> list[str]:
        with self._lock:
            return sorted(
                job_id for job_id, thread in self._threads.items() if thread.is_alive()
            )
