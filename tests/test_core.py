import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.analysis import DETERMINISTIC_ACTOR_ID, WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class WisdomStudioCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        self.db = Database(self.db_path)
        self.cards = CardCatalog(self.db)
        self.cards.import_csv(CATALOG, "test")
        self.studio = StoryStudio(self.db)
        self.engine = WisdomEngine(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_catalog_import_is_complete_and_idempotent(self):
        cards = self.cards.list(limit=1000)
        self.assertEqual(160, len(cards))
        self.assertEqual(
            {"Narrative", "Character & Reader Psychology", "Worldbuilding as Systems Thinking", "Genre Logic", "Revision & Diagnostics"},
            {card["deck"] for card in cards},
        )
        edges = [edge for card in cards for edge in card["activation"]["dependencyEdges"]]
        self.assertEqual(278, len(edges))
        self.assertEqual(58, sum(edge["hardGate"] is True for edge in edges))
        self.assertTrue(all(edge["hardGate"] == (edge["relation"] == "requires") for edge in edges))
        repeat = self.cards.import_csv(CATALOG, "test")
        self.assertEqual(160, repeat["unchanged"])
        self.assertEqual(0, repeat["imported"])
        self.assertTrue(self.cards.validate()["ok"])

    def test_novel_ingest_distill_and_views(self):
        project = self.studio.create_project("The Harbor", constitution={"premise": "Mara returns to a city that fears her."})
        text = """# Chapter One

Mara crossed the harbor before dawn. Ivo waited by the gate, but Mara did not stop.

***

Ivo found Mara's broken compass. Therefore he followed her into the old city.

# Chapter Two

Mara returned at night. Ivo asked why she had lied, and Mara chose silence.
"""
        imported = self.studio.ingest_text(project["id"], text, "harbor.md")
        self.assertGreaterEqual(imported["chunkCount"], 2)
        result = self.studio.distill(project["id"])
        self.assertEqual(160, result["created"]["wisdomAnswers"])
        self.assertGreaterEqual(len(self.studio.story_objects(project["id"], "scene")), 2)
        self.assertIn("character", self.studio.workspace(project["id"])["objectCounts"])
        self.assertEqual(160, len(self.studio.answers(project["id"])))

    def test_card_council_creates_transaction_and_experience(self):
        project = self.studio.create_project("Council Test")
        self.studio.ingest_text(project["id"], "# Chapter One\n\nMara made a promise. Then the gate opened without cause.", "council.md")
        result = self.engine.run({
            "projectId": project["id"],
            "mode": "evaluate",
            "cardIds": ["NAR-002", "NAR-009", "REV-023"],
            "intentStatement": "Make the turn causal while preserving the spare voice.",
            "protectedInvariants": ["spare voice"],
        }, actor_id="human:test")
        self.assertEqual(3, len(result["cardRuns"]))
        self.assertFalse(result["execution"]["semantic"])
        self.assertEqual(DETERMINISTIC_ACTOR_ID, result["execution"]["actorId"])
        self.assertIsNone(result["execution"]["providerId"])
        self.assertIsNone(result["execution"]["modelId"])
        self.assertEqual([], result["execution"]["participants"])
        self.assertEqual("not-invoked", result["execution"]["avatarParticipation"])
        self.assertIn("No Avatar or model participated", result["truthBoundary"])
        self.assertTrue(all(record["advocateId"] == DETERMINISTIC_ACTOR_ID for record in result["cardRuns"]))
        self.assertTrue(all(record["providerId"] is None for record in result["cardRuns"]))
        self.assertTrue(all(record["modelId"] is None for record in result["cardRuns"]))
        self.assertTrue(all(record["avatarParticipation"] == "not-invoked" for record in result["cardRuns"]))
        experience_actors = {
            row["actor_id"]
            for row in self.db.all("SELECT actor_id FROM card_experiences WHERE run_id=?", (result["runId"],))
        }
        self.assertEqual({DETERMINISTIC_ACTOR_ID}, experience_actors)
        self.assertEqual("human:test", result["revisionTransaction"]["owner"])
        self.assertEqual("proposed", result["revisionTransaction"]["status"])
        self.assertTrue(result["proposalId"].startswith("proposal-"))
        decision = self.engine.decide_proposal(result["proposalId"], "accept", "Approved as a plan only")
        self.assertEqual("accepted", decision["status"])
        self.assertEqual(6, self.db.counts()["card_experiences"])


if __name__ == "__main__":
    unittest.main()
