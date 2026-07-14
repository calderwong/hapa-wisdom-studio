from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    BranchDiffError,
    BranchDiffStore,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.partial_merge import (
    CREATE_REQUEST_SCHEMA_VERSION,
    FOLLOW_UP_REQUEST_SCHEMA_VERSION,
    REVISION_REQUEST_SCHEMA_VERSION,
    SELECTION_REQUEST_SCHEMA_VERSION,
    PartialMergeError,
    PartialMergeStore,
    _digest_document,
    _sealed_digest,
)
from hapa_wisdom_studio.patch_preview import (
    CREATE_REQUEST_SCHEMA_VERSION as PREVIEW_CREATE_SCHEMA_VERSION,
    OPERATION_SCHEMA_VERSION,
    REVISION_REQUEST_SCHEMA_VERSION as PREVIEW_REVISION_SCHEMA_VERSION,
    PatchPreviewStore,
)
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nAt harbor, Mara waits. Later, Mara listens.\n"
TARGET = (
    "# Chapter One\n\nAt harbor, Mara waits until dawn. "
    "Later, Mara listens for bells.\n"
)
FIRST_ONLY = (
    "# Chapter One\n\nAt harbor, Mara waits until dawn. "
    "Later, Mara listens.\n"
)


class PartialMergeStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "partial-merge.sqlite3"
        self.artifact_root = self.root / "artifacts"
        self.db = Database(self.db_path)
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Partial Merge")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, BASE, "base.md")
        self.studio.distill(self.project_id)
        objects = self.studio.story_objects(self.project_id)
        self.scene = next(item for item in objects if item["object_type"] == "scene")
        self.artifacts = ContentArtifactStore(self.db, self.artifact_root)
        self.branches = BranchDiffStore(self.db, self.artifacts)
        self.previews = PatchPreviewStore(self.db, self.branches)
        self.store = PartialMergeStore(self.db, self.branches, self.previews)
        self.base_ref = self._snapshot(BASE, "aref-partial-base", "branch-baseline")
        self.target_ref = self._snapshot(TARGET, "aref-partial-target", "branch-candidate")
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
            reference_id="aref-partial-diff",
            attributes={
                "baseArtifactDigest": self.base_ref["artifact"]["digest"],
                "targetArtifactDigest": self.target_ref["artifact"]["digest"],
                "changeSummary": "Clarify two moments of pressure.",
            },
        )["reference"]
        self.branches.create_branch(
            self.project_id,
            "branch-partial",
            "partial",
            baseline_snapshot_reference_id=self.base_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
        )
        self.diff = self.branches.propose_diff(
            self.project_id,
            "branch-partial",
            "diff-partial",
            target_snapshot_reference_id=self.target_ref["referenceId"],
            diff_reference_id=self.diff_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": "scope-partial",
                "baseStartOffset": 0,
                "baseEndOffset": len(BASE),
                "storyObjectIds": [self.scene["id"]],
            }],
            affected_story_object_ids=[self.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Clarify two moments of pressure.",
                "intent": "Separate the deadline from the later warning.",
                "narrativeEffects": ["The scene gains two distinct pressure cues."],
                "continuityRisks": ["The second cue may feel too explicit."],
            },
        )["diff"]
        self.preview = self._create_preview()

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

    def _create_preview(self, *, exclude_second: bool = False) -> dict:
        template = self.previews.template(self.project_id, self.diff["diffId"])
        operations = copy.deepcopy(template["operations"])
        if exclude_second:
            operations[1]["selected"] = False
            operations[1]["rationale"] = "Exclude the second cue from this preview."
        request = {
            "schemaVersion": PREVIEW_CREATE_SCHEMA_VERSION,
            "proposalId": "preview-partial",
            "revisionId": "preview-partial-revision-1",
            "requestId": "preview-partial-request-1",
            "idempotencyKey": "preview-partial-idempotency-1",
            "branchId": self.diff["branchId"],
            "diffId": self.diff["diffId"],
            "expectedDiffRecordDigest": self.diff["recordDigest"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "title": "Two exact cue changes",
            "rationale": "Review both changes without applying them.",
            "operations": operations,
        }
        return self.previews.create(
            self.project_id,
            request,
            actor_id="human:test",
        )["preview"]

    def _bindings(self) -> dict:
        return copy.deepcopy(self.store.template(
            self.project_id,
            self.preview["proposalId"],
        )["sourceBindings"])

    def _selections(self, *, accept_index: int = 0) -> list[dict]:
        template = self.store.template(self.project_id, self.preview["proposalId"])
        prose = [
            item for item in template["selectionItems"]
            if item["kind"] == "prose-span"
        ]
        prose.sort(
            key=lambda item: (
                item["sourceBinding"]["baseStartOffset"],
                item["sourceBinding"]["baseEndOffset"],
                item["operationId"],
            )
        )
        return [{
            "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
            "operationId": item["operationId"],
            "disposition": "accept" if index == accept_index else "discard",
            "rationale": (
                "Keep this exact change." if index == accept_index
                else "Hold this exact change for bounded reconsideration."
            ),
        } for index, item in enumerate(prose)]

    @staticmethod
    def _tickets(selections: list[dict], suffix: str = "one") -> list[dict]:
        discarded = [
            item["operationId"] for item in selections
            if item["disposition"] == "discard"
        ]
        return [{
            "schemaVersion": FOLLOW_UP_REQUEST_SCHEMA_VERSION,
            "ticketId": f"follow-up-{suffix}",
            "title": "Reconsider discarded exact changes",
            "action": "reconsider",
            "owner": "human:writer",
            "operationIds": discarded,
            "reason": "The human excluded these exact operations from this projection.",
            "completionCriteria": "Append a new explicit decision or retire each operation.",
        }]

    def _create_request(self, suffix: str = "one", *, accept_index: int = 0) -> dict:
        bindings = self._bindings()
        selections = self._selections(accept_index=accept_index)
        return {
            "schemaVersion": CREATE_REQUEST_SCHEMA_VERSION,
            "partialMergeId": f"partial-merge-{suffix}",
            "selectionRevisionId": f"partial-merge-{suffix}-revision-1",
            "requestId": f"partial-merge-{suffix}-request-1",
            "idempotencyKey": f"partial-merge-{suffix}-idempotency-1",
            "branchId": bindings["branch"]["branchId"],
            "expectedBranchRecordDigest": bindings["branch"]["branchRecordDigest"],
            "diffId": bindings["diff"]["diffId"],
            "expectedDiffRecordDigest": bindings["diff"]["diffRecordDigest"],
            "previewProposalId": bindings["preview"]["proposalId"],
            "expectedPreviewRevisionId": bindings["preview"]["revisionId"],
            "expectedPreviewRecordDigest": bindings["preview"]["recordDigest"],
            "expectedPreviewImpactDigest": bindings["preview"]["impactDigest"],
            "expectedHeadVersionId": bindings["acceptedHead"]["manuscriptVersionId"],
            "expectedHeadDigest": bindings["acceptedHead"]["manuscriptDigest"],
            "title": "Human partial merge decision",
            "rationale": "Keep the dawn cue and defer the bells cue.",
            "selections": selections,
            "followUpTickets": self._tickets(selections, suffix),
        }

    def _revision_request(
        self,
        created: dict,
        suffix: str = "two",
        *,
        accept_index: int = 1,
    ) -> dict:
        bindings = created["revision"]["sourceBindings"]
        selections = self._selections(accept_index=accept_index)
        return {
            "schemaVersion": REVISION_REQUEST_SCHEMA_VERSION,
            "selectionRevisionId": f"partial-merge-revision-{suffix}",
            "requestId": f"partial-merge-request-{suffix}",
            "idempotencyKey": f"partial-merge-idempotency-{suffix}",
            "expectedParentRevisionId": created["revision"]["revisionId"],
            "expectedParentRecordDigest": created["revision"]["recordDigest"],
            "branchId": bindings["branch"]["branchId"],
            "expectedBranchRecordDigest": bindings["branch"]["branchRecordDigest"],
            "diffId": bindings["diff"]["diffId"],
            "expectedDiffRecordDigest": bindings["diff"]["diffRecordDigest"],
            "previewProposalId": bindings["preview"]["proposalId"],
            "expectedPreviewRevisionId": bindings["preview"]["revisionId"],
            "expectedPreviewRecordDigest": bindings["preview"]["recordDigest"],
            "expectedPreviewImpactDigest": bindings["preview"]["impactDigest"],
            "expectedHeadVersionId": bindings["acceptedHead"]["manuscriptVersionId"],
            "expectedHeadDigest": bindings["acceptedHead"]["manuscriptDigest"],
            "title": "Revised human partial merge decision",
            "rationale": "Swap which exact cue advances to a derived branch.",
            "selections": selections,
            "followUpTickets": self._tickets(selections, suffix),
        }

    def test_exact_partial_selection_projects_without_mutating_and_blocks_full_diff_accept(self) -> None:
        before_head = self.studio.get_project(self.project_id)["current_manuscript_version_id"]
        result = self.store.create(
            self.project_id,
            self._create_request(),
            actor_id="human:test",
        )
        view = result["partialMerge"]
        self.assertEqual(FIRST_ONLY, view["projectedCandidate"]["projectedTargetText"])
        self.assertEqual(BASE, view["projectedCandidate"]["baselineText"])
        self.assertEqual(TARGET, view["projectedCandidate"]["originalTargetText"])
        self.assertEqual(
            ["accept", "discard"],
            [item["disposition"] for item in view["proseComparisons"]],
        )
        self.assertEqual(
            [view["proseComparisons"][1]["operationId"]],
            view["followUpTickets"][0]["operationIds"],
        )
        self.assertEqual(
            before_head,
            self.studio.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertFalse(view["authority"]["applyAllowed"])
        self.assertTrue(view["authority"]["separateDerivedBranchDiffRequired"])
        self.assertEqual(
            "not-invoked",
            view["revision"]["authority"]["avatarParticipation"],
        )

        with self.assertRaises(BranchDiffError) as blocked:
            self.branches.decide_head(
                self.project_id,
                "decision-full-diff-forbidden",
                "branch-diff",
                self.diff["diffId"],
                "accept",
                expected_head_version_id=self.ingest["manuscriptVersionId"],
                expected_head_digest=self.ingest["contentDigest"],
                rationale="This must not restore the discarded span.",
                actor_id="human:test",
            )
        self.assertEqual(
            "branch_diff_partial_merge_requires_derived_diff",
            blocked.exception.code,
        )
        self.assertEqual(
            before_head,
            self.studio.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS count FROM revision_head_decisions WHERE proposal_id=?",
                (self.diff["diffId"],),
            )["count"],
        )
        with self.assertRaises(sqlite3.IntegrityError) as storage_guard:
            self.db.connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "decision-direct-sql-forbidden", self.project_id, 1, None, None,
                    "branch-diff", self.diff["diffId"], "accept",
                    self.ingest["manuscriptVersionId"], self.ingest["contentDigest"],
                    self.ingest["manuscriptVersionId"], self.ingest["contentDigest"],
                    None, "{}", "0" * 64, "human:test", "2026-07-13T00:00:00Z",
                ),
            )
        self.db.connection.rollback()
        self.assertIn(
            "partial_merge_requires_derived_branch_diff",
            str(storage_guard.exception),
        )

    def test_materialized_partial_projection_requires_reviewed_writer_adapter(self) -> None:
        partial = self.store.create(
            self.project_id,
            self._create_request("derived-lineage"),
            actor_id="human:test",
        )["partialMerge"]
        projected = partial["projectedCandidate"]
        self.assertEqual(FIRST_ONLY, projected["projectedTargetText"])
        target = self._snapshot(
            projected["projectedTargetText"],
            "aref-partial-derived-target",
            "branch-candidate",
        )
        patch = canonical_unified_diff(
            BASE,
            projected["projectedTargetText"],
            self.base_ref["artifact"]["digest"],
            target["artifact"]["digest"],
        )
        diff_reference = self.artifacts.put_text(
            self.project_id,
            patch,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-partial-derived-diff",
            attributes={
                "baseArtifactDigest": self.base_ref["artifact"]["digest"],
                "targetArtifactDigest": target["artifact"]["digest"],
                "changeSummary": "Materialize only the human-selected exact span.",
            },
        )["reference"]
        self.branches.create_branch(
            self.project_id,
            "branch-partial-derived",
            "partial-derived",
            baseline_snapshot_reference_id=self.base_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
        )
        derived = self.branches.propose_diff(
            self.project_id,
            "branch-partial-derived",
            "diff-partial-derived",
            target_snapshot_reference_id=target["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": "scope-partial-derived",
                "baseStartOffset": 0,
                "baseEndOffset": len(BASE),
                "storyObjectIds": [self.scene["id"]],
            }],
            affected_story_object_ids=[self.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Materialize the selected dawn cue only.",
                "intent": "Carry the exact partial selection into a peer proposal.",
                "narrativeEffects": ["Only the selected pressure cue remains."],
                "continuityRisks": ["Independent Sentinel review remains required."],
            },
        )["diff"]
        self.assertEqual(
            partial["revision"]["transactionProjection"]["projectedTargetDigest"],
            derived["target"]["snapshotDigest"],
        )
        before = {
            "head": self.studio.get_project(self.project_id)[
                "current_manuscript_version_id"
            ],
            "versions": self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "decisions": self.db.one(
                "SELECT COUNT(*) AS count FROM revision_head_decisions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "headEvents": self.db.one(
                """SELECT COUNT(*) AS count FROM revision_branch_lineage_events
                   WHERE project_id=? AND event_type='head-decision'""",
                (self.project_id,),
            )["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
            "authority": self.db.one(
                "SELECT COUNT(*) AS count FROM tool_authority_audit"
            )["count"],
        }
        with self.assertRaises(BranchDiffError) as blocked:
            self.branches.decide_head(
                self.project_id,
                "decision-partial-derived-without-writer-adapter",
                "branch-diff",
                derived["diffId"],
                "accept",
                expected_head_version_id=self.ingest["manuscriptVersionId"],
                expected_head_digest=self.ingest["contentDigest"],
                rationale="A digest match alone is not reviewed Writer lineage.",
                actor_id="human:test",
            )
        self.assertEqual(
            "branch_diff_reviewed_writer_lineage_required", blocked.exception.code
        )
        with self.assertRaises(sqlite3.IntegrityError) as direct_sql:
            self.db.connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "decision-direct-sql-partial-derived",
                    self.project_id,
                    1,
                    None,
                    None,
                    "branch-diff",
                    derived["diffId"],
                    "accept",
                    self.ingest["manuscriptVersionId"],
                    self.ingest["contentDigest"],
                    self.ingest["manuscriptVersionId"],
                    self.ingest["contentDigest"],
                    None,
                    "{}",
                    "0" * 64,
                    "human:test",
                    "2026-07-13T00:00:00Z",
                ),
            )
        self.db.connection.rollback()
        self.assertIn(
            "partial_merge_projection_requires_reviewed_writer_lineage",
            str(direct_sql.exception),
        )
        after = {
            "head": self.studio.get_project(self.project_id)[
                "current_manuscript_version_id"
            ],
            "versions": self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "decisions": self.db.one(
                "SELECT COUNT(*) AS count FROM revision_head_decisions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "headEvents": self.db.one(
                """SELECT COUNT(*) AS count FROM revision_branch_lineage_events
                   WHERE project_id=? AND event_type='head-decision'""",
                (self.project_id,),
            )["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
            "authority": self.db.one(
                "SELECT COUNT(*) AS count FROM tool_authority_audit"
            )["count"],
        }
        self.assertEqual(before, after)

    def test_implicit_all_one_side_nonhuman_and_closed_input_append_nothing(self) -> None:
        template = self.store.template(self.project_id, self.preview["proposalId"])
        self.assertTrue(template["readiness"]["eligible"])
        self.assertTrue(all(
            item["disposition"] == "undecided"
            for item in template["selectionItems"]
        ))
        request = self._create_request("missing")
        request["selections"] = request["selections"][:-1]
        with self.assertRaises(PartialMergeError) as missing:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_implicit_selection_forbidden", missing.exception.code)

        request = self._create_request("all-accept")
        for item in request["selections"]:
            item["disposition"] = "accept"
        request["followUpTickets"] = self._tickets(request["selections"], "all-accept")
        with self.assertRaises(PartialMergeError) as not_partial:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_not_partial", not_partial.exception.code)

        with self.assertRaises(PartialMergeError) as authority:
            self.store.create(
                self.project_id,
                self._create_request("machine"),
                actor_id="agent:editor",
            )
        self.assertEqual("partial_merge_human_authority_required", authority.exception.code)
        denied_authority = self.store.tool_authority.list(
            project_id=self.project_id,
            action="propose",
            decision="deny",
        )
        self.assertEqual(1, denied_authority["count"])
        self.assertEqual("partial-merge", denied_authority["items"][0]["scope"])

        request = self._create_request("open")
        request["apply"] = True
        with self.assertRaises(PartialMergeError) as closed:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_input_invalid", closed.exception.code)
        self.assertEqual(
            0,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_transactions")["count"],
        )

    def test_follow_up_coverage_is_exact_bounded_and_never_dispatches(self) -> None:
        request = self._create_request("missing-ticket")
        request["followUpTickets"][0]["operationIds"] = []
        with self.assertRaises(PartialMergeError) as empty:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_input_invalid", empty.exception.code)

        request = self._create_request("accepted-ticket")
        accepted_id = next(
            item["operationId"] for item in request["selections"]
            if item["disposition"] == "accept"
        )
        request["followUpTickets"][0]["operationIds"].append(accepted_id)
        with self.assertRaises(PartialMergeError) as accepted:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_follow_up_invalid", accepted.exception.code)

        created = self.store.create(
            self.project_id,
            self._create_request("ticket-ok"),
            actor_id="human:test",
        )["partialMerge"]
        ticket = created["followUpTickets"][0]
        self.assertEqual("recorded-not-dispatched", ticket["status"])
        self.assertFalse(ticket["externalTicketMutationPerformed"])
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='partial-merge.selection-appended'"
        )
        payload = json.loads(event["payload_json"])
        self.assertNotIn("until dawn", event["payload_json"])
        self.assertNotIn("for bells", event["payload_json"])
        self.assertNotIn("baselineText", payload)
        self.assertNotIn("projectedTargetText", payload)

    def test_preview_exclusion_cannot_be_accepted(self) -> None:
        operations = copy.deepcopy(
            self.previews.template(self.project_id, self.diff["diffId"])["operations"]
        )
        operations[1]["selected"] = False
        operations[1]["rationale"] = "Exclude the second cue from this preview."
        self.preview = self.previews.revise(
            self.project_id,
            self.preview["proposalId"],
            {
                "schemaVersion": PREVIEW_REVISION_SCHEMA_VERSION,
                "revisionId": "preview-partial-revision-2",
                "requestId": "preview-partial-request-2",
                "idempotencyKey": "preview-partial-idempotency-2",
                "expectedParentRevisionId": self.preview["revision"]["revisionId"],
                "expectedParentRecordDigest": self.preview["revision"]["recordDigest"],
                "title": "Exclude the later cue",
                "rationale": "The later cue is not eligible for acceptance yet.",
                "operations": operations,
            },
            actor_id="human:test",
        )["preview"]
        request = self._create_request("excluded", accept_index=1)
        with self.assertRaises(PartialMergeError) as excluded:
            self.store.create(self.project_id, request, actor_id="human:test")
        self.assertEqual("partial_merge_preview_exclusion_conflict", excluded.exception.code)

    def test_story_state_selection_is_explicit_but_remains_inert(self) -> None:
        preview_template = self.previews.template(self.project_id, self.diff["diffId"])
        binding = next(
            item for item in preview_template["affectedStoryObjects"]
            if item["storyObjectId"] == self.scene["id"]
        )
        operations = copy.deepcopy(preview_template["operations"])
        operations.append({
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": "op-partial-scene-summary",
            "kind": "story-state",
            "storyObjectId": self.scene["id"],
            "expectedRevisionId": binding["revisionId"],
            "expectedRevisionDigest": binding["revisionDigest"],
            "path": "/payload/summary",
            "proposedValue": "Mara waits for dawn and listens for bells.",
            "selected": True,
            "rationale": "Keep the modular scene proposal visible but inert.",
        })
        self.preview = self.previews.revise(
            self.project_id,
            self.preview["proposalId"],
            {
                "schemaVersion": PREVIEW_REVISION_SCHEMA_VERSION,
                "revisionId": "preview-partial-state-revision-2",
                "requestId": "preview-partial-state-request-2",
                "idempotencyKey": "preview-partial-state-idempotency-2",
                "expectedParentRevisionId": self.preview["revision"]["revisionId"],
                "expectedParentRecordDigest": self.preview["revision"]["recordDigest"],
                "title": "Two cues with a modular scene proposal",
                "rationale": "Review prose and state separately without applying either.",
                "operations": operations,
            },
            actor_id="human:test",
        )["preview"]
        request = self._create_request("story-state")
        request["selections"].append({
            "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
            "operationId": "op-partial-scene-summary",
            "disposition": "accept",
            "rationale": "Advance this exact state proposal only to a future derived workflow.",
        })
        before = next(
            item for item in self.studio.story_objects(self.project_id)
            if item["id"] == self.scene["id"]
        )["payload"]["summary"]
        view = self.store.create(
            self.project_id,
            request,
            actor_id="human:test",
        )["partialMerge"]
        comparison = view["storyStateComparisons"][0]
        self.assertEqual("accept", comparison["disposition"])
        self.assertFalse(comparison["mutationPerformed"])
        after = next(
            item for item in self.studio.story_objects(self.project_id)
            if item["id"] == self.scene["id"]
        )["payload"]["summary"]
        self.assertEqual(before, after)
        self.assertFalse(view["revision"]["authority"]["storyStateMutationPerformed"])

    def test_story_state_revision_drift_blocks_partial_selection(self) -> None:
        preview_template = self.previews.template(self.project_id, self.diff["diffId"])
        binding = next(
            item for item in preview_template["affectedStoryObjects"]
            if item["storyObjectId"] == self.scene["id"]
        )
        operations = copy.deepcopy(preview_template["operations"])
        operations.append({
            "schemaVersion": OPERATION_SCHEMA_VERSION,
            "operationId": "op-partial-stale-scene-summary",
            "kind": "story-state",
            "storyObjectId": self.scene["id"],
            "expectedRevisionId": binding["revisionId"],
            "expectedRevisionDigest": binding["revisionDigest"],
            "path": "/payload/summary",
            "proposedValue": "Mara waits for dawn and listens for bells.",
            "selected": True,
            "rationale": "Bind the exact current scene revision.",
        })
        self.preview = self.previews.revise(
            self.project_id,
            self.preview["proposalId"],
            {
                "schemaVersion": PREVIEW_REVISION_SCHEMA_VERSION,
                "revisionId": "preview-partial-stale-state-revision-2",
                "requestId": "preview-partial-stale-state-request-2",
                "idempotencyKey": "preview-partial-stale-state-idempotency-2",
                "expectedParentRevisionId": self.preview["revision"]["revisionId"],
                "expectedParentRecordDigest": self.preview["revision"]["recordDigest"],
                "title": "A state-bound exact preview",
                "rationale": "The later partial decision must use this exact Story Object revision.",
                "operations": operations,
            },
            actor_id="human:test",
        )["preview"]
        self.studio.revise_story_object(
            self.scene["id"],
            {"summary": "A different accepted modular summary."},
            actor_id="human:test",
        )
        request = self._create_request("stale-story-state")
        with self.assertRaises(PartialMergeError) as stale:
            self.store.create(
                self.project_id,
                request,
                actor_id="human:test",
            )
        self.assertEqual("partial_merge_source_stale", stale.exception.code)
        self.assertIn("storyStateMoved", stale.exception.details["reasons"])
        self.assertEqual(
            0,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_transactions")["count"],
        )

    def test_append_only_revision_replay_recovery_and_stale_parent(self) -> None:
        created = self.store.create(
            self.project_id,
            self._create_request("chain"),
            actor_id="human:test",
        )["partialMerge"]
        request = self._revision_request(created, "chain-2")
        revised = self.store.revise(
            self.project_id,
            created["partialMergeId"],
            request,
            actor_id="human:editor",
        )["partialMerge"]
        self.assertEqual(2, revised["revision"]["revisionNumber"])
        self.assertEqual(
            created["revision"]["recordDigest"],
            revised["revision"]["parentRecordDigest"],
        )
        historical = self.store.get(
            self.project_id,
            created["partialMergeId"],
            revision_id=created["revision"]["revisionId"],
        )
        self.assertEqual(1, historical["revision"]["revisionNumber"])
        self.assertEqual(FIRST_ONLY, historical["projectedCandidate"]["projectedTargetText"])
        replay = self.store.replay(self.project_id, created["partialMergeId"])
        self.assertTrue(replay["valid"])
        self.assertEqual(2, replay["revisionCount"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["count"])
        listing = self.store.list(self.project_id)
        self.assertEqual(1, listing["count"])
        self.assertEqual(2, listing["items"][0]["revisionNumber"])
        self.assertEqual(created["partialMergeId"], listing["items"][0]["partialMergeId"])

        stale_request = self._revision_request(created, "chain-stale")
        with self.assertRaises(PartialMergeError) as stale:
            self.store.revise(
                self.project_id,
                created["partialMergeId"],
                stale_request,
                actor_id="human:test",
            )
        self.assertEqual("partial_merge_parent_stale", stale.exception.code)

    def test_source_movement_blocks_append_but_historical_read_remains(self) -> None:
        create_request = self._create_request("stale")
        created = self.store.create(
            self.project_id,
            create_request,
            actor_id="human:test",
        )["partialMerge"]
        self.studio.ingest_text(
            self.project_id,
            BASE + "A new accepted coda.\n",
            "coda.md",
        )
        historical = self.store.get(self.project_id, created["partialMergeId"])
        self.assertTrue(historical["sourceStatus"]["acceptedHeadMoved"])
        retried = self.store.create(
            self.project_id,
            create_request,
            actor_id="human:test",
        )
        self.assertTrue(retried["idempotentReplay"])
        self.assertTrue(retried["partialMerge"]["sourceStatus"]["acceptedHeadMoved"])
        request = self._revision_request(created, "stale-2")
        with self.assertRaises(PartialMergeError) as stale:
            self.store.revise(
                self.project_id,
                created["partialMergeId"],
                request,
                actor_id="human:test",
            )
        self.assertEqual("partial_merge_source_stale", stale.exception.code)

    def test_preview_tail_movement_blocks_an_old_exact_decision_request(self) -> None:
        old_request = self._create_request("old-preview")
        operations = copy.deepcopy(
            self.previews.template(self.project_id, self.diff["diffId"])["operations"]
        )
        self.preview = self.previews.revise(
            self.project_id,
            self.preview["proposalId"],
            {
                "schemaVersion": PREVIEW_REVISION_SCHEMA_VERSION,
                "revisionId": "preview-tail-moved-revision-2",
                "requestId": "preview-tail-moved-request-2",
                "idempotencyKey": "preview-tail-moved-idempotency-2",
                "expectedParentRevisionId": self.preview["revision"]["revisionId"],
                "expectedParentRecordDigest": self.preview["revision"]["recordDigest"],
                "title": "A newer exact preview revision",
                "rationale": "Move the preview tail without changing the immutable old revision.",
                "operations": operations,
            },
            actor_id="human:test",
        )["preview"]
        with self.assertRaises(PartialMergeError) as stale:
            self.store.create(
                self.project_id,
                old_request,
                actor_id="human:test",
            )
        self.assertEqual("partial_merge_source_stale", stale.exception.code)
        self.assertIn("previewTailMoved", stale.exception.details["reasons"])
        self.assertEqual(
            0,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_transactions")["count"],
        )

    def test_concurrent_decisions_yield_one_append_only_winner(self) -> None:
        barrier = threading.Barrier(2)
        results: list[tuple[str, str]] = []
        lock = threading.Lock()

        class RacingStore(PartialMergeStore):
            def _projection(self, *args, **kwargs):  # type: ignore[no-untyped-def]
                value = super()._projection(*args, **kwargs)
                if not getattr(self, "_race_projection_reached", False):
                    self._race_projection_reached = True
                    barrier.wait(timeout=10)
                return value

        requests = [
            self._create_request("race-a", accept_index=0),
            self._create_request("race-b", accept_index=1),
        ]

        def contender(request: dict) -> None:
            db = Database(self.db_path)
            try:
                artifacts = ContentArtifactStore(db, self.artifact_root)
                branches = BranchDiffStore(db, artifacts)
                previews = PatchPreviewStore(db, branches)
                store = RacingStore(db, branches, previews)
                try:
                    value = store.create(self.project_id, request, actor_id="human:test")
                    outcome = ("ok", value["partialMerge"]["partialMergeId"])
                except PartialMergeError as error:
                    outcome = ("error", error.code)
                with lock:
                    results.append(outcome)
            finally:
                db.close()

        threads = [threading.Thread(target=contender, args=(request,)) for request in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(1, sum(kind == "ok" for kind, _ in results))
        self.assertEqual(1, sum(kind == "error" for kind, _ in results))
        self.assertEqual(
            1,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_transactions")["count"],
        )
        self.assertEqual(
            1,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_revisions")["count"],
        )

    def test_concurrent_revisions_from_one_parent_yield_one_successor(self) -> None:
        created = self.store.create(
            self.project_id,
            self._create_request("revision-race"),
            actor_id="human:test",
        )["partialMerge"]
        barrier = threading.Barrier(2)
        results: list[tuple[str, str]] = []
        lock = threading.Lock()

        class RacingStore(PartialMergeStore):
            def _projection(self, *args, **kwargs):  # type: ignore[no-untyped-def]
                value = super()._projection(*args, **kwargs)
                if not getattr(self, "_race_projection_reached", False):
                    self._race_projection_reached = True
                    barrier.wait(timeout=10)
                return value

        requests = [
            self._revision_request(created, "race-revision-a", accept_index=0),
            self._revision_request(created, "race-revision-b", accept_index=1),
        ]

        def contender(request: dict) -> None:
            db = Database(self.db_path)
            try:
                artifacts = ContentArtifactStore(db, self.artifact_root)
                branches = BranchDiffStore(db, artifacts)
                previews = PatchPreviewStore(db, branches)
                store = RacingStore(db, branches, previews)
                try:
                    value = store.revise(
                        self.project_id,
                        created["partialMergeId"],
                        request,
                        actor_id="human:test",
                    )
                    outcome = ("ok", value["partialMerge"]["revision"]["revisionId"])
                except PartialMergeError as error:
                    outcome = ("error", error.code)
                with lock:
                    results.append(outcome)
            finally:
                db.close()

        threads = [threading.Thread(target=contender, args=(request,)) for request in requests]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(1, sum(kind == "ok" for kind, _ in results))
        self.assertEqual(1, sum(kind == "error" for kind, _ in results))
        self.assertEqual(
            2,
            self.db.one("SELECT COUNT(*) AS count FROM partial_merge_revisions")["count"],
        )
        self.assertEqual(
            2,
            self.store.replay(self.project_id, created["partialMergeId"])["revisionCount"],
        )

    def test_tamper_and_cross_project_reads_fail_closed(self) -> None:
        created = self.store.create(
            self.project_id,
            self._create_request("tamper"),
            actor_id="human:test",
        )["partialMerge"]
        other = self.studio.create_project("Other")
        with self.assertRaises(PartialMergeError) as ownership:
            self.store.get(other["id"], created["partialMergeId"])
        self.assertEqual("partial_merge_unknown", ownership.exception.code)

        self.db.connection.execute("DROP TRIGGER partial_merge_revisions_no_update")
        row = self.db.one(
            "SELECT revision_id,record_json FROM partial_merge_revisions WHERE partial_merge_id=?",
            (created["partialMergeId"],),
        )
        record = json.loads(row["record_json"])
        discarded = next(
            item for item in record["decision"]["selections"]
            if item["kind"] == "prose-span" and item["disposition"] == "discard"
        )
        discarded["sourceBinding"]["baseStartOffset"] += 1
        discarded["selectionDigest"] = _sealed_digest(discarded, "selectionDigest")
        record["decision"]["selectionDigest"] = _digest_document(
            {"items": record["decision"]["selections"]}
        )
        selection_digests = {
            item["operationId"]: item["selectionDigest"]
            for item in record["decision"]["selections"]
        }
        for ticket in record["followUpTickets"]:
            ticket["operationSelectionDigests"] = [{
                "operationId": operation_id,
                "selectionDigest": selection_digests[operation_id],
            } for operation_id in sorted(ticket["operationIds"])]
            ticket["ticketDigest"] = _sealed_digest(ticket, "ticketDigest")
        record["followUpDigest"] = _digest_document(
            {"items": record["followUpTickets"]}
        )
        record["causalChain"] = self.store._causal_chain(
            record["sourceBindings"],
            record["decision"]["selectionDigest"],
            record["followUpDigest"],
            record["transactionProjection"]["projectionDigest"],
        )
        record["causalTailDigest"] = record["causalChain"][-1]["stepDigest"]
        record["recordDigest"] = _sealed_digest(record)
        self.db.connection.execute(
            "UPDATE partial_merge_revisions SET record_json=?,record_digest=? WHERE revision_id=?",
            (json.dumps(record), record["recordDigest"], row["revision_id"]),
        )
        self.db.connection.commit()
        with self.assertRaises(PartialMergeError) as tampered:
            self.store.replay(self.project_id, created["partialMergeId"])
        self.assertEqual("partial_merge_store_tampered", tampered.exception.code)

    def test_portable_partial_merge_schemas_are_parseable_and_close_every_contract_object(self) -> None:
        schema_root = Path(__file__).resolve().parents[1] / "schemas"
        names = [
            "partial-merge-common.schema.json",
            "partial-merge-selection-request.schema.json",
            "partial-merge-follow-up-ticket-request.schema.json",
            "partial-merge-create-request.schema.json",
            "partial-merge-revision-request.schema.json",
            "partial-merge-template.schema.json",
            "partial-merge-revision.schema.json",
            "partial-merge.schema.json",
            "partial-merge-list.schema.json",
            "partial-merge-replay.schema.json",
            "partial-merge-recovery.schema.json",
            "partial-merge-put-result.schema.json",
            "partial-merge-revision-put-result.schema.json",
        ]

        def assert_closed_objects(value: object, path: str) -> None:
            if isinstance(value, dict):
                if value.get("type") == "object":
                    self.assertIs(
                        False,
                        value.get("additionalProperties"),
                        f"{path} must close its object contract",
                    )
                for key, nested in value.items():
                    assert_closed_objects(nested, f"{path}/{key}")
            elif isinstance(value, list):
                for index, nested in enumerate(value):
                    assert_closed_objects(nested, f"{path}/{index}")

        for name in names:
            schema = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
            self.assertIs(False, schema["additionalProperties"])
            assert_closed_objects(schema, name)


if __name__ == "__main__":
    unittest.main()
