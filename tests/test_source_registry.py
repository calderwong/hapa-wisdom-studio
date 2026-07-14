import csv
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import CardCatalog, split_values
from hapa_wisdom_studio.db import Database, json_load
from hapa_wisdom_studio.source_registry import (
    CATALOG_SHA256,
    DEFAULT_SOURCE_ROOT,
    EXPECTED_REGISTRY_SHA256,
    SOURCE_SPECS,
    SourceRegistry,
    SourceRegistryError,
)


ROOT = Path(__file__).resolve().parent.parent
CATALOG = DEFAULT_SOURCE_ROOT / "hapa_card_catalog.csv"


class SourceRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = SourceRegistry()
        cls.document = cls.registry.document()

    def test_s1_through_s6_are_exactly_mapped_and_truth_labeled(self):
        expected = [
            (
                "S1",
                "A Wide Survey of Long-Form Fiction and Character Craft",
                "deep-research-report (2).md",
                "066ffee61b12036b0cca9b8a38a8f1905d8b1fb935299a7a548ddadb3a2ea01c",
            ),
            (
                "S2",
                "Advanced Narrative for Long-Form Character-Driven Fiction",
                "deep-research-report.md",
                "4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009",
            ),
            (
                "S3",
                "Character and Reader Psychology for Long-Form Character-Driven Fiction",
                "deep-research-report (1).md",
                "147c2f05fbacc3e1cc498d69668f845b7238c7e7736bf3207f87bf340516cac6",
            ),
            (
                "S4",
                "Graduate Survey of Worldbuilding as Systems Thinking",
                "deep-research-report (4).md",
                "aeb4c83f33333acef1b4ceb2da545b14cd79a3b3dfd42c0dfbeda91de6d387e4",
            ),
            (
                "S5",
                "Worldbuilding as Systems Thinking for Long-Form Fiction",
                "deep-research-report (5).md",
                "a47e581bf2501b8e03478ac48ce114cc27a35790b0cbadf3611dc66dc358daf1",
            ),
            (
                "S6",
                "Revision and Diagnostics for Long-Form, Character-Driven Fiction",
                "deep-research-report (6).md",
                "231d04de7711e90bbf573bfff6c81a8bd1e191a89fe12210178240152f71ae1d",
            ),
        ]
        self.assertEqual(6, self.document["sourceClassCount"])
        self.assertEqual([item[0] for item in expected], self.document["sourceIds"])
        self.assertEqual(
            expected,
            [
                (entry["sourceId"], entry["title"], entry["custodyFileName"], entry["sha256"])
                for entry in self.document["entries"]
            ],
        )
        for entry in self.document["entries"]:
            self.assertIsNone(entry["author"])
            self.assertIsNone(entry["authoredDate"])
            self.assertEqual("not-stated-in-source", entry["metadataTruth"]["author"])
            self.assertEqual("not-stated-in-source", entry["metadataTruth"]["authoredDate"])
            self.assertEqual("custody-derived-unversioned-snapshot", entry["metadataTruth"]["version"])
            self.assertTrue(entry["version"].startswith("unversioned-sha256-"))
            self.assertTrue(entry["sourceUri"].startswith("hapa-source://"))
            self.assertEqual("frozen-registry-entry", entry["immutability"]["status"])

    def test_s2_preserves_the_verified_duplicate_as_an_alias_not_a_seventh_class(self):
        entry = self.registry.entry("S2")
        self.assertEqual(1, len(entry["custodyAliases"]))
        alias = entry["custodyAliases"][0]
        self.assertEqual("deep-research-report (3).md", alias["fileName"])
        self.assertEqual(entry["sha256"], alias["sha256"])
        self.assertEqual(entry["byteCount"], alias["byteCount"])
        self.assertEqual("verified-byte-identical-alias", alias["truthStatus"])
        self.assertEqual(
            (DEFAULT_SOURCE_ROOT / entry["custodyFileName"]).read_bytes(),
            (DEFAULT_SOURCE_ROOT / alias["fileName"]).read_bytes(),
        )

    def test_every_heading_locator_replays_to_the_exact_span_digest(self):
        spec_by_id = {spec.source_id: spec for spec in SOURCE_SPECS}
        for entry in self.document["entries"]:
            lines = (DEFAULT_SOURCE_ROOT / spec_by_id[entry["sourceId"]].file_name).read_text(
                encoding="utf-8"
            ).splitlines()
            self.assertEqual(entry["lineCount"], len(lines))
            for locator in entry["sectionLocators"]:
                span = "\n".join(lines[locator["lineStart"] - 1:locator["lineEnd"]])
                heading_line = lines[locator["lineStart"] - 1]
                self.assertEqual(locator["spanSha256"], hashlib.sha256(span.encode()).hexdigest())
                self.assertEqual(locator["headingLineSha256"], hashlib.sha256(heading_line.encode()).hexdigest())
                self.assertEqual(locator, self.registry.citation(locator["locatorId"]))
                self.assertEqual("exact-pinned-source-span", locator["truthStatus"])

    def test_all_opaque_report_markers_are_exactly_indexed_but_not_falsely_resolved(self):
        expected_counts = {
            "S1": (46, 150, 53),
            "S2": (103, 278, 58),
            "S3": (95, 279, 90),
            "S4": (84, 332, 109),
            "S5": (56, 166, 46),
            "S6": (94, 251, 66),
        }
        spec_by_id = {spec.source_id: spec for spec in SOURCE_SPECS}
        total_markers = 0
        for entry in self.document["entries"]:
            audit = entry["opaqueCitationAudit"]
            self.assertEqual(
                expected_counts[entry["sourceId"]],
                (audit["markerCount"], audit["tokenOccurrenceCount"], audit["uniqueTokenCount"]),
            )
            total_markers += audit["markerCount"]
            lines = (DEFAULT_SOURCE_ROOT / spec_by_id[entry["sourceId"]].file_name).read_text().splitlines()
            for marker in audit["markers"]:
                line = lines[marker["lineStart"] - 1]
                exact = line[marker["columnStart"] - 1:marker["columnEnd"]]
                self.assertEqual(marker["markerText"], exact)
                self.assertEqual(marker["markerSha256"], hashlib.sha256(exact.encode()).hexdigest())
                self.assertEqual(
                    "unresolved-not-recoverable-from-pinned-corpus",
                    marker["externalResolutionStatus"],
                )
                self.assertTrue(all(token.startswith("turn") for token in marker["opaqueTokens"]))
        self.assertEqual(478, total_markers)

    def test_public_registry_and_citations_never_leak_absolute_custody_paths(self):
        serialized = json.dumps(self.document, ensure_ascii=False)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), serialized)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn("file://", serialized)
        self.assertEqual(
            "forbidden-in-public-or-model-facing-payloads",
            self.document["citationPolicy"]["absoluteCustodyPaths"],
        )
        for entry in self.document["entries"]:
            self.assertNotIn("/", entry["custodyFileName"])
            self.assertTrue(entry["documentLocator"]["citationUri"].startswith("hapa-cite://"))

    def test_registry_is_copy_isolated_digest_pinned_and_deterministically_replayable(self):
        self.assertEqual(EXPECTED_REGISTRY_SHA256, self.document["registrySha256"])
        self.assertTrue(self.registry.assert_replay()["deterministic"])
        self.assertTrue(all(
            entry["entrySha256"] == hashlib.sha256(json.dumps(
                {key: value for key, value in entry.items() if key != "entrySha256"},
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            ).encode()).hexdigest()
            for entry in self.document["entries"]
        ))

        mutated = self.registry.document()
        mutated["entries"][0]["title"] = "silently changed"
        replay = self.registry.replay(mutated)
        self.assertFalse(replay["deterministic"])
        self.assertFalse(replay["entryDigestsValid"])
        self.assertFalse(replay["documentMatchesRebuild"])
        with self.assertRaises(SourceRegistryError) as caught:
            self.registry.assert_replay(mutated)
        self.assertEqual("source_registry_replay_failed", caught.exception.code)
        self.assertNotEqual("silently changed", self.registry.entry("S1")["title"])

    def test_source_or_alias_drift_fails_closed_without_returning_a_private_path(self):
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "source"
            shutil.copytree(DEFAULT_SOURCE_ROOT, copied)
            changed = copied / "deep-research-report (4).md"
            changed.write_bytes(changed.read_bytes() + b"\n")
            with self.assertRaises(SourceRegistryError) as caught:
                SourceRegistry(copied)
        self.assertEqual("source_registry_source_drift", caught.exception.code)
        self.assertEqual("deep-research-report (4).md", caught.exception.details["fileName"])
        self.assertNotIn(str(copied), json.dumps(caught.exception.to_dict()))

    def test_unknown_source_and_locator_fail_closed(self):
        with self.assertRaises(SourceRegistryError) as source:
            self.registry.entry("S7")
        self.assertEqual("source_registry_source_unknown", source.exception.code)
        with self.assertRaises(SourceRegistryError) as locator:
            self.registry.citation("hsrc-does-not-exist")
        self.assertEqual("source_registry_locator_unknown", locator.exception.code)

    def test_every_card_gets_stable_report_and_source_section_citations(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                imported = catalog.import_csv(CATALOG, "test:source-curator")
                self.assertEqual(160, imported["imported"])
                self.assertEqual(EXPECTED_REGISTRY_SHA256, imported["sourceRegistry"]["registrySha256"])
                self.assertTrue(imported["source"].startswith("hapa-source://"))
                self.assertNotIn("/Users/", json.dumps(imported))

                with CATALOG.open(encoding="utf-8-sig", newline="") as handle:
                    rows = {row["Card ID"]: row for row in csv.DictReader(handle)}
                all_cards = catalog.list(limit=1000)
                self.assertEqual(160, len(all_cards))
                for card in all_cards:
                    source = card["provenance"]["sourceRegistry"]
                    expected_reports = split_values(rows[card["cardId"]]["Source Reports"], r"[;]")
                    expected_sections = split_values(rows[card["cardId"]]["Source Sections"], r"[;]")
                    self.assertEqual(expected_reports, [item["sourceId"] for item in source["sourceReportRefs"]])
                    self.assertEqual(expected_sections, [item["sourceSectionLabel"] for item in source["sourceSectionRefs"]])
                    self.assertEqual(len(expected_sections), len({item["locatorId"] for item in source["sourceSectionRefs"]}))
                    self.assertTrue(all(
                        item["truthStatus"] == "exact-catalog-source-section-label"
                        and item["reportSectionResolution"].startswith("unresolved-")
                        for item in source["sourceSectionRefs"]
                    ))
                    self.assertNotIn("/Users/", json.dumps(card, ensure_ascii=False))

                repeated = catalog.import_csv(CATALOG, "test:source-curator")
                self.assertEqual((160, 0), (repeated["unchanged"], repeated["revised"]))
                events = db.all("SELECT payload_json FROM events WHERE aggregate_type='wisdom-card'")
                self.assertEqual(160, len(events))
                self.assertTrue(all(
                    json_load(event["payload_json"])["source"].startswith("hapa-source://")
                    and "/Users/" not in event["payload_json"]
                    for event in events
                ))
            finally:
                db.close()

    def test_card_source_provenance_rejects_unknown_or_drifted_tokens(self):
        kwargs = {
            "card_id": "NAR-001",
            "catalog_row_number": 2,
            "source_sections": ["Core bodies of narrative knowledge"],
            "catalog_digest": CATALOG_SHA256,
            "catalog_row_digest": "0" * 64,
        }
        with self.assertRaises(SourceRegistryError) as unknown:
            self.registry.card_provenance(source_reports=["S7"], **kwargs)
        self.assertEqual("source_registry_source_unknown", unknown.exception.code)
        with self.assertRaises(SourceRegistryError) as drift:
            self.registry.card_provenance(source_reports=["S2"], **{**kwargs, "catalog_digest": "0" * 64})
        self.assertEqual("source_registry_catalog_drift", drift.exception.code)

    def test_registry_and_card_schemas_pin_the_truth_and_privacy_contract(self):
        registry_schema = json.loads((ROOT / "schemas" / "source-registry.schema.json").read_text())
        citation_schema = json.loads((ROOT / "schemas" / "opaque-source-citation.schema.json").read_text())
        card_source_schema = json.loads((ROOT / "schemas" / "card-source-provenance.schema.json").read_text())
        replay_schema = json.loads((ROOT / "schemas" / "source-registry-replay.schema.json").read_text())
        wisdom_schema = json.loads((ROOT / "schemas" / "wisdom-card.schema.json").read_text())
        self.assertEqual("hapa.source-registry.v1", registry_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(6, registry_schema["properties"]["sourceClassCount"]["const"])
        self.assertEqual(EXPECTED_REGISTRY_SHA256, registry_schema["properties"]["registrySha256"]["const"])
        self.assertEqual("hapa.opaque-source-citation.v1", citation_schema["properties"]["schemaVersion"]["const"])
        self.assertIn("truthStatus", citation_schema["required"])
        self.assertEqual("hapa.card-source-provenance.v1", card_source_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual("hapa.source-registry-replay.v1", replay_schema["properties"]["schemaVersion"]["const"])
        self.assertIn("deterministic", replay_schema["required"])
        provenance = wisdom_schema["properties"]["provenance"]
        self.assertIn("sourceRegistry", provenance["required"])
        self.assertIn("upstreamCitationStatus", provenance["required"])


if __name__ == "__main__":
    unittest.main()
