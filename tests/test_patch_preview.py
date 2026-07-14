from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    BranchDiffStore,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.patch_preview import (
    CREATE_REQUEST_SCHEMA_VERSION,
    OPERATION_SCHEMA_VERSION,
    REVISION_REQUEST_SCHEMA_VERSION,
    PatchPreviewError,
    PatchPreviewStore,
)
from hapa_wisdom_studio.revision_passes import NEVER_AUTHORIZED_OPERATIONS
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nAt harbor, Mara waits. Mara listens.\n"
TARGET = "# Chapter One\n\nAt harbor, Mara waits until dawn. Mara listens.\n"


class PatchPreviewStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "preview.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Patch Preview")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, BASE, "base.md")
        self.studio.distill(self.project_id)
        objects = self.studio.story_objects(self.project_id)
        self.scene = next(item for item in objects if item["object_type"] == "scene")
        self.character = next(item for item in objects if item["object_type"] == "character")
        self.artifacts = ContentArtifactStore(self.db, root / "artifacts")
        self.branches = BranchDiffStore(self.db, self.artifacts)
        self.store = PatchPreviewStore(self.db, self.branches)
        self.base_ref = self._snapshot(BASE, "aref-preview-base", "branch-baseline")
        self.target_ref = self._snapshot(TARGET, "aref-preview-target", "branch-candidate")
        patch = canonical_unified_diff(
            BASE,
            TARGET,
            self.base_ref["artifact"]["digest"],
            self.target_ref["artifact"]["digest"],
        )
        self.diff_ref = self.artifacts.put_text(
            self.project_id,
            patch,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-preview-diff",
            attributes={
                "baseArtifactDigest": self.base_ref["artifact"]["digest"],
                "targetArtifactDigest": self.target_ref["artifact"]["digest"],
                "changeSummary": "Clarify dawn pressure.",
            },
        )["reference"]
        self.branches.create_branch(
            self.project_id,
            "branch-preview",
            "preview",
            baseline_snapshot_reference_id=self.base_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
        )
        self.diff = self.branches.propose_diff(
            self.project_id,
            "branch-preview",
            "diff-preview",
            target_snapshot_reference_id=self.target_ref["referenceId"],
            diff_reference_id=self.diff_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": "scope-preview",
                "baseStartOffset": 0,
                "baseEndOffset": len(BASE),
                "storyObjectIds": [self.scene["id"]],
            }],
            affected_story_object_ids=[self.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Clarify dawn pressure.",
                "intent": "Make the waiting deadline explicit.",
                "narrativeEffects": ["The scene gains a deadline."],
                "continuityRisks": ["Later time references need review."],
            },
        )["diff"]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _snapshot(self, content: str, reference_id: str, relation: str) -> dict:
        return self.artifacts.put_text(
            self.project_id,
            content,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation=relation,
            reference_id=reference_id,
        )["reference"]

    def _create_request(self, suffix: str = "one") -> dict:
        template = self.store.template(self.project_id, self.diff["diffId"])
        return {
            "schemaVersion": CREATE_REQUEST_SCHEMA_VERSION,
            "proposalId": f"preview-{suffix}",
            "revisionId": f"preview-revision-{suffix}-1",
            "requestId": f"preview-request-{suffix}-1",
            "idempotencyKey": f"preview-idempotency-{suffix}-1",
            "branchId": self.diff["branchId"],
            "diffId": self.diff["diffId"],
            "expectedDiffRecordDigest": self.diff["recordDigest"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "title": "Exact dawn patch",
            "rationale": "Review all exact source and state impact before trial.",
            "operations": template["operations"],
        }

    def test_exact_preview_independently_derives_character_scene_and_coverage(self) -> None:
        before_head = self.studio.get_project(self.project_id)["current_manuscript_version_id"]
        result = self.store.create(
            self.project_id,
            self._create_request(),
            actor_id="human:test",
        )
        preview = result["preview"]
        self.assertFalse(result["headMutationPerformed"])
        self.assertFalse(result["trialCreated"])
        self.assertEqual(before_head, self.studio.get_project(self.project_id)["current_manuscript_version_id"])
        self.assertEqual(
            canonical_unified_diff(
                BASE, TARGET, self.ingest["contentDigest"], self.target_ref["artifact"]["digest"]
            ),
            preview["exactDiff"]["content"],
        )
        self.assertEqual(" until dawn", preview["exactDiff"]["changedSpans"][0]["afterText"])
        self.assertEqual(self.scene["id"], preview["impact"]["impacts"]["scenes"][0]["itemId"])
        self.assertEqual(self.character["id"], preview["impact"]["impacts"]["characters"][0]["itemId"])
        for category in (
            "characters", "scenes", "threads", "timelineStates", "knowledgeStates",
            "worldStates", "continuityStates",
        ):
            self.assertIn(category, preview["impact"]["coverage"])
        self.assertEqual("not-performed", preview["impact"]["candidateContinuityValidation"])
        self.assertTrue(preview["trialReadiness"]["eligible"])
        self.assertFalse(preview["authority"]["applyAllowed"])

    def test_append_only_human_edit_can_exclude_span_and_propose_story_state(self) -> None:
        created = self.store.create(
            self.project_id, self._create_request("edit"), actor_id="human:test"
        )["preview"]
        template = self.store.template(self.project_id, self.diff["diffId"])
        scene_binding = next(
            item for item in template["affectedStoryObjects"] if item["storyObjectId"] == self.scene["id"]
        )
        prose = created["revision"]["operations"][0]
        edit_operations = [{
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": prose["operationId"],
            "kind": "prose-span",
            "spanId": prose["sourceBinding"]["spanId"],
            "selected": False,
            "rationale": "Exclude this span from the next future trial handoff.",
        }, {
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": "op-story-summary",
            "kind": "story-state",
            "storyObjectId": self.scene["id"],
            "expectedRevisionId": scene_binding["revisionId"],
            "expectedRevisionDigest": scene_binding["revisionDigest"],
            "path": "/payload/summary",
            "proposedValue": "Mara waits for dawn.",
            "selected": True,
            "rationale": "Keep the modular scene summary aligned with the candidate.",
        }]
        request = {
            "schemaVersion": REVISION_REQUEST_SCHEMA_VERSION,
            "revisionId": "preview-revision-edit-2",
            "requestId": "preview-request-edit-2",
            "idempotencyKey": "preview-idempotency-edit-2",
            "expectedParentRevisionId": created["revision"]["revisionId"],
            "expectedParentRecordDigest": created["revision"]["recordDigest"],
            "title": "Exact dawn patch, revised",
            "rationale": "Prefer state-only review in this proposal revision.",
            "operations": edit_operations,
        }
        revised = self.store.revise(
            self.project_id, "preview-edit", request, actor_id="human:test"
        )["preview"]
        self.assertEqual(2, revised["revision"]["revisionNumber"])
        self.assertFalse(revised["exactDiff"]["changedSpans"][0]["selected"])
        self.assertEqual("Mara waits for dawn.", revised["storyStateOperations"][0]["proposedValue"])
        self.assertFalse(revised["storyStateOperations"][0]["mutationPerformed"])
        self.assertNotEqual(
            "Mara waits for dawn.",
            next(item for item in self.studio.story_objects(self.project_id) if item["id"] == self.scene["id"])["payload"]["summary"],
        )
        replay = self.store.replay(self.project_id, "preview-edit")
        self.assertTrue(replay["valid"])
        self.assertEqual(2, replay["revisionCount"])

    def test_forbidden_missing_overlap_and_nonhuman_operations_append_nothing(self) -> None:
        request = self._create_request("forbidden")
        request["operations"] = [{
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": "op-apply",
            "kind": "apply",
            "spanId": self.diff["changedSpans"][0]["spanId"],
            "selected": True,
            "rationale": "Forbidden.",
        }]
        with self.assertRaises(PatchPreviewError) as forbidden:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("patch_preview_forbidden_operation", forbidden.exception.code)
        request = self._create_request("missing")
        request["operations"] = []
        with self.assertRaises(PatchPreviewError):
            self.store.create(self.project_id, request, actor_id="human:test")
        request = self._create_request("machine")
        with self.assertRaises(PatchPreviewError) as authority:
            self.store.create(self.project_id, request, actor_id="agent:test")
        self.assertEqual("patch_preview_human_authority_required", authority.exception.code)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM patch_preview_proposals")["count"])

    def test_stale_head_blocks_new_edits_but_historical_preview_remains_visible(self) -> None:
        created = self.store.create(
            self.project_id, self._create_request("stale"), actor_id="human:test"
        )["preview"]
        self.studio.ingest_text(self.project_id, BASE + "A new accepted coda.\n", "coda.md")
        historical = self.store.preview(self.project_id, "preview-stale")
        self.assertTrue(historical["staleHead"])
        self.assertFalse(historical["trialReadiness"]["eligible"])
        request = {
            "schemaVersion": REVISION_REQUEST_SCHEMA_VERSION,
            "revisionId": "preview-revision-stale-2",
            "requestId": "preview-request-stale-2",
            "idempotencyKey": "preview-idempotency-stale-2",
            "expectedParentRevisionId": created["revision"]["revisionId"],
            "expectedParentRecordDigest": created["revision"]["recordDigest"],
            "title": "Blocked stale revision",
            "rationale": "This must not append after accepted-head movement.",
            "operations": self.store.template(self.project_id, self.diff["diffId"])["operations"],
        }
        with self.assertRaises(PatchPreviewError) as stale:
            self.store.revise(self.project_id, "preview-stale", request, actor_id="human:test")
        self.assertEqual("patch_preview_stale_head", stale.exception.code)

    def test_story_state_drift_is_visible_and_blocks_another_append(self) -> None:
        template = self.store.template(self.project_id, self.diff["diffId"])
        binding = next(
            item for item in template["affectedStoryObjects"] if item["storyObjectId"] == self.scene["id"]
        )
        request = self._create_request("state-stale")
        request["operations"].append({
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": "op-state-stale-summary",
            "kind": "story-state",
            "storyObjectId": self.scene["id"],
            "expectedRevisionId": binding["revisionId"],
            "expectedRevisionDigest": binding["revisionDigest"],
            "path": "/payload/summary",
            "proposedValue": "Mara waits for dawn.",
            "selected": True,
            "rationale": "Review the candidate scene summary without mutating it.",
        })
        created = self.store.create(self.project_id, request, actor_id="human:test")["preview"]
        self.studio.revise_story_object(
            self.scene["id"], {"summary": "A different accepted modular summary."}, actor_id="human:test"
        )
        historical = self.store.preview(self.project_id, "preview-state-stale")
        self.assertTrue(historical["storyStateStale"])
        self.assertFalse(historical["trialReadiness"]["eligible"])
        revision = {
            "schemaVersion": REVISION_REQUEST_SCHEMA_VERSION,
            "revisionId": "preview-revision-state-stale-2",
            "requestId": "preview-request-state-stale-2",
            "idempotencyKey": "preview-idempotency-state-stale-2",
            "expectedParentRevisionId": created["revision"]["revisionId"],
            "expectedParentRecordDigest": created["revision"]["recordDigest"],
            "title": "Blocked stale state proposal",
            "rationale": "This append must fail because the Story Object revision moved.",
            "operations": request["operations"],
        }
        with self.assertRaises(PatchPreviewError) as stale:
            self.store.revise(
                self.project_id, "preview-state-stale", revision, actor_id="human:test"
            )
        self.assertEqual("patch_preview_story_state_stale", stale.exception.code)
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM patch_preview_revisions WHERE proposal_id=?",
                ("preview-state-stale",),
            )["count"],
        )

    def test_every_never_authorized_operation_and_cross_project_read_fail_closed(self) -> None:
        for index, operation in enumerate(sorted(NEVER_AUTHORIZED_OPERATIONS), start=1):
            request = self._create_request(f"forbidden-{index}")
            request["operations"] = [{
                "schemaVersion": OPERATION_SCHEMA_VERSION,
                "operationId": f"op-forbidden-{index}",
                "kind": operation,
                "spanId": self.diff["changedSpans"][0]["spanId"],
                "selected": True,
                "rationale": "This operation is outside preview authority.",
            }]
            with self.assertRaises(PatchPreviewError) as forbidden:
                self.store.create(self.project_id, request, actor_id="human:test")
            self.assertEqual("patch_preview_forbidden_operation", forbidden.exception.code)
        self.store.create(
            self.project_id, self._create_request("project-scope"), actor_id="human:test"
        )
        other_project = self.studio.create_project("Other Patch Preview")
        with self.assertRaises(PatchPreviewError) as hidden:
            self.store.preview(other_project["id"], "preview-project-scope")
        self.assertEqual(404, hidden.exception.status)
        self.assertEqual("patch_preview_unknown", hidden.exception.code)

    def test_append_only_triggers_and_body_free_lineage_event(self) -> None:
        self.store.create(self.project_id, self._create_request("immutable"), actor_id="human:test")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE patch_preview_revisions SET actor_id='tampered' WHERE proposal_id='preview-immutable'"
            )
        self.db.connection.rollback()
        event = self.db.one(
            "SELECT payload_json FROM events WHERE aggregate_type='patch-preview' ORDER BY sequence DESC LIMIT 1"
        )
        self.assertNotIn("Mara", event["payload_json"])
        self.assertNotIn("diff --git", event["payload_json"])


if __name__ == "__main__":
    unittest.main()
