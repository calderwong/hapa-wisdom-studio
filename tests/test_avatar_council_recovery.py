from __future__ import annotations

import sqlite3
import unittest

from hapa_wisdom_studio.avatar_council_recovery import (
    RETRY_REQUEST_SCHEMA_VERSION,
    AvatarCouncilRecoveryStore,
)
from hapa_wisdom_studio.avatar_councils import AvatarCouncilError, AvatarCouncilStore
from tests import test_avatar_councils as council_fixtures


class FailOnceCouncilStore(AvatarCouncilStore):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fail_next_create = True

    def create(self, job_ids, *, actor_id="human:operator"):
        if self.fail_next_create:
            self.fail_next_create = False
            raise RuntimeError("synthetic process interruption after recovery intent")
        return super().create(job_ids, actor_id=actor_id)


class AvatarCouncilRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = council_fixtures.AvatarCouncilTests(
            "test_failed_seat_and_partial_dissent_remain_visible_but_cannot_be_sealed"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.store = AvatarCouncilRecoveryStore(
            self.fixture.db,
            councils=self.fixture.store,
        )

    def failed_parent(self, *, terminal_state: str = "failed"):
        jobs = self.fixture.completed_jobs(2)
        binding = self.fixture.binding(3)
        self.fixture.clients["wisdom-profile-3"].state = "failed"
        failed = self.fixture.executor.start(
            self.fixture.request(3, "sentinel", binding),
            actor_id="human:test",
        )
        if terminal_state == "timed-out":
            self.fixture.executor._append_job_event(
                failed["jobId"],
                "avatar-execution.timed-out",
                {
                    "state": "timed-out",
                    "error": {
                        "code": "avatar_execution_timeout",
                        "message": "Synthetic bounded timeout.",
                        "retryable": True,
                    },
                },
                "synthetic:test",
                event_key="synthetic-timeout",
            )
        elif terminal_state == "cancelled":
            self.fixture.executor._append_job_event(
                failed["jobId"],
                "avatar-execution.cancelled",
                {
                    "state": "cancelled",
                    "error": {
                        "code": "avatar_execution_cancelled",
                        "message": "Synthetic confirmed cancellation receipt.",
                        "retryable": True,
                    },
                },
                "synthetic:test",
                event_key="synthetic-cancelled",
            )
        else:
            self.fixture.executor.refresh(failed["jobId"], actor_id="human:test")
        jobs.append(failed["jobId"])
        return self.fixture.store.create(jobs, actor_id="human:test"), binding

    def completed_attempt_job(self, index: int, role: str, binding, *, suffix: str) -> str:
        self.fixture.clients[f"wisdom-profile-{index}"].state = "completed"
        request = self.fixture.request(index, role, binding)
        request["invocationId"] = f"avatar-council-invocation-{index}-{suffix}"
        started = self.fixture.executor.start(request, actor_id="human:test")
        completed = self.fixture.executor.refresh(started["jobId"], actor_id="human:test")
        self.assertEqual("completed", completed["state"])
        return started["jobId"]

    def replacement_job(self, binding, *, suffix: str = "retry-1") -> str:
        return self.completed_attempt_job(3, "sentinel", binding, suffix=suffix)

    @staticmethod
    def retry_request(parent, seat_id: str, replacement_job_id: str, *, key="retry-command-1"):
        return {
            "schemaVersion": RETRY_REQUEST_SCHEMA_VERSION,
            "idempotencyKey": key,
            "expectedParentProjectionDigest": parent["projectionDigest"],
            "replacements": [{"seatId": seat_id, "jobId": replacement_job_id}],
        }

    def test_failed_seat_retry_creates_append_only_successor_and_preserves_partial_evidence(self):
        parent, binding = self.failed_parent()
        failed_seat_id = parent["seats"][2]["seatId"]
        replacement_job_id = self.replacement_job(binding)
        experience_before = {
            table: self.fixture.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
            for table in (
                "card_experiences",
                "card_experience_projections",
                "card_experience_checkpoints",
            )
        }
        def forbidden_remote_request(*_args, **_kwargs):
            raise AssertionError("Council recovery must not contact the synthetic Hermes adapter")

        for client in self.fixture.clients.values():
            client.request = forbidden_remote_request

        recovered = self.store.request_retry(
            parent["councilId"],
            self.retry_request(parent, failed_seat_id, replacement_job_id),
            actor_id="human:test",
        )

        self.assertEqual("successor-created", recovered["state"])
        self.assertFalse(recovered["retryEligible"])
        self.assertEqual(2, recovered["lineage"]["attemptCount"])
        self.assertEqual(1, len(recovered["attempts"]))
        self.assertEqual("successor-created", recovered["attempts"][0]["state"])
        self.assertEqual(parent["seats"][2]["jobId"], recovered["attempts"][0]["replacements"][0]["priorJobId"])
        successor = self.fixture.store.get(recovered["successorCouncilId"])
        self.assertEqual(parent["seats"][0]["jobId"], successor["seats"][0]["jobId"])
        self.assertEqual(parent["seats"][1]["jobId"], successor["seats"][1]["jobId"])
        self.assertEqual(replacement_job_id, successor["seats"][2]["jobId"])
        self.assertTrue(successor["completion"]["allVerifiedExecuted"])
        self.assertEqual("failed", self.fixture.store.get(parent["councilId"])["state"])
        self.assertIsNotNone(self.fixture.store.get(parent["councilId"])["seats"][2]["failure"])
        self.assertEqual(
            experience_before,
            {
                table: self.fixture.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
                for table in experience_before
            },
        )
        self.assertFalse(recovered["experienceMutationPerformed"])
        self.assertFalse(recovered["externalMutationPerformed"])
        authority = self.fixture.executor.tool_authority.get(
            recovered["attempts"][0]["toolAuthorityRecordId"]
        )
        self.assertEqual("allow", authority["decision"])
        self.assertEqual("propose", authority["action"])
        self.assertEqual("avatar-execution", authority["scope"])
        self.assertEqual("revise", authority["exactTarget"]["operation"])
        self.assertFalse(authority["externalMutationPerformed"])
        self.assertTrue(self.store.replay(parent["councilId"])["valid"])

    def test_exact_retry_is_idempotent_and_cannot_fork_or_reuse_an_attempt(self):
        parent, binding = self.failed_parent()
        seat_id = parent["seats"][2]["seatId"]
        replacement_job_id = self.replacement_job(binding)
        request = self.retry_request(parent, seat_id, replacement_job_id)
        with self.assertRaisesRegex(AvatarCouncilError, "prior Council attempt"):
            self.store.request_retry(
                parent["councilId"],
                self.retry_request(
                    parent,
                    seat_id,
                    parent["seats"][2]["jobId"],
                    key="prior-attempt-reuse",
                ),
                actor_id="human:test",
            )
        first = self.store.request_retry(parent["councilId"], request, actor_id="human:test")
        second = self.store.request_retry(parent["councilId"], request, actor_id="human:test")
        self.assertEqual(first, second)
        self.assertEqual(
            1,
            self.fixture.db.one("SELECT COUNT(*) AS count FROM avatar_council_recovery_commands")["count"],
        )
        self.assertEqual(
            1,
            self.fixture.db.one("SELECT COUNT(*) AS count FROM avatar_council_recovery_materializations")["count"],
        )
        conflicting = dict(request)
        conflicting["idempotencyKey"] = "different-command"
        with self.assertRaisesRegex(AvatarCouncilError, "different append-only successor"):
            self.store.request_retry(parent["councilId"], conflicting, actor_id="human:test")

    def test_retry_requires_terminal_exact_failed_seat_contract_and_current_projection(self):
        parent, binding = self.failed_parent()
        seat_id = parent["seats"][2]["seatId"]
        wrong_request = self.fixture.request(3, "sentinel", binding)
        wrong_request["invocationId"] = "avatar-council-invocation-3-wrong-card"
        wrong_request["card"]["cardId"] = "NAR-099"
        wrong_request["card"]["cardRevisionId"] = "card-revision-wrong"
        self.fixture.clients["wisdom-profile-3"].state = "completed"
        wrong_job = self.fixture.executor.start(
            wrong_request,
            actor_id="human:test",
        )
        wrong_job = self.fixture.executor.refresh(wrong_job["jobId"], actor_id="human:test")
        with self.assertRaisesRegex(AvatarCouncilError, "changed the seat"):
            self.store.request_retry(
                parent["councilId"],
                self.retry_request(parent, seat_id, wrong_job["jobId"]),
                actor_id="human:test",
            )
        replacement = self.replacement_job(binding)
        stale = self.retry_request(parent, seat_id, replacement)
        stale["expectedParentProjectionDigest"] = "0" * 64
        with self.assertRaisesRegex(AvatarCouncilError, "projection changed"):
            self.store.request_retry(parent["councilId"], stale, actor_id="human:test")

        binding_one = self.fixture.binding(1)
        active_request = self.fixture.request(1, "primary", binding_one)
        active_request["invocationId"] = "avatar-council-invocation-1-active"
        active_job = self.fixture.executor.start(
            active_request,
            actor_id="human:test",
        )
        active_parent = self.fixture.store.create([active_job["jobId"]], actor_id="human:test")
        active_recovery = self.store.get(active_parent["councilId"])
        self.assertEqual("awaiting-terminal-seats", active_recovery["state"])
        separate_cancel = next(
            item
            for item in active_recovery["choices"]
            if item["choice"] == "request-executor-cancellation-separately"
        )
        self.assertTrue(separate_cancel["available"])
        self.assertFalse(separate_cancel["performsWrite"])
        self.assertFalse(separate_cancel["externalMutationPerformed"])
        with self.assertRaisesRegex(AvatarCouncilError, "terminal state"):
            self.store.request_retry(
                active_parent["councilId"],
                self.retry_request(
                    active_parent,
                    active_parent["seats"][0]["seatId"],
                    replacement,
                    key="active-retry",
                ),
                actor_id="human:test",
            )

    def test_replacement_job_cannot_be_recycled_from_an_unrelated_council(self):
        parent, binding_three = self.failed_parent()
        replacement = self.replacement_job(binding_three, suffix="already-counciled")
        binding_one = self.fixture.executor.get_binding("agent-wisdom-editor-1", "card-advocate")
        binding_two = self.fixture.executor.get_binding("agent-wisdom-editor-2", "card-advocate")
        alternate_primary = self.completed_attempt_job(
            1,
            "primary",
            binding_one,
            suffix="unrelated-primary",
        )
        alternate_companion = self.completed_attempt_job(
            2,
            "companion",
            binding_two,
            suffix="unrelated-companion",
        )
        unrelated = self.fixture.store.create(
            [alternate_primary, alternate_companion, replacement],
            actor_id="human:test",
        )
        self.assertNotEqual(parent["councilId"], unrelated["councilId"])
        with self.assertRaisesRegex(AvatarCouncilError, "different Council attempt"):
            self.store.request_retry(
                parent["councilId"],
                self.retry_request(
                    parent,
                    parent["seats"][2]["seatId"],
                    replacement,
                    key="unrelated-reuse",
                ),
                actor_id="human:test",
            )

    def test_timeout_is_visible_and_recoverable_without_claiming_remote_cancellation(self):
        parent, binding = self.failed_parent(terminal_state="timed-out")
        recovery = self.store.get(parent["councilId"])
        self.assertEqual("retry-eligible", recovery["state"])
        self.assertEqual("timed-out", recovery["preservedEvidence"][0]["seats"][2]["status"])
        cancel_choice = next(
            item for item in recovery["choices"] if item["choice"] == "request-executor-cancellation-separately"
        )
        self.assertFalse(cancel_choice["available"])
        self.assertFalse(cancel_choice["externalMutationPerformed"])
        replacement = self.replacement_job(binding, suffix="after-timeout")
        result = self.store.request_retry(
            parent["councilId"],
            self.retry_request(parent, parent["seats"][2]["seatId"], replacement, key="timeout-retry"),
            actor_id="human:test",
        )
        self.assertEqual("successor-created", result["state"])

    def test_confirmed_cancelled_seat_remains_visible_and_can_receive_a_separate_attempt(self):
        parent, binding = self.failed_parent(terminal_state="cancelled")
        recovery = self.store.get(parent["councilId"])
        self.assertEqual("retry-eligible", recovery["state"])
        self.assertEqual("cancelled", recovery["preservedEvidence"][0]["seats"][2]["status"])
        self.assertEqual(
            "avatar_execution_cancelled",
            recovery["preservedEvidence"][0]["seats"][2]["failureCode"],
        )
        replacement = self.replacement_job(binding, suffix="after-cancel")
        result = self.store.request_retry(
            parent["councilId"],
            self.retry_request(
                parent,
                parent["seats"][2]["seatId"],
                replacement,
                key="cancelled-retry",
            ),
            actor_id="human:test",
        )
        self.assertEqual("successor-created", result["state"])
        self.assertEqual("cancelled", result["preservedEvidence"][0]["seats"][2]["status"])
        self.assertFalse(result["externalMutationPerformed"])

    def test_restart_recovery_materializes_persisted_intent_once(self):
        parent, binding = self.failed_parent()
        replacement = self.replacement_job(binding, suffix="restart")
        failing_councils = FailOnceCouncilStore(
            self.fixture.db,
            executor=self.fixture.executor,
        )
        interrupted = AvatarCouncilRecoveryStore(
            self.fixture.db,
            councils=failing_councils,
        )
        with self.assertRaisesRegex(RuntimeError, "synthetic process interruption"):
            interrupted.request_retry(
                parent["councilId"],
                self.retry_request(
                    parent,
                    parent["seats"][2]["seatId"],
                    replacement,
                    key="restart-recovery",
                ),
                actor_id="human:test",
            )
        pending = interrupted.get(parent["councilId"])
        self.assertEqual("materialization-pending", pending["state"])
        self.assertIsNone(pending["successorCouncilId"])

        restarted = AvatarCouncilRecoveryStore(
            self.fixture.db,
            councils=AvatarCouncilStore(self.fixture.db, executor=self.fixture.executor),
        )
        report = restarted.recover(parent["councilId"])
        self.assertEqual(1, report["inspectedCommandCount"])
        self.assertEqual(1, len(report["recoveredCommandIds"]))
        self.assertEqual([], report["failedCommands"])
        self.assertFalse(report["externalMutationPerformed"])
        self.assertFalse(report["experienceMutationPerformed"])
        repeated = restarted.recover(parent["councilId"])
        self.assertEqual([], repeated["recoveredCommandIds"])
        self.assertEqual(1, len(repeated["unchangedCommandIds"]))
        self.assertTrue(restarted.replay(parent["councilId"])["valid"])

    def test_recovery_tables_are_append_only(self):
        parent, binding = self.failed_parent()
        replacement = self.replacement_job(binding, suffix="append-only")
        result = self.store.request_retry(
            parent["councilId"],
            self.retry_request(parent, parent["seats"][2]["seatId"], replacement),
            actor_id="human:test",
        )
        command_id = result["attempts"][0]["recoveryCommandId"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.fixture.db.connection.execute(
                "UPDATE avatar_council_recovery_commands SET requested_by='tamper' WHERE id=?",
                (command_id,),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.fixture.db.connection.execute(
                "DELETE FROM avatar_council_recovery_materializations WHERE recovery_command_id=?",
                (command_id,),
            )


if __name__ == "__main__":
    unittest.main()
