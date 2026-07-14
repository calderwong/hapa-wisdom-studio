from __future__ import annotations

import copy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.revision_pass_service import RevisionPassService
from hapa_wisdom_studio.revision_pass_store import RevisionPassStoreError
from hapa_wisdom_studio.revision_passes import EXCEPTION_SCHEMA_VERSION
from hapa_wisdom_studio.story import StoryStudio


SOURCE = """# The Harbor

Mara reaches the sealed gate before dawn. The captain recognizes her obsolete token.

Mara runs toward the old wall, making Ivo visible to the watch.
"""


class RevisionPassServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.studio = StoryStudio(self.db)
        project = self.studio.create_project("Revision pass workbench")
        self.project_id = project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, SOURCE, "harbor.md")
        self.service = RevisionPassService(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_start_and_inspect_expose_current_pass_targets_without_mutating_manuscript(self):
        before = self.studio.get_project(self.project_id)["current_manuscript_version_id"]
        initial = self.service.inspect(self.project_id)
        self.assertFalse(initial["configured"])
        self.assertEqual("macro-architecture", initial["passOrder"][0]["passId"])
        self.assertTrue(any(item["targetType"] == "Manuscript" for item in initial["eligibleTargets"]))

        started = self.service.start(self.project_id)
        self.assertTrue(started["configured"])
        self.assertEqual("macro-architecture", started["projection"]["currentPassId"])
        self.assertFalse(started["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual(before, self.studio.get_project(self.project_id)["current_manuscript_version_id"])

    def test_current_work_is_eligible_finer_work_is_deferred_and_stale_targets_fail(self):
        current = self.service.start(self.project_id)["projection"]
        book = next(item for item in self.service.targets(self.project_id, "macro-architecture") if item["targetType"] == "Book")
        sentence = next(item for item in self.service.targets(self.project_id, "line-proof") if item["targetType"] == "Sentence")
        payload = {
            "evaluationId": "service-current-and-finer",
            "transactionId": "transaction-current-and-finer",
            "expectedTransitionId": current["currentTransition"]["transitionId"],
            "expectedDecisionDigest": None,
            "boundedAction": "Evaluate two bounded proposals without applying either one.",
            "allowedOperations": ["propose", "modular-patch"],
            "protectedInvariants": ["Mara protects Ivo", "The accepted prose stays immutable"],
            "rollbackReference": self.ingest["manuscriptVersionId"],
            "owner": "human:test",
            "suggestions": [
                {
                    "actionId": "book-architecture",
                    "target": {key: book[key] for key in ("targetType", "targetId", "targetDigest")},
                    "operation": "propose",
                    "summary": "Clarify the story-wide cost of protective concealment.",
                    "exception": None,
                },
                {
                    "actionId": "line-shape",
                    "target": {key: sentence[key] for key in ("targetType", "targetId", "targetDigest")},
                    "operation": "modular-patch",
                    "summary": "Tighten one sentence after structural work is settled.",
                    "exception": None,
                },
            ],
        }
        result = self.service.evaluate(self.project_id, payload)
        self.assertEqual(["eligible-proposal", "deferred"], [item["status"] for item in result["decisions"]])
        self.assertEqual("line-proof", result["decisions"][1]["scheduledPassId"])
        self.assertEqual(2, self.service.inspect(self.project_id)["projection"]["decisionCount"])

        stale = copy.deepcopy(payload)
        stale["evaluationId"] = "stale-target"
        stale["transactionId"] = "transaction-stale-target"
        stale["expectedDecisionDigest"] = result["terminalDecisionDigest"]
        stale["suggestions"] = [copy.deepcopy(stale["suggestions"][0])]
        stale["suggestions"][0]["target"]["targetDigest"] = "0" * 64
        with self.assertRaisesRegex(RevisionPassStoreError, "not bound"):
            self.service.evaluate(self.project_id, stale)

    def test_adjacent_pass_moves_only_and_human_experiment_is_explicit(self):
        current = self.service.start(self.project_id)["projection"]
        with self.assertRaisesRegex(RevisionPassStoreError, "one macro-to-micro step"):
            self.service.move(
                self.project_id,
                "scene-design",
                expected_transition_id=current["currentTransition"]["transitionId"],
                reason="Skipping sequence work would hide unresolved structure.",
            )

        scene = next(item for item in self.service.targets(self.project_id, "scene-design") if item["targetType"] == "Scene")
        now = datetime.now(timezone.utc)
        exception = {
            "schemaVersion": EXCEPTION_SCHEMA_VERSION,
            "exceptionId": "bounded-scene-experiment",
            "experimentId": "experiment-scene-pressure",
            "hypothesis": "One scene proposal will reveal whether the macro premise is testable.",
            "boundedTarget": {key: scene[key] for key in ("targetType", "targetId", "targetDigest")},
            "operation": "scene-proposal",
            "expiresAt": (now + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            "stopRule": "Stop after one proposal or any protected-invariant regression.",
            "authorizedBy": {"actorId": "calder-wong", "actorType": "human"},
            "authorizedAt": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        }
        result = self.service.evaluate(self.project_id, {
            "evaluationId": "explicit-scene-experiment",
            "transactionId": "transaction-scene-experiment",
            "expectedTransitionId": current["currentTransition"]["transitionId"],
            "expectedDecisionDigest": None,
            "boundedAction": "Evaluate one human-authorized cross-pass experiment.",
            "allowedOperations": ["scene-proposal"],
            "protectedInvariants": ["No prose or accepted-head mutation"],
            "rollbackReference": self.ingest["manuscriptVersionId"],
            "owner": "human:calder-wong",
            "suggestions": [{
                "actionId": "scene-pressure-test",
                "target": {key: scene[key] for key in ("targetType", "targetId", "targetDigest")},
                "operation": "scene-proposal",
                "summary": "Test the gate scene pressure in one proposal-only experiment.",
                "exception": exception,
            }],
        })
        self.assertEqual("exception-proposal", result["decisions"][0]["status"])
        self.assertEqual("bounded-scene-experiment", result["decisions"][0]["exceptionId"])

        moved = self.service.move(
            self.project_id,
            "story-sequence",
            expected_transition_id=current["currentTransition"]["transitionId"],
            reason="Macro proposals are recorded; inspect sequence next.",
        )
        self.assertEqual("story-sequence", moved["projection"]["currentPassId"])


if __name__ == "__main__":
    unittest.main()
