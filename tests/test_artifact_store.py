from __future__ import annotations

import copy
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from hapa_wisdom_studio.artifact_store import (
    ArtifactStoreError,
    ArtifactStoreIntegrityError,
    ArtifactStoreOwnershipError,
    ContentArtifactStore,
    validate_artifact_reference,
)
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio


class ContentArtifactStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "studio.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Artifact Store")
        self.other_project = self.studio.create_project("Other Project")
        self.store = ContentArtifactStore(self.db, self.root / "artifacts")

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def snapshot(self, project_id: str, text: str, **options):
        return self.store.put_text(
            project_id,
            text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=project_id,
            relation=options.pop("relation", "snapshot"),
            **options,
        )

    @staticmethod
    def reference(result):
        return result["reference"]

    def copy_project_identity(self, source: Database, target: Database, project_id: str) -> None:
        row = source.one("SELECT * FROM projects WHERE id=?", (project_id,))
        assert row is not None
        target.connection.execute(
            """INSERT INTO projects(
               id,name,kind,status,constitution_json,current_manuscript_version_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                row["id"], row["name"], row["kind"], row["status"], row["constitution_json"],
                None, row["created_at"], row["updated_at"],
            ),
        )
        target.connection.commit()

    def test_sha256_deduplicates_bytes_but_keeps_project_scoped_references(self):
        text = "# Chapter One\n\nMara keeps the impossible promise."
        first = self.snapshot(self.project["id"], text, reference_id="aref-dedupe-one")
        second = self.snapshot(
            self.project["id"], text, reference_id="aref-dedupe-two", relation="accepted-head"
        )
        third = self.snapshot(self.other_project["id"], text, reference_id="aref-dedupe-three")

        self.assertFalse(first["deduplicated"])
        self.assertTrue(second["deduplicated"])
        self.assertTrue(third["deduplicated"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM content_artifact_blobs")["n"])
        self.assertEqual(3, self.db.one("SELECT COUNT(*) AS n FROM content_artifact_references")["n"])
        self.assertEqual(text, self.store.read_text(self.project["id"], "aref-dedupe-one"))
        with self.assertRaises(ArtifactStoreOwnershipError):
            self.store.read_text(self.other_project["id"], "aref-dedupe-one")

        event = self.db.one(
            "SELECT payload_json FROM events WHERE aggregate_id=?", ("aref-dedupe-one",)
        )
        self.assertIsNotNone(event)
        self.assertNotIn(text, event["payload_json"])
        self.assertFalse(json.loads(event["payload_json"])["contentInline"])

    def test_explicit_reference_id_is_idempotent_and_conflicts_fail_closed(self):
        first = self.snapshot(
            self.project["id"],
            "The first stable snapshot.",
            reference_id="aref-stable-request",
            actor_id="human:test",
        )
        replay = self.snapshot(
            self.project["id"],
            "The first stable snapshot.",
            reference_id="aref-stable-request",
            actor_id="human:test",
        )
        self.assertTrue(replay["idempotentReplay"])
        self.assertEqual(first["reference"], replay["reference"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM content_artifact_references")["n"])
        with self.assertRaisesRegex(ArtifactStoreError, "different immutable content"):
            self.snapshot(
                self.project["id"],
                "A conflicting snapshot.",
                reference_id="aref-stable-request",
                actor_id="human:test",
            )
        self.assertEqual(1, self.db.counts()["content_artifact_blobs"])
        self.assertEqual(1, self.db.counts()["content_artifact_references"])

    def test_owner_binding_and_metadata_paths_cannot_cross_projects(self):
        ingest = self.studio.ingest_text(self.other_project["id"], "# Other\n\nPrivate text.", "other.md")
        with self.assertRaises(ArtifactStoreOwnershipError):
            self.store.put_text(
                self.project["id"],
                "Attempted cross-project owner binding.",
                artifact_kind="manuscript-snapshot",
                media_type="text/plain",
                owner_type="manuscript-version",
                owner_id=ingest["manuscriptVersionId"],
                relation="snapshot",
            )
        with self.assertRaisesRegex(ArtifactStoreError, "base name"):
            self.snapshot(
                self.project["id"],
                "Safe bytes, unsafe metadata.",
                attributes={"sourceName": "../../private.md"},
            )

    def test_diff_requires_project_owned_base_and_target_snapshots(self):
        base = self.reference(self.snapshot(self.project["id"], "Base manuscript."))
        target = self.reference(self.snapshot(self.project["id"], "Target manuscript."))
        other = self.reference(self.snapshot(self.other_project["id"], "Other private manuscript."))
        diff = self.store.put_text(
            self.project["id"],
            "@@ -1 +1 @@\n-Base manuscript.\n+Target manuscript.",
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project["id"],
            relation="diff",
            attributes={
                "baseArtifactDigest": base["artifact"]["digest"],
                "targetArtifactDigest": target["artifact"]["digest"],
                "changeSummary": "Replace the bounded sentence.",
            },
        )
        self.assertEqual("manuscript-diff", diff["reference"]["classification"]["artifactKind"])
        with self.assertRaisesRegex(ArtifactStoreOwnershipError, "targetArtifactDigest"):
            self.store.put_text(
                self.project["id"],
                "A cross-project diff.",
                artifact_kind="manuscript-diff",
                media_type="text/x-diff",
                owner_type="project",
                owner_id=self.project["id"],
                relation="diff",
                attributes={
                    "baseArtifactDigest": base["artifact"]["digest"],
                    "targetArtifactDigest": other["artifact"]["digest"],
                },
            )

    def test_read_replay_detects_byte_tamper_and_tables_are_append_only(self):
        result = self.snapshot(self.project["id"], "Tamper-evident manuscript.")
        reference = self.reference(result)
        digest = reference["artifact"]["digest"]
        blob = self.db.one("SELECT * FROM content_artifact_blobs WHERE digest=?", (digest,))
        path = self.store.root / blob["storage_relpath"]
        os.chmod(path, 0o600)
        path.write_bytes(b"tampered manuscript bytes")

        with self.assertRaises(ArtifactStoreIntegrityError):
            self.store.read_bytes(self.project["id"], reference["referenceId"])
        report = self.store.verify_project(self.project["id"])
        self.assertFalse(report["valid"])
        self.assertEqual("artifact_store_integrity_failed", report["errors"][0]["code"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE content_artifact_references SET relation='changed' WHERE id=?",
                (reference["referenceId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM content_artifact_blobs WHERE digest=?", (digest,))
        self.db.connection.rollback()

    def test_export_restore_retains_every_reference_and_is_idempotent(self):
        base = self.reference(self.snapshot(self.project["id"], "Base chapter.", reference_id="aref-export-base"))
        target = self.reference(self.snapshot(self.project["id"], "Revised chapter.", reference_id="aref-export-target"))
        self.snapshot(
            self.project["id"],
            "Base chapter.",
            reference_id="aref-export-base-alias",
            relation="context",
        )
        self.store.put_text(
            self.project["id"],
            "@@ -1 +1 @@\n-Base chapter.\n+Revised chapter.",
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project["id"],
            relation="diff",
            reference_id="aref-export-diff",
            attributes={
                "baseArtifactDigest": base["artifact"]["digest"],
                "targetArtifactDigest": target["artifact"]["digest"],
                "annotations": {"pass": "structure"},
            },
        )
        expected = self.store.list_references(self.project["id"])["items"]
        bundle_path = self.root / "project-artifacts.hapa.zip"
        exported = self.store.export_bundle(self.project["id"], bundle_path)
        self.assertEqual(4, exported["referenceCount"])
        self.assertEqual(3, exported["blobCount"])

        restored_db = Database(self.root / "restored.sqlite3")
        try:
            self.copy_project_identity(self.db, restored_db, self.project["id"])
            restored_store = ContentArtifactStore(restored_db, self.root / "restored-artifacts")
            restored = restored_store.restore_bundle(bundle_path)
            self.assertEqual(4, restored["insertedReferences"])
            self.assertEqual(0, restored["replayedReferences"])
            self.assertTrue(restored["verified"])
            self.assertEqual(expected, restored_store.list_references(self.project["id"])["items"])
            replay = restored_store.restore_bundle(bundle_path)
            self.assertTrue(replay["idempotentReplay"])
            self.assertEqual(0, replay["insertedReferences"])
            self.assertEqual(4, replay["replayedReferences"])
            self.assertEqual(3, restored_db.one("SELECT COUNT(*) AS n FROM content_artifact_blobs")["n"])
        finally:
            restored_db.close()

    def test_restore_rejects_traversal_extra_members_without_writing(self):
        self.snapshot(self.project["id"], "Archived manuscript.")
        good = self.root / "good.zip"
        self.store.export_bundle(self.project["id"], good)
        evil = self.root / "evil.zip"
        with zipfile.ZipFile(good, "r") as source, zipfile.ZipFile(evil, "w") as target:
            for info in source.infolist():
                target.writestr(info.filename, source.read(info.filename))
            target.writestr("../escaped.txt", b"must never be extracted")

        restored_db = Database(self.root / "traversal.sqlite3")
        try:
            self.copy_project_identity(self.db, restored_db, self.project["id"])
            restored_store = ContentArtifactStore(restored_db, self.root / "traversal-artifacts")
            with self.assertRaisesRegex(ArtifactStoreError, "traversal"):
                restored_store.restore_bundle(evil)
            self.assertFalse((self.root / "escaped.txt").exists())
            self.assertEqual(0, restored_db.one("SELECT COUNT(*) AS n FROM content_artifact_references")["n"])
        finally:
            restored_db.close()

    def test_restore_rejects_corrupt_blob_before_reference_append(self):
        self.snapshot(self.project["id"], "Archive integrity fixture.")
        good = self.root / "integrity-good.zip"
        self.store.export_bundle(self.project["id"], good)
        bad = self.root / "integrity-bad.zip"
        with zipfile.ZipFile(good, "r") as source:
            manifest = json.loads(source.read("manifest.json"))
            blob_path = manifest["blobs"][0]["path"]
            with zipfile.ZipFile(bad, "w") as target:
                target.writestr("manifest.json", json.dumps(manifest))
                original = source.read(blob_path)
                target.writestr(blob_path, b"X" + original[1:])

        restored_db = Database(self.root / "integrity.sqlite3")
        try:
            self.copy_project_identity(self.db, restored_db, self.project["id"])
            restored_store = ContentArtifactStore(restored_db, self.root / "integrity-artifacts")
            with self.assertRaises(ArtifactStoreIntegrityError):
                restored_store.restore_bundle(bad)
            self.assertEqual(0, restored_db.one("SELECT COUNT(*) AS n FROM content_artifact_references")["n"])
            self.assertEqual(0, restored_db.one("SELECT COUNT(*) AS n FROM content_artifact_blobs")["n"])
        finally:
            restored_db.close()

    def test_store_rejects_symlinked_digest_tree(self):
        symlink_db = Database(self.root / "symlink.sqlite3")
        try:
            studio = StoryStudio(symlink_db)
            project = studio.create_project("Symlink project")
            store_root = self.root / "symlink-artifacts"
            store = ContentArtifactStore(symlink_db, store_root)
            redirected = store_root / "redirected"
            redirected.mkdir()
            (store_root / "sha256").symlink_to(redirected, target_is_directory=True)
            with self.assertRaisesRegex(ArtifactStoreError, "symlink"):
                store.put_text(
                    project["id"],
                    "Bytes must not follow a symlink.",
                    artifact_kind="manuscript-snapshot",
                    media_type="text/plain",
                    owner_type="project",
                    owner_id=project["id"],
                    relation="snapshot",
                )
        finally:
            symlink_db.close()

    def test_reference_and_export_schemas_are_closed_and_parseable(self):
        result = self.snapshot(self.project["id"], "Schema fixture.")
        checked = validate_artifact_reference(result["reference"])
        self.assertEqual(result["reference"], checked)
        changed = copy.deepcopy(checked)
        changed["unexpected"] = True
        with self.assertRaisesRegex(ArtifactStoreError, "closed"):
            validate_artifact_reference(changed)
        for name in ("content-artifact-reference.schema.json", "content-artifact-export.schema.json"):
            schema = json.loads((Path(__file__).parents[1] / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])


if __name__ == "__main__":
    unittest.main()
