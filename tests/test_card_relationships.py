import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hapa_wisdom_studio.card_relationships as relationship_rules
from hapa_wisdom_studio.card_relationships import (
    EXPECTED_CATALOG_SHA256,
    EXPECTED_EDGE_SET_SHA256,
    RELATIONSHIP_RULE_VERSION,
    classify_catalog_relationships,
)
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database, json_load


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
ROOT = Path(__file__).resolve().parent.parent


def source_rows():
    with CATALOG.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class CardRelationshipClassificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "relationships.sqlite3")
        self.catalog = CardCatalog(self.db)
        self.first_import = self.catalog.import_csv(CATALOG, "test:relationship-curator")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_source_edges_and_exact_curator_classification_are_frozen(self):
        self.assertEqual(EXPECTED_CATALOG_SHA256, hashlib.sha256(CATALOG.read_bytes()).hexdigest())
        registry = self.catalog.relationships()
        self.assertEqual(278, registry["relationshipCount"])
        self.assertEqual(278, len({(item["sourceCardId"], item["targetCardId"]) for item in registry["items"]}))
        self.assertEqual(
            {
                "requires": 58,
                "recommended_precheck": 10,
                "informs": 72,
                "protects": 20,
                "related": 6,
                "reciprocal_system": 112,
            },
            registry["relationCounts"],
        )
        self.assertEqual(58, registry["hardGateCount"])
        self.assertEqual(RELATIONSHIP_RULE_VERSION, registry["classificationRuleVersion"])
        self.assertRegex(registry["classificationManifestSha256"], r"^[a-f0-9]{64}$")

    def test_all_26_cyclic_components_are_reviewed_and_reciprocal(self):
        registry = self.catalog.relationships()
        audit = registry["cyclicComponentAudit"]
        self.assertEqual((26, 80, 112, True), (
            audit["componentCount"], audit["cardCount"], audit["edgeCount"], audit["allReviewed"],
        ))
        self.assertEqual({"2": 14, "3": 7, "4": 1, "5": 1, "7": 2, "8": 1}, audit["sizeDistribution"])
        reciprocal = [item for item in registry["items"] if item["relation"] == "reciprocal_system"]
        self.assertEqual(112, len(reciprocal))
        edge_pairs = {(item["sourceCardId"], item["targetCardId"]) for item in reciprocal}
        mirrored = [pair for pair in edge_pairs if (pair[1], pair[0]) in edge_pairs]
        self.assertEqual(104, len(mirrored))
        self.assertEqual(8, len(edge_pairs) - len(mirrored))
        self.assertTrue(all(item["cyclicComponentId"] and not item["hardGate"] for item in reciprocal))

    def test_requires_is_a_depth_three_dag_and_every_other_type_is_retrievable(self):
        registry = self.catalog.relationships()
        self.assertEqual(
            {
                "edgeCount": 58,
                "involvedCardCount": 75,
                "nodeCount": 160,
                "emittedNodeCount": 160,
                "acyclic": True,
                "maximumDependencyDepth": 3,
                "policy": registry["requiresDag"]["policy"],
            },
            registry["requiresDag"],
        )
        self.assertTrue(all(item["hardGate"] == (item["relation"] == "requires") for item in registry["items"]))
        for relation, count in registry["relationCounts"].items():
            filtered = self.catalog.relationships(relation=relation)
            self.assertEqual(count, filtered["filteredCount"])
            self.assertTrue(all(item["relation"] == relation for item in filtered["items"]))

    def test_dependency_gate_schedules_prerequisites_and_never_deadlocks(self):
        gate = self.catalog.dependency_gate(["REV-007"])
        self.assertEqual(["REV-002", "REV-004", "REV-006", "REV-007"], gate["requiresClosureCardIds"])
        self.assertEqual(["REV-002", "REV-004", "REV-006"], gate["autoScheduledPrerequisiteIds"])
        self.assertEqual(["REV-002"], gate["runnableNowCardIds"])
        self.assertEqual("prerequisites-scheduled", gate["gateStatus"])
        self.assertFalse(gate["deadlock"])
        self.assertEqual(["REV-006"], gate["blockedRequestedCards"][0]["missingRequires"])

        satisfied = self.catalog.dependency_gate(["NAR-006"], ["NAR-005"])
        self.assertEqual(["NAR-006"], satisfied["runnableNowCardIds"])
        self.assertEqual([], satisfied["blockedRequestedCards"])
        self.assertEqual("ready", satisfied["gateStatus"])

        all_cards = [card["cardId"] for card in self.catalog.list(limit=1000)]
        complete = self.catalog.dependency_gate(all_cards)
        self.assertFalse(complete["deadlock"])
        positions = {card_id: index for index, card_id in enumerate(complete["requiresClosureCardIds"])}
        for edge in self.catalog.relationships(relation="requires")["items"]:
            self.assertLess(positions[edge["targetCardId"]], positions[edge["sourceCardId"]])

    def test_dependency_gate_ignores_soft_edges_and_rejects_unknown_cards(self):
        gate = self.catalog.dependency_gate(["NAR-005"])
        self.assertEqual(["NAR-005"], gate["runnableNowCardIds"])
        self.assertEqual([], gate["blockedRequestedCards"])
        self.assertGreater(gate["nonBlockingRelationshipCount"], 0)
        self.assertTrue(all(not edge["hardGate"] for edge in gate["nonBlockingRelationships"]))
        with self.assertRaisesRegex(ValueError, "unknown Card IDs"):
            self.catalog.dependency_gate(["NOT-A-CARD"])

    def test_every_edge_records_source_truth_rationale_curator_and_revision_endpoints(self):
        registry = self.catalog.relationships()
        for edge in registry["items"]:
            self.assertEqual("Dependencies", edge["sourceField"])
            self.assertEqual("catalog-asserted-untyped-link", edge["sourceTruth"])
            self.assertEqual(EXPECTED_CATALOG_SHA256, edge["sourceCatalogSha256"])
            self.assertEqual(EXPECTED_EDGE_SET_SHA256, edge["sourceEdgeSetSha256"])
            self.assertEqual("curator-classified", edge["truthStatus"])
            self.assertEqual("codex-root", edge["curator"]["actorId"])
            self.assertEqual("origin-custody-curation", edge["curator"]["authority"])
            self.assertTrue(edge["rationaleCode"] and edge["rationale"])
            self.assertTrue(edge["sourceCardRevisionId"].startswith("cardrev-"))
            self.assertTrue(edge["targetCardRevisionId"].startswith("cardrev-"))
            if edge["relation"] == "protects":
                self.assertEqual(edge["sourceCardId"], edge["sentinelCardId"])
            else:
                self.assertIsNone(edge["sentinelCardId"])

    def test_import_is_idempotent_and_classification_change_appends_card_revisions(self):
        before_events = self.db.one("SELECT COUNT(*) AS count FROM events")["count"]
        repeat = self.catalog.import_csv(CATALOG, "test:relationship-curator")
        self.assertEqual((160, 0), (repeat["unchanged"], repeat["revised"]))
        self.assertEqual(before_events, self.db.one("SELECT COUNT(*) AS count FROM events")["count"])

        edge_key = "NAR-006>NAR-005"
        changed_requires = frozenset(item for item in relationship_rules.REQUIRES if item != edge_key)
        changed_related = frozenset((*relationship_rules.RELATED, edge_key))
        with mock.patch.object(relationship_rules, "REQUIRES", changed_requires), mock.patch.object(
            relationship_rules, "RELATED", changed_related
        ):
            changed = self.catalog.import_csv(CATALOG, "test:relationship-curator")
            self.assertEqual(157, changed["revised"])
            self.assertEqual(3, changed["unchanged"])
            unchanged_again = self.catalog.import_csv(CATALOG, "test:relationship-curator")
            self.assertEqual((160, 0), (unchanged_again["unchanged"], unchanged_again["revised"]))

        revisions = self.db.all(
            "SELECT revision_number,payload_json FROM card_revisions WHERE card_id='NAR-006' ORDER BY revision_number"
        )
        self.assertEqual(2, len(revisions))
        relations = [
            next(edge["relation"] for edge in json_load(item["payload_json"])["activation"]["dependencyEdges"] if edge["targetCardId"] == "NAR-005")
            for item in revisions
        ]
        self.assertEqual(["requires", "related"], relations)
        with self.assertRaises(Exception):
            self.db.connection.execute("UPDATE card_revisions SET reason='mutated' WHERE card_id='NAR-006'")

    def test_source_or_edge_drift_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "pinned to catalog"):
            classify_catalog_relationships(source_rows(), "0" * 64)
        rows = source_rows()
        rows[1] = dict(rows[1])
        rows[1]["Dependencies"] = rows[1]["Dependencies"] + "; REV-036"
        with self.assertRaisesRegex(ValueError, "source-edge set drifted"):
            classify_catalog_relationships(rows, EXPECTED_CATALOG_SHA256)

    def test_registry_and_card_schemas_pin_the_contract(self):
        registry_schema = json.loads((ROOT / "schemas" / "card-relationship-registry.schema.json").read_text())
        gate_schema = json.loads((ROOT / "schemas" / "card-dependency-gate.schema.json").read_text())
        card_schema = json.loads((ROOT / "schemas" / "wisdom-card.schema.json").read_text())
        self.assertEqual("hapa.card-relationship-registry.v1", registry_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(278, registry_schema["properties"]["relationshipCount"]["const"])
        edge = card_schema["properties"]["activation"]["properties"]["dependencyEdges"]["items"]
        self.assertFalse(edge["additionalProperties"])
        self.assertIn("classificationManifestSha256", edge["required"])
        self.assertEqual("hapa.card-dependency-gate.v1", gate_schema["properties"]["schemaVersion"]["const"])
        self.assertFalse(gate_schema["properties"]["deadlock"]["const"])

    def test_browser_surfaces_bundle_truth_and_edge_rationale(self):
        html = (ROOT / "web" / "index.html").read_text()
        javascript = (ROOT / "web" / "app.js").read_text()
        self.assertIn('id="card-topology-audit"', html)
        self.assertIn("/v1/activation-bundles", javascript)
        self.assertIn("/v1/card-relationships", javascript)
        self.assertIn("Automatic bundle routing fails closed", javascript)
        self.assertIn("edge.rationale", javascript)
        self.assertIn("edge.curatorId", javascript)


if __name__ == "__main__":
    unittest.main()
