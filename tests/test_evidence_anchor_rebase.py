from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    BranchDiffStore,
    canonical_unified_diff,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.evidence_anchor_rebase import (
    ANCHOR_SCHEMA_VERSION,
    PROJECTION_SCHEMA_VERSION,
    REBASE_SCHEMA_VERSION,
    REVIEW_SCHEMA_VERSION,
    EvidenceAnchorError,
    EvidenceAnchorRebaseStore,
    StaleEvidenceAnchorError,
)
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nMara waits at the sealed gate. 🧋 The moon rises.\n"
QUOTE = "Mara waits at the sealed gate."


class EvidenceAnchorRebaseStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "anchor.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Evidence Rebase")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, BASE, "base.md")
        self.version_id = self.ingest["manuscriptVersionId"]
        self.version_digest = self.ingest["contentDigest"]
        self.other = self.studio.create_project("Other Evidence Rebase")
        self.other_ingest = self.studio.ingest_text(
            self.other["id"],
            "# Other\n\nPrivate other-project prose.\n",
            "other.md",
        )
        now = utc_now()
        self.db.connection.execute(
            """INSERT INTO story_objects(
               id,project_id,object_type,stable_key,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("story-scene-anchor", self.project_id, "scene", "chapter-one", now, now),
        )
        self.db.connection.execute(
            """INSERT INTO semantic_batches(
               id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            ("sembatch-anchor", self.project_id, self.version_id, None, digest_text("batch"), "provider:test", now),
        )
        self.db.connection.execute(
            """INSERT INTO semantic_assertions(
               id,project_id,assertion_type,current_revision_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("sem-anchor-owner", self.project_id, "claim", "semrev-anchor-owner", now, now),
        )
        self.db.connection.execute(
            """INSERT INTO semantic_assertion_revisions(
               id,semantic_id,revision_number,parent_revision_id,batch_id,
               manuscript_version_id,payload_json,payload_digest,truth_status,
               confidence,provider_invocation_id,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "semrev-anchor-owner", "sem-anchor-owner", 1, None, "sembatch-anchor",
                self.version_id, json_dump({"fixture": "owner"}), digest_text(json_dump({"fixture": "owner"})),
                "supported", 1.0, "inv-anchor", "provider:test", now,
            ),
        )
        self.db.connection.commit()
        self.artifacts = ContentArtifactStore(self.db, self.root / "artifacts")
        self.base_reference = self.artifacts.put_text(
            self.project_id,
            BASE,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation="evidence-baseline",
            reference_id="aref-evidence-base",
        )["reference"]
        self.branches = BranchDiffStore(self.db, self.artifacts)
        self.store = EvidenceAnchorRebaseStore(self.db, self.artifacts, self.branches)
        self.hierarchy = HierarchyStore(self.db).inspect(self.project_id, self.version_id)
        self.scene_unit = next(item for item in self.hierarchy["units"] if item["type"] == "scene")
        self.quote_start = BASE.index(QUOTE)
        self.quote_end = self.quote_start + len(QUOTE)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def summary() -> dict:
        return {
            "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
            "summary": "Bounded anchor transition fixture.",
            "intent": "Exercise exact evidence movement without changing owner authority.",
            "narrativeEffects": ["The fixture changes one bounded scene."],
            "continuityRisks": [],
        }

    def create_anchor(self, suffix: str = "main") -> dict:
        return self.store.create_anchor(
            self.project_id,
            f"eanchor-{suffix}",
            f"evidence-{suffix}",
            owner_type="semantic-assertion",
            owner_id="sem-anchor-owner",
            owner_revision_id="semrev-anchor-owner",
            manuscript_version_id=self.version_id,
            expected_manuscript_digest=self.version_digest,
            hierarchy_unit_id=self.scene_unit["unitId"],
            expected_unit_digest=self.scene_unit["contentDigest"],
            source_snapshot_reference_id=self.base_reference["referenceId"],
            expected_snapshot_digest=self.base_reference["artifact"]["digest"],
            manuscript_start_offset=self.quote_start,
            manuscript_end_offset=self.quote_end,
            quote=QUOTE,
            expected_quote_digest=digest_text(QUOTE),
            actor_id="system:test",
        )["anchor"]

    def create_diff(self, suffix: str, target_content: str) -> dict:
        branch_id = f"branch-{suffix}"
        diff_id = f"diff-{suffix}"
        self.branches.create_branch(
            self.project_id,
            branch_id,
            f"rewrite-{suffix}",
            baseline_snapshot_reference_id=self.base_reference["referenceId"],
            expected_head_version_id=self.version_id,
            expected_head_digest=self.version_digest,
            actor_id="avatar:editor",
        )
        target_reference = self.artifacts.put_text(
            self.project_id,
            target_content,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-candidate",
            reference_id=f"aref-target-{suffix}",
        )["reference"]
        diff_content = canonical_unified_diff(
            BASE,
            target_content,
            self.base_reference["artifact"]["digest"],
            target_reference["artifact"]["digest"],
        )
        diff_reference = self.artifacts.put_text(
            self.project_id,
            diff_content,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id=f"aref-patch-{suffix}",
            attributes={
                "baseArtifactDigest": self.base_reference["artifact"]["digest"],
                "targetArtifactDigest": target_reference["artifact"]["digest"],
                "changeSummary": "Evidence rebase fixture.",
            },
        )["reference"]
        return self.branches.propose_diff(
            self.project_id,
            branch_id,
            diff_id,
            target_snapshot_reference_id=target_reference["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=self.version_id,
            expected_head_digest=self.version_digest,
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": f"scope-{suffix}",
                "baseStartOffset": 0,
                "baseEndOffset": len(BASE),
                "storyObjectIds": ["story-scene-anchor"],
            }],
            affected_story_object_ids=["story-scene-anchor"],
            semantic_summary=self.summary(),
            actor_id="avatar:editor",
        )["diff"]

    def rebase(self, suffix: str, target: str, *, anchor_suffix: str | None = None) -> dict:
        anchor = self.create_anchor(anchor_suffix or suffix)
        diff = self.create_diff(suffix, target)
        result = self.store.propose_rebase(
            self.project_id,
            anchor["anchorId"],
            f"erebase-{suffix}",
            transition_kind="branch-diff",
            transition_id=diff["diffId"],
            transition_record_digest=diff["recordDigest"],
            expected_parent_rebase_id=None,
            expected_source_anchor_digest=anchor["recordDigest"],
            actor_id="system:test-rebase",
        )
        return result["rebase"]

    def test_anchor_binds_exact_owner_artifact_hierarchy_unicode_quote_and_chunks_immutably(self) -> None:
        anchor = self.create_anchor()
        self.assertEqual(ANCHOR_SCHEMA_VERSION, anchor["schemaVersion"])
        self.assertEqual("unicode-code-point", anchor["offsetUnit"])
        self.assertEqual(QUOTE, anchor["quote"]["text"])
        self.assertEqual(digest_text(QUOTE), anchor["quote"]["quoteDigest"])
        self.assertEqual(self.version_digest, anchor["manuscript"]["manuscriptDigest"])
        self.assertEqual(self.scene_unit["contentDigest"], anchor["hierarchy"]["unitDigest"])
        self.assertTrue(anchor["sourceChunkRefs"])
        self.assertEqual("semrev-anchor-owner", anchor["owner"]["revisionId"])
        self.assertEqual("🧋", BASE[46])
        replay = self.store.replay_anchor(self.project_id, anchor["anchorId"])
        self.assertTrue(replay["valid"])
        self.assertFalse(replay["writePerformed"])
        retry = self.create_anchor()
        self.assertEqual(anchor["recordDigest"], retry["recordDigest"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE evidence_anchors SET actor_id='changed' WHERE id=?",
                (anchor["anchorId"],),
            )
        self.db.connection.rollback()

    def test_all_six_states_are_deterministic_and_only_one_exact_structural_match_auto_rebases(self) -> None:
        targets = {
            "exact": BASE.replace("moon", "stars"),
            "shifted": BASE.replace(QUOTE, "At dawn, " + QUOTE),
            "changed": BASE.replace(QUOTE, "Mara lingers at the sealed gate."),
            "ambiguous": BASE.replace(QUOTE, QUOTE + " Then " + QUOTE),
            "deleted": BASE.replace(QUOTE + " ", ""),
            "out-of-scope": BASE.replace("Chapter One", "Chapter Uno").replace("moon", "sun"),
        }
        for expected_state, target in targets.items():
            with self.subTest(state=expected_state):
                rebase = self.rebase(expected_state, target)
                self.assertEqual(REBASE_SCHEMA_VERSION, rebase["schemaVersion"])
                self.assertEqual(expected_state, rebase["state"])
                should_auto = expected_state in {"exact", "shifted"}
                self.assertEqual(should_auto, rebase["autoRebased"])
                self.assertEqual(not should_auto, rebase["reviewRequired"])
                self.assertFalse(rebase["authority"]["ownerMutationPerformed"])
                self.assertEqual(
                    should_auto,
                    rebase["analysis"]["uniqueExactStructurallyBoundedMatch"],
                )
                if should_auto:
                    self.assertEqual(1, len(rebase["candidateMatches"]))
                    self.assertTrue(rebase["candidateMatches"][0]["structurallyBounded"])
                    self.assertEqual(PROJECTION_SCHEMA_VERSION, rebase["resolvedAnchor"]["schemaVersion"])
                else:
                    self.assertIsNone(rebase["resolvedAnchor"])
                self.assertTrue(self.store.replay_rebase(self.project_id, rebase["rebaseId"])["valid"])

    def test_accepted_head_transition_is_exactly_bound_without_moving_owner(self) -> None:
        anchor = self.create_anchor("head")
        target = BASE.replace(QUOTE, "At dawn, " + QUOTE)
        diff = self.create_diff("head", target)
        decision = self.branches.decide_head(
            self.project_id,
            "decision-head-anchor",
            "branch-diff",
            diff["diffId"],
            "accept",
            expected_head_version_id=self.version_id,
            expected_head_digest=self.version_digest,
            rationale="Accept bounded prefix for head transition fixture.",
            actor_id="human:author",
        )["decision"]
        owner_before = self.db.one(
            "SELECT current_revision_id FROM semantic_assertions WHERE id='sem-anchor-owner'"
        )
        rebase = self.store.propose_rebase(
            self.project_id,
            anchor["anchorId"],
            "erebase-head",
            transition_kind="head-decision",
            transition_id=decision["decisionId"],
            transition_record_digest=decision["recordDigest"],
            expected_parent_rebase_id=None,
            expected_source_anchor_digest=anchor["recordDigest"],
            actor_id="system:test-rebase",
        )["rebase"]
        self.assertEqual("shifted", rebase["state"])
        self.assertEqual(decision["resultingHead"]["manuscriptVersionId"], rebase["transition"]["target"]["manuscriptVersionId"])
        self.assertEqual(diff["recordDigest"], rebase["transition"]["branchDiffRecordDigest"])
        self.assertEqual(owner_before, self.db.one(
            "SELECT current_revision_id FROM semantic_assertions WHERE id='sem-anchor-owner'"
        ))

    def test_uncertain_change_requires_append_only_human_review_and_never_silently_mutates_owner(self) -> None:
        target = BASE.replace(QUOTE, "Mara lingers at the sealed gate.")
        rebase = self.rebase("review", target)
        self.assertEqual("changed", rebase["state"])
        self.assertFalse(rebase["autoRebased"])
        candidate_id = rebase["candidateMatches"][0]["candidateMatchId"]
        original = self.store.get_anchor(self.project_id, rebase["anchorId"])
        owner_before = self.db.one(
            "SELECT * FROM semantic_assertion_revisions WHERE id='semrev-anchor-owner'"
        )
        review_result = self.store.review_rebase(
            self.project_id,
            rebase["anchorId"],
            rebase["rebaseId"],
            "ereview-change",
            "accept-candidate",
            expected_rebase_record_digest=rebase["recordDigest"],
            expected_parent_review_id=None,
            selected_candidate_id=candidate_id,
            correction=None,
            rationale="Human confirms the changed phrase as the intended evidence.",
            actor_id="human:author",
        )
        review = review_result["review"]
        self.assertEqual(REVIEW_SCHEMA_VERSION, review["schemaVersion"])
        self.assertIsNotNone(review["resolvedAnchor"])
        projection = self.store.current_projection(self.project_id, rebase["anchorId"])
        self.assertEqual("active", projection["status"])
        self.assertEqual(review["resolvedAnchor"], projection["effectiveAnchor"])
        self.assertEqual(original, self.store.get_anchor(self.project_id, rebase["anchorId"]))
        self.assertEqual(owner_before, self.db.one(
            "SELECT * FROM semantic_assertion_revisions WHERE id='semrev-anchor-owner'"
        ))
        retry = self.store.review_rebase(
            self.project_id,
            rebase["anchorId"],
            rebase["rebaseId"],
            "ereview-change",
            "accept-candidate",
            expected_rebase_record_digest=rebase["recordDigest"],
            expected_parent_review_id=None,
            selected_candidate_id=candidate_id,
            correction=None,
            rationale="Human confirms the changed phrase as the intended evidence.",
            actor_id="human:author",
        )
        self.assertTrue(retry["idempotentReplay"])
        with self.assertRaises(StaleEvidenceAnchorError):
            self.store.review_rebase(
                self.project_id,
                rebase["anchorId"],
                rebase["rebaseId"],
                "ereview-race",
                "reject-rebase",
                expected_rebase_record_digest=rebase["recordDigest"],
                expected_parent_review_id=None,
                rationale="Stale competing review.",
                actor_id="human:editor",
            )

    def test_deleted_review_is_explicit_and_blocks_further_rebase(self) -> None:
        rebase = self.rebase("deleted-review", BASE.replace(QUOTE + " ", ""))
        review = self.store.review_rebase(
            self.project_id,
            rebase["anchorId"],
            rebase["rebaseId"],
            "ereview-deleted",
            "confirm-deleted",
            expected_rebase_record_digest=rebase["recordDigest"],
            expected_parent_review_id=None,
            rationale="The author confirms this evidence no longer exists.",
            actor_id="human:author",
        )["review"]
        self.assertIsNone(review["resolvedAnchor"])
        projection = self.store.current_projection(self.project_id, rebase["anchorId"])
        self.assertEqual("deleted", projection["status"])
        with self.assertRaises(EvidenceAnchorError) as context:
            self.store.propose_rebase(
                self.project_id,
                rebase["anchorId"],
                "erebase-after-deleted",
                transition_kind="branch-diff",
                transition_id=rebase["transition"]["branchDiffId"],
                transition_record_digest=rebase["transition"]["branchDiffRecordDigest"],
                expected_parent_rebase_id=rebase["rebaseId"],
                expected_source_anchor_digest=rebase["sourceAnchorDigest"],
                actor_id="system:test-rebase",
            )
        self.assertEqual("evidence_anchor_review_unresolved", context.exception.code)

    def test_human_correction_and_superseding_review_are_explicit_linear_records(self) -> None:
        target = BASE.replace(QUOTE, QUOTE + " Then " + QUOTE)
        rebase = self.rebase("correction", target)
        self.assertEqual("ambiguous", rebase["state"])
        target_hierarchy = HierarchyStore(self.db).inspect(
            self.project_id,
            rebase["transition"]["target"]["manuscriptVersionId"],
        )
        scene = next(item for item in target_hierarchy["units"] if item["type"] == "scene")
        second_start = target.rindex(QUOTE)
        first = self.store.review_rebase(
            self.project_id,
            rebase["anchorId"],
            rebase["rebaseId"],
            "ereview-correction-one",
            "supply-correction",
            expected_rebase_record_digest=rebase["recordDigest"],
            expected_parent_review_id=None,
            rationale="The second occurrence is the intended evidence after human inspection.",
            actor_id="human:author",
            correction={
                "hierarchyUnitId": scene["unitId"],
                "expectedUnitDigest": scene["contentDigest"],
                "manuscriptStartOffset": second_start,
                "manuscriptEndOffset": second_start + len(QUOTE),
                "quote": QUOTE,
                "expectedQuoteDigest": digest_text(QUOTE),
            },
        )["review"]
        self.assertEqual(second_start, first["resolvedAnchor"]["offsets"]["manuscriptStartOffset"])
        first_candidate_id = rebase["candidateMatches"][0]["candidateMatchId"]
        second = self.store.review_rebase(
            self.project_id,
            rebase["anchorId"],
            rebase["rebaseId"],
            "ereview-correction-two",
            "accept-candidate",
            expected_rebase_record_digest=rebase["recordDigest"],
            expected_parent_review_id=first["reviewId"],
            selected_candidate_id=first_candidate_id,
            rationale="A later human review explicitly supersedes the first correction.",
            actor_id="human:author",
        )["review"]
        self.assertEqual(first["reviewId"], second["parentReviewId"])
        self.assertEqual(first["recordDigest"], second["parentReviewDigest"])
        self.assertEqual(
            first["resolvedAnchor"]["projectionDigest"],
            second["resolvedAnchor"]["supersedesAnchorDigest"],
        )
        projection = self.store.current_projection(self.project_id, rebase["anchorId"])
        self.assertEqual(second["resolvedAnchor"], projection["effectiveAnchor"])
        self.assertTrue(self.store.replay_review(self.project_id, second["reviewId"])["valid"])

    def test_rebase_and_review_staleness_idempotency_cross_project_and_body_free_events(self) -> None:
        anchor = self.create_anchor("stale")
        target = BASE.replace(QUOTE, "At dawn, " + QUOTE)
        diff = self.create_diff("stale", target)
        first = self.store.propose_rebase(
            self.project_id,
            anchor["anchorId"],
            "erebase-stale",
            transition_kind="branch-diff",
            transition_id=diff["diffId"],
            transition_record_digest=diff["recordDigest"],
            expected_parent_rebase_id=None,
            expected_source_anchor_digest=anchor["recordDigest"],
            actor_id="system:test-rebase",
        )
        retry = self.store.propose_rebase(
            self.project_id,
            anchor["anchorId"],
            "erebase-stale",
            transition_kind="branch-diff",
            transition_id=diff["diffId"],
            transition_record_digest=diff["recordDigest"],
            expected_parent_rebase_id=None,
            expected_source_anchor_digest=anchor["recordDigest"],
            actor_id="system:test-rebase",
        )
        self.assertTrue(retry["idempotentReplay"])
        self.assertEqual(first["rebase"]["recordDigest"], retry["rebase"]["recordDigest"])
        with self.assertRaises(StaleEvidenceAnchorError):
            self.store.propose_rebase(
                self.project_id,
                anchor["anchorId"],
                "erebase-stale-race",
                transition_kind="branch-diff",
                transition_id=diff["diffId"],
                transition_record_digest=diff["recordDigest"],
                expected_parent_rebase_id=None,
                expected_source_anchor_digest=anchor["recordDigest"],
                actor_id="system:test-rebase",
            )
        with self.assertRaises(EvidenceAnchorError) as context:
            self.store.propose_rebase(
                self.other["id"],
                anchor["anchorId"],
                "erebase-cross-project",
                transition_kind="branch-diff",
                transition_id=diff["diffId"],
                transition_record_digest=diff["recordDigest"],
                expected_parent_rebase_id=None,
                expected_source_anchor_digest=anchor["recordDigest"],
                actor_id="system:test-rebase",
            )
        self.assertEqual("evidence_anchor_unknown", context.exception.code)
        event_payload = "\n".join(
            row["payload_json"]
            for row in self.db.all("SELECT payload_json FROM events WHERE event_type LIKE 'evidence-anchor.%'")
        )
        self.assertNotIn(BASE, event_payload)
        self.assertNotIn(target, event_payload)
        self.assertNotIn(QUOTE, event_payload)
        self.assertIn('"contentInline":false', event_payload)

    def test_replay_recover_are_read_only_and_tamper_fails_closed(self) -> None:
        rebase = self.rebase("replay", BASE.replace(QUOTE, "At dawn, " + QUOTE))
        event_count = self.db.one("SELECT COUNT(*) AS n FROM events")["n"]
        table_counts = {
            table: self.db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
            for table in (
                "evidence_anchors", "evidence_anchor_rebases",
                "evidence_anchor_rebase_reviews",
            )
        }
        replay = self.store.replay_rebase(self.project_id, rebase["rebaseId"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(replay["valid"])
        self.assertTrue(recovery["valid"])
        self.assertFalse(recovery["writePerformed"])
        self.assertEqual(event_count, self.db.one("SELECT COUNT(*) AS n FROM events")["n"])
        self.assertEqual(
            table_counts,
            {
                table: self.db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                for table in table_counts
            },
        )
        self.db.connection.execute("DROP TRIGGER evidence_anchor_rebases_no_update")
        self.db.connection.execute(
            "UPDATE evidence_anchor_rebases SET record_json='{}' WHERE id=?",
            (rebase["rebaseId"],),
        )
        self.db.connection.commit()
        with self.assertRaises(EvidenceAnchorError) as context:
            self.store.replay_rebase(self.project_id, rebase["rebaseId"])
        self.assertEqual("evidence_anchor_store_tampered", context.exception.code)

    def test_public_schemas_are_closed_parseable_and_pin_the_four_contracts(self) -> None:
        expected = {
            "evidence-anchor.schema.json": ANCHOR_SCHEMA_VERSION,
            "evidence-anchor-projection.schema.json": PROJECTION_SCHEMA_VERSION,
            "evidence-anchor-rebase.schema.json": REBASE_SCHEMA_VERSION,
            "evidence-anchor-rebase-review.schema.json": REVIEW_SCHEMA_VERSION,
        }
        for name, version in expected.items():
            with self.subTest(schema=name):
                document = json.loads((Path(__file__).parents[1] / "schemas" / name).read_text())
                self.assertFalse(document["additionalProperties"])
                self.assertEqual(version, document["properties"]["schemaVersion"]["const"])


if __name__ == "__main__":
    unittest.main()
