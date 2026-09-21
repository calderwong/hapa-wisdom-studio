from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import BranchDiffStore
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.workspace_backup import WorkspaceBackup, WorkspaceBackupError


MANUSCRIPT = """# Chapter One

Mara reaches the harbor gate. The captain asks for the truth, so Mara chooses the old wall.
"""

STORYBOARD = {
    "title": "The Harbor Return",
    "logline": "Mara returns to a city that no longer trusts her.",
    "dramaticQuestion": "Will truth cost Mara belonging?",
    "thematicThroughline": "Belonging without truth becomes exile.",
    "sequenceStrategy": "Each return closes one safe route.",
    "endingPromise": "Mara tells the truth in public.",
    "notes": "Working architecture; not manuscript canon.",
}


class WorkspaceBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database_path = self.root / "source" / "studio.sqlite3"
        self.artifact_root = self.root / "source" / "artifacts"
        self.db = Database(self.database_path)
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Recovery Novel", actor_id="human:test")
        self.ingest = self.studio.ingest_text(
            self.project["id"],
            MANUSCRIPT,
            "harbor.md",
            "/author/manuscripts/harbor.md",
            actor_id="human:test",
        )
        self.head = self.studio.get_project(self.project["id"])["current_manuscript_version_id"]
        self.store = ContentArtifactStore(self.db, self.artifact_root)
        self.reference = self.store.put_text(
            self.project["id"],
            MANUSCRIPT,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project["id"],
            relation="snapshot",
            reference_id="aref-workspace-backup-proof",
            actor_id="human:test",
        )["reference"]
        BranchDiffStore(self.db, self.store)
        self._insert_rejected_head_decision()
        self.board = self.studio.create_storyboard(
            self.project["id"], "main architecture", STORYBOARD, decision_state="rejected"
        )
        self.archive = self.root / "backups" / "workspace.hapa-backup.zip"

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _insert_rejected_head_decision(self) -> None:
        version = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (self.head,))
        record = {
            "decisionId": "head-decision-rejected-proof",
            "projectId": self.project["id"],
            "decision": "reject",
            "resultingHeadVersionId": self.head,
        }
        self.db.connection.execute(
            """INSERT INTO revision_head_decisions(
               id,project_id,sequence,previous_decision_id,previous_decision_digest,
               proposal_type,proposal_id,decision,expected_head_version_id,expected_head_digest,
               resulting_head_version_id,resulting_head_digest,created_version_id,
               record_json,record_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "head-decision-rejected-proof", self.project["id"], 1, None, None,
                "branch-diff", "proposal-rejected-proof", "reject", self.head,
                version["content_digest"], self.head, version["content_digest"], None,
                json_dump(record), "d" * 64, "human:test", "2026-09-20T12:00:00Z",
            ),
        )
        self.db.connection.commit()

    def _create(self) -> dict:
        return WorkspaceBackup(self.database_path, self.artifact_root).create(self.archive)

    def test_fresh_restore_preserves_heads_rejections_sources_and_artifacts(self) -> None:
        created = self._create()
        self.assertTrue(created["verified"])
        self.assertEqual(1, created["custody"]["acceptedHeadPointers"])
        self.assertEqual(1, created["custody"]["rejectedHeadDecisions"])
        self.assertEqual(1, created["custody"]["sourcePathPointers"])
        self.assertEqual(1, created["custody"]["artifactReferences"])

        target_database = self.root / "fresh" / "studio.sqlite3"
        target_artifacts = self.root / "fresh" / "artifacts"
        restored = WorkspaceBackup.restore(self.archive, target_database, target_artifacts)
        self.assertTrue(restored["verified"])
        self.assertEqual(created["custody"], restored["custody"])

        restored_db = Database(target_database)
        try:
            self.assertEqual(
                self.head,
                restored_db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],))["current_manuscript_version_id"],
            )
            self.assertEqual(
                "/author/manuscripts/harbor.md",
                restored_db.one("SELECT source_path FROM source_documents WHERE project_id=?", (self.project["id"],))["source_path"],
            )
            self.assertEqual(
                "reject",
                restored_db.one("SELECT decision FROM revision_head_decisions WHERE id='head-decision-rejected-proof'")["decision"],
            )
            restored_store = ContentArtifactStore(restored_db, target_artifacts)
            self.assertTrue(restored_store.verify_project(self.project["id"])["valid"])
            self.assertEqual(
                MANUSCRIPT,
                restored_store.read_text(self.project["id"], self.reference["referenceId"]),
            )
        finally:
            restored_db.close()

    def test_corrupt_archive_is_reported_before_any_restore_write(self) -> None:
        self._create()
        corrupt = self.root / "corrupt.hapa-backup.zip"
        with zipfile.ZipFile(self.archive, "r") as source, zipfile.ZipFile(corrupt, "w") as target:
            for info in source.infolist():
                payload = source.read(info.filename)
                if info.filename.startswith("artifacts/"):
                    payload += b"corrupt"
                target.writestr(info.filename, payload)
        with self.assertRaises(WorkspaceBackupError) as caught:
            WorkspaceBackup.restore(
                corrupt,
                self.root / "must-not-exist" / "studio.sqlite3",
                self.root / "must-not-exist" / "artifacts",
            )
        self.assertEqual("workspace_backup_artifact_corrupt", caught.exception.code)
        self.assertFalse((self.root / "must-not-exist" / "studio.sqlite3").exists())
        self.assertFalse((self.root / "must-not-exist" / "artifacts").exists())

    def test_projection_rebuild_repairs_only_projection_pointer(self) -> None:
        self._create()
        target_database = self.root / "repair" / "studio.sqlite3"
        WorkspaceBackup.restore(self.archive, target_database, self.root / "repair" / "artifacts")
        restored_db = Database(target_database)
        try:
            restored_db.connection.execute(
                "UPDATE story_artifacts SET current_revision_id=NULL WHERE id=?", (self.board["artifactId"],)
            )
            restored_db.connection.commit()
        finally:
            restored_db.close()
        rebuilt = WorkspaceBackup.rebuild_projections(target_database)
        self.assertTrue(rebuilt["ok"])
        storyboard = next(item for item in rebuilt["reports"] if item["kind"] == "storyboard")
        self.assertEqual([self.board["artifactId"]], storyboard["repairedArtifactIds"])
        self.assertTrue(storyboard["manuscriptHeadUnchanged"])
        verify_db = Database(target_database)
        try:
            self.assertEqual(
                self.head,
                verify_db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],))["current_manuscript_version_id"],
            )
        finally:
            verify_db.close()

    def test_cli_drill_emits_complete_truthful_receipt(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            code = cli.main([
                "--db", str(self.database_path), "workspace-backup", "drill",
                str(self.root / "cli-drill"), "--artifact-root", str(self.artifact_root),
            ])
        document = json.loads(output.getvalue())
        self.assertEqual(0, code)
        self.assertTrue(document["ok"])
        self.assertTrue(document["custodyEquivalent"])
        self.assertFalse(document["qualityMeasured"])
        self.assertTrue(document["projectionRebuild"]["health"]["healthy"])


if __name__ == "__main__":
    unittest.main()
