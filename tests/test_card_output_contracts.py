from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_output_contracts import (
    CURRENT_OUTPUT_CONTRACT_VERSION,
    HAPA_SPIRAL_SHA256,
    LEGACY_OUTPUT_CONTRACT_VERSION,
    LEGACY_SUCCESS_TEST,
    OUTPUT_CONTRACT_SCHEMA_VERSION,
    REQUIRED_OUTPUT_ARTIFACTS,
    output_contract_success_text,
    validate_card_output_contract,
)
from hapa_wisdom_studio.cards import CardCatalog, digest_text, parse_score_anchors, split_values
from hapa_wisdom_studio.db import Database, json_load


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = Path("/Users/calderwong/Desktop/boba-tea-strum-set")
CATALOG = SOURCE_ROOT / "hapa_card_catalog.csv"
FRAMEWORK = SOURCE_ROOT / "hapa_continuous_improvement_framework.md"


def source_rows() -> list[dict[str, str]]:
    with CATALOG.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class WisdomCardOutputContractTests(unittest.TestCase):
    def test_source_catalog_exposes_all_160_distinct_contract_inputs_without_implied_contract_text(self):
        rows = source_rows()
        self.assertEqual(160, len(rows))
        self.assertEqual(160, len({row["Card ID"] for row in rows}))
        self.assertEqual({LEGACY_OUTPUT_CONTRACT_VERSION}, {row["Version"] for row in rows})
        self.assertEqual(
            {tuple(REQUIRED_OUTPUT_ARTIFACTS)},
            {tuple(split_values(row["Output Artifact"])) for row in rows},
        )
        for field in (
            "Advice Pattern",
            "Guardrails / Misuse",
            "Evaluation Protocol",
            "Evidence to Extract",
            "Compare Against",
            "Score Anchors (0 / 2 / 4)",
        ):
            values = [row[field].strip() for row in rows]
            self.assertTrue(all(values), field)
            self.assertEqual(160, len(set(values)), field)
        self.assertEqual(
            HAPA_SPIRAL_SHA256,
            hashlib.sha256(FRAMEWORK.read_bytes()).hexdigest(),
        )

    def test_fresh_import_materializes_distinct_grounded_v02_contracts_for_every_card(self):
        rows = {row["Card ID"]: row for row in source_rows()}
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                result = catalog.import_csv(CATALOG, "test:output-contract-curator")
                self.assertEqual((160, 0, 0), (result["imported"], result["revised"], result["unchanged"]))
                self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, result["outputContract"]["version"])
                self.assertEqual("studio-authored-operational-contract", result["outputContract"]["truthStatus"])
                self.assertFalse(result["outputContract"]["materializationDigestIsSourceCustody"])
                self.assertEqual(160, len(db.all("SELECT id FROM card_revisions")))

                cards = catalog.list(limit=2000)
                self.assertEqual(160, len(cards))
                digests: set[str] = set()
                preserves: set[str] = set()
                methods: set[str] = set()
                criteria: set[str] = set()
                for card in cards:
                    row = rows[card["cardId"]]
                    contract = card["outputContract"]
                    self.assertEqual([], validate_card_output_contract(contract, card=card), card["cardId"])
                    self.assertEqual(OUTPUT_CONTRACT_SCHEMA_VERSION, contract["schemaVersion"])
                    self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, contract["contractVersion"])
                    self.assertEqual(card["cardId"], contract["cardId"])
                    self.assertEqual(REQUIRED_OUTPUT_ARTIFACTS, contract["requiredArtifacts"])
                    self.assertEqual("studio-authored-operational-contract", contract["truthStatus"])
                    self.assertIn("not recovered catalog text", contract["truthBoundary"])
                    self.assertEqual(row["Advice Pattern"], contract["sourceBindings"]["advicePattern"]["text"])
                    self.assertEqual(row["Guardrails / Misuse"], contract["sourceBindings"]["guardrails"]["text"])
                    self.assertEqual(row["Evaluation Protocol"], contract["sourceBindings"]["evaluationProtocol"]["text"])
                    self.assertEqual(row["Compare Against"], contract["sourceBindings"]["compareAgainst"]["text"])
                    self.assertEqual(
                        parse_score_anchors(row["Score Anchors (0 / 2 / 4)"])["4"],
                        contract["sourceBindings"]["quality4Anchor"]["text"],
                    )
                    for binding in contract["sourceBindings"].values():
                        self.assertEqual("exact-catalog-field", binding["truthStatus"])
                        self.assertEqual(digest_text(binding["text"]), binding["textSha256"])
                    self.assertEqual(contract["preserveNote"]["instruction"], card["advice"]["preserve"])
                    self.assertEqual(output_contract_success_text(contract), card["advice"]["successTest"])
                    self.assertEqual(contract["contractDigest"], card["provenance"]["outputContractDigest"])
                    self.assertNotEqual(card["provenance"]["sourceDigest"], card["provenance"]["materializationDigest"])
                    self.assertEqual(
                        "derived-equality-key-not-source-custody",
                        card["provenance"]["materializationTruthStatus"],
                    )
                    digests.add(contract["contractDigest"])
                    preserves.add(contract["preserveNote"]["instruction"])
                    methods.add(contract["successTest"]["method"])
                    criteria.add(contract["successTest"]["criterion"])
                self.assertEqual((160, 160, 160, 160), (len(digests), len(preserves), len(methods), len(criteria)))
                self.assertEqual({"0.1"}, {card["provenance"]["catalogVersion"] for card in cards})
                self.assertTrue(catalog.validate()["ok"], catalog.validate()["problems"][:5])

                repeated = catalog.import_csv(CATALOG, "test:output-contract-curator")
                self.assertEqual((0, 0, 160), (repeated["imported"], repeated["revised"], repeated["unchanged"]))
                self.assertEqual(160, len(db.all("SELECT id FROM card_revisions")))
            finally:
                db.close()

    def test_v01_to_v02_is_append_only_source_stable_queryable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                legacy = catalog.import_csv(
                    CATALOG,
                    "test:legacy-replay",
                    output_contract_version=LEGACY_OUTPUT_CONTRACT_VERSION,
                )
                self.assertEqual((160, 0), (legacy["imported"], legacy["revised"]))
                self.assertEqual(
                    "preserved-legacy-v0.1-without-structured-output-contract",
                    legacy["outputContract"]["truthStatus"],
                )
                legacy_rows = {
                    row["card_id"]: row["payload_json"]
                    for row in db.all(
                        "SELECT card_id,payload_json FROM card_revisions WHERE revision_number=1"
                    )
                }
                self.assertEqual(160, len(legacy_rows))
                for payload_json in legacy_rows.values():
                    payload = json_load(payload_json, {})
                    self.assertNotIn("outputContract", payload)
                    self.assertNotIn("outputContractVersion", payload["provenance"])
                    self.assertEqual(LEGACY_SUCCESS_TEST, payload["advice"]["successTest"])

                upgraded = catalog.import_csv(CATALOG, "test:output-contract-curator")
                self.assertEqual((0, 160, 0), (upgraded["imported"], upgraded["revised"], upgraded["unchanged"]))
                self.assertEqual(320, len(db.all("SELECT id FROM card_revisions")))
                for card_id, original_payload_json in legacy_rows.items():
                    revisions = db.all(
                        "SELECT revision_number,parent_revision_id,payload_json FROM card_revisions WHERE card_id=? ORDER BY revision_number",
                        (card_id,),
                    )
                    self.assertEqual([1, 2], [row["revision_number"] for row in revisions])
                    self.assertEqual(original_payload_json, revisions[0]["payload_json"])
                    prior = json_load(revisions[0]["payload_json"], {})
                    current = json_load(revisions[1]["payload_json"], {})
                    self.assertEqual(prior["revision"]["revisionId"], revisions[1]["parent_revision_id"])
                    self.assertEqual(prior["provenance"]["sourceDigest"], current["provenance"]["sourceDigest"])
                    self.assertEqual(prior["provenance"]["catalogRowDigest"], current["provenance"]["catalogRowDigest"])
                    self.assertEqual(prior["provenance"]["catalogDigest"], current["provenance"]["catalogDigest"])
                    self.assertEqual(
                        "Wisdom Card output contract upgraded from v0.1 to v0.2",
                        current["revision"]["reason"],
                    )
                    self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, current["outputContract"]["contractVersion"])

                dossier = catalog.get("NAR-001")
                self.assertEqual(2, len(dossier["history"]))
                self.assertNotIn("outputContract", dossier["history"][0]["payload"])
                self.assertEqual(LEGACY_SUCCESS_TEST, dossier["history"][0]["payload"]["advice"]["successTest"])
                self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, dossier["history"][1]["payload"]["outputContract"]["contractVersion"])
                self.assertTrue(catalog.validate()["ok"], catalog.validate()["problems"][:5])

                repeated = catalog.import_csv(CATALOG, "test:output-contract-curator")
                self.assertEqual((0, 0, 160), (repeated["imported"], repeated["revised"], repeated["unchanged"]))
                self.assertEqual(320, len(db.all("SELECT id FROM card_revisions")))
                with self.assertRaises(sqlite3.DatabaseError):
                    db.connection.execute(
                        "UPDATE card_revisions SET reason='silently rewritten' WHERE card_id='NAR-001'"
                    )
            finally:
                db.close()

    def test_contract_validation_fails_closed_on_tamper_and_unknown_version(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                catalog.import_csv(CATALOG, "test:output-contract-curator")
                card = catalog.get("REV-035")
                contract = json.loads(json.dumps(card["outputContract"]))
                contract["successTest"]["criterion"] = "It feels better."
                problems = validate_card_output_contract(contract, card=card)
                self.assertIn("success-test criterion differs from its exact Card inputs", problems)
                self.assertIn("output contract digest mismatch", problems)

                contract = json.loads(json.dumps(card["outputContract"]))
                contract["sourceBindings"]["guardrails"]["text"] = "Invented boundary"
                problems = validate_card_output_contract(contract, card=card)
                self.assertIn("output contract guardrails binding failed exact-source integrity", problems)
                self.assertIn("output contract guardrails text differs from Card payload", problems)

                with self.assertRaisesRegex(ValueError, "unsupported Wisdom Card output contract version"):
                    catalog.import_csv(CATALOG, output_contract_version="0.3")
            finally:
                db.close()

    def test_schemas_and_manifest_publish_the_versioned_legacy_compatible_contract(self):
        contract_schema = json.loads(
            (ROOT / "schemas" / "wisdom-card-output-contract.schema.json").read_text(encoding="utf-8")
        )
        card_schema = json.loads(
            (ROOT / "schemas" / "wisdom-card.schema.json").read_text(encoding="utf-8")
        )
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertFalse(contract_schema["additionalProperties"])
        self.assertEqual(OUTPUT_CONTRACT_SCHEMA_VERSION, contract_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, contract_schema["properties"]["contractVersion"]["const"])
        self.assertEqual(HAPA_SPIRAL_SHA256, contract_schema["properties"]["frameworkBinding"]["properties"]["sourceSha256"]["const"])
        self.assertEqual(
            "https://hapa.ai/schemas/hapa.wisdom-card-output-contract.v1.json",
            card_schema["properties"]["outputContract"]["$ref"],
        )
        self.assertNotIn("outputContract", card_schema["required"])
        then = card_schema["allOf"][0]["then"]
        self.assertIn("outputContract", then["required"])
        self.assertIn("outputContractDigest", then["properties"]["provenance"]["required"])
        self.assertEqual(
            "schemas/wisdom-card-output-contract.schema.json",
            manifest["interfaces"]["wisdomCardOutputContractSchema"],
        )
        self.assertEqual(CURRENT_OUTPUT_CONTRACT_VERSION, manifest["cardPlane"]["currentOutputContractVersion"])
        self.assertIn("v0.1", manifest["cardPlane"]["legacyOutputContractBoundary"])
        self.assertIn("versioned-wisdom-card-preserve-success-contracts", manifest["capabilities"])


if __name__ == "__main__":
    unittest.main()
