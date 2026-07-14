from __future__ import annotations

import copy
import csv
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.subdeck_taxonomy import (
    CATALOG_FILE_NAME,
    CURATED_ASSIGNMENTS,
    DEFAULT_SOURCE_ROOT,
    EXPECTED_TAXONOMY_SHA256,
    SubdeckTaxonomy,
    SubdeckTaxonomyError,
    TAXONOMY_REVIEWED_AT,
    _digest,
    _without_digest,
)


ROOT = Path(__file__).resolve().parent.parent
CATALOG = DEFAULT_SOURCE_ROOT / CATALOG_FILE_NAME
SCHEMA_NAMES = (
    "subdeck-learning-taxonomy.schema.json",
    "subdeck-learning-taxonomy-replay.schema.json",
)


def source_rows() -> list[dict[str, str]]:
    with CATALOG.open(encoding="utf-8-sig", newline="") as handle:
        return [
            {key: (value or "").strip() for key, value in row.items()}
            for row in csv.DictReader(handle)
        ]


def assert_closed_objects(test: unittest.TestCase, node: object, path: str = "$") -> None:
    if isinstance(node, dict):
        if node.get("type") == "object":
            test.assertIs(
                False,
                node.get("additionalProperties"),
                f"open object schema at {path}",
            )
        for key, value in node.items():
            assert_closed_objects(test, value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            assert_closed_objects(test, value, f"{path}[{index}]")


class SubdeckTaxonomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = source_rows()
        cls.taxonomy = SubdeckTaxonomy()
        cls.document = cls.taxonomy.document()

    def test_all_140_exact_labels_and_all_160_cards_preserve_source_order(self):
        exact_labels = list(dict.fromkeys(row["Subdeck"] for row in self.rows))
        source_cards = [row["Card ID"] for row in self.rows]
        assignments = self.document["assignments"]
        mappings = self.document["cardMappings"]

        self.assertEqual(160, len(self.rows))
        self.assertEqual(140, len(exact_labels))
        self.assertEqual(exact_labels, [item["exactSubdeckLabel"] for item in assignments])
        self.assertEqual(list(range(1, 141)), [item["sourceOrdinal"] for item in assignments])
        self.assertEqual(source_cards, [item["cardId"] for item in mappings])
        self.assertEqual(list(range(1, 161)), [item["cardOrdinal"] for item in mappings])
        self.assertEqual(list(range(2, 162)), [item["catalogRowNumber"] for item in mappings])

        for row, mapping in zip(self.rows, mappings):
            self.assertEqual(row["Card ID"], mapping["cardId"])
            self.assertEqual(row["Card Name"], mapping["cardName"])
            self.assertEqual(row["Deck"], mapping["sourceDeckLabel"])
            self.assertEqual(row["Subdeck"], mapping["exactSubdeckLabel"])
            self.assertEqual(
                "exact-card-subdeck-projection-with-separate-curator-navigation",
                mapping["truthStatus"],
            )

    def test_every_exact_label_has_one_auditable_primary_family_and_explicit_facets(self):
        assignments = self.document["assignments"]
        family_ids = {item["familyId"] for item in self.document["families"]}
        facet_ids = {item["facetId"] for item in self.document["secondaryFacets"]}
        assignment_ids = [item["assignmentId"] for item in assignments]

        self.assertEqual(140, len(CURATED_ASSIGNMENTS))
        self.assertEqual(140, len(assignments))
        self.assertEqual(140, len(set(assignment_ids)))
        self.assertEqual(set(CURATED_ASSIGNMENTS), {item["exactSubdeckLabel"] for item in assignments})
        for assignment in assignments:
            label = assignment["exactSubdeckLabel"]
            expected_family, expected_facets = CURATED_ASSIGNMENTS[label]
            self.assertEqual(expected_family, assignment["primaryFamilyId"])
            self.assertEqual(list(expected_facets), assignment["secondaryFacetIds"])
            self.assertIn(assignment["primaryFamilyId"], family_ids)
            self.assertTrue(set(assignment["secondaryFacetIds"]).issubset(facet_ids))
            self.assertEqual(len(assignment["secondaryFacetIds"]), len(set(assignment["secondaryFacetIds"])))
            self.assertEqual(
                hashlib.sha256(label.encode("utf-8")).hexdigest(),
                assignment["exactSubdeckLabelSha256"],
            )
            self.assertIn(label, assignment["rationale"])
            self.assertEqual("hapa-wisdom-studio:wis-012-curation", assignment["curatorId"])
            self.assertEqual(
                "curator-classified-primary-family-preserving-exact-source-subdeck",
                assignment["truthStatus"],
            )

        family_memberships = [
            assignment_id
            for family in self.document["families"]
            for assignment_id in family["assignmentIds"]
        ]
        self.assertEqual(sorted(assignment_ids), sorted(family_memberships))
        self.assertEqual(len(family_memberships), len(set(family_memberships)))

    def test_navigation_is_stable_complete_and_separate_from_source_decks(self):
        audit = self.document["countAudit"]
        self.assertEqual(
            {
                "cardCount": 160,
                "exactSubdeckCount": 140,
                "primaryAssignmentCount": 140,
                "orphanExactSubdeckCount": 0,
                "duplicatePrimaryAssignmentCount": 0,
                "unknownCuratedLabelCount": 0,
                "trackCount": 5,
                "familyCount": 20,
                "secondaryFacetCount": 12,
                "familyCardOccurrenceCount": 160,
                "familyPartitionCardCount": 160,
                "sourceOrderPreserved": True,
            },
            audit,
        )
        self.assertEqual(list(range(1, 6)), [item["order"] for item in self.document["tracks"]])
        self.assertEqual(list(range(1, 21)), [item["order"] for item in self.document["families"]])
        self.assertEqual(list(range(1, 13)), [item["order"] for item in self.document["secondaryFacets"]])
        self.assertTrue(all(item["description"] for item in self.document["tracks"]))
        self.assertTrue(all(item["description"] for item in self.document["families"]))
        self.assertTrue(all(item["description"] for item in self.document["secondaryFacets"]))

        pacing = self.taxonomy.assignment("Pacing")
        voice = self.taxonomy.assignment("Voice")
        orientation = self.taxonomy.assignment("Reader orientation")
        self.assertEqual(["Narrative", "Revision & Diagnostics"], pacing["sourceDeckLabels"])
        self.assertEqual(["NAR-026", "REV-018"], pacing["cardIds"])
        self.assertEqual(["Narrative", "Character & Reader Psychology"], voice["sourceDeckLabels"])
        self.assertEqual(["NAR-028", "CHR-021"], voice["cardIds"])
        self.assertEqual(["Narrative", "Revision & Diagnostics"], orientation["sourceDeckLabels"])
        self.assertEqual(["NAR-027", "REV-020"], orientation["cardIds"])
        self.assertIn("explicit origin-writer curation", self.document["truthBoundary"]["curatedNavigation"])
        self.assertIn("No source label", self.document["truthBoundary"]["semanticRewrite"])

    def test_source_manifest_and_entry_digests_are_replayable_and_frozen(self):
        source = self.document["sourceManifest"]
        exact_labels = list(dict.fromkeys(row["Subdeck"] for row in self.rows))
        source_projection = [
            {
                "cardOrdinal": index,
                "catalogRowNumber": index + 1,
                "cardId": row["Card ID"],
                "cardName": row["Card Name"],
                "sourceDeckLabel": row["Deck"],
                "exactSubdeckLabel": row["Subdeck"],
            }
            for index, row in enumerate(self.rows, start=1)
        ]
        self.assertEqual(_digest(exact_labels), source["exactSubdeckSequenceSha256"])
        self.assertEqual(_digest(source_projection), source["cardProjectionSha256"])
        self.assertEqual("2026-07-13T09:45:00Z", TAXONOMY_REVIEWED_AT)
        self.assertEqual(TAXONOMY_REVIEWED_AT, self.document["reviewedAt"])
        self.assertEqual(TAXONOMY_REVIEWED_AT, self.document["curation"]["reviewedAt"])
        self.assertEqual(
            {TAXONOMY_REVIEWED_AT},
            {item["curatedAt"] for item in self.document["assignments"]},
        )
        self.assertEqual(
            _digest(_without_digest(source, "manifestSha256")),
            source["manifestSha256"],
        )
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, self.document["taxonomySha256"])

        replay = self.taxonomy.assert_replay()
        self.assertTrue(replay["entryDigestsValid"])
        self.assertTrue(replay["membershipAuditValid"])
        self.assertTrue(replay["documentMatchesRebuild"])
        self.assertTrue(replay["deterministic"])

    def test_tampering_fails_replay_even_if_outer_digest_is_recomputed(self):
        changed = self.taxonomy.document()
        changed["assignments"][0]["primaryFamilyId"] = changed["families"][1]["familyId"]
        changed["assignments"][0]["assignmentSha256"] = _digest(
            _without_digest(changed["assignments"][0], "assignmentSha256")
        )
        changed["taxonomySha256"] = _digest(_without_digest(changed, "taxonomySha256"))
        replay = self.taxonomy.replay(changed)
        self.assertTrue(replay["entryDigestsValid"])
        self.assertFalse(replay["membershipAuditValid"])
        self.assertFalse(replay["documentMatchesRebuild"])
        self.assertFalse(replay["deterministic"])
        with self.assertRaises(SubdeckTaxonomyError) as caught:
            self.taxonomy.assert_replay(changed)
        self.assertEqual("subdeck_taxonomy_replay_failed", caught.exception.code)

    def test_exact_lookup_has_no_normalization_fuzzy_or_copy_mutation(self):
        pacing = self.taxonomy.assignment("Pacing")
        pacing["cardIds"].clear()
        self.assertEqual(["NAR-026", "REV-018"], self.taxonomy.assignment("Pacing")["cardIds"])
        with self.assertRaises(SubdeckTaxonomyError) as caught:
            self.taxonomy.assignment("pacing")
        self.assertEqual("subdeck_taxonomy_label_unknown", caught.exception.code)
        with self.assertRaises(SubdeckTaxonomyError):
            self.taxonomy.family("wlearnfam-does-not-exist")
        with self.assertRaises(SubdeckTaxonomyError):
            self.taxonomy.card_mapping("NAR-999")

    def test_source_drift_fails_closed_without_custody_path_leakage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "source"
            root.mkdir()
            shutil.copy2(CATALOG, root / CATALOG_FILE_NAME)
            changed = root / CATALOG_FILE_NAME
            changed.write_bytes(changed.read_bytes() + b"\n")
            with self.assertRaises(SubdeckTaxonomyError) as caught:
                SubdeckTaxonomy(root)
            payload = json.dumps(caught.exception.to_dict())
        self.assertEqual("subdeck_taxonomy_source_drift", caught.exception.code)
        self.assertEqual(CATALOG_FILE_NAME, caught.exception.details["fileName"])
        self.assertNotIn(str(root), payload)
        self.assertNotIn("/Users/", payload)

    def test_public_document_is_path_safe_and_marks_origin_writer_boundary(self):
        serialized = json.dumps(self.document, ensure_ascii=False)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), serialized)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn("file://", serialized)
        self.assertIn("Hapa Wisdom Studio retains authoring custody", self.document["truthBoundary"]["consumerBoundary"])
        self.assertIn("Hapa Anvil", self.document["truthBoundary"]["consumerBoundary"])
        self.assertEqual("agent-assisted-origin-writer-curation", self.document["curation"]["curatorType"])

    def test_schemas_are_closed_and_pin_counts_and_digests(self):
        schemas = {
            name: json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            for name in SCHEMA_NAMES
        }
        for schema in schemas.values():
            assert_closed_objects(self, schema)
        taxonomy = schemas["subdeck-learning-taxonomy.schema.json"]
        replay = schemas["subdeck-learning-taxonomy-replay.schema.json"]
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, taxonomy["properties"]["taxonomySha256"]["const"])
        self.assertEqual(140, taxonomy["properties"]["assignments"]["minItems"])
        self.assertEqual(160, taxonomy["properties"]["cardMappings"]["minItems"])
        self.assertEqual(20, taxonomy["properties"]["families"]["minItems"])
        self.assertEqual(12, taxonomy["properties"]["secondaryFacets"]["minItems"])
        self.assertEqual(
            self.document["sourceManifest"]["manifestSha256"],
            taxonomy["$defs"]["sourceManifest"]["properties"]["manifestSha256"]["const"],
        )
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, replay["properties"]["pinnedTaxonomySha256"]["const"])


if __name__ == "__main__":
    unittest.main()
