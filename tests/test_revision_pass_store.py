from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.revision_pass_store import (
    TRANSITION_SCHEMA_VERSION,
    RevisionPassStore,
    RevisionPassStoreError,
    StaleRevisionPassStateError,
)
from hapa_wisdom_studio.revision_passes import (
    EXCEPTION_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
    build_revision_pass_policy,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent


class RevisionPassStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "studio.sqlite3"
        self.db = Database(self.path)
        self.studio = StoryStudio(self.db)
        project = self.studio.create_project("Revision pass store fixture")
        self.project_id = project["id"]
        self.ingest = self.studio.ingest_text(
            self.project_id,
            "# The Harbor\n\nMara waits beside the sealed harbor gate. The bell does not ring.\n",
            "fixture.md",
        )
        self.policy = self.make_policy("policy-1", self.ingest)
        self.assertIsNone(self.db.one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='revision_pass_tracks'"
        ))
        self.store = RevisionPassStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def make_policy(self, policy_id: str, ingest: dict) -> dict:
        return build_revision_pass_policy(
            policy_id=policy_id,
            project_id=self.project_id,
            base_version_id=ingest["manuscriptVersionId"],
            base_version_digest=ingest["contentDigest"],
        )

    @staticmethod
    def target(target_type: str, target_id: str, character: str = "b") -> dict[str, str]:
        return {
            "targetType": target_type,
            "targetId": target_id,
            "targetDigest": character * 64,
        }

    def suggestion(
        self,
        action_id: str,
        target_type: str,
        operation: str,
        *,
        character: str = "b",
        exception: dict | None = None,
    ) -> dict:
        return {
            "actionId": action_id,
            "target": self.target(target_type, f"target-{action_id}", character),
            "operation": operation,
            "summary": f"Bounded {operation} proposal for {target_type}.",
            "exception": exception,
        }

    def exception_for(self, suggestion: dict) -> dict:
        return {
            "schemaVersion": EXCEPTION_SCHEMA_VERSION,
            "exceptionId": f"exception-{suggestion['actionId']}",
            "experimentId": f"experiment-{suggestion['actionId']}",
            "hypothesis": "One bounded proposal will expose the cross-pass dependency.",
            "boundedTarget": copy.deepcopy(suggestion["target"]),
            "operation": suggestion["operation"],
            "expiresAt": "2026-07-14T12:00:00Z",
            "stopRule": "Stop after one proposal or on any continuity regression.",
            "authorizedBy": {"actorId": "calder-wong", "actorType": "human"},
            "authorizedAt": "2026-07-13T11:55:00Z",
        }

    def request(
        self,
        evaluation_id: str,
        suggestions: list[dict],
        *,
        policy: dict | None = None,
        current_pass: str = "macro-architecture",
        previous_digest: str | None = None,
        operations: list[str] | None = None,
        ingest: dict | None = None,
    ) -> dict:
        policy = policy or self.policy
        ingest = ingest or self.ingest
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "evaluationId": evaluation_id,
            "transactionId": f"transaction-{evaluation_id}",
            "projectId": self.project_id,
            "baseVersionId": ingest["manuscriptVersionId"],
            "baseVersionDigest": ingest["contentDigest"],
            "policyDigest": policy["policyDigest"],
            "currentPassId": current_pass,
            "boundedAction": "Evaluate bounded proposals without accepting or applying prose.",
            "allowedOperations": operations or ["propose"],
            "protectedInvariants": ["Mara's clipped voice", "The harbor chronology"],
            "rollbackReference": ingest["manuscriptVersionId"],
            "owner": "human:calder",
            "status": "proposed",
            "evaluatedAt": "2026-07-13T12:00:00Z",
            "previousDecisionDigest": previous_digest,
            "suggestions": suggestions,
        }

    def create_track(self) -> dict:
        return self.store.create_track(self.policy, branch_name="main")

    def test_lazy_schema_track_projection_events_and_append_only_guards(self):
        tables = {
            row["name"]
            for row in self.db.all(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'revision_pass_%'"
            )
        }
        self.assertEqual(
            {
                "revision_pass_tracks", "revision_pass_policy_snapshots",
                "revision_pass_transitions", "revision_pass_evaluations",
                "revision_pass_decisions",
            },
            tables,
        )
        projection = self.create_track()
        self.assertEqual("macro-architecture", projection["currentPassId"])
        self.assertEqual(1, projection["currentPassOrdinal"])
        self.assertIsNone(projection["decisionTailDigest"])
        self.assertEqual(self.policy, projection["policy"])
        transition = projection["currentTransition"]
        self.assertEqual(TRANSITION_SCHEMA_VERSION, transition["schemaVersion"])
        self.assertIsNone(transition["parentTransitionId"])
        self.assertFalse(transition["authority"]["acceptedHeadMutationPerformed"])

        events = self.db.all(
            "SELECT event_type,payload_json FROM events WHERE correlation_id=? ORDER BY sequence",
            (projection["trackId"],),
        )
        self.assertEqual(
            [
                "revision-pass.track-created",
                "revision-pass.policy-snapshot-appended",
                "revision-pass.transition-appended",
            ],
            [item["event_type"] for item in events],
        )
        for event in events:
            self.assertFalse(json.loads(event["payload_json"])["manuscriptMutationPerformed"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE revision_pass_transitions SET to_pass_id='line-proof' WHERE id=?",
                (transition["transitionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM revision_pass_policy_snapshots WHERE id=?",
                (projection["policySnapshotId"],),
            )
        self.db.connection.rollback()

    def test_atomic_evaluation_persists_every_disposition_and_never_mutates_manuscript(self):
        current = self.create_track()
        head_before = self.studio.get_project(self.project_id)["current_manuscript_version_id"]
        version_before = self.db.one(
            "SELECT content,content_digest,accepted FROM manuscript_versions WHERE id=?",
            (head_before,),
        )
        version_count = self.db.one(
            "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
            (self.project_id,),
        )["count"]

        exception = self.suggestion("scene-exception", "Scene", "scene-proposal", character="d")
        exception["exception"] = self.exception_for(exception)
        request = self.request(
            "evaluation-all-statuses",
            [
                self.suggestion("architecture", "Book", "propose"),
                self.suggestion("line", "Sentence", "modular-patch", character="c"),
                exception,
                self.suggestion("overwrite", "Sentence", "overwrite", character="e"),
            ],
            operations=["propose", "modular-patch", "scene-proposal", "overwrite"],
        )
        stored = self.store.evaluate_and_append(
            self.project_id,
            "main",
            request,
            expected_transition_id=current["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        self.assertEqual(
            ["eligible-proposal", "deferred", "exception-proposal", "blocked"],
            [item["status"] for item in stored["decisions"]],
        )
        self.assertEqual("line-proof", stored["decisions"][1]["scheduledPassId"])
        self.assertEqual("exception-scene-exception", stored["decisions"][2]["exceptionId"])
        self.assertEqual(request["suggestions"][1], stored["decisions"][1]["preservedSuggestion"])
        self.assertFalse(stored["authority"]["canonMutationPerformed"])
        self.assertFalse(stored["authority"]["acceptedHeadMutationPerformed"])

        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS count FROM revision_pass_evaluations")["count"])
        self.assertEqual(4, self.db.one("SELECT COUNT(*) AS count FROM revision_pass_decisions")["count"])
        statuses = self.db.all(
            "SELECT status,scheduled_pass_id,exception_id FROM revision_pass_decisions ORDER BY evaluation_ordinal"
        )
        self.assertEqual("deferred", statuses[1]["status"])
        self.assertEqual("exception-proposal", statuses[2]["status"])
        self.assertEqual(head_before, self.studio.get_project(self.project_id)["current_manuscript_version_id"])
        self.assertEqual(version_before, self.db.one(
            "SELECT content,content_digest,accepted FROM manuscript_versions WHERE id=?", (head_before,)
        ))
        self.assertEqual(version_count, self.db.one(
            "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?", (self.project_id,)
        )["count"])

        decision_events = self.db.all(
            "SELECT payload_json FROM events WHERE event_type='revision-pass.decision-appended' ORDER BY sequence"
        )
        self.assertEqual(4, len(decision_events))
        self.assertEqual(
            ["eligible-proposal", "deferred", "exception-proposal", "blocked"],
            [json.loads(item["payload_json"])["status"] for item in decision_events],
        )

    def test_stale_transition_parent_and_stale_decision_tail_reject_without_partial_writes(self):
        current = self.create_track()
        second_db = Database(self.path)
        second_store = RevisionPassStore(second_db)
        try:
            stale_projection = second_store.current(self.project_id, "main")
            moved = self.store.transition(
                self.project_id,
                "main",
                "story-sequence",
                reason="Macro proposals are recorded; move to sequence review.",
                expected_transition_id=current["currentTransition"]["transitionId"],
            )
            self.assertEqual("story-sequence", moved["currentPassId"])
            with self.assertRaises(StaleRevisionPassStateError):
                second_store.transition(
                    self.project_id,
                    "main",
                    "scene-design",
                    reason="A concurrent operator selected another pass.",
                    expected_transition_id=stale_projection["currentTransition"]["transitionId"],
                )
        finally:
            second_db.close()
        self.assertEqual(2, self.db.one("SELECT COUNT(*) AS count FROM revision_pass_transitions")["count"])

        request = self.request(
            "evaluation-sequence",
            [self.suggestion("chapter", "Chapter", "propose")],
            current_pass="story-sequence",
        )
        first = self.store.evaluate_and_append(
            self.project_id,
            "main",
            request,
            expected_transition_id=moved["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        before = {
            "evaluations": self.db.one("SELECT COUNT(*) AS count FROM revision_pass_evaluations")["count"],
            "decisions": self.db.one("SELECT COUNT(*) AS count FROM revision_pass_decisions")["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
        }
        stale_request = self.request(
            "evaluation-stale",
            [self.suggestion("part", "Part", "propose", character="c")],
            current_pass="story-sequence",
            previous_digest=None,
        )
        with self.assertRaises(StaleRevisionPassStateError):
            self.store.evaluate_and_append(
                self.project_id,
                "main",
                stale_request,
                expected_transition_id=moved["currentTransition"]["transitionId"],
                expected_decision_digest=None,
            )
        after = {
            "evaluations": self.db.one("SELECT COUNT(*) AS count FROM revision_pass_evaluations")["count"],
            "decisions": self.db.one("SELECT COUNT(*) AS count FROM revision_pass_decisions")["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
        }
        self.assertEqual(before, after)
        self.assertEqual(first["terminalDecisionDigest"], self.store.current(self.project_id, "main")["decisionTailDigest"])

    def test_idempotency_exact_replay_recovery_and_tamper_detection(self):
        current = self.create_track()
        request = self.request(
            "evaluation-replay",
            [self.suggestion("book", "Book", "propose")],
        )
        first = self.store.evaluate_and_append(
            self.project_id,
            "main",
            request,
            expected_transition_id=current["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        second = self.store.evaluate_and_append(
            self.project_id,
            "main",
            copy.deepcopy(request),
            expected_transition_id=current["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(second["idempotentReplay"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS count FROM revision_pass_evaluations")["count"])

        conflict = copy.deepcopy(request)
        conflict["suggestions"][0]["summary"] = "A conflicting request under the same evaluation identity."
        with self.assertRaisesRegex(RevisionPassStoreError, "different request"):
            self.store.evaluate_and_append(
                self.project_id,
                "main",
                conflict,
                expected_transition_id=current["currentTransition"]["transitionId"],
                expected_decision_digest=first["terminalDecisionDigest"],
            )

        replay = self.store.replay(self.project_id, "main", "evaluation-replay")
        self.assertTrue(replay["ok"])
        self.assertFalse(replay["writePerformed"])
        self.assertEqual(first["resultDigest"], replay["resultDigest"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["replayedEvaluationCount"])
        self.assertFalse(recovery["writePerformed"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE revision_pass_evaluations SET result_json='{}' WHERE evaluation_id='evaluation-replay'"
            )
        self.db.connection.rollback()
        self.db.connection.execute("DROP TRIGGER revision_pass_evaluations_no_update")
        self.db.connection.execute(
            "UPDATE revision_pass_evaluations SET result_json='{}' WHERE evaluation_id='evaluation-replay'"
        )
        self.db.connection.commit()
        with self.assertRaisesRegex(RevisionPassStoreError, "failed validation|digest|JSON"):
            self.store.recover(self.project_id)

    def test_rebase_appends_policy_transition_and_starts_a_new_decision_chain(self):
        current = self.create_track()
        original = self.store.evaluate_and_append(
            self.project_id,
            "main",
            self.request("evaluation-old-base", [self.suggestion("book", "Book", "propose")]),
            expected_transition_id=current["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        new_ingest = self.studio.ingest_text(
            self.project_id,
            "# The Harbor\n\nMara opens the sealed harbor gate, but the bell remains silent.\n",
            "revision.md",
            branch_name="main",
            change_summary="Accepted author revision",
        )
        new_policy = self.make_policy("policy-2", new_ingest)
        rebased = self.store.transition(
            self.project_id,
            "main",
            "macro-architecture",
            reason="Rebind the macro pass to the newly accepted manuscript head.",
            expected_transition_id=current["currentTransition"]["transitionId"],
            policy=new_policy,
        )
        self.assertEqual("macro-architecture", rebased["currentPassId"])
        self.assertNotEqual(current["policySnapshotId"], rebased["policySnapshotId"])
        self.assertIsNone(rebased["decisionTailDigest"])
        self.assertEqual(0, rebased["decisionCount"])

        new_result = self.store.evaluate_and_append(
            self.project_id,
            "main",
            self.request(
                "evaluation-new-base",
                [self.suggestion("new-book", "Book", "propose", character="f")],
                policy=new_policy,
                ingest=new_ingest,
            ),
            expected_transition_id=rebased["currentTransition"]["transitionId"],
            expected_decision_digest=None,
        )
        self.assertIsNone(new_result["previousDecisionDigest"])
        self.assertNotEqual(original["terminalDecisionDigest"], new_result["terminalDecisionDigest"])
        self.assertTrue(self.store.replay(self.project_id, "main", "evaluation-old-base")["ok"])
        recovery = self.store.recover(self.project_id)
        self.assertEqual(2, recovery["policySnapshotCount"])
        self.assertEqual(2, recovery["replayedEvaluationCount"])

    def test_history_is_project_filtered_and_transition_schema_is_closed(self):
        first = self.create_track()
        other = self.studio.create_project("Other project")
        other_ingest = self.studio.ingest_text(other["id"], "# Other\n\nNo shared history.\n", "other.md")
        other_policy = build_revision_pass_policy(
            policy_id="other-policy",
            project_id=other["id"],
            base_version_id=other_ingest["manuscriptVersionId"],
            base_version_digest=other_ingest["contentDigest"],
        )
        self.store.create_track(other_policy, branch_name="main")

        history = self.store.history(self.project_id, include_evaluations=True, include_decisions=True)
        self.assertEqual(self.project_id, history["projectId"])
        self.assertEqual(1, history["counts"]["tracks"])
        self.assertEqual(first["trackId"], history["tracks"][0]["trackId"])
        self.assertTrue(all(item["projectId"] == self.project_id for item in history["tracks"]))

        schema = json.loads((ROOT / "schemas" / "revision-pass-transition.schema.json").read_text())
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(TRANSITION_SCHEMA_VERSION, schema["properties"]["schemaVersion"]["const"])
        self.assertFalse(schema["$defs"]["authority"]["properties"]["acceptedHeadMutationPerformed"]["const"])


if __name__ == "__main__":
    unittest.main()
