from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.dissent_synthesis import (
    CATEGORIES,
    CREATIVE_DIRECTOR_ROUTE,
    DissentSynthesisError,
    DissentSynthesisStore,
    synthesize_council_dissent,
    validate_dissent_synthesis,
)
from hapa_wisdom_studio.parallel_advocates import ParallelCardAdvocateCouncil
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.story import StoryStudio


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class DissentSynthesisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "dissent.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "test")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Dissent Harbor")
        self.story.ingest_text(
            self.project["id"],
            "# Chapter One\nMara promised to return. The gate opened without cause. Ivo kept watch.\n",
            actor_id="human:author",
        )
        self.packet = WisdomEngine(self.db).build_context_packet(
            {
                "projectId": self.project["id"],
                "mode": "evaluate",
                "intentStatement": "Clarify the turn without flattening the spare voice.",
                "protectedInvariants": ["spare voice", "causal ambiguity"],
            }
        )
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        self.registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.council = ParallelCardAdvocateCouncil(self.db, self.registry, allow_test_provider=True)
        self.store = DissentSynthesisStore(self.db)
        self.selections = [
            {"cardId": "NAR-009", "role": "primary"},
            {"cardId": "REV-023", "role": "companion"},
            {"cardId": "NAR-007", "role": "sentinel"},
        ]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def execute(self, run_id: str = "run-dissent", **options: object) -> dict:
        args = {
            "context_packet": self.packet,
            "selections": self.selections,
            "analysis_run_id": run_id,
            "project_id": self.project["id"],
            "requester_actor_id": "human:director",
            "timeout_seconds": 2.0,
        }
        args.update(options)
        return self.council.execute(**args)

    def test_classifies_scope_goal_evidence_and_mechanism_without_averaging(self) -> None:
        synthesis = synthesize_council_dissent(self.execute())
        self.assertGreater(synthesis["summary"]["disagreementCount"], 0)
        self.assertFalse(synthesis["summary"]["averagedVerdictProduced"])
        self.assertFalse(synthesis["summary"]["preferredActionSelected"])
        self.assertFalse(synthesis["authority"]["acceptedHeadMutationPerformed"])
        categories = {item["category"] for item in synthesis["disagreements"]}
        self.assertTrue({"goal", "mechanism"}.issubset(categories))
        self.assertTrue(categories.issubset(set(CATEGORIES)))
        for item in synthesis["disagreements"]:
            self.assertTrue(item["averagingForbidden"])
            self.assertTrue(item["experiment"]["proposalOnly"])
            self.assertLessEqual(item["experiment"]["estimatedCostRank"], 3)
            self.assertNotEqual(item["seatA"]["cardId"], item["seatB"]["cardId"])
        self.assertEqual(synthesis, validate_dissent_synthesis(synthesis))

    def test_explicit_guardrail_risk_routes_true_tradeoff_to_human_director(self) -> None:
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def add_risk(request, model_id):
            result, runtime = original(request, model_id)
            if request["card"]["cardId"] == "NAR-009":
                result["guardrailChecks"][0]["status"] = "risk"
                result["guardrailChecks"][0]["rationale"] = "The proposed clarity may flatten protected ambiguity."
            return result, runtime

        with patch.object(adapter, "generate_result", side_effect=add_risk):
            synthesis = synthesize_council_dissent(self.execute("run-tradeoff"))
        tradeoffs = [item for item in synthesis["disagreements"] if item["category"] == "true-tradeoff"]
        self.assertGreater(len(tradeoffs), 0)
        self.assertEqual(len(tradeoffs), len(synthesis["creativeDirectorQueue"]))
        self.assertEqual(
            {item["disagreementId"] for item in tradeoffs},
            {item["disagreementId"] for item in synthesis["creativeDirectorQueue"]},
        )
        self.assertTrue(all(item["resolutionRoute"] == CREATIVE_DIRECTOR_ROUTE for item in tradeoffs))
        self.assertTrue(all(item["experiment"]["kind"] == "creative-director-decision" for item in tradeoffs))

    def test_non_tradeoff_disagreement_routes_to_bounded_experiment(self) -> None:
        council = self.execute()
        synthesis = synthesize_council_dissent(council)
        self.assertEqual(synthesis, synthesize_council_dissent(council))
        for item in synthesis["disagreements"]:
            if item["category"] != "true-tradeoff":
                self.assertEqual(item["resolutionRoute"], "bounded-discriminating-experiment")
        self.assertEqual(
            synthesis["summary"]["countsByCategory"]["true-tradeoff"],
            len(synthesis["creativeDirectorQueue"]),
        )

    def test_failed_council_cannot_publish_dissent(self) -> None:
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def fail_one(request, model_id):
            result, runtime = original(request, model_id)
            if request["card"]["cardId"] == "REV-023":
                result.pop("successTest")
            return result, runtime

        with patch.object(adapter, "generate_result", side_effect=fail_one):
            report = self.execute("run-failed")
        self.assertEqual(report["state"], "failed")
        with self.assertRaisesRegex(DissentSynthesisError, "cannot produce"):
            synthesize_council_dissent(report)

    def test_store_is_append_only_idempotent_and_replayable(self) -> None:
        council = self.execute()
        before_head = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],)
        )["current_manuscript_version_id"]
        first = self.store.append(council)
        second = self.store.append(council)
        self.assertEqual(first, second)
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM council_dissent_syntheses")["n"], 1)
        self.assertEqual(len(self.store.list(self.project["id"])), 1)
        self.assertTrue(self.store.replay(first["synthesisId"])["healthy"])
        after_head = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],)
        )["current_manuscript_version_id"]
        self.assertEqual(before_head, after_head)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE council_dissent_syntheses SET actor_id='tamper' WHERE id=?",
                (first["synthesisId"],),
            )

    def test_tampered_category_count_or_route_fails_closed(self) -> None:
        synthesis = synthesize_council_dissent(self.execute())
        tampered = copy.deepcopy(synthesis)
        tampered["summary"]["disagreementCount"] += 1
        with self.assertRaisesRegex(DissentSynthesisError, "summary"):
            validate_dissent_synthesis(tampered)
        tampered = copy.deepcopy(synthesis)
        first = tampered["disagreements"][0]
        first["resolutionRoute"] = CREATIVE_DIRECTOR_ROUTE
        with self.assertRaisesRegex(DissentSynthesisError, "route"):
            validate_dissent_synthesis(tampered)

    def test_output_carries_provider_hypothesis_truth_not_avatar_or_verdict(self) -> None:
        synthesis = synthesize_council_dissent(self.execute())
        encoded = json.dumps(synthesis, sort_keys=True)
        self.assertEqual(synthesis["truthStatus"], "synthetic-test-structure")
        self.assertIn("provider-model Card records", synthesis["truthBoundary"])
        self.assertNotIn('"avatarParticipation": "verified"', encoded)
        self.assertNotIn('"preferredAction"', encoded)
        self.assertNotIn('"acceptedHeadMutationPerformed": true', encoded)


if __name__ == "__main__":
    unittest.main()
