import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyError, UNIT_TYPES
from hapa_wisdom_studio.story import StoryStudio, word_count


MANUSCRIPT = """# Part One

# Chapter One

Mara crossed the harbor before dawn. Ivo waited by the gate.

Mara stopped beneath the clock. Then the rain began.

***

Ivo found the broken compass. He followed Mara into the old city.
"""


class HierarchyCoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "hierarchy.sqlite3"
        self.db = Database(self.db_path)
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Harbor Book")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def _identity_map(manifest):
        return {
            (unit["type"], unit["startOffset"], unit["endOffset"], unit["contentDigest"]): unit["unitId"]
            for unit in manifest["units"]
        }

    def test_stable_hierarchical_ids_survive_unchanged_reimport(self):
        first_ingest = self.studio.ingest_text(self.project["id"], MANUSCRIPT, "harbor.md")
        first = self.studio.hierarchy_manifest(
            self.project["id"], first_ingest["manuscriptVersionId"], include_history=True
        )
        second_ingest = self.studio.ingest_text(self.project["id"], MANUSCRIPT, "renamed-source.md")
        second = self.studio.hierarchy_manifest(
            self.project["id"], second_ingest["manuscriptVersionId"], include_history=True
        )

        self.assertNotEqual(first["manifestId"], second["manifestId"])
        self.assertNotEqual(first["manuscriptVersionId"], second["manuscriptVersionId"])
        self.assertEqual(self._identity_map(first), self._identity_map(second))
        self.assertEqual(set(UNIT_TYPES), {unit_type for unit_type, count in first["counts"].items() if count})
        self.assertEqual(len(first["units"]), len({unit["unitId"] for unit in first["units"]}))
        self.assertTrue(first["replay"]["verified"])
        self.assertEqual(first["projectionDigest"], first["replay"]["headDigest"])
        for boundary in first["boundaries"]:
            source = MANUSCRIPT[boundary["startOffset"]:boundary["endOffset"]]
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), boundary["contentDigest"])
            self.assertEqual(boundary["unitId"], boundary["path"][-1])

    def test_split_merge_corrections_append_and_replay(self):
        self.studio.ingest_text(self.project["id"], MANUSCRIPT, "harbor.md")
        base = self.studio.hierarchy_manifest(self.project["id"], include_history=True)
        scene = next(
            unit for unit in base["units"]
            if unit["type"] == "scene"
            and len([child for child in base["units"] if child["parentUnitId"] == unit["unitId"] and child["type"] == "beat"]) >= 2
        )
        beats = sorted(
            [child for child in base["units"] if child["parentUnitId"] == scene["unitId"] and child["type"] == "beat"],
            key=lambda child: child["startOffset"],
        )
        split = self.studio.correct_hierarchy(self.project["id"], {
            "operation": "split",
            "unitId": scene["unitId"],
            "offset": beats[1]["startOffset"],
            "offsetBasis": "manuscript",
            "reason": "The second paragraph begins a new scene.",
            "expectedProjectionDigest": base["projectionDigest"],
        }, actor_id="human:test")
        self.assertEqual(1, split["replay"]["correctionCount"])
        self.assertEqual("split", split["appendedCorrection"]["operation"])
        self.assertNotIn(scene["unitId"], {unit["unitId"] for unit in split["units"]})
        replacements = split["appendedCorrection"]["replacementUnits"]
        self.assertEqual(2, len(replacements))

        merged = self.studio.correct_hierarchy(self.project["id"], {
            "operation": "merge",
            "unitIds": [unit["unitId"] for unit in replacements],
            "reason": "Review restored the original scene boundary.",
            "expectedProjectionDigest": split["projectionDigest"],
        }, actor_id="human:test")
        self.assertEqual(2, merged["replay"]["correctionCount"])
        self.assertEqual("merge", merged["appendedCorrection"]["operation"])
        replayed = self.studio.hierarchy_manifest(self.project["id"], include_history=True)
        self.assertEqual(merged["projectionDigest"], replayed["projectionDigest"])
        self.assertEqual(["split", "merge"], [item["operation"] for item in replayed["corrections"]])
        self.assertEqual(2, self.db.counts()["hierarchy_corrections"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE hierarchy_corrections SET reason='rewritten' WHERE manifest_id=?",
                (base["manifestId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM hierarchy_manifests WHERE id=?", (base["manifestId"],)
            )
        self.db.connection.rollback()

    def test_stale_or_crossing_split_appends_nothing(self):
        self.studio.ingest_text(self.project["id"], MANUSCRIPT, "harbor.md")
        base = self.studio.hierarchy_manifest(self.project["id"])
        scene = next(unit for unit in base["units"] if unit["type"] == "scene")
        span = next(unit for unit in base["units"] if unit["type"] == "span" and scene["startOffset"] <= unit["startOffset"] < scene["endOffset"])
        before = self.db.counts()["hierarchy_corrections"]
        with self.assertRaises(HierarchyError):
            self.studio.correct_hierarchy(self.project["id"], {
                "operation": "split",
                "unitId": scene["unitId"],
                "offset": span["startOffset"] + 1,
                "offsetBasis": "manuscript",
                "expectedProjectionDigest": "0" * 64,
            })
        self.assertEqual(before, self.db.counts()["hierarchy_corrections"])

    def test_pre_v3_manuscript_is_backfilled_once(self):
        legacy_project = "project-legacy"
        document_id = "doc-legacy"
        version_id = "msv-legacy"
        chunk_id = "chunk-legacy"
        content = "# Chapter One\n\nLegacy prose remains inspectable."
        digest = hashlib.sha256(content.encode()).hexdigest()
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO projects(id,name,kind,status,constitution_json,current_manuscript_version_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (legacy_project, "Legacy", "novel", "active", json_dump({}), version_id, now, now),
            )
            cx.execute(
                "INSERT INTO source_documents(id,project_id,source_name,media_type,content_digest,byte_count,word_count,imported_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (document_id, legacy_project, "legacy.md", "text/markdown", digest, len(content.encode()), word_count(content), "legacy", now),
            )
            cx.execute(
                "INSERT INTO manuscript_versions(id,project_id,source_document_id,branch_name,content,content_digest,word_count,change_summary,created_by,accepted,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (version_id, legacy_project, document_id, "main", content, digest, word_count(content), "legacy import", "legacy", 1, now),
            )
            cx.execute(
                "INSERT INTO chunks(id,project_id,manuscript_version_id,ordinal,unit_type,title,content,content_digest,start_offset,end_offset,word_count,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (chunk_id, legacy_project, version_id, 1, "chapter", "Chapter One", content, digest, 0, len(content), word_count(content), now),
            )

        first = self.studio.hierarchy_manifest(legacy_project, include_history=True)
        second = self.studio.hierarchy_manifest(legacy_project, include_history=True)
        self.assertEqual(first["manifestId"], second["manifestId"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS count FROM hierarchy_manifests WHERE project_id=?", (legacy_project,))["count"])
        self.assertIn(chunk_id, first["units"][0]["sourceChunkIds"])
        parsed_events = self.db.one(
            "SELECT COUNT(*) AS count FROM events WHERE event_type='hierarchy.parsed' AND aggregate_id=?",
            (first["manifestId"],),
        )
        self.assertEqual(1, parsed_events["count"])


class HierarchyCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "hierarchy-cli.sqlite3"
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            self.project = studio.create_project("CLI Hierarchy")
            studio.ingest_text(self.project["id"], MANUSCRIPT, "cli.md")

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, status)
        return json.loads(output.getvalue())

    def test_cli_inspects_and_corrects_same_manifest(self):
        manifest = self.invoke("hierarchy", self.project["id"], "--history")
        scene = next(
            unit for unit in manifest["units"]
            if unit["type"] == "scene"
            and len([child for child in manifest["units"] if child["parentUnitId"] == unit["unitId"] and child["type"] == "beat"]) >= 2
        )
        beats = sorted(
            [child for child in manifest["units"] if child["parentUnitId"] == scene["unitId"] and child["type"] == "beat"],
            key=lambda child: child["startOffset"],
        )
        revised = self.invoke(
            "hierarchy-correct", self.project["id"], "split",
            "--unit", scene["unitId"],
            "--offset", str(beats[1]["startOffset"]),
            "--offset-basis", "manuscript",
            "--expected-digest", manifest["projectionDigest"],
            "--reason", "CLI split",
        )
        self.assertEqual(manifest["manifestId"], revised["manifestId"])
        self.assertEqual("split", revised["appendedCorrection"]["operation"])
        self.assertEqual(1, revised["replay"]["correctionCount"])


if __name__ == "__main__":
    unittest.main()
