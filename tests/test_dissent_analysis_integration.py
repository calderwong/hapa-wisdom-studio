from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database, json_load
from hapa_wisdom_studio.dissent_synthesis import (
    CREATIVE_DIRECTOR_ROUTE,
    DissentSynthesisError,
    validate_dissent_synthesis,
)
from hapa_wisdom_studio.parallel_advocates import ParallelAdvocateCouncilError
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
ATOMIC_TABLES = (
    "analysis_runs",
    "revision_transactions",
    "proposals",
    "card_run_records",
    "card_experiences",
    "card_experience_projections",
    "opportunity_tickets",
    "events",
)


class DissentAnalysisIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "dissent-analysis.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "test")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Unresolved Council Harbor")
        self.story.ingest_text(
            self.project["id"],
            "# Chapter One\n\nMara promised to return. The gate opened without cause. Ivo kept watch.\n",
            actor_id="human:author",
        )
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.engine = WisdomEngine(self.db, self.registry, allow_test_provider=True)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def request(self, **overrides: object) -> dict[str, object]:
        request: dict[str, object] = {
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "verified-provider",
            "cardIds": ["NAR-009", "REV-023", "NAR-007"],
            "intentStatement": "Clarify the turn without flattening the causal ambiguity.",
            "protectedInvariants": ["causal ambiguity", "spare voice"],
        }
        request.update(overrides)
        return request

    def counts(self) -> dict[str, int]:
        return {
            table: self.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
            for table in ATOMIC_TABLES
        }

    def test_completed_council_persists_validated_unresolved_synthesis_and_lineage(self) -> None:
        result = self.engine.run(self.request(), actor_id="human:director")
        council = result["advocateCouncil"]
        synthesis = result["dissentSynthesis"]

        self.assertEqual(synthesis, validate_dissent_synthesis(synthesis))
        self.assertEqual(result["runId"], synthesis["analysisRunId"])
        self.assertEqual(council["councilId"], synthesis["councilId"])
        self.assertEqual(council["recordDigest"], synthesis["councilRecordDigest"])
        self.assertEqual(council["seal"]["sealDigest"], synthesis["councilSealDigest"])
        self.assertEqual(
            synthesis["summary"]["disagreementCount"],
            synthesis["summary"]["unresolvedCount"],
        )
        self.assertFalse(synthesis["summary"]["averagedVerdictProduced"])
        self.assertFalse(synthesis["summary"]["preferredActionSelected"])

        transaction = result["revisionTransaction"]
        self.assertEqual(len(result["cardRuns"]), len(transaction["candidateActions"]))
        self.assertEqual(
            {record["recordDigest"] for record in result["cardRuns"]},
            {candidate["recordDigest"] for candidate in transaction["candidateActions"]},
        )
        self.assertNotIn(
            transaction["boundedAction"],
            {record["oneBoundedAction"] for record in result["cardRuns"]},
        )
        self.assertFalse(transaction["validation"]["primaryMustImprove"])
        self.assertTrue(transaction["validation"]["allCandidateActionsRemainCoEqual"])
        self.assertFalse(transaction["dissentResolution"]["preferredActionSelected"])
        self.assertEqual(CREATIVE_DIRECTOR_ROUTE, transaction["dissentResolution"]["trueTradeoffRoute"])

        stored = self.engine.get_run(result["runId"])
        self.assertEqual(synthesis, stored["output"]["dissentSynthesis"])
        proposal = stored["proposals"][0]["patch"]
        self.assertFalse(proposal["requiresGeneratedText"])
        self.assertFalse(proposal["preferredActionSelected"])
        self.assertEqual(synthesis["synthesisId"], proposal["dissentSynthesisId"])

        row = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='analysis-run.completed' AND aggregate_id=?",
            (result["runId"],),
        )
        event = json_load(row["payload_json"], {})
        self.assertEqual(synthesis["synthesisId"], event["dissentSynthesisId"])
        self.assertEqual(synthesis["recordDigest"], event["dissentSynthesisRecordDigest"])
        self.assertEqual(synthesis["councilRecordDigest"], event["dissentSynthesisCouncilRecordDigest"])
        self.assertEqual(synthesis["summary"]["unresolvedCount"], event["dissentUnresolvedCount"])
        self.assertFalse(event["dissentPreferredActionSelected"])

    def test_invalid_synthesis_fails_before_all_run_card_experience_and_proposal_writes(self) -> None:
        before = self.counts()
        head_before = self.story.manuscript(self.project["id"])["version"]["id"]

        with patch(
            "hapa_wisdom_studio.analysis.synthesize_council_dissent",
            return_value={"schemaVersion": "invalid"},
        ):
            with self.assertRaises(DissentSynthesisError):
                self.engine.run(self.request(), actor_id="human:director")

        self.assertEqual(before, self.counts())
        self.assertEqual(head_before, self.story.manuscript(self.project["id"])["version"]["id"])

    def test_failed_council_never_invokes_or_persists_synthesis(self) -> None:
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def fail_one(request, model_id):
            result, runtime = original(request, model_id)
            if request["card"]["cardId"] == "REV-023":
                result.pop("successTest")
            return result, runtime

        before = self.counts()
        with patch.object(adapter, "generate_result", side_effect=fail_one):
            with patch("hapa_wisdom_studio.analysis.synthesize_council_dissent") as synthesize:
                with self.assertRaises(ParallelAdvocateCouncilError) as caught:
                    self.engine.run(self.request(), actor_id="human:director")
        synthesize.assert_not_called()
        self.assertNotIn("dissentSynthesis", caught.exception.document())
        self.assertEqual(before, self.counts())

    def test_true_tradeoffs_remain_unresolved_and_route_only_to_human_director(self) -> None:
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def add_guardrail_risk(request, model_id):
            result, runtime = original(request, model_id)
            if request["card"]["cardId"] == "NAR-009":
                result["guardrailChecks"][0]["status"] = "risk"
                result["guardrailChecks"][0]["rationale"] = (
                    "Clarity may flatten the author-protected causal ambiguity."
                )
            return result, runtime

        with patch.object(adapter, "generate_result", side_effect=add_guardrail_risk):
            result = self.engine.run(self.request(), actor_id="human:director")
        synthesis = result["dissentSynthesis"]
        tradeoffs = [
            item for item in synthesis["disagreements"]
            if item["category"] == "true-tradeoff"
        ]
        self.assertGreater(len(tradeoffs), 0)
        self.assertEqual(len(tradeoffs), len(synthesis["creativeDirectorQueue"]))
        self.assertEqual(
            len(tradeoffs),
            synthesis["summary"]["countsByCategory"]["true-tradeoff"],
        )
        self.assertEqual(
            synthesis["summary"]["disagreementCount"],
            synthesis["summary"]["unresolvedCount"],
        )
        self.assertTrue(all(item["resolutionRoute"] == CREATIVE_DIRECTOR_ROUTE for item in tradeoffs))
        self.assertTrue(all(item["route"] == CREATIVE_DIRECTOR_ROUTE for item in synthesis["creativeDirectorQueue"]))
        self.assertFalse(result["revisionTransaction"]["dissentResolution"]["preferredActionSelected"])

    def test_deterministic_run_has_no_council_or_synthesis(self) -> None:
        result = WisdomEngine(self.db).run(
            self.request(executionPath="deterministic"),
            actor_id="human:director",
        )
        self.assertIsNone(result["advocateCouncil"])
        self.assertIsNone(result["dissentSynthesis"])

    def test_manifest_registers_closed_dissent_contracts_and_truth_boundary(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text())
        self.assertEqual(
            "schemas/card-council-dissent-synthesis.schema.json",
            manifest["interfaces"]["cardCouncilDissentSynthesisSchema"],
        )
        self.assertEqual(
            "schemas/card-council-dissent-replay.schema.json",
            manifest["interfaces"]["cardCouncilDissentReplaySchema"],
        )
        self.assertIn("card-council-dissent-synthesis", manifest["capabilities"])
        self.assertFalse(manifest["dissentPlane"]["preferredActionSelected"])
        self.assertEqual(CREATIVE_DIRECTOR_ROUTE, manifest["dissentPlane"]["trueTradeoffRoute"])
        for name in (
            "card-council-dissent-synthesis.schema.json",
            "card-council-dissent-replay.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text())
            self.assertFalse(schema["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
