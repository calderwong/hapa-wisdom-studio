from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio
from scripts.run_wis127_real_novel_pilot import run_pilot


CATALOG = "/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv"


class RealNovelPilotTests(unittest.TestCase):
    def test_ten_cycle_fixture_is_body_free_proposal_only_and_head_stable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "pilot.sqlite3"
            marker = "PRIVATE_FIXTURE_MARKER_NEVER_IN_REPORT"
            content = " ".join(
                f"{marker}-{index} because choice-{index} causes consequence-{index}."
                for index in range(300)
            )
            with Database(db_path) as db:
                CardCatalog(db).import_csv(CATALOG, "test:wis127")
                studio = StoryStudio(db)
                project = studio.create_project("Synthetic Novel", kind="novel", actor_id="test:author")
                ingest = studio.ingest_text(project["id"], content, "fixture.md", actor_id="test:author")
                head_before = ingest["manuscriptVersionId"]
            snapshot_digest = hashlib.sha256(db_path.read_bytes()).hexdigest()
            report = run_pilot(
                db_path=db_path,
                project_id=project["id"],
                card_id="NAR-007",
                cycle_count=10,
                source_snapshot_sha256=snapshot_digest,
                authorization_id="test-authorization",
                authorized_by="test:author",
                operational_reviewer="codex:test-operational-proxy",
                source_kind="synthetic-fixture",
                data_classification="SYNTHETIC_PUBLIC",
                source_revision="abcdef1",
            )
            serialized = json.dumps(report, sort_keys=True)
            self.assertNotIn(marker, serialized)
            self.assertNotIn(str(db_path), serialized)
            self.assertEqual(10, report["pilot"]["cycleCount"])
            self.assertTrue(report["pilot"]["allCyclesComplete"])
            self.assertTrue(report["pilot"]["allRunsProposalOnly"])
            self.assertTrue(report["pilot"]["acceptedHeadUnchanged"])
            self.assertTrue(report["pilot"]["sourceDigestUnchanged"])
            self.assertEqual(0, report["pilot"]["providerInvocationCount"])
            self.assertEqual(0, report["pilot"]["avatarParticipationCount"])
            self.assertEqual(10, report["pilot"]["countDeltas"]["analysis_runs"])
            self.assertEqual(10, report["pilot"]["countDeltas"]["card_experiences"])
            self.assertEqual(0, report["pilot"]["countDeltas"]["manuscript_versions"])
            self.assertEqual("not-measured", report["outcomeAndFriction"]["literaryBenefit"])
            self.assertFalse(report["review"]["genuineHumanAuthorReviewPerformed"])
            self.assertFalse(report["review"]["qualityMeasured"])
            with Database(db_path) as db:
                self.assertEqual(
                    head_before,
                    db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project["id"],))["current_manuscript_version_id"],
                )

    def test_runner_refuses_default_or_under_ten_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "empty.sqlite3"
            db_path.touch()
            with self.assertRaisesRegex(RuntimeError, "between 10 and 50"):
                run_pilot(
                    db_path=db_path,
                    project_id="project-test",
                    card_id="NAR-007",
                    cycle_count=9,
                    source_snapshot_sha256="0" * 64,
                    authorization_id="test",
                    authorized_by="test",
                    operational_reviewer="test",
                    source_kind="synthetic-fixture",
                    data_classification="SYNTHETIC_PUBLIC",
                    source_revision="abcdef1",
                )


if __name__ == "__main__":
    unittest.main()
