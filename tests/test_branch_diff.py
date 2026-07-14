from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    BRANCH_SCHEMA_VERSION,
    DECISION_SCHEMA_VERSION,
    DIFF_SCHEMA_VERSION,
    ROLLBACK_SCHEMA_VERSION,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    BranchDiffError,
    BranchDiffStore,
    StaleAcceptedHeadError,
    canonical_unified_diff,
)
from hapa_wisdom_studio.db import Database, utc_now
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nMara waits at the sealed gate. Ivo watches from the wall.\n"
TARGET = "# Chapter One\n\nMara waits at the sealed gate until dawn. Ivo watches from the wall.\n"


class BranchDiffStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "branch-diff.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Branch Diff")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, BASE, "base.md")
        self.head_id = self.ingest["manuscriptVersionId"]
        self.head_digest = self.ingest["contentDigest"]
        self.other = self.studio.create_project("Other Branch Diff")
        self.other_ingest = self.studio.ingest_text(self.other["id"], "Other private prose.", "other.md")
        now = utc_now()
        self.db.connection.execute(
            """INSERT INTO story_objects(
               id,project_id,object_type,stable_key,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("story-scene-1", self.project_id, "scene", "chapter-one-scene", now, now),
        )
        self.db.connection.execute(
            """INSERT INTO story_objects(
               id,project_id,object_type,stable_key,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("story-other-1", self.other["id"], "scene", "other-scene", now, now),
        )
        self.db.connection.commit()
        self.artifacts = ContentArtifactStore(self.db, self.root / "artifacts")
        self.store = BranchDiffStore(self.db, self.artifacts)
        self.base_reference = self.snapshot(
            self.project_id,
            BASE,
            "aref-branch-base",
            "branch-baseline",
        )

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def snapshot(
        self,
        project_id: str,
        content: str,
        reference_id: str,
        relation: str,
    ) -> dict:
        return self.artifacts.put_text(
            project_id,
            content,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=project_id,
            relation=relation,
            reference_id=reference_id,
        )["reference"]

    def staged_diff(
        self,
        base_content: str,
        base_reference: dict,
        target_content: str,
        target_reference_id: str,
        diff_reference_id: str,
    ) -> tuple[dict, dict]:
        target = self.snapshot(
            self.project_id,
            target_content,
            target_reference_id,
            "branch-candidate",
        )
        base_digest = base_reference["artifact"]["digest"]
        target_digest = target["artifact"]["digest"]
        content = canonical_unified_diff(
            base_content,
            target_content,
            base_digest,
            target_digest,
        )
        diff = self.artifacts.put_text(
            self.project_id,
            content,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id=diff_reference_id,
            attributes={
                "baseArtifactDigest": base_digest,
                "targetArtifactDigest": target_digest,
                "changeSummary": "Bounded test revision.",
            },
        )["reference"]
        return target, diff

    @staticmethod
    def summary(label: str = "Adds explicit dawn pressure.") -> dict:
        return {
            "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
            "summary": label,
            "intent": "Clarify the scene's temporal pressure without changing its outcome.",
            "narrativeEffects": ["The waiting beat now carries a visible deadline."],
            "continuityRisks": ["Later references to an unspecified hour may need review."],
        }

    @staticmethod
    def scope(content: str, object_id: str = "story-scene-1") -> list[dict]:
        return [{
            "scopeId": "scope-chapter-one",
            "baseStartOffset": 0,
            "baseEndOffset": len(content),
            "storyObjectIds": [object_id],
        }]

    def create_branch(self, branch_id: str = "branch-test", branch_key: str = "rewrite-test") -> dict:
        return self.store.create_branch(
            self.project_id,
            branch_id,
            branch_key,
            baseline_snapshot_reference_id=self.base_reference["referenceId"],
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            actor_id="avatar:editor",
        )

    def propose(
        self,
        branch_id: str = "branch-test",
        diff_id: str = "diff-test",
        *,
        target: str = TARGET,
        expected_parent: str | None = None,
        scope: list[dict] | None = None,
        affected: list[str] | None = None,
    ) -> dict:
        target_reference, diff_reference = self.staged_diff(
            BASE,
            self.base_reference,
            target,
            f"aref-{diff_id}-target",
            f"aref-{diff_id}-patch",
        )
        return self.store.propose_diff(
            self.project_id,
            branch_id,
            diff_id,
            target_snapshot_reference_id=target_reference["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            expected_parent_diff_id=expected_parent,
            scope=scope or self.scope(BASE),
            affected_story_object_ids=affected or ["story-scene-1"],
            semantic_summary=self.summary(),
            actor_id="avatar:editor",
        )

    def current_head(self) -> dict:
        return self.db.one(
            """SELECT p.current_manuscript_version_id AS version_id,m.content,m.content_digest,
                      m.parent_version_id,m.branch_name,m.accepted
               FROM projects p JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id WHERE p.id=?""",
            (self.project_id,),
        )

    def test_branch_and_diff_are_inert_append_only_replayable_and_idempotent(self) -> None:
        head_before = self.current_head()
        branch = self.create_branch()
        self.assertEqual(BRANCH_SCHEMA_VERSION, branch["branch"]["schemaVersion"])
        self.assertFalse(branch["headMutationPerformed"])
        self.assertEqual(head_before, self.current_head())
        replayed_branch = self.create_branch()
        self.assertTrue(replayed_branch["idempotentReplay"])

        proposed = self.propose()
        document = proposed["diff"]
        self.assertEqual(DIFF_SCHEMA_VERSION, document["schemaVersion"])
        self.assertFalse(proposed["headMutationPerformed"])
        self.assertTrue(proposed["candidateCreated"])
        self.assertEqual(head_before, self.current_head())
        self.assertTrue(document["changedSpans"])
        self.assertEqual("unicode-code-point", document["offsetUnit"])
        self.assertEqual(["story-scene-1"], document["affectedStoryObjectIds"])
        self.assertEqual("allow", document["toolAuthority"]["decision"])
        self.assertEqual(
            "branch-diff",
            self.store.tool_authority.get(document["toolAuthority"]["recordId"])["exactTarget"]["resourceType"],
        )
        self.assertTrue(
            self.store.tool_authority.replay(document["toolAuthority"]["recordId"])["valid"]
        )
        candidate = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=?",
            (document["target"]["manuscriptVersionId"],),
        )
        self.assertFalse(candidate["accepted"])
        self.assertEqual("rewrite-test", candidate["branch_name"])
        self.assertEqual(TARGET, candidate["content"])
        self.assertGreater(
            self.db.one("SELECT COUNT(*) AS n FROM chunks WHERE manuscript_version_id=?", (candidate["id"],))["n"],
            0,
        )
        self.assertIsNotNone(
            self.db.one("SELECT id FROM hierarchy_manifests WHERE manuscript_version_id=?", (candidate["id"],))
        )

        replay = self.store.replay_branch(self.project_id, "branch-test")
        self.assertTrue(replay["valid"])
        self.assertEqual(1, replay["diffCount"])
        self.assertFalse(replay["writePerformed"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["branchCount"])
        self.assertEqual(1, recovery["diffCount"])
        self.assertFalse(recovery["writePerformed"])

        replayed = self.propose()
        self.assertTrue(replayed["idempotentReplay"])
        self.assertFalse(replayed["candidateCreated"])
        self.assertEqual(
            1,
            self.db.one("SELECT COUNT(*) AS n FROM revision_branch_diffs")["n"],
        )
        event_payloads = "\n".join(
            row["payload_json"] for row in self.db.all(
                "SELECT payload_json FROM events WHERE event_type LIKE 'revision-branch.%' OR event_type LIKE 'manuscript.branch-%'"
            )
        )
        self.assertNotIn(BASE, event_payloads)
        self.assertNotIn(TARGET, event_payloads)
        self.assertIn('"contentInline":false', event_payloads)

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE revision_branch_diffs SET actor_id='changed' WHERE id='diff-test'"
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE manuscript_versions SET accepted=1 WHERE id=?", (candidate["id"],))
        self.db.connection.rollback()

    def test_multi_diff_branch_replays_in_parent_lineage_order(self) -> None:
        self.create_branch()
        first = self.propose(diff_id="diff-first")
        first_target = self.artifacts.get_reference(
            self.project_id,
            first["diff"]["target"]["snapshotReferenceId"],
        )
        self.assertIsNotNone(first_target)
        final_content = TARGET + "Ivo marks the hour in his watch ledger.\n"
        target_reference, diff_reference = self.staged_diff(
            TARGET,
            first_target,
            final_content,
            "aref-diff-second-target",
            "aref-diff-second-patch",
        )
        second = self.store.propose_diff(
            self.project_id,
            "branch-test",
            "diff-second",
            target_snapshot_reference_id=target_reference["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            expected_parent_diff_id="diff-first",
            scope=self.scope(TARGET),
            affected_story_object_ids=["story-scene-1"],
            semantic_summary=self.summary("Adds Ivo's durable timekeeping response."),
            actor_id="avatar:editor",
        )
        self.assertEqual("diff-first", second["diff"]["parentDiffId"])
        branch = self.store.get_branch(self.project_id, "branch-test")
        self.assertIsNotNone(branch)
        self.assertEqual(
            ["diff-first", "diff-second"],
            [document["diffId"] for document in branch["diffs"]],
        )
        replay = self.store.replay_branch(self.project_id, "branch-test")
        self.assertTrue(replay["valid"])
        self.assertEqual(2, replay["diffCount"])
        self.assertEqual("diff-second", replay["terminalDiffId"])

    def test_only_explicit_human_acceptance_moves_head_and_appends_a_new_version(self) -> None:
        self.create_branch()
        proposed = self.propose()
        candidate_id = proposed["diff"]["target"]["manuscriptVersionId"]
        head_before = self.current_head()
        version_count = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        with self.assertRaisesRegex(BranchDiffError, "human actorId"):
            self.store.decide_head(
                self.project_id,
                "decision-avatar",
                "branch-diff",
                "diff-test",
                "accept",
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                rationale="An Avatar must not promote its own proposal.",
                actor_id="avatar:editor",
            )
        self.assertEqual(head_before, self.current_head())
        self.assertEqual(version_count, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        denied_audit = self.store.tool_authority.list(
            project_id=self.project_id,
            action="merge",
            decision="deny",
        )
        self.assertEqual(1, denied_audit["count"])
        self.assertEqual("accepted-head", denied_audit["items"][0]["scope"])

        accepted = self.store.decide_head(
            self.project_id,
            "decision-human",
            "branch-diff",
            "diff-test",
            "accept",
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            rationale="Accept the bounded temporal clarification.",
            actor_id="human:author",
        )
        decision = accepted["decision"]
        self.assertEqual(DECISION_SCHEMA_VERSION, decision["schemaVersion"])
        self.assertTrue(decision["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual("allow", decision["toolAuthority"]["decision"])
        self.assertIsNotNone(
            self.store.tool_authority.get(decision["toolAuthority"]["recordId"])
        )
        head_after = self.current_head()
        self.assertNotEqual(candidate_id, head_after["version_id"])
        self.assertEqual(decision["createdManuscriptVersionId"], head_after["version_id"])
        self.assertEqual(self.head_id, head_after["parent_version_id"])
        self.assertEqual("main", head_after["branch_name"])
        self.assertEqual(TARGET, head_after["content"])
        self.assertTrue(head_after["accepted"])
        self.assertFalse(self.db.one("SELECT accepted FROM manuscript_versions WHERE id=?", (candidate_id,))["accepted"])
        self.assertEqual(version_count + 1, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        replay = self.store.replay_decision(self.project_id, "decision-human")
        self.assertTrue(replay["valid"])
        idempotent = self.store.decide_head(
            self.project_id,
            "decision-human",
            "branch-diff",
            "diff-test",
            "accept",
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            rationale="Accept the bounded temporal clarification.",
            actor_id="human:author",
        )
        self.assertTrue(idempotent["idempotentReplay"])
        self.assertEqual(head_after, self.current_head())
        with self.assertRaisesRegex(BranchDiffError, "different immutable inputs"):
            self.store.decide_head(
                self.project_id,
                "decision-human",
                "branch-diff",
                "diff-test",
                "reject",
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                rationale="Conflicting retry.",
                actor_id="human:author",
            )

    def test_rejection_and_rollback_are_explicit_and_never_rewind_the_pointer(self) -> None:
        self.create_branch()
        self.propose()
        head_before = self.current_head()
        version_count = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        rejected = self.store.decide_head(
            self.project_id,
            "decision-reject",
            "branch-diff",
            "diff-test",
            "reject",
            expected_head_version_id=self.head_id,
            expected_head_digest=self.head_digest,
            rationale="Keep the original timing for now.",
            actor_id="human:author",
        )
        self.assertFalse(rejected["decision"]["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual(head_before, self.current_head())
        self.assertEqual(version_count, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])

        updated = self.studio.ingest_text(
            self.project_id,
            TARGET,
            "external-accepted.md",
            change_summary="A separately accepted source replacement.",
        )
        current_before_rollback = self.current_head()
        rollback = self.store.propose_rollback(
            self.project_id,
            "rollback-one",
            self.head_id,
            target_snapshot_reference_id=self.base_reference["referenceId"],
            expected_head_version_id=updated["manuscriptVersionId"],
            expected_head_digest=updated["contentDigest"],
            reason="Return to the previous accepted wording.",
            actor_id="avatar:editor",
        )
        self.assertEqual(ROLLBACK_SCHEMA_VERSION, rollback["rollback"]["schemaVersion"])
        self.assertEqual("allow", rollback["rollback"]["toolAuthority"]["decision"])
        self.assertEqual(
            "rollback-proposal",
            self.store.tool_authority.get(
                rollback["rollback"]["toolAuthority"]["recordId"]
            )["exactTarget"]["resourceType"],
        )
        self.assertFalse(rollback["headMutationPerformed"])
        self.assertEqual(current_before_rollback, self.current_head())
        rolled_back = self.store.decide_head(
            self.project_id,
            "decision-rollback",
            "rollback",
            "rollback-one",
            "accept",
            expected_head_version_id=updated["manuscriptVersionId"],
            expected_head_digest=updated["contentDigest"],
            rationale="Restore the prior accepted wording as a new linear head.",
            actor_id="human:author",
        )
        result = rolled_back["decision"]
        self.assertTrue(result["authority"]["rollbackPerformed"])
        final_head = self.current_head()
        self.assertNotEqual(self.head_id, final_head["version_id"])
        self.assertEqual(updated["manuscriptVersionId"], final_head["parent_version_id"])
        self.assertEqual(BASE, final_head["content"])
        self.assertEqual("main", final_head["branch_name"])
        self.assertTrue(self.store.replay_decision(self.project_id, "decision-rollback")["valid"])

    def test_diff_and_rollback_proposals_deny_unresolved_actor_without_appending(self) -> None:
        self.create_branch()
        target_reference, diff_reference = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-denied-target",
            "aref-denied-patch",
        )
        version_count = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        with self.assertRaisesRegex(BranchDiffError, "Tool Authority denied"):
            self.store.propose_diff(
                self.project_id,
                "branch-test",
                "diff-denied",
                target_snapshot_reference_id=target_reference["referenceId"],
                diff_reference_id=diff_reference["referenceId"],
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                expected_parent_diff_id=None,
                scope=self.scope(BASE),
                affected_story_object_ids=["story-scene-1"],
                semantic_summary=self.summary(),
                actor_id="agent:unresolved-writer",
            )
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM revision_branch_diffs")["n"])
        self.assertEqual(version_count, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])

        updated = self.studio.ingest_text(
            self.project_id,
            TARGET,
            "accepted-before-denied-rollback.md",
        )
        head_before = self.current_head()
        with self.assertRaisesRegex(BranchDiffError, "Tool Authority denied"):
            self.store.propose_rollback(
                self.project_id,
                "rollback-denied",
                self.head_id,
                target_snapshot_reference_id=self.base_reference["referenceId"],
                expected_head_version_id=updated["manuscriptVersionId"],
                expected_head_digest=updated["contentDigest"],
                reason="An unresolved actor must not append a rollback proposal.",
                actor_id="agent:unresolved-writer",
            )
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM revision_rollback_proposals")["n"])
        self.assertEqual(head_before, self.current_head())

        denied = self.store.tool_authority.list(
            project_id=self.project_id,
            action="propose",
            decision="deny",
        )
        self.assertEqual(2, denied["count"])
        self.assertEqual(
            {"branch-diff", "rollback-proposal"},
            {item["exactTarget"]["resourceType"] for item in denied["items"]},
        )
        self.assertTrue(all(item["bodyPersisted"] is False for item in denied["items"]))
        self.assertTrue(self.store.tool_authority.recover(project_id=self.project_id)["valid"])

    def test_stale_cross_project_out_of_scope_and_parent_races_fail_closed(self) -> None:
        self.create_branch()
        target_reference, diff_reference = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-out-target",
            "aref-out-diff",
        )
        narrow = [{
            "scopeId": "scope-heading-only",
            "baseStartOffset": 0,
            "baseEndOffset": len("# Chapter One"),
            "storyObjectIds": ["story-scene-1"],
        }]
        before_versions = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        with self.assertRaisesRegex(BranchDiffError, "outside the declared scope"):
            self.store.propose_diff(
                self.project_id,
                "branch-test",
                "diff-out-of-scope",
                target_snapshot_reference_id=target_reference["referenceId"],
                diff_reference_id=diff_reference["referenceId"],
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                expected_parent_diff_id=None,
                scope=narrow,
                affected_story_object_ids=["story-scene-1"],
                semantic_summary=self.summary(),
            )
        self.assertEqual(before_versions, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM revision_branch_diffs")["n"])

        other_reference = self.snapshot(
            self.other["id"],
            "Other project candidate.",
            "aref-other-candidate",
            "branch-candidate",
        )
        with self.assertRaisesRegex(BranchDiffError, "does not belong to the project"):
            self.store.propose_diff(
                self.project_id,
                "branch-test",
                "diff-cross-project",
                target_snapshot_reference_id=other_reference["referenceId"],
                diff_reference_id=diff_reference["referenceId"],
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                expected_parent_diff_id=None,
                scope=self.scope(BASE),
                affected_story_object_ids=["story-scene-1"],
                semantic_summary=self.summary(),
            )

        first = self.propose(diff_id="diff-first")
        with self.assertRaisesRegex(BranchDiffError, "current branch tail"):
            self.propose(diff_id="diff-parent-stale", expected_parent=None)
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM revision_branch_diffs")["n"])
        self.assertEqual(first["diff"]["diffId"], "diff-first")

        changed = self.studio.ingest_text(
            self.project_id,
            TARGET + "A new accepted ending.\n",
            "new-head.md",
        )
        versions_after_external = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        with self.assertRaises(StaleAcceptedHeadError):
            self.store.decide_head(
                self.project_id,
                "decision-stale",
                "branch-diff",
                "diff-first",
                "accept",
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                rationale="This proposal is stale and must not apply.",
                actor_id="human:author",
            )
        self.assertEqual(changed["manuscriptVersionId"], self.current_head()["version_id"])
        self.assertEqual(versions_after_external, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM revision_head_decisions")["n"])

    def test_story_object_ownership_failure_is_atomic(self) -> None:
        self.create_branch()
        target_reference, diff_reference = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-object-target",
            "aref-object-diff",
        )
        before = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        with self.assertRaisesRegex(BranchDiffError, "do not belong"):
            self.store.propose_diff(
                self.project_id,
                "branch-test",
                "diff-object-cross",
                target_snapshot_reference_id=target_reference["referenceId"],
                diff_reference_id=diff_reference["referenceId"],
                expected_head_version_id=self.head_id,
                expected_head_digest=self.head_digest,
                expected_parent_diff_id=None,
                scope=self.scope(BASE, "story-other-1"),
                affected_story_object_ids=["story-other-1"],
                semantic_summary=self.summary(),
            )
        self.assertEqual(before, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM revision_branch_diffs")["n"])

    def test_tamper_is_detected_without_recovery_writes(self) -> None:
        self.create_branch()
        proposed = self.propose()
        head_before = self.current_head()
        event_count = self.db.one("SELECT COUNT(*) AS n FROM events")["n"]
        self.db.connection.execute("DROP TRIGGER revision_branch_diffs_no_update")
        self.db.connection.execute(
            "UPDATE revision_branch_diffs SET record_json='{}' WHERE id='diff-test'"
        )
        self.db.connection.commit()
        with self.assertRaisesRegex(BranchDiffError, "schemaVersion"):
            self.store.replay_diff(self.project_id, "diff-test")
        recovery = self.store.recover(self.project_id)
        self.assertFalse(recovery["valid"])
        self.assertTrue(recovery["errors"])
        self.assertFalse(recovery["writePerformed"])
        self.assertEqual(head_before, self.current_head())
        self.assertEqual(event_count, self.db.one("SELECT COUNT(*) AS n FROM events")["n"])

        target_digest = proposed["diff"]["target"]["snapshotDigest"]
        blob = self.db.one(
            "SELECT storage_relpath FROM content_artifact_blobs WHERE digest=?",
            (target_digest,),
        )
        path = self.artifacts.root / blob["storage_relpath"]
        os.chmod(path, 0o600)
        path.write_bytes(b"tampered candidate bytes")
        with self.assertRaises(BranchDiffError):
            self.store._snapshot_reference(self.project_id, proposed["diff"]["target"]["snapshotReferenceId"])

    def test_schemas_are_closed_and_match_public_versions(self) -> None:
        expected = {
            "revision-branch.schema.json": BRANCH_SCHEMA_VERSION,
            "revision-branch-diff.schema.json": DIFF_SCHEMA_VERSION,
            "revision-rollback-proposal.schema.json": ROLLBACK_SCHEMA_VERSION,
            "revision-head-decision.schema.json": DECISION_SCHEMA_VERSION,
            "revision-semantic-diff-summary.schema.json": SEMANTIC_SUMMARY_SCHEMA_VERSION,
        }
        schema_root = Path(__file__).parents[1] / "schemas"
        for name, version in expected.items():
            schema = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])
        self.assertIn(
            "toolAuthority",
            json.loads((schema_root / "revision-branch-diff.schema.json").read_text())["required"],
        )
        self.assertIn(
            "toolAuthority",
            json.loads((schema_root / "revision-rollback-proposal.schema.json").read_text())["required"],
        )


if __name__ == "__main__":
    unittest.main()
