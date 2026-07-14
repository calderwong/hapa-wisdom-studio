from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database, json_dump, json_load
from hapa_wisdom_studio.tag_registry import (
    ACRONYM_LONG_FORM_ALIASES,
    CATALOG_FILE_NAME,
    DEFAULT_SOURCE_ROOT,
    EXPECTED_REGISTRY_SHA256,
    SOURCE_INFLECTION_REDIRECTS,
    TagRegistry,
    TagRegistryError,
    normalize_tag,
    split_tag_values,
)


ROOT = Path(__file__).resolve().parent.parent
CATALOG = DEFAULT_SOURCE_ROOT / CATALOG_FILE_NAME
SCHEMA_NAMES = (
    "tag-registry.schema.json",
    "tag-registry-replay.schema.json",
    "tag-resolution.schema.json",
    "card-tag-projection.schema.json",
)


def canonical_row(row: dict[str, str]) -> dict[str, str]:
    return {key: (value or "").strip() for key, value in row.items()}


class TagRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = TagRegistry()
        cls.document = cls.registry.document()
        with CATALOG.open(encoding="utf-8-sig", newline="") as handle:
            cls.rows = [canonical_row(row) for row in csv.DictReader(handle)]

    def test_source_count_is_387_but_canonical_count_truthfully_reduces_to_383(self):
        source_mentions = [
            tag for row in self.rows for tag in split_tag_values(row["Group Tags"])
        ]
        source_counts = Counter(source_mentions)
        source_forms = [
            form["sourceText"]
            for tag in self.document["tags"]
            for form in tag["sourceForms"]
        ]
        locators = [
            locator
            for tag in self.document["tags"]
            for form in tag["sourceForms"]
            for locator in form["locators"]
        ]
        audit = self.document["countAudit"]

        self.assertEqual(160, len(self.rows))
        self.assertEqual(906, len(source_mentions))
        self.assertEqual(387, len(source_counts))
        self.assertEqual(247, sum(count == 1 for count in source_counts.values()))
        self.assertEqual(sorted(source_counts), sorted(source_forms))
        self.assertEqual(906, len(locators))
        self.assertEqual(383, len(self.document["tags"]))
        self.assertEqual(242, sum(tag["mentionCount"] == 1 for tag in self.document["tags"]))
        self.assertEqual(5, len(self.document["categories"]))
        self.assertEqual(140, len(self.document["families"]))
        self.assertEqual(
            {
                "cardCount": 160,
                "sourceMentionCount": 906,
                "sourceUniqueLabelCount": 387,
                "sourceSingletonLabelCount": 247,
                "canonicalTagCount": 383,
                "canonicalSingletonTagCount": 242,
                "sourceInflectionRedirectCount": 4,
                "curatorLongFormAliasCount": 12,
                "aliasRecordCount": 16,
                "categoryCount": 5,
                "sourceSubdeckLabelCount": 140,
                "familyProjectionCount": 140,
                "claimed387Status": "verified-as-exact-source-label-count-not-canonical-concept-count",
            },
            audit,
        )
        self.assertIn("387 exact Group Tags labels", self.document["truthBoundary"])
        self.assertIn("383 canonical tags", self.document["truthBoundary"])

    def test_plural_case_and_acronym_aliases_resolve_without_fuzzy_fallback(self):
        for source_alias, canonical in SOURCE_INFLECTION_REDIRECTS.items():
            resolved = self.registry.resolve(source_alias.upper())
            self.assertEqual("resolved", resolved["status"])
            self.assertEqual(f"wtag-{normalize_tag(canonical)}", resolved["canonicalTagId"])
            self.assertEqual("alias-redirect", resolved["resolutionBasis"])
            entry = self.registry.get(resolved["canonicalTagId"])
            self.assertEqual(
                {canonical, source_alias},
                {form["sourceText"] for form in entry["sourceForms"]},
            )
            self.assertTrue(all(form["locators"] for form in entry["sourceForms"]))

        self.assertEqual("wtag-pov", self.registry.resolve("pOv")["canonicalTagId"])
        self.assertEqual("wtag-pov", self.registry.resolve("point-of-view")["canonicalTagId"])
        self.assertEqual("wtag-npc", self.registry.resolve("non player character")["canonicalTagId"])
        self.assertEqual("wtag-ai-agent", self.registry.resolve("Artificial Intelligence Agent")["canonicalTagId"])
        self.assertEqual("wtag-mbti", self.registry.resolve("myers briggs type indicator")["canonicalTagId"])
        self.assertEqual(12, len(ACRONYM_LONG_FORM_ALIASES))
        self.assertEqual(
            "wtag-pov",
            self.registry.alias("wtagalias-point-of-view")["targetTagId"],
        )

        unknown = self.registry.resolve("diagnostics")
        self.assertEqual("unknown", unknown["status"])
        self.assertEqual([], unknown["candidateTagIds"])
        self.assertEqual("forbidden", self.document["normalizationPolicy"]["stemming"])

    def test_every_source_locator_replays_to_exact_csv_row_field_and_digest(self):
        by_row = {index: row for index, row in enumerate(self.rows, start=2)}
        seen_locator_ids: set[str] = set()
        reconstructed: list[tuple[int, int, str]] = []
        for tag in self.document["tags"]:
            for form in tag["sourceForms"]:
                self.assertEqual(
                    hashlib.sha256(form["sourceText"].encode()).hexdigest(),
                    form["sourceTextSha256"],
                )
                for locator in form["locators"]:
                    row = by_row[locator["catalogRowNumber"]]
                    source_tags = split_tag_values(row["Group Tags"])
                    exact = source_tags[locator["sourceTagOrdinal"] - 1]
                    expected_row_digest = hashlib.sha256(json_dump(row).encode()).hexdigest()
                    self.assertEqual(row["Card ID"], locator["cardId"])
                    self.assertEqual("Group Tags", locator["catalogField"])
                    self.assertEqual(exact, locator["sourceTagText"])
                    self.assertEqual(form["sourceText"], exact)
                    self.assertEqual(hashlib.sha256(exact.encode()).hexdigest(), locator["sourceTagSha256"])
                    self.assertEqual(expected_row_digest, locator["catalogRowSha256"])
                    self.assertEqual("exact-catalog-field-item", locator["truthStatus"])
                    self.assertTrue(locator["citationUri"].startswith("hapa-cite://"))
                    self.assertEqual(locator, self.registry.locator(locator["locatorId"]))
                    self.assertNotIn(locator["locatorId"], seen_locator_ids)
                    seen_locator_ids.add(locator["locatorId"])
                    reconstructed.append((locator["catalogRowNumber"], locator["sourceTagOrdinal"], exact))
        expected = [
            (row_number, ordinal, tag)
            for row_number, row in enumerate(self.rows, start=2)
            for ordinal, tag in enumerate(split_tag_values(row["Group Tags"]), start=1)
        ]
        self.assertEqual(expected, sorted(reconstructed))

    def test_registry_is_digest_pinned_copy_isolated_and_deterministically_replayable(self):
        self.assertEqual(EXPECTED_REGISTRY_SHA256, self.document["registrySha256"])
        replay = self.registry.assert_replay()
        self.assertTrue(replay["deterministic"])
        self.assertTrue(replay["entryDigestsValid"])
        self.assertTrue(replay["aliasDigestsValid"])

        mutated = self.registry.document()
        mutated["tags"][0]["canonicalLabel"] = "silently changed"
        failed = self.registry.replay(mutated)
        self.assertFalse(failed["deterministic"])
        self.assertFalse(failed["entryDigestsValid"])
        self.assertFalse(failed["documentMatchesRebuild"])
        with self.assertRaises(TagRegistryError) as caught:
            self.registry.assert_replay(mutated)
        self.assertEqual("tag_registry_replay_failed", caught.exception.code)
        self.assertNotEqual("silently changed", self.registry.get("wtag-affect")["canonicalLabel"])

        isolated = self.registry.get("wtag-clue")
        isolated["sourceForms"].clear()
        self.assertEqual(2, len(self.registry.get("wtag-clue")["sourceForms"]))

    def test_collision_and_family_projection_report_ambiguity_instead_of_hiding_it(self):
        audit = self.document["collisionAudit"]
        self.assertEqual(0, audit["normalizedSourceKeyCollisionCount"])
        self.assertEqual(0, audit["canonicalIdCollisionCount"])
        self.assertEqual(0, audit["aliasKeyCollisionCount"])
        self.assertEqual(0, audit["ambiguousLookupKeyCount"])
        self.assertEqual(4, audit["intentionalInflectionMergeCount"])
        self.assertEqual(
            set(SOURCE_INFLECTION_REDIRECTS),
            {item["sourceAlias"] for item in audit["intentionalInflectionMerges"]},
        )

        pacing = self.registry.family("wtagfam-pacing")
        voice = self.registry.family("wtagfam-voice")
        self.assertEqual(2, len(pacing["categoryIds"]))
        self.assertEqual(2, len(voice["categoryIds"]))
        self.assertEqual(
            "exact-catalog-subdeck-projection-not-curated-family-taxonomy",
            pacing["truthStatus"],
        )

        pov_search = self.registry.search("point of view")
        self.assertEqual(1, pov_search["total"])
        self.assertEqual("wtag-pov", pov_search["items"][0]["tagId"])
        narrative_voice = self.registry.search(
            "voice", category_id="wtagcat-narrative", family_id="wtagfam-voice"
        )
        self.assertEqual(["wtag-voice"], [item["tagId"] for item in narrative_voice["items"]])

    def test_public_document_and_ids_are_path_safe_and_never_leak_custody_root(self):
        serialized = json.dumps(self.document, ensure_ascii=False)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), serialized)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn("file://", serialized)
        self.assertEqual(
            "forbidden-in-public-or-model-facing-payloads",
            self.document["privacy"]["absoluteCustodyPaths"],
        )
        self.assertRegex(self.document["source"]["custodyFileName"], r"^[^/]+$")
        for tag in self.document["tags"]:
            self.assertRegex(tag["tagId"], r"^wtag-[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertRegex(tag["pathSegment"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertEqual(f"hapa-tag://wisdom/{tag['tagId']}", tag["publicUri"])
        for alias in self.document["aliases"]:
            self.assertRegex(alias["aliasId"], r"^wtagalias-[a-z0-9]+(?:-[a-z0-9]+)*$")

    def test_source_drift_fails_closed_without_returning_the_private_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "source"
            root.mkdir()
            shutil.copy2(CATALOG, root / CATALOG_FILE_NAME)
            changed = root / CATALOG_FILE_NAME
            changed.write_bytes(changed.read_bytes() + b"\n")
            with self.assertRaises(TagRegistryError) as caught:
                TagRegistry(root)
        self.assertEqual("tag_registry_source_drift", caught.exception.code)
        self.assertEqual(CATALOG_FILE_NAME, caught.exception.details["fileName"])
        self.assertNotIn(str(root), json.dumps(caught.exception.to_dict()))
        self.assertNotIn("/Users/", json.dumps(caught.exception.to_dict()))

    def test_card_import_embeds_exact_source_text_and_canonical_facet_ids_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                imported = catalog.import_csv(CATALOG, "test:tag-curator")
                self.assertEqual((160, 0, 0), (imported["imported"], imported["revised"], imported["unchanged"]))
                self.assertEqual(EXPECTED_REGISTRY_SHA256, imported["tagRegistry"]["registrySha256"])
                self.assertEqual(387, imported["tagRegistry"]["sourceUniqueLabelCount"])
                self.assertEqual(383, imported["tagRegistry"]["canonicalTagCount"])

                cards = catalog.list(limit=1000)
                self.assertEqual(160, len(cards))
                for card in cards:
                    projection = card["activation"]["tagRegistry"]
                    self.assertEqual(card["activation"]["tags"], projection["sourceTags"])
                    self.assertEqual(
                        projection["canonicalTagIds"],
                        list(dict.fromkeys(ref["tagId"] for ref in projection["references"])),
                    )
                    self.assertTrue(all(ref["citationUri"].startswith("hapa-cite://") for ref in projection["references"]))
                    self.assertNotIn("/Users/", json.dumps(projection))
                self.assertEqual(["wtag-clue"], [
                    ref["tagId"]
                    for ref in catalog.get("GEN-013")["activation"]["tagRegistry"]["references"]
                    if ref["sourceTagText"] == "clues"
                ])
                self.assertTrue(catalog.validate()["ok"])

                repeated = catalog.import_csv(CATALOG, "test:tag-curator")
                self.assertEqual((160, 0), (repeated["unchanged"], repeated["revised"]))
                self.assertEqual(160, len(db.all("SELECT id FROM card_revisions")))
                self.assertTrue(all(
                    json_load(item["payload_json"])["tagRegistrySha256"] == EXPECTED_REGISTRY_SHA256
                    for item in db.all("SELECT payload_json FROM events WHERE aggregate_type='wisdom-card'")
                ))
            finally:
                db.close()

    def test_projection_migration_appends_a_revision_and_never_rewrites_history(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "cards.sqlite3")
            try:
                catalog = CardCatalog(db)
                catalog.import_csv(CATALOG, "test:tag-curator")
                before = catalog.get("NAR-001")
                first_revision_id = before["revision"]["revisionId"]
                first_payload = db.one(
                    "SELECT payload_json FROM card_revisions WHERE id=?", (first_revision_id,)
                )["payload_json"]
                db.connection.execute(
                    "UPDATE cards SET source_digest=? WHERE id=?", ("legacy-tag-projection", "NAR-001")
                )
                db.connection.commit()

                migrated = catalog.import_csv(CATALOG, "test:tag-curator")
                self.assertEqual((159, 1), (migrated["unchanged"], migrated["revised"]))
                after = catalog.get("NAR-001")
                self.assertEqual(2, len(after["history"]))
                self.assertEqual(first_revision_id, after["revision"]["parentRevisionId"])
                self.assertEqual(first_payload, db.one(
                    "SELECT payload_json FROM card_revisions WHERE id=?", (first_revision_id,)
                )["payload_json"])
                with self.assertRaises(sqlite3.DatabaseError):
                    db.connection.execute(
                        "UPDATE card_revisions SET reason='rewritten' WHERE id=?", (first_revision_id,)
                    )
            finally:
                db.close()

    def test_new_public_schemas_are_closed_and_pin_the_same_counts_and_digest(self):
        schemas = {
            name: json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            for name in SCHEMA_NAMES
        }
        registry = schemas["tag-registry.schema.json"]
        self.assertFalse(registry["additionalProperties"])
        self.assertEqual(383, registry["properties"]["tags"]["minItems"])
        self.assertEqual(140, registry["properties"]["families"]["minItems"])
        self.assertEqual(
            EXPECTED_REGISTRY_SHA256,
            registry["properties"]["registrySha256"]["const"],
        )
        self.assertEqual(
            387,
            registry["$defs"]["countAudit"]["properties"]["sourceUniqueLabelCount"]["const"],
        )
        self.assertEqual(
            "hapa.wisdom-tag-registry-replay.v1",
            schemas["tag-registry-replay.schema.json"]["properties"]["schemaVersion"]["const"],
        )
        self.assertEqual(
            "hapa.wisdom-tag-resolution.v1",
            schemas["tag-resolution.schema.json"]["properties"]["schemaVersion"]["const"],
        )
        self.assertEqual(
            "hapa.card-tag-projection.v1",
            schemas["card-tag-projection.schema.json"]["properties"]["schemaVersion"]["const"],
        )

        def assert_closed_objects(node: object, path: str = "schema") -> None:
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(
                        False,
                        node.get("additionalProperties"),
                        f"{path} is not a closed object schema",
                    )
                for key, value in node.items():
                    assert_closed_objects(value, f"{path}.{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    assert_closed_objects(value, f"{path}[{index}]")

        for name, schema in schemas.items():
            assert_closed_objects(schema, name)

        wisdom = json.loads((ROOT / "schemas" / "wisdom-card.schema.json").read_text())
        activation = wisdom["properties"]["activation"]
        self.assertIn("tagRegistry", activation["required"])
        self.assertEqual(
            "https://hapa.ai/schemas/hapa.card-tag-projection.v1.json",
            activation["properties"]["tagRegistry"]["$ref"],
        )


if __name__ == "__main__":
    unittest.main()
