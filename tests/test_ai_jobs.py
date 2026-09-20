from __future__ import annotations

import copy
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.ai_jobs import (
    AIJobError,
    AIJobOrchestrator,
    AIJobStore,
    build_action_request,
    build_submit_request,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio


class FixtureHandler:
    kind = "semantic-distillation"

    def __init__(self, *, fail_unit: str | None = None, fail_finalize: bool = False):
        self.fail_unit = fail_unit
        self.fail_finalize = fail_finalize
        self.failed_units: set[str] = set()
        self.finalize_failed = False
        self.calls: list[str] = []

    def plan(self, project_id, job_input):
        units = [
            {
                "unitId": f"unit-{index}",
                "unitType": "story-unit",
                "affectedUnitIds": [f"story-object-{index}"],
                "inputDigest": digest_text(f"input-{index}"),
                "label": f"Fixture unit {index}",
            }
            for index in range(1, 4)
        ]
        return units, {"projectId": project_id, "input": copy.deepcopy(job_input)}

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        self.calls.append(unit["unitId"])
        if unit["unitId"] == self.fail_unit and unit["unitId"] not in self.failed_units:
            self.failed_units.add(unit["unitId"])
            raise AIJobError("fixture_transient", "fixture unit failed", retryable=True)
        return {
            "unitId": unit["unitId"],
            "affectedUnitIds": copy.deepcopy(unit["affectedUnitIds"]),
            "value": f"answer-for-{unit['unitId']}",
        }

    def finalize(self, job, handler_state, completed_outputs):
        if self.fail_finalize and not self.finalize_failed:
            self.finalize_failed = True
            raise AIJobError("fixture_finalize_transient", "fixture finalize failed", retryable=True)
        return {
            "jobId": job["jobId"],
            "unitOutputs": copy.deepcopy(list(completed_outputs)),
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }

    def public_checkpoint(self, unit, output):
        return {
            "unitId": unit["unitId"],
            "affectedUnitIds": copy.deepcopy(unit["affectedUnitIds"]),
        }

    def public_output(self, output):
        return {
            "jobId": output["jobId"],
            "completedUnitCount": len(output["unitOutputs"]),
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }


class AIJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "studio.sqlite3"
        self.db = Database(self.path)
        self.addCleanup(self.db.close)
        self.project = StoryStudio(self.db).create_project("Durable fixture")

    def request(self, *, job_id="ai-job-fixture", idempotency="submit-fixture"):
        return build_submit_request(
            project_id=self.project["id"],
            kind="semantic-distillation",
            idempotency_key=idempotency,
            job_input={"manuscriptVersionId": "version-fixture"},
            job_id=job_id,
        )

    def action(self, action, key):
        return build_action_request(action, idempotency_key=key, reason="fixture action")

    def test_partial_retry_reuses_successful_checkpoints_and_preserves_attempt_lineage(self):
        first_handler = FixtureHandler(fail_unit="unit-2")
        first = AIJobOrchestrator(self.db, {first_handler.kind: first_handler})
        submitted = first.submit(self.request(), actor_id="human:test")
        self.assertEqual("queued", submitted["job"]["state"])

        partial = first.run("ai-job-fixture")
        self.assertEqual("partial", partial["state"])
        self.assertEqual(["unit-1", "unit-2"], first_handler.calls)
        self.assertEqual(1, partial["progress"]["completedUnitCount"])
        self.assertEqual(["story-object-1"], partial["plan"]["units"][0]["affectedUnitIds"])

        resumed_handler = FixtureHandler()
        resumed = AIJobOrchestrator(self.db, {resumed_handler.kind: resumed_handler})
        queued = resumed.store.resume(
            "ai-job-fixture", self.action("resume", "resume-fixture"), actor_id="human:test"
        )
        self.assertEqual("retry", queued["job"]["state"])
        completed = resumed.run("ai-job-fixture")

        self.assertEqual("completed", completed["state"])
        self.assertEqual(["unit-2", "unit-3"], resumed_handler.calls)
        self.assertEqual(2, completed["attemptCount"])
        self.assertEqual(
            completed["attempts"][0]["attemptId"], completed["attempts"][1]["parentAttemptId"]
        )
        self.assertEqual(4, len(completed["checkpoints"]))
        self.assertEqual(3, completed["output"]["publicResult"]["completedUnitCount"])
        self.assertTrue(resumed.store.replay("ai-job-fixture")["valid"])

    def test_submission_and_resume_idempotency_are_closed(self):
        handler = FixtureHandler()
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        first = service.submit(self.request(), actor_id="human:test")
        replay = service.submit(self.request(), actor_id="human:test")
        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(replay["idempotentReplay"])
        self.assertEqual(first["job"]["jobId"], replay["job"]["jobId"])

        with self.assertRaises(AIJobError) as conflict:
            service.submit(
                self.request(job_id="ai-job-other", idempotency="submit-fixture"),
                actor_id="human:test",
            )
        self.assertEqual("ai_job_idempotency_conflict", conflict.exception.code)

        failed_handler = FixtureHandler(fail_unit="unit-1")
        failing = AIJobOrchestrator(self.db, {failed_handler.kind: failed_handler})
        failing.run("ai-job-fixture")
        resume = failing.store.resume(
            "ai-job-fixture", self.action("resume", "resume-once"), actor_id="human:test"
        )
        resume_replay = failing.store.resume(
            "ai-job-fixture", self.action("resume", "resume-once"), actor_id="human:test"
        )
        self.assertFalse(resume["idempotentReplay"])
        self.assertTrue(resume_replay["idempotentReplay"])
        self.assertEqual(2, resume_replay["job"]["attemptCount"])

    def test_restart_recovery_marks_running_jobs_partial_without_erasing_work(self):
        handler = FixtureHandler()
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(self.request(), actor_id="human:test")
        running = service.store.claim("ai-job-fixture", actor_id="system:test-worker")
        unit = running["plan"]["units"][0]
        service.store._append_checkpoint(
            job_id=running["jobId"],
            attempt_id=running["currentAttempt"]["attemptId"],
            unit_id=unit["unitId"],
            status="completed",
            public_result={"unitId": unit["unitId"]},
            output={"unitId": unit["unitId"], "value": "durable"},
            error=None,
            actor_id="system:test-worker",
        )

        with patch("hapa_wisdom_studio.ai_jobs._timestamp_is_future", return_value=False):
            recovery = service.store.recover_interrupted(actor_id="system:test-recovery")
        recovered = service.store.get("ai-job-fixture")
        self.assertEqual(["ai-job-fixture"], recovery["recoveredJobIds"])
        self.assertEqual("partial", recovered["state"])
        self.assertEqual(1, recovered["progress"]["completedUnitCount"])
        self.assertEqual("partial", recovered["leases"][0]["disposition"])
        self.assertTrue(service.store.replay("ai-job-fixture")["valid"])

    def test_unexpired_lease_defers_recovery_and_heartbeats_are_append_only(self):
        service = AIJobOrchestrator(self.db, {"semantic-distillation": FixtureHandler()})
        service.submit(self.request(), actor_id="human:test")
        running = service.store.claim("ai-job-fixture", actor_id="system:test-worker")
        first_count = running["activeLease"]["heartbeatCount"]
        heartbeat = service.store.heartbeat(
            "ai-job-fixture", actor_id="system:test-worker", lease_seconds=30
        )
        self.assertEqual(2, heartbeat["sequence"])
        refreshed = service.store.get("ai-job-fixture")
        self.assertEqual(first_count + 1, refreshed["activeLease"]["heartbeatCount"])
        recovery = service.store.recover_interrupted(actor_id="system:test-recovery")
        self.assertEqual([], recovery["recoveredJobIds"])
        self.assertIn("ai-job-fixture", recovery["unchangedJobIds"])

    def test_long_unit_receives_periodic_persisted_heartbeats(self):
        handler = FixtureHandler()
        original = handler.execute_unit

        def slow_unit(job, unit, state, cancelled):
            time.sleep(0.04)
            return original(job, unit, state, cancelled)

        handler.execute_unit = slow_unit
        service = AIJobOrchestrator(
            self.db,
            {handler.kind: handler},
            heartbeat_interval_seconds=0.01,
        )
        service.submit(self.request(), actor_id="human:test")
        completed = service.run("ai-job-fixture")
        self.assertEqual("completed", completed["state"])
        self.assertGreater(completed["leases"][0]["heartbeatCount"], 5)

    def test_cancel_request_is_truthful_and_acknowledged_separately(self):
        handler = FixtureHandler()
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(self.request(), actor_id="human:test")
        service.store.claim("ai-job-fixture", actor_id="system:test-worker")
        requested = service.store.cancel(
            "ai-job-fixture", self.action("cancel", "cancel-fixture"), actor_id="human:test"
        )["job"]
        self.assertEqual("running", requested["state"])
        self.assertTrue(requested["cancelRequested"])
        self.assertFalse(requested["cancelRequest"]["remoteStopClaimed"])

        cancelled = service.store._finish_cancelled(
            "ai-job-fixture", actor_id="system:test-worker"
        )
        self.assertEqual("cancelled", cancelled["state"])
        self.assertFalse(cancelled["cancelRequested"])
        self.assertTrue(cancelled["resumable"])

    def test_finalize_retry_does_not_repeat_completed_units_and_wait_has_parity(self):
        handler = FixtureHandler(fail_finalize=True)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(self.request(), actor_id="human:test")
        partial = service.run("ai-job-fixture")
        self.assertEqual("partial", partial["state"])
        self.assertEqual(3, partial["progress"]["completedUnitCount"])
        first_calls = list(handler.calls)

        service.store.resume(
            "ai-job-fixture", self.action("resume", "resume-finalize"), actor_id="human:test"
        )
        completed = service.run("ai-job-fixture")
        self.assertEqual("completed", completed["state"])
        self.assertEqual(first_calls, handler.calls)
        waited = service.wait("ai-job-fixture", timeout_seconds=0)
        self.assertFalse(waited["timedOut"])
        self.assertEqual("completed", waited["job"]["state"])

    def test_append_only_guards_and_replay_detect_tampering(self):
        handler = FixtureHandler()
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(self.request(), actor_id="human:test")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE ai_jobs SET actor_id='tamper' WHERE job_id='ai-job-fixture'"
            )
        self.db.connection.rollback()

        self.db.connection.execute("DROP TRIGGER ai_job_events_no_update")
        self.db.connection.execute(
            "UPDATE ai_job_events SET payload_json='{}' WHERE job_id='ai-job-fixture' AND sequence=1"
        )
        self.db.connection.commit()
        replay = AIJobStore(self.db).replay("ai-job-fixture")
        self.assertFalse(replay["valid"])
        self.assertIn("event digest drifted", replay["errors"])

    def test_handler_state_digest_is_checked_on_every_read(self):
        service = AIJobOrchestrator(self.db, {"semantic-distillation": FixtureHandler()})
        service.submit(self.request(), actor_id="human:test")
        self.db.connection.execute("DROP TRIGGER ai_jobs_no_update")
        self.db.connection.execute(
            "UPDATE ai_jobs SET handler_state_json='{}' WHERE job_id='ai-job-fixture'"
        )
        self.db.connection.commit()
        with self.assertRaises(AIJobError) as caught:
            AIJobStore(self.db).get("ai-job-fixture")
        self.assertEqual("ai_job_store_tampered", caught.exception.code)

    def test_record_digest_is_stable_when_event_history_is_expanded(self):
        service = AIJobOrchestrator(self.db, {"semantic-distillation": FixtureHandler()})
        service.submit(self.request(), actor_id="human:test")
        compact = service.store.get("ai-job-fixture")
        expanded = service.store.get("ai-job-fixture", include_events=True)
        self.assertNotIn("events", compact)
        self.assertTrue(expanded["events"])
        self.assertEqual(compact["recordDigest"], expanded["recordDigest"])

    def test_v1_kind_check_migrates_without_breaking_child_foreign_keys(self):
        migration_path = Path(self.temp.name) / "migration.sqlite3"
        with Database(migration_path) as db:
            project = StoryStudio(db).create_project("Migration fixture")
            db.connection.executescript(
                """
                CREATE TABLE ai_jobs (
                  job_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                  kind TEXT NOT NULL CHECK(kind IN ('semantic-distillation','card-answers','card-council','storyboard-generation','rewrite-generation')),
                  idempotency_key TEXT NOT NULL, request_json TEXT NOT NULL,
                  request_digest TEXT NOT NULL, plan_json TEXT NOT NULL, plan_digest TEXT NOT NULL,
                  handler_state_json TEXT NOT NULL, handler_state_digest TEXT NOT NULL,
                  actor_id TEXT NOT NULL, created_at TEXT NOT NULL,
                  UNIQUE(project_id,idempotency_key)
                );
                CREATE TABLE ai_job_attempts (
                  attempt_id TEXT PRIMARY KEY,
                  job_id TEXT NOT NULL REFERENCES ai_jobs(job_id),
                  attempt_number INTEGER NOT NULL, parent_attempt_id TEXT,
                  trigger TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                  actor_id TEXT NOT NULL, created_at TEXT NOT NULL,
                  UNIQUE(job_id,attempt_number), UNIQUE(job_id,idempotency_key), UNIQUE(parent_attempt_id)
                );
                """
            )
            db.connection.commit()
            AIJobStore(db)
            table_sql = db.one(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='ai_jobs'"
            )["sql"]
            self.assertIn("memory-import", table_sql)
            self.assertEqual(
                "ai_jobs",
                db.connection.execute("PRAGMA foreign_key_list(ai_job_attempts)").fetchone()[2],
            )
            self.assertEqual([], db.connection.execute("PRAGMA foreign_key_check").fetchall())
            self.assertIsNotNone(project["id"])


if __name__ == "__main__":
    unittest.main()
