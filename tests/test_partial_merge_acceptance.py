from __future__ import annotations

import copy
import io
import json
import sqlite3
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from unittest import mock

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.branch_diff import (
    BranchDiffError,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.continuity_sentinel import ContinuitySentinelStore
from hapa_wisdom_studio.partial_merge import (
    CREATE_REQUEST_SCHEMA_VERSION as PARTIAL_CREATE_VERSION,
    FOLLOW_UP_REQUEST_SCHEMA_VERSION,
    REVISION_REQUEST_SCHEMA_VERSION as PARTIAL_REVISION_VERSION,
    SELECTION_REQUEST_SCHEMA_VERSION,
    PartialMergeStore,
)
from hapa_wisdom_studio.partial_merge_acceptance import (
    REQUEST_VERSION,
    PartialMergeAcceptanceError,
    PartialMergeAcceptanceStore,
)
from hapa_wisdom_studio.patch_preview import (
    CREATE_REQUEST_SCHEMA_VERSION as PREVIEW_CREATE_VERSION,
)
from hapa_wisdom_studio.rewrite_review import RewriteReviewService
from hapa_wisdom_studio.rewrite_variant_store import (
    CREATE_VERSION as REWRITE_CREATE_VERSION,
    REVISION_REQUEST_VERSION as REWRITE_REVISION_VERSION,
    RewriteVariantStore,
)
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests import test_continuity_sentinel as sentinel_fixture
from tests import test_writer_generation as writer_fixture


class PartialMergeAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = writer_fixture.WriterGenerationTests(
            "test_verified_generation_creates_distinct_inert_branches_and_replays"
        )
        self.fixture.setUp()
        self.db = self.fixture.db
        self.project_id = self.fixture.project_id
        base = writer_fixture.BASE
        reference = base.replace("At harbor,", "At the old harbor,").replace(
            "Mara waits.", "Mara waits until dawn."
        )
        target_ref = self.fixture._snapshot(
            reference, "aref-partial-accept-reference", "branch-candidate"
        )
        patch = canonical_unified_diff(
            base,
            reference,
            self.fixture.ingest["contentDigest"],
            target_ref["artifact"]["digest"],
        )
        diff_ref = self.fixture.artifacts.put_text(
            self.project_id,
            patch,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-partial-accept-reference-diff",
            attributes={
                "baseArtifactDigest": self.fixture.ingest["contentDigest"],
                "targetArtifactDigest": target_ref["artifact"]["digest"],
                "changeSummary": "Expose two independently selectable exact spans.",
            },
        )["reference"]
        self.fixture.branches.create_branch(
            self.project_id,
            "branch-partial-accept-reference",
            "partial-accept-reference",
            baseline_snapshot_reference_id=self.fixture.base_ref["referenceId"],
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
        )
        source_diff = self.fixture.branches.propose_diff(
            self.project_id,
            "branch-partial-accept-reference",
            "diff-partial-accept-reference",
            target_snapshot_reference_id=target_ref["referenceId"],
            diff_reference_id=diff_ref["referenceId"],
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=[
                {
                    "scopeId": "scope-partial-accept",
                    "baseStartOffset": 0,
                    "baseEndOffset": len(base),
                    "storyObjectIds": [self.fixture.scene["id"]],
                }
            ],
            affected_story_object_ids=[self.fixture.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Expose two exact rewrite slots.",
                "intent": "Test explicit human selection of a strict subset.",
                "narrativeEffects": ["Two separate pressure details may be revised."],
                "continuityRisks": ["Preserve the scarf and unanswered silence."],
            },
        )["diff"]
        self.manual_diff = source_diff
        operations = self.fixture.previews.template(
            self.project_id, source_diff["diffId"]
        )["operations"]
        self.assertGreaterEqual(len(operations), 2)
        self.fixture.preview = self.fixture.previews.create(
            self.project_id,
            {
                "schemaVersion": PREVIEW_CREATE_VERSION,
                "proposalId": "preview-partial-accept-writer-source",
                "revisionId": "preview-partial-accept-writer-source-r1",
                "requestId": "preview-partial-accept-writer-source-request-r1",
                "idempotencyKey": "preview-partial-accept-writer-source-idempotency-r1",
                "branchId": source_diff["branchId"],
                "diffId": source_diff["diffId"],
                "expectedDiffRecordDigest": source_diff["recordDigest"],
                "expectedHeadVersionId": self.fixture.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.fixture.ingest["contentDigest"],
                "title": "Two exact Writer permissions",
                "rationale": "Keep the two exact slots independently selectable.",
                "operations": operations,
            },
            actor_id="human:creative-director",
        )["preview"]

        self.writer, _ = self.fixture.store()
        generated = self.writer.generate(
            self.project_id,
            self.fixture.command("partial-acceptance", variants=1),
            actor_id="agent:writer-requester",
            allow_test=True,
        )
        self.variant = generated["variants"][0]
        self.sentinels = ContinuitySentinelStore(
            self.db,
            self.fixture.artifacts,
            self.fixture.branches,
            self.fixture.previews,
        )
        helper = sentinel_fixture.ContinuitySentinelTests("runTest")
        helper.fixture = self.fixture
        helper.variant = self.variant
        helper.store = self.sentinels
        helper.template = self.sentinels.template(
            self.project_id, self.variant["variantId"]
        )
        self.sentinel_helper = helper
        self.sentinel_revision = self.sentinels.append(
            self.project_id,
            helper.command("partial-acceptance"),
            actor_id="agent:continuity-reviewer",
        )["revision"]

        self.rewrites = RewriteVariantStore(self.db, self.writer)
        generation_row = self.db.one(
            "SELECT record_digest FROM writer_generation_runs WHERE generation_id=?",
            (self.variant["generationId"],),
        )
        captured = self.rewrites.capture(
            self.project_id,
            {
                "schemaVersion": REWRITE_CREATE_VERSION,
                "rewriteVariantId": "rewrite-partial-acceptance",
                "sourceWriterVariantId": self.variant["variantId"],
                "expectedWriterVariantRecordDigest": self.variant["recordDigest"],
                "expectedGenerationRecordDigest": generation_row["record_digest"],
                "modeReceipt": None,
                "idempotencyKey": "rewrite-partial-acceptance-capture",
            },
            actor_id="requester:editor",
        )
        self.rewrite_revision = captured["currentRevision"]

        variant_diff = self.fixture.branches.get_diff(
            self.project_id, self.variant["branch"]["diffId"]
        )
        variant_operations = self.fixture.previews.template(
            self.project_id, variant_diff["diffId"]
        )["operations"]
        self.variant_preview = self.fixture.previews.create(
            self.project_id,
            {
                "schemaVersion": PREVIEW_CREATE_VERSION,
                "proposalId": "preview-partial-acceptance-variant",
                "revisionId": "preview-partial-acceptance-variant-r1",
                "requestId": "preview-partial-acceptance-variant-request-r1",
                "idempotencyKey": "preview-partial-acceptance-variant-idempotency-r1",
                "branchId": variant_diff["branchId"],
                "diffId": variant_diff["diffId"],
                "expectedDiffRecordDigest": variant_diff["recordDigest"],
                "expectedHeadVersionId": self.fixture.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.fixture.ingest["contentDigest"],
                "title": "Select an exact Writer subset",
                "rationale": "Review the two generated exact spans independently.",
                "operations": variant_operations,
            },
            actor_id="human:creative-director",
        )["preview"]
        self.partial_merges = PartialMergeStore(
            self.db, self.fixture.branches, self.fixture.previews
        )
        template = self.partial_merges.template(
            self.project_id, self.variant_preview["proposalId"]
        )
        prose = sorted(
            [item for item in template["selectionItems"] if item["kind"] == "prose-span"],
            key=lambda item: item["sourceBinding"]["baseStartOffset"],
        )
        self.assertGreaterEqual(len(prose), 2)
        selections = []
        for index, item in enumerate(prose):
            selections.append(
                {
                    "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
                    "operationId": item["operationId"],
                    "disposition": "accept" if index == 0 else "discard",
                    "rationale": (
                        "Advance this exact generated span."
                        if index == 0
                        else "Retain this generated span only as discarded history."
                    ),
                }
            )
        discarded_ids = [
            item["operationId"]
            for item in selections
            if item["disposition"] == "discard"
        ]
        bindings = template["sourceBindings"]
        self.partial = self.partial_merges.create(
            self.project_id,
            {
                "schemaVersion": PARTIAL_CREATE_VERSION,
                "partialMergeId": "partial-acceptance-selection",
                "selectionRevisionId": "partial-acceptance-selection-r1",
                "requestId": "partial-acceptance-selection-request-r1",
                "idempotencyKey": "partial-acceptance-selection-idempotency-r1",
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
                "title": "Accept one exact Writer span",
                "rationale": "Preserve one generated change and discard the other.",
                "selections": selections,
                "followUpTickets": [
                    {
                        "schemaVersion": FOLLOW_UP_REQUEST_SCHEMA_VERSION,
                        "ticketId": "partial-acceptance-follow-up",
                        "title": "Reconsider discarded Writer spans",
                        "action": "reconsider",
                        "owner": "human:writer",
                        "operationIds": discarded_ids,
                        "reason": "The human excluded these exact generated operations.",
                        "completionCriteria": "Append a new decision or retire each operation.",
                    }
                ],
            },
            actor_id="human:creative-director",
        )["partialMerge"]
        review = RewriteReviewService(
            self.rewrites,
            self.sentinels,
            preview_store=self.fixture.previews,
        )
        self.store = PartialMergeAcceptanceStore(
            self.db,
            self.partial_merges,
            self.rewrites,
            self.sentinels,
            review,
        )

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def request(self) -> dict:
        return {
            "schemaVersion": REQUEST_VERSION,
            "acceptanceId": "partial-acceptance-main",
            "partialMergeRevisionId": self.partial["revision"]["revisionId"],
            "expectedPartialMergeRecordDigest": self.partial["revision"]["recordDigest"],
            "rewriteVariantId": "rewrite-partial-acceptance",
            "rewriteRevisionId": self.rewrite_revision["revisionId"],
            "expectedRewriteRevisionRecordDigest": self.rewrite_revision["recordDigest"],
            "expectedWriterVariantId": self.variant["variantId"],
            "expectedWriterVariantRecordDigest": self.variant["recordDigest"],
            "expectedSentinelRevisionId": self.sentinel_revision["revisionId"],
            "expectedSentinelRecordDigest": self.sentinel_revision["recordDigest"],
            "derivedBranchId": "branch-partial-acceptance-main",
            "derivedDiffId": "diff-partial-acceptance-main",
            "decisionId": "decision-partial-acceptance-main",
            "decision": "accept",
            "expectedHeadVersionId": self.fixture.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.fixture.ingest["contentDigest"],
            "idempotencyKey": "partial-acceptance-main-idempotency",
            "rationale": "Explicitly accept only the selected exact Writer span.",
        }

    def derived_sentinel_command(
        self,
        suffix: str = "one",
        *,
        parent: dict | None = None,
        critical_unknown: bool = False,
    ) -> dict:
        template = self.store.derived_sentinel_template(
            self.project_id, self.request()["acceptanceId"]
        )
        materialization = self.store.get(
            self.project_id, self.request()["acceptanceId"]
        )["materialization"]
        base = self.db.one(
            "SELECT content FROM manuscript_versions WHERE id=?",
            (materialization["expectedHead"]["manuscriptVersionId"],),
        )["content"]
        candidate = self.store.artifacts.read_text(
            self.project_id,
            materialization["derivedCandidate"]["targetSnapshotReferenceId"],
        )
        evidence = [
            {
                "evidenceId": f"derived-base-{suffix}",
                "sourceKind": "accepted-base",
                "startOffset": 0,
                "endOffset": len(base),
                "exactText": base,
                "textDigest": digest_text(base),
                "role": "before-state",
            },
            {
                "evidenceId": f"derived-candidate-{suffix}",
                "sourceKind": "derived-candidate",
                "startOffset": 0,
                "endOffset": len(candidate),
                "exactText": candidate,
                "textDigest": digest_text(candidate),
                "role": "after-state",
            },
        ]
        evidence_ids = [item["evidenceId"] for item in evidence]
        unknowns = []
        if critical_unknown:
            unknowns.append(
                {
                    "unknownId": f"derived-unknown-{suffix}",
                    "domain": "causality",
                    "stateKey": f"causality:derived:{suffix}",
                    "question": "Does this partial subset preserve the causal consequence?",
                    "severity": "critical",
                    "evidenceIds": evidence_ids,
                    "sourceOperationIds": template["sourceOperationIds"],
                    "dependentStateKeys": [],
                    "rationale": "The reassessment deliberately leaves one critical causal question open.",
                }
            )
        assessments = []
        for domain in sentinel_fixture.DOMAINS:
            domain_unknowns = [
                item["unknownId"] for item in unknowns if item["domain"] == domain
            ]
            assessments.append(
                {
                    "domain": domain,
                    "state": "unknown" if domain_unknowns else "no-change-observed",
                    "changeIds": [],
                    "unknownIds": domain_unknowns,
                    "conflictIds": [],
                    "evidenceIds": evidence_ids,
                    "sourceOperationIds": template["sourceOperationIds"],
                    "rationale": f"Compared the exact derived subset for {domain}.",
                }
            )
        return {
            "schemaVersion": "hapa.partial-merge-derived-sentinel-command.v1",
            "acceptanceId": self.request()["acceptanceId"],
            "revisionId": f"derived-sentinel-revision-{suffix}",
            "requestId": f"derived-sentinel-request-{suffix}",
            "idempotencyKey": f"derived-sentinel-idempotency-{suffix}",
            "expectedMaterializationRecordDigest": template[
                "expectedMaterializationRecordDigest"
            ],
            "expectedDerivedDiffId": template["expectedDerivedDiffId"],
            "expectedDerivedDiffRecordDigest": template[
                "expectedDerivedDiffRecordDigest"
            ],
            "expectedDerivedTargetDigest": template["expectedDerivedTargetDigest"],
            "expectedSourceSentinelRevisionId": template[
                "expectedSourceSentinelRevisionId"
            ],
            "expectedSourceSentinelRecordDigest": template[
                "expectedSourceSentinelRecordDigest"
            ],
            "expectedConstitutionDigest": template["expectedConstitutionDigest"],
            "expectedParentRevisionId": parent["revisionId"] if parent else None,
            "expectedParentRevisionDigest": parent["recordDigest"] if parent else None,
            "analysis": {
                "summary": "Independent assessment of the exact materialized partial-derived candidate.",
                "evidenceAnchors": evidence,
                "candidateChanges": [],
                "unknowns": unknowns,
                "conflicts": [],
                "canonConstraints": [
                    {
                        "constraintId": item["constraintId"],
                        "statement": item["statement"],
                        "criticality": item["criticality"],
                        "status": "preserved",
                        "authority": item["authority"],
                        "evidenceIds": evidence_ids,
                        "changeIds": [],
                        "rationale": "The exact derived candidate preserves this bound constraint.",
                    }
                    for item in template["requiredCanonConstraints"]
                ],
                "propagationEdges": [],
                "domainAssessments": assessments,
            },
        }

    def append_derived_sentinel(
        self,
        suffix: str = "one",
        *,
        parent: dict | None = None,
        critical_unknown: bool = False,
    ) -> dict:
        return self.store.append_derived_sentinel(
            self.project_id,
            self.request()["acceptanceId"],
            self.derived_sentinel_command(
                suffix, parent=parent, critical_unknown=critical_unknown
            ),
            actor_id="agent:derived-continuity-reviewer",
        )["revision"]

    def accept_with_derived_sentinel(self, *, suffix: str = "one") -> dict:
        pending = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("materialized-awaiting-derived-sentinel", pending["state"])
        self.append_derived_sentinel(suffix)
        return self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )

    def counts(self) -> dict:
        return {
            table: self.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
            for table in (
                "partial_merge_acceptance_materializations",
                "partial_merge_derived_sentinel_revisions",
                "partial_merge_acceptance_results",
                "revision_head_decisions",
                "manuscript_versions",
            )
        }

    def partial_revision_request(self, suffix: str) -> dict:
        revision = self.partial["revision"]
        bindings = revision["sourceBindings"]
        selections = [
            {
                "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
                "operationId": item["operationId"],
                "disposition": item["disposition"],
                "rationale": f"Reaffirm this exact {item['disposition']} decision at {suffix}.",
            }
            for item in revision["decision"]["selections"]
        ]
        discarded = [
            item["operationId"]
            for item in selections
            if item["disposition"] == "discard"
        ]
        return {
            "schemaVersion": PARTIAL_REVISION_VERSION,
            "selectionRevisionId": f"partial-acceptance-selection-{suffix}",
            "requestId": f"partial-acceptance-selection-request-{suffix}",
            "idempotencyKey": f"partial-acceptance-selection-idempotency-{suffix}",
            "expectedParentRevisionId": revision["revisionId"],
            "expectedParentRecordDigest": revision["recordDigest"],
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
            "title": "Reaffirm the exact partial selection",
            "rationale": "Append a newer valid human selection tail for race testing.",
            "selections": selections,
            "followUpTickets": [
                {
                    "schemaVersion": FOLLOW_UP_REQUEST_SCHEMA_VERSION,
                    "ticketId": f"partial-acceptance-follow-up-{suffix}",
                    "title": "Retain discarded Writer spans",
                    "action": "reconsider",
                    "owner": "human:writer",
                    "operationIds": discarded,
                    "reason": "The newer human revision still excludes these exact operations.",
                    "completionCriteria": "Append another explicit decision or retire each operation.",
                }
            ],
        }

    def rewrite_edit_request(self, suffix: str) -> dict:
        parent = self.rewrite_revision
        return {
            "schemaVersion": REWRITE_REVISION_VERSION,
            "revisionId": f"rewrite-revision-{suffix}",
            "parentRevisionId": parent["revisionId"],
            "expectedParentRecordDigest": parent["recordDigest"],
            "idempotencyKey": f"rewrite-edit-{suffix}",
            "action": "edit",
            "title": "Newer bounded requester edit",
            "summary": "Append a newer Rewrite tail inside the authorized slots.",
            "slotEdits": [
                {
                    "spanOrdinal": item["spanOrdinal"],
                    "operationId": item["operationId"],
                    "replacementText": item["replacementText"] + " under race review",
                    "rationale": "Remain inside the original exact Writer permission.",
                }
                for item in parent["slotEdits"]
            ],
            "rollbackTarget": None,
        }

    def test_reviewed_materializer_is_only_partial_derived_acceptance_path(self) -> None:
        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        story_revision_count = self.db.one(
            "SELECT COUNT(*) AS count FROM story_object_revisions"
        )["count"]
        card_experience_count = self.db.one(
            "SELECT COUNT(*) AS count FROM card_experiences"
        )["count"]
        result = self.accept_with_derived_sentinel(suffix="positive")
        self.assertEqual("accepted", result["state"])
        self.assertTrue(result["derivedSentinel"]["verdict"]["mergeEligible"])
        self.assertTrue(
            result["acceptance"]["authority"]["derivedCandidateSentinelVerified"]
        )
        self.assertTrue(
            result["acceptance"]["authority"]["acceptedHeadMutationPerformed"]
        )
        self.assertFalse(result["acceptance"]["authority"]["canonMutationPerformed"])
        self.assertFalse(result["acceptance"]["authority"]["storyStateMutationPerformed"])
        accepted_id = result["acceptance"]["resultingHead"]["manuscriptVersionId"]
        accepted = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=?", (accepted_id,)
        )
        self.assertEqual(
            self.partial["projectedCandidate"]["projectedTargetText"],
            accepted["content"],
        )
        self.assertEqual(head_before, accepted["parent_version_id"])
        self.assertEqual(
            story_revision_count,
            self.db.one("SELECT COUNT(*) AS count FROM story_object_revisions")["count"],
        )
        self.assertEqual(
            card_experience_count,
            self.db.one("SELECT COUNT(*) AS count FROM card_experiences")["count"],
        )
        replay = self.store.replay(self.project_id, result["acceptanceId"])
        self.assertTrue(replay["valid"])
        self.assertEqual(result["acceptance"]["resultingHead"], replay["resultingHead"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual([], recovery["incompleteAcceptanceIds"])
        counts = self.counts()
        repeated = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertTrue(repeated["idempotentReplay"])
        self.assertEqual(counts, self.counts())

        rollback = self.fixture.branches.propose_rollback(
            self.project_id,
            "rollback-partial-acceptance-main",
            self.fixture.ingest["manuscriptVersionId"],
            target_snapshot_reference_id=self.fixture.base_ref["referenceId"],
            expected_head_version_id=accepted_id,
            expected_head_digest=result["acceptance"]["resultingHead"]["manuscriptDigest"],
            reason="Restore the prior accepted prose through an append-only proposal.",
            actor_id="human:creative-director",
        )["rollback"]
        rolled_back = self.fixture.branches.decide_head(
            self.project_id,
            "decision-rollback-partial-acceptance-main",
            "rollback",
            rollback["rollbackId"],
            "accept",
            expected_head_version_id=accepted_id,
            expected_head_digest=result["acceptance"]["resultingHead"]["manuscriptDigest"],
            rationale="Exercise the preserved append-only rollback lineage.",
            actor_id="human:creative-director",
        )["decision"]
        rollback_head = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=?",
            (rolled_back["resultingHead"]["manuscriptVersionId"],),
        )
        self.assertEqual(accepted_id, rollback_head["parent_version_id"])
        self.assertEqual(writer_fixture.BASE, rollback_head["content"])
        self.assertTrue(self.store.replay(self.project_id, result["acceptanceId"])["valid"])

    def test_handcrafted_partial_projection_and_direct_sql_remain_blocked(self) -> None:
        projection = self.partial["projectedCandidate"]
        target = self.fixture.artifacts.put_text(
            self.project_id,
            projection["projectedTargetText"],
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-candidate",
            reference_id="aref-untrusted-partial-target",
        )["reference"]
        diff = self.fixture.artifacts.put_text(
            self.project_id,
            projection["projectedUnifiedDiff"],
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-untrusted-partial-diff",
            attributes={
                "baseArtifactDigest": self.fixture.ingest["contentDigest"],
                "targetArtifactDigest": target["artifact"]["digest"],
                "changeSummary": "Attempt an untrusted partial-derived candidate.",
            },
        )["reference"]
        self.fixture.branches.create_branch(
            self.project_id,
            "branch-untrusted-partial",
            "untrusted-partial",
            baseline_snapshot_reference_id=self.fixture.base_ref["referenceId"],
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
        )
        candidate = self.fixture.branches.propose_diff(
            self.project_id,
            "branch-untrusted-partial",
            "diff-untrusted-partial",
            target_snapshot_reference_id=target["referenceId"],
            diff_reference_id=diff["referenceId"],
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=self.fixture.branches.get_diff(
                self.project_id, self.variant["branch"]["diffId"]
            )["scope"],
            affected_story_object_ids=[self.fixture.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Handcraft the selected subset.",
                "intent": "Prove digest equality is not trusted lineage.",
                "narrativeEffects": ["One generated span remains."],
                "continuityRisks": ["No reviewed materializer record exists."],
            },
        )["diff"]
        counts = self.counts()
        with self.assertRaises(BranchDiffError) as blocked:
            self.fixture.branches.decide_head(
                self.project_id,
                "decision-untrusted-partial",
                "branch-diff",
                candidate["diffId"],
                "accept",
                expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
                expected_head_digest=self.fixture.ingest["contentDigest"],
                rationale="Digest equality must not grant trusted adapter lineage.",
                actor_id="human:creative-director",
            )
        self.assertEqual(
            "branch_diff_reviewed_writer_lineage_required", blocked.exception.code
        )
        with self.assertRaises(sqlite3.IntegrityError) as direct:
            self.db.connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "decision-direct-untrusted-partial",
                    self.project_id,
                    1,
                    None,
                    None,
                    "branch-diff",
                    candidate["diffId"],
                    "accept",
                    self.fixture.ingest["manuscriptVersionId"],
                    self.fixture.ingest["contentDigest"],
                    self.fixture.ingest["manuscriptVersionId"],
                    self.fixture.ingest["contentDigest"],
                    None,
                    "{}",
                    "0" * 64,
                    "human:creative-director",
                    "2026-07-13T00:00:00Z",
                ),
            )
        self.db.connection.rollback()
        self.assertIn(
            "partial_merge_projection_requires_reviewed_writer_lineage",
            str(direct.exception),
        )
        self.assertEqual(counts, self.counts())

    def test_stale_or_tampered_bindings_append_no_acceptance(self) -> None:
        request = self.request()
        request["expectedSentinelRecordDigest"] = "0" * 64
        before = self.counts()
        with self.assertRaises(PartialMergeAcceptanceError) as caught:
            self.store.accept(
                self.project_id,
                self.partial["partialMergeId"],
                request,
                actor_id="human:creative-director",
            )
        self.assertEqual(
            "partial_merge_acceptance_sentinel_required", caught.exception.code
        )
        self.assertEqual(before, self.counts())

        self.fixture.story.ingest_text(
            self.project_id,
            writer_fixture.BASE + "\nA later accepted note moves the head.\n",
            "later-accepted-head.md",
            actor_id="human:creative-director",
            change_summary="Move the accepted head before partial acceptance.",
        )
        stale_before = self.counts()
        with self.assertRaises(PartialMergeAcceptanceError) as stale:
            self.store.accept(
                self.project_id,
                self.partial["partialMergeId"],
                self.request(),
                actor_id="human:creative-director",
            )
        self.assertEqual("partial_merge_acceptance_head_stale", stale.exception.code)
        self.assertEqual(stale_before, self.counts())

        with self.assertRaises(PartialMergeAcceptanceError) as scope:
            self.store.get("project-outside-scope", "partial-acceptance-main")
        self.assertEqual("partial_merge_acceptance_unknown", scope.exception.code)

    def test_interrupted_materialization_recovers_and_retry_finishes_once(self) -> None:
        pending = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("materialized-awaiting-derived-sentinel", pending["state"])
        self.append_derived_sentinel("interrupted")
        with mock.patch.object(
            self.store.branches,
            "decide_head",
            side_effect=BranchDiffError(
                "branch_diff_simulated_interruption",
                "simulated crash after durable materialization",
            ),
        ):
            with self.assertRaises(PartialMergeAcceptanceError) as interrupted:
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual(
            "partial_merge_acceptance_decision_failed", interrupted.exception.code
        )
        after_interruption = self.counts()
        self.assertEqual(1, after_interruption["partial_merge_acceptance_materializations"])
        self.assertEqual(0, after_interruption["partial_merge_acceptance_results"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(
            [self.request()["acceptanceId"]], recovery["incompleteAcceptanceIds"]
        )

        completed = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("accepted", completed["state"])
        self.assertTrue(completed["idempotentReplay"])
        self.assertEqual(
            1, self.counts()["partial_merge_acceptance_materializations"]
        )
        self.assertEqual(1, self.counts()["partial_merge_acceptance_results"])
        self.assertEqual([], self.store.recover(self.project_id)["incompleteAcceptanceIds"])

    def test_committed_decision_pending_result_is_truthful_and_retry_converges(self) -> None:
        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("result-crash")
        with mock.patch.object(
            self.store,
            "_append_result",
            side_effect=RuntimeError("simulated crash after accepted-head commit"),
        ):
            with self.assertRaisesRegex(RuntimeError, "accepted-head commit"):
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        counts_after_crash = self.counts()
        self.assertEqual(1, counts_after_crash["partial_merge_acceptance_materializations"])
        self.assertEqual(0, counts_after_crash["partial_merge_acceptance_results"])
        self.assertGreater(counts_after_crash["revision_head_decisions"], 0)
        self.assertNotEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )
        view = self.store.get(self.project_id, self.request()["acceptanceId"])
        self.assertEqual("accepted-head-recorded-awaiting-result", view["state"])
        replay = self.store.replay(self.project_id, self.request()["acceptanceId"])
        self.assertTrue(replay["valid"])
        self.assertEqual(self.request()["decisionId"], replay["decisionId"])
        recovery = self.store.recover(self.project_id)
        self.assertEqual(
            [self.request()["acceptanceId"]], recovery["incompleteAcceptanceIds"]
        )
        self.assertEqual(
            "accepted-head-recorded-awaiting-result", recovery["items"][0]["state"]
        )

        completed = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertTrue(completed["idempotentReplay"])
        self.assertEqual("accepted", completed["state"])
        self.assertEqual(
            counts_after_crash["revision_head_decisions"],
            self.counts()["revision_head_decisions"],
        )
        self.assertEqual(1, self.counts()["partial_merge_acceptance_results"])

    def test_direct_decision_must_match_sealed_actor_and_rationale(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("direct-decision")
        with mock.patch.object(
            self.store.branches,
            "decide_head",
            side_effect=BranchDiffError(
                "branch_diff_simulated_interruption",
                "leave the legitimate materialization incomplete",
            ),
        ):
            with self.assertRaises(PartialMergeAcceptanceError):
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        decisions_before = self.counts()["revision_head_decisions"]
        with self.assertRaises(BranchDiffError) as mismatched:
            self.fixture.branches.decide_head(
                self.project_id,
                self.request()["decisionId"],
                "branch-diff",
                self.request()["derivedDiffId"],
                "accept",
                expected_head_version_id=self.request()["expectedHeadVersionId"],
                expected_head_digest=self.request()["expectedHeadDigest"],
                rationale="A different rationale must not inherit adapter authority.",
                actor_id="human:other-operator",
            )
        self.assertEqual(
            "branch_diff_generated_lineage_invalid", mismatched.exception.code
        )
        self.assertEqual(decisions_before, self.counts()["revision_head_decisions"])
        self.assertEqual(0, self.counts()["partial_merge_acceptance_results"])
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )

        with self.assertRaises(BranchDiffError) as direct_exact:
            self.fixture.branches.decide_head(
                self.project_id,
                self.request()["decisionId"],
                "branch-diff",
                self.request()["derivedDiffId"],
                "accept",
                expected_head_version_id=self.request()["expectedHeadVersionId"],
                expected_head_digest=self.request()["expectedHeadDigest"],
                rationale=self.request()["rationale"],
                actor_id="human:creative-director",
            )
        self.assertEqual(
            "branch_diff_generated_lineage_invalid", direct_exact.exception.code
        )
        self.assertEqual(decisions_before, self.counts()["revision_head_decisions"])
        completed = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("accepted", completed["state"])

    def test_exact_bound_malformed_raw_sql_is_denied_on_app_and_external_connections(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("raw-sql")
        with mock.patch.object(
            self.store.branches,
            "decide_head",
            side_effect=BranchDiffError(
                "branch_diff_simulated_interruption",
                "leave a legitimate materialization awaiting decision",
            ),
        ):
            with self.assertRaises(PartialMergeAcceptanceError):
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        counts_before = self.counts()
        malformed = json.dumps({"rationale": self.request()["rationale"]})

        def insert(connection):
            sequence = connection.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM revision_head_decisions WHERE project_id=?",
                (self.project_id,),
            ).fetchone()[0]
            connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.request()["decisionId"], self.project_id, sequence, None, None,
                    "branch-diff", self.request()["derivedDiffId"], "accept",
                    self.request()["expectedHeadVersionId"],
                    self.request()["expectedHeadDigest"],
                    self.request()["expectedHeadVersionId"],
                    self.request()["expectedHeadDigest"], None, malformed, "0" * 64,
                    "human:creative-director", "2026-07-13T00:00:00Z",
                ),
            )

        with self.assertRaises(sqlite3.IntegrityError):
            insert(self.db.connection)
        self.db.connection.rollback()
        self.assertEqual(counts_before, self.counts())

        external = sqlite3.connect(self.db.path, timeout=5)
        try:
            with self.assertRaises((sqlite3.IntegrityError, sqlite3.OperationalError)):
                insert(external)
            external.rollback()
        finally:
            external.close()
        self.assertEqual(counts_before, self.counts())
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(
            "derived-sentinel-recorded-awaiting-decision",
            self.store.get(self.project_id, self.request()["acceptanceId"])["state"],
        )
        self.assertTrue(self.store.recover(self.project_id)["valid"])

    def test_database_owned_permit_is_exact_non_nested_and_always_cleaned(self) -> None:
        binding = (
            "acceptance-permit-test",
            "1" * 64,
            "2" * 64,
            "decision-permit-test",
            "diff-permit-test",
            "human:creative-director",
            self.fixture.ingest["manuscriptVersionId"],
            self.fixture.ingest["contentDigest"],
            "One exact rationale.",
            "derived-sentinel-permit-test",
            "4" * 64,
        )

        def permit_value(values):
            placeholders = ",".join("?" for _ in values)
            return self.db.connection.execute(
                f"SELECT hapa_partial_merge_acceptance_permit({placeholders})",
                values,
            ).fetchone()[0]

        self.assertEqual(0, permit_value(binding))
        with self.db.partial_merge_acceptance_decision_permit(binding):
            self.assertEqual(1, permit_value(binding))
            changed = list(binding)
            changed[1] = "3" * 64
            self.assertEqual(0, permit_value(tuple(changed)))
            PartialMergeAcceptanceStore(
                self.db,
                self.partial_merges,
                self.rewrites,
                self.sentinels,
                self.store.review,
            )
            self.assertEqual(1, permit_value(binding))
            with self.assertRaisesRegex(RuntimeError, "already active"):
                with self.db.partial_merge_acceptance_decision_permit(binding):
                    pass
        self.assertEqual(0, permit_value(binding))
        with self.assertRaisesRegex(ValueError, "cleanup"):
            with self.db.partial_merge_acceptance_decision_permit(binding):
                raise ValueError("cleanup")
        self.assertEqual(0, permit_value(binding))

    def test_ordinary_manual_branch_decision_does_not_require_adapter_permit(self) -> None:
        result = self.fixture.branches.decide_head(
            self.project_id,
            "decision-ordinary-manual-diff",
            "branch-diff",
            self.manual_diff["diffId"],
            "accept",
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            rationale="Accept an unrelated manual BranchDiff through normal authority.",
            actor_id="human:creative-director",
        )["decision"]
        self.assertTrue(result["authority"]["acceptedHeadMutationPerformed"])
        self.assertTrue(self.fixture.branches.replay_decision(
            self.project_id, result["decisionId"]
        )["valid"])

    def test_newer_partial_tail_between_materialization_and_decision_fails_closed(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("partial-tail-race")
        original = self.store.branches.decide_head

        def append_partial_tail_then_decide(*args, **kwargs):
            self.partial_merges.revise(
                self.project_id,
                self.partial["partialMergeId"],
                self.partial_revision_request("race-tail"),
                actor_id="human:creative-director",
            )
            return original(*args, **kwargs)

        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        decisions_before = self.counts()["revision_head_decisions"]
        with mock.patch.object(
            self.store.branches,
            "decide_head",
            side_effect=append_partial_tail_then_decide,
        ):
            with self.assertRaises(PartialMergeAcceptanceError) as stale:
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual("partial_merge_acceptance_decision_failed", stale.exception.code)
        self.assertEqual(
            "branch_diff_generated_lineage_invalid",
            stale.exception.details["causeCode"],
        )
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(decisions_before, self.counts()["revision_head_decisions"])
        self.assertEqual(0, self.counts()["partial_merge_acceptance_results"])
        self.assertEqual(
            [self.request()["acceptanceId"]],
            self.store.recover(self.project_id)["incompleteAcceptanceIds"],
        )

        sequence = self.db.one(
            "SELECT COALESCE(MAX(sequence),0)+1 AS value FROM revision_head_decisions WHERE project_id=?",
            (self.project_id,),
        )["value"]
        with self.assertRaises(sqlite3.IntegrityError) as direct:
            self.db.connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.request()["decisionId"], self.project_id, sequence, None, None,
                    "branch-diff", self.request()["derivedDiffId"], "accept",
                    self.request()["expectedHeadVersionId"],
                    self.request()["expectedHeadDigest"],
                    self.request()["expectedHeadVersionId"],
                    self.request()["expectedHeadDigest"], None, "{}", "0" * 64,
                    "human:creative-director", "2026-07-13T00:00:00Z",
                ),
            )
        self.db.connection.rollback()
        self.assertIn(
            "partial_merge_projection_requires_reviewed_writer_lineage",
            str(direct.exception),
        )

    def test_newer_rewrite_tail_between_materialization_and_decision_fails_closed(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("rewrite-tail-race")
        original = self.store.branches.decide_head

        def append_rewrite_tail_then_decide(*args, **kwargs):
            self.rewrites.revise(
                self.project_id,
                self.request()["rewriteVariantId"],
                self.rewrite_edit_request("race-tail"),
                actor_id="requester:editor",
            )
            return original(*args, **kwargs)

        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        decisions_before = self.counts()["revision_head_decisions"]
        with mock.patch.object(
            self.store.branches,
            "decide_head",
            side_effect=append_rewrite_tail_then_decide,
        ):
            with self.assertRaises(PartialMergeAcceptanceError) as stale:
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual("partial_merge_acceptance_decision_failed", stale.exception.code)
        self.assertEqual(
            "branch_diff_generated_lineage_invalid",
            stale.exception.details["causeCode"],
        )
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(decisions_before, self.counts()["revision_head_decisions"])
        self.assertEqual(0, self.counts()["partial_merge_acceptance_results"])

    def test_newer_sentinel_tail_during_decision_authorization_fails_closed(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.append_derived_sentinel("source-sentinel-tail-race")
        original = self.store.branches._authorize_tool
        appended = False

        def authorize_then_append_sentinel(**kwargs):
            nonlocal appended
            result = original(**kwargs)
            if kwargs.get("resource_type") == "accepted-head" and not appended:
                appended = True
                self.sentinels.append(
                    self.project_id,
                    self.sentinel_helper.command(
                        "partial-acceptance-race-blocked",
                        critical_unknown=True,
                        parent=self.sentinel_revision,
                    ),
                    actor_id="agent:continuity-reviewer",
                )
            return result

        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        decisions_before = self.counts()["revision_head_decisions"]
        with mock.patch.object(
            self.store.branches,
            "_authorize_tool",
            side_effect=authorize_then_append_sentinel,
        ):
            with self.assertRaises(PartialMergeAcceptanceError) as stale:
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual("partial_merge_acceptance_decision_failed", stale.exception.code)
        self.assertIn(
            stale.exception.details["causeCode"],
            {"branch_diff_generated_lineage_invalid", "branch_diff_continuity_sentinel_invalid"},
        )
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(decisions_before, self.counts()["revision_head_decisions"])
        self.assertEqual(0, self.counts()["partial_merge_acceptance_results"])

    def test_derived_sentinel_block_then_append_only_pass_unlocks_decision(self) -> None:
        head_before = self.fixture.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        pending = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("materialized-awaiting-derived-sentinel", pending["state"])
        blocked = self.append_derived_sentinel(
            "blocked", critical_unknown=True
        )
        self.assertFalse(blocked["verdict"]["mergeEligible"])
        still_blocked = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("derived-sentinel-blocked", still_blocked["state"])
        self.assertIsNone(still_blocked["acceptance"])
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(self.project_id)[
                "current_manuscript_version_id"
            ],
        )
        passed = self.append_derived_sentinel("resolved", parent=blocked)
        self.assertTrue(passed["verdict"]["mergeEligible"])
        replay = self.store.replay_derived_sentinel(
            self.project_id, self.request()["acceptanceId"]
        )
        self.assertTrue(replay["valid"], replay["failures"])
        self.assertEqual(2, replay["revisionCount"])
        accepted = self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        self.assertEqual("accepted", accepted["state"])
        self.assertEqual(
            passed["recordDigest"],
            accepted["acceptance"]["derivedSentinel"]["recordDigest"],
        )

    def test_newer_derived_sentinel_tail_inside_decision_fails_closed(self) -> None:
        self.store.accept(
            self.project_id,
            self.partial["partialMergeId"],
            self.request(),
            actor_id="human:creative-director",
        )
        passed = self.append_derived_sentinel("tail-pass")
        original = self.store.branches._authorize_tool
        appended = False

        def authorize_then_append_blocked(**kwargs):
            nonlocal appended
            result = original(**kwargs)
            if kwargs.get("resource_type") == "accepted-head" and not appended:
                appended = True
                self.append_derived_sentinel(
                    "tail-blocked", parent=passed, critical_unknown=True
                )
            return result

        with mock.patch.object(
            self.store.branches,
            "_authorize_tool",
            side_effect=authorize_then_append_blocked,
        ):
            with self.assertRaises(PartialMergeAcceptanceError) as caught:
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual("partial_merge_acceptance_decision_failed", caught.exception.code)
        self.assertEqual(0, self.counts()["partial_merge_acceptance_results"])
        self.assertEqual(
            "derived-sentinel-blocked",
            self.store.get(self.project_id, self.request()["acceptanceId"])["state"],
        )

    def test_inert_orphans_are_discovered_and_explicitly_disposed_without_deletion(self) -> None:
        original_append_event = self.db.append_event

        def crash_after_components(event_type, *args, **kwargs):
            if event_type == "partial-merge.acceptance-materialized":
                raise RuntimeError("simulated crash before materialization record commit")
            return original_append_event(event_type, *args, **kwargs)

        with mock.patch.object(
            self.db, "append_event", side_effect=crash_after_components
        ):
            with self.assertRaisesRegex(RuntimeError, "materialization record"):
                self.store.accept(
                    self.project_id,
                    self.partial["partialMergeId"],
                    self.request(),
                    actor_id="human:creative-director",
                )
        self.assertEqual(0, self.counts()["partial_merge_acceptance_materializations"])
        scan = self.store.scan_orphans(self.project_id)
        self.assertEqual(1, scan["count"])
        orphan = scan["items"][0]
        self.assertEqual("artifacts-branch-diff-candidate", orphan["stage"])
        self.assertTrue(orphan["safeDispositionAllowed"])
        before = {
            table: self.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
            for table in (
                "content_artifact_references",
                "revision_branches",
                "revision_branch_diffs",
                "manuscript_versions",
            )
        }
        request = {
            "schemaVersion": "hapa.partial-merge-acceptance-orphan-disposition-request.v1",
            "dispositionId": "orphan-disposition-main",
            "orphanKey": orphan["orphanKey"],
            "expectedDiscoveryDigest": orphan["discoveryDigest"],
            "action": "preserve-inert",
            "reason": "Preserve the interrupted candidate as inert append-only evidence.",
            "idempotencyKey": "orphan-disposition-main-idempotency",
        }
        disposed = self.store.dispose_orphan(
            self.project_id,
            request,
            actor_id="human:creative-director",
        )
        self.assertFalse(disposed["disposition"]["authority"]["cleanupPerformed"])
        repeated = self.store.dispose_orphan(
            self.project_id,
            request,
            actor_id="human:creative-director",
        )
        self.assertTrue(repeated["idempotentReplay"])
        after = {
            table: self.db.one(f"SELECT COUNT(*) AS count FROM {table}")["count"]
            for table in before
        }
        self.assertEqual(before, after)
        rescanned = self.store.scan_orphans(self.project_id)
        self.assertEqual(
            disposed["disposition"]["recordDigest"],
            rescanned["items"][0]["disposition"]["recordDigest"],
        )
        self.assertEqual([], self.store.recover(self.project_id)["undisposedOrphanKeys"])
        with self.assertRaises(PartialMergeAcceptanceError) as rematerialize:
            self.store.accept(
                self.project_id,
                self.partial["partialMergeId"],
                self.request(),
                actor_id="human:creative-director",
            )
        self.assertEqual(
            "partial_merge_acceptance_append_conflict", rematerialize.exception.code
        )
        self.assertEqual(0, self.counts()["partial_merge_acceptance_materializations"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE partial_merge_acceptance_orphan_dispositions SET action='preserve-inert' WHERE disposition_id=?",
                (request["dispositionId"],),
            )
        self.db.connection.rollback()

    def test_authenticated_api_and_cli_share_acceptance_replay_and_recovery(self) -> None:
        token = "partial-merge-acceptance-token"
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db.path,
            token=token,
            provider_registry=self.writer.provider,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"

        def api(path: str, method: str = "GET", body: dict | None = None, auth: bool = True):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            if auth:
                headers["Authorization"] = f"Bearer {token}"
            request = urllib.request.Request(
                base_url + path,
                data=data,
                method=method,
                headers=headers,
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, json.loads(response.read())

        def invoke_cli(*arguments: str) -> dict:
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(["--db", str(self.db.path), *arguments])
            self.assertEqual(0, status)
            return json.loads(output.getvalue())

        try:
            partial_id = self.partial["partialMergeId"]
            acceptance_id = self.request()["acceptanceId"]
            post_path = (
                f"/v1/projects/{self.project_id}/partial-merges/"
                f"{partial_id}/acceptances"
            )
            status, created = api(post_path, "POST", self.request())
            self.assertEqual(200, status)
            self.assertEqual(
                "materialized-awaiting-derived-sentinel", created["state"]
            )

            get_path = (
                f"/v1/projects/{self.project_id}/partial-merge-acceptances/"
                f"{acceptance_id}"
            )
            status, api_template = api(get_path + "/derived-sentinel-template")
            self.assertEqual(200, status)
            self.assertEqual(
                api_template,
                invoke_cli(
                    "partial-merge",
                    "acceptance-sentinel-template",
                    self.project_id,
                    acceptance_id,
                ),
            )
            sentinel_command = self.derived_sentinel_command("surface")
            status, appended = api(
                get_path + "/derived-sentinels",
                "POST",
                sentinel_command,
            )
            self.assertEqual(200, status)
            self.assertTrue(appended["revision"]["verdict"]["mergeEligible"])
            status, api_sentinel_replay = api(
                get_path + "/derived-sentinel-replay"
            )
            self.assertEqual(200, status)
            self.assertEqual(
                api_sentinel_replay,
                invoke_cli(
                    "partial-merge",
                    "acceptance-sentinel-replay",
                    self.project_id,
                    acceptance_id,
                ),
            )
            status, created = api(post_path, "POST", self.request())
            self.assertEqual(200, status)
            self.assertEqual("accepted", created["state"])

            status, api_view = api(get_path)
            self.assertEqual(200, status)
            self.assertEqual(
                api_view,
                invoke_cli(
                    "partial-merge",
                    "acceptance-show",
                    self.project_id,
                    acceptance_id,
                ),
            )
            status, api_replay = api(get_path + "/replay")
            self.assertEqual(200, status)
            self.assertEqual(
                api_replay,
                invoke_cli(
                    "partial-merge",
                    "acceptance-replay",
                    self.project_id,
                    acceptance_id,
                ),
            )
            recovery_path = (
                f"/v1/projects/{self.project_id}/partial-merge-acceptances/recovery"
            )
            status, api_recovery = api(recovery_path)
            self.assertEqual(200, status)
            self.assertEqual(
                api_recovery,
                invoke_cli(
                    "partial-merge",
                    "acceptance-recover",
                    self.project_id,
                ),
            )
            orphan_path = (
                f"/v1/projects/{self.project_id}/partial-merge-acceptances/orphans"
            )
            status, api_orphans = api(orphan_path)
            self.assertEqual(200, status)
            self.assertEqual(
                api_orphans,
                invoke_cli(
                    "partial-merge",
                    "acceptance-orphans",
                    self.project_id,
                ),
            )
            cli_retry = invoke_cli(
                "partial-merge",
                "accept",
                self.project_id,
                partial_id,
                json.dumps(self.request()),
            )
            self.assertTrue(cli_retry["idempotentReplay"])

            with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
                api(get_path, auth=False)
            self.assertEqual(401, unauthenticated.exception.code)

            spoofed = self.request()
            spoofed["actorId"] = "avatar:spoofed"
            with self.assertRaises(urllib.error.HTTPError) as closed:
                api(post_path, "POST", spoofed)
            self.assertEqual(400, closed.exception.code)
            payload = json.loads(closed.exception.read())
            self.assertEqual(
                "partial_merge_acceptance_contract_invalid", payload["code"]
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
