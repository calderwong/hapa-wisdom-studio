from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import BranchDiffStore
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.project_bundle import ProjectBundle, ProjectBundleError
from hapa_wisdom_studio.story import StoryStudio


NOW = "2026-09-20T12:00:00Z"
DIGEST = "a" * 64


class ProjectBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "source" / "studio.sqlite3"
        self.artifacts = self.root / "source" / "artifacts"
        self.db = Database(self.database)
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Portable Novel", actor_id="human:test")
        self.other = self.studio.create_project("Must Stay Private", actor_id="human:test")
        self.ingest = self.studio.ingest_text(
            self.project["id"], "# Chapter One\n\nMara keeps the map.", "portable.md", "/private/portable.md"
        )
        self.studio.ingest_text(
            self.other["id"], "# Other\n\nThis body must not travel.", "other.md", "/private/other.md"
        )
        self.content_store = ContentArtifactStore(self.db, self.artifacts)
        BranchDiffStore(self.db, self.content_store)
        self._seed_cards_and_cases()
        self._seed_accepted_and_rejected_cases()
        self.artifact = self.content_store.put_text(
            self.project["id"],
            "# Chapter One\n\nMara keeps the map.",
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project["id"],
            relation="snapshot",
            reference_id="aref-portable-proof",
        )["reference"]
        self.content_store.put_text(
            self.other["id"],
            "private other bytes",
            artifact_kind="manuscript-snapshot",
            media_type="text/plain",
            owner_type="project",
            owner_id=self.other["id"],
            relation="snapshot",
            reference_id="aref-other-private",
        )
        self.bundle = ProjectBundle(self.database, self.artifacts)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _seed_cards_and_cases(self) -> None:
        with self.db.transaction() as cx:
            for card, revision in (("NAR-007", "card-rev-portable"), ("NAR-999", "card-rev-other")):
                cx.execute(
                    "INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (card, card, "wisdom", "Narrative", "", revision, DIGEST, NOW, NOW),
                )
                cx.execute(
                    "INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (revision, card, 1, None, "{}", "fixture", "human:test", NOW),
                )
            cx.execute(
                "INSERT INTO card_experiences(id,card_id,card_revision_id,project_id,run_id,event_type,context_fingerprint,actor_id,avatar_role,confidence,evidence_json,outcome_json,parent_event_ids_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("experience-portable", "NAR-007", "card-rev-portable", self.project["id"], None, "accepted", DIGEST, "human:test", None, 1.0, "[]", "{}", "[]", NOW),
            )
            cx.execute(
                "INSERT INTO card_experiences(id,card_id,card_revision_id,project_id,run_id,event_type,context_fingerprint,actor_id,avatar_role,confidence,evidence_json,outcome_json,parent_event_ids_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("experience-other", "NAR-999", "card-rev-other", self.other["id"], None, "rejected", DIGEST, "human:test", None, 1.0, "[]", "{}", "[]", NOW),
            )

    def _seed_accepted_and_rejected_cases(self) -> None:
        head = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],))["current_manuscript_version_id"]
        head_digest = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (head,))["content_digest"]
        with self.db.transaction() as cx:
            for sequence, decision in ((1, "accept"), (2, "reject")):
                decision_id = f"portable-{decision}-case"
                record = {"decisionId": decision_id, "projectId": self.project["id"], "decision": decision}
                cx.execute(
                    """INSERT INTO revision_head_decisions(
                       id,project_id,sequence,previous_decision_id,previous_decision_digest,
                       proposal_type,proposal_id,decision,expected_head_version_id,expected_head_digest,
                       resulting_head_version_id,resulting_head_digest,created_version_id,
                       record_json,record_digest,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        decision_id, self.project["id"], sequence,
                        "portable-accept-case" if sequence == 2 else None,
                        "b" * 64 if sequence == 2 else None,
                        "branch-diff", f"portable-proposal-{decision}", decision, head, head_digest,
                        head, head_digest, None, json.dumps(record, sort_keys=True, separators=(",", ":")),
                        ("b" if sequence == 1 else "c") * 64, "human:test", NOW,
                    ),
                )

    def test_private_bundle_is_project_scoped_hashed_and_freshly_restorable(self) -> None:
        archive = self.root / "portable.private.hapa.zip"
        created = self.bundle.create(self.project["id"], archive, scope="private")
        manifest = created["manifest"]
        self.assertTrue(created["verified"])
        self.assertTrue(manifest["scope"]["restoreCapable"])
        self.assertTrue(manifest["scope"]["containsBodies"])
        self.assertTrue(all(item["sha256"] and item["byteCount"] > 0 for item in manifest["members"]))
        self.assertEqual(1, manifest["custody"]["componentCounts"]["projects"])
        self.assertEqual(1, manifest["custody"]["componentCounts"]["cards"])
        self.assertEqual(1, manifest["custody"]["componentCounts"]["cardExperienceEvents"])
        self.assertEqual(1, manifest["custody"]["acceptedHeadDecisionCount"])
        self.assertEqual(1, manifest["custody"]["rejectedHeadDecisionCount"])
        self.assertEqual(2, manifest["custody"]["componentCounts"]["caseRecords"])

        restored_database = self.root / "restored" / "studio.sqlite3"
        restored_artifacts = self.root / "restored" / "artifacts"
        restored = ProjectBundle.restore(archive, restored_database, restored_artifacts)
        self.assertTrue(restored["verified"])
        db = sqlite3.connect(restored_database)
        try:
            self.assertEqual([(self.project["id"],)], db.execute("SELECT id FROM projects").fetchall())
            self.assertEqual([("NAR-007",)], db.execute("SELECT id FROM cards").fetchall())
            self.assertEqual([("experience-portable",)], db.execute("SELECT id FROM card_experiences").fetchall())
            self.assertEqual([("accept",), ("reject",)], db.execute("SELECT decision FROM revision_head_decisions ORDER BY sequence").fetchall())
            self.assertEqual("/private/portable.md", db.execute("SELECT source_path FROM source_documents").fetchone()[0])
        finally:
            db.close()
        store = ContentArtifactStore(Database(restored_database), restored_artifacts)
        try:
            self.assertIn("Mara keeps the map", store.read_text(self.project["id"], "aref-portable-proof"))
        finally:
            store.db.close()

    def test_public_bundle_is_redacted_and_not_restorable(self) -> None:
        archive = self.root / "portable.public.hapa.zip"
        created = self.bundle.create(self.project["id"], archive, scope="public")
        manifest = created["manifest"]
        self.assertFalse(manifest["scope"]["restoreCapable"])
        self.assertFalse(manifest["scope"]["containsBodies"])
        self.assertFalse(manifest["scope"]["containsAbsoluteSourcePaths"])
        self.assertIsNone(manifest["project"]["name"])
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual({"manifest.json", "project-summary.json"}, set(bundle.namelist()))
            payload = bundle.read("project-summary.json").decode("utf-8")
            self.assertNotIn("Mara keeps the map", payload)
            self.assertNotIn("/private/portable.md", payload)
            self.assertNotIn("Must Stay Private", payload)
        with self.assertRaises(ProjectBundleError) as caught:
            ProjectBundle.restore(archive, self.root / "no" / "studio.sqlite3")
        self.assertEqual("project_bundle_restore_forbidden", caught.exception.code)

    def test_shared_card_does_not_pull_another_projects_projectless_run(self) -> None:
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO analysis_runs(
                   id,project_id,mode,status,context_packet_json,selected_cards_json,
                   agent_roster_json,output_json,created_by,created_at,completed_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "run-other-shared-card", self.other["id"], "evaluate", "proposed",
                    "{}", "[]", "[]", "{}", "test", NOW, NOW,
                ),
            )
            cx.execute(
                """INSERT INTO card_run_records(
                   id,run_id,card_id,card_revision_id,role,advocate_id,record_json,sealed_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    "cardrun-other-shared-card", "run-other-shared-card", "NAR-007",
                    "card-rev-portable", "primary", "test", "{}", NOW,
                ),
            )

        archive = self.root / "shared-card.private.hapa.zip"
        created = self.bundle.create(self.project["id"], archive, scope="private")
        self.assertTrue(created["verified"])
        restored = self.root / "shared-card-restored.sqlite3"
        ProjectBundle.restore(archive, restored)
        db = sqlite3.connect(restored)
        try:
            self.assertEqual([], db.execute("SELECT id FROM analysis_runs").fetchall())
            self.assertEqual([], db.execute("SELECT id FROM card_run_records").fetchall())
            self.assertEqual([("NAR-007",)], db.execute("SELECT id FROM cards").fetchall())
        finally:
            db.close()

    def test_tamper_and_non_fresh_restore_fail_closed(self) -> None:
        archive = self.root / "portable.private.hapa.zip"
        self.bundle.create(self.project["id"], archive)
        target = self.root / "occupied" / "studio.sqlite3"
        target.parent.mkdir(parents=True)
        target.write_text("occupied")
        with self.assertRaises(ProjectBundleError) as caught:
            ProjectBundle.restore(archive, target)
        self.assertEqual("project_bundle_restore_destination_not_fresh", caught.exception.code)

        corrupt = self.root / "corrupt.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(corrupt, "w") as output:
            for info in source.infolist():
                payload = source.read(info.filename)
                if info.filename == "project.sqlite3":
                    payload += b"tamper"
                output.writestr(info, payload)
        with self.assertRaises(ProjectBundleError) as caught:
            ProjectBundle.verify(corrupt)
        self.assertEqual("project_bundle_member_corrupt", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
