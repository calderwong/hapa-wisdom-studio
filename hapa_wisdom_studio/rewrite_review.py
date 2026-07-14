from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Mapping, Sequence

from .artifact_store import ArtifactStoreError, ContentArtifactStore
from .branch_diff import BranchDiffError, BranchDiffStore
from .cards import digest_text
from .continuity_sentinel import (
    ContinuitySentinelError,
    ContinuitySentinelStore,
)
from .db import Database, json_dump, json_load
from .mode_orchestrator import (
    ModeOrchestrationError,
    _digest as _mode_digest,
    _sealed as _mode_sealed,
    validate_mode_command,
    validate_mode_execution_result,
)
from .patch_preview import (
    OPERATION_SCHEMA_VERSION,
    PatchPreviewError,
    PatchPreviewStore,
    _sealed_digest as _patch_sealed_digest,
)
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore
from .tool_authority import ToolAuthorityError, ToolAuthorityStore
from .writer_generation import WriterGenerationError, WriterGenerationStore


SCHEMA_VERSION = "hapa.rewrite-review-aggregate.v1"
SERVICE_VERSION = "hapa-rewrite-review/1.0.0"

AUTHORITY = {
    "scope": "trusted-read-only-rewrite-review",
    "readOnly": True,
    "proposalOnly": True,
    "humanDecisionRequired": True,
    "mergeAllowed": False,
    "applyAllowed": False,
    "acceptedHeadMutationPerformed": False,
    "manuscriptVersionCreated": False,
    "storyStateMutationPerformed": False,
    "canonMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInvocationPerformed": False,
    "avatarParticipation": "not-invoked",
}

TRUTH_BOUNDARY = (
    "This aggregate is a read-only, server-derived review projection over exact sealed "
    "Rewrite Variant, Writer, BranchDiff, Patch Preview, Card, Continuity Sentinel, Mode, "
    "Story Object, and Tool Authority lineage. It does not convert declared effects into "
    "semantic fact, does not hide unassessed state, and cannot merge, apply, accept, mutate "
    "canon or Story state, append Card Experience, invoke a provider or Avatar, or write an "
    "external system. Only the separate authenticated accepted-head decision path can act."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_POLICY_BLOCK_CODES = frozenset(
    {
        "branch_diff_rewrite_revision_ineligible",
        "branch_diff_reviewed_writer_lineage_required",
        "branch_diff_continuity_sentinel_required",
        "branch_diff_continuity_sentinel_invalid",
    }
)


class RewriteReviewError(RuntimeError):
    """A rewrite review could not be assembled from one exact trusted lineage."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise RewriteReviewError(
            "rewrite_review_contract_invalid",
            f"{path} must be a stable identifier",
            status=400,
        )
    return value


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _domain_error(stage: str, error: Exception) -> RewriteReviewError:
    return RewriteReviewError(
        "rewrite_review_lineage_invalid",
        f"{stage} failed exact lineage replay",
        details={
            "stage": stage,
            "sourceCode": getattr(error, "code", type(error).__name__),
            "sourceDetails": _copy(getattr(error, "details", {})),
        },
    )


class RewriteReviewService:
    """Join one rewrite candidate without writing any review or accepted-head state.

    All stores are injected after their ordinary application initialization. The
    service deliberately creates no tables, events, projections, or durable review
    records. Its result is a deterministic snapshot of the current trusted reads.
    """

    def __init__(
        self,
        rewrite_store: RewriteVariantStore,
        sentinel_store: ContinuitySentinelStore,
        *,
        preview_store: PatchPreviewStore | None = None,
        branch_store: BranchDiffStore | None = None,
        writer_store: WriterGenerationStore | None = None,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.rewrites = rewrite_store
        self.db: Database = rewrite_store.db
        self.sentinels = sentinel_store
        self.previews = preview_store or sentinel_store.previews
        self.branches = branch_store or rewrite_store.branches
        self.writer = writer_store or rewrite_store.writer
        self.authority = authority_store or rewrite_store.tool_authority
        stores = (
            self.sentinels.db,
            self.previews.db,
            self.branches.db,
            self.writer.db,
            self.authority.db,
        )
        if any(store is not self.db for store in stores):
            raise RewriteReviewError(
                "rewrite_review_contract_invalid",
                "all joined stores must share the exact Database instance",
                status=500,
            )

    def _rewrite_detail(
        self, project_id: str, rewrite_variant_id: str
    ) -> dict[str, Any]:
        detail = self.rewrites.get(project_id, rewrite_variant_id)
        if detail is None:
            raise RewriteReviewError(
                "rewrite_review_unknown",
                "rewrite variant was not found",
                status=404,
            )
        try:
            replay = self.rewrites.replay(project_id, rewrite_variant_id)
        except (
            RewriteVariantError,
            WriterGenerationError,
            BranchDiffError,
            PatchPreviewError,
            ToolAuthorityError,
            ArtifactStoreError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("rewrite-variant", error) from error
        if replay.get("valid") is not True:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "Rewrite Variant history failed deterministic replay",
                details={
                    "stage": "rewrite-variant",
                    "failures": _copy(replay.get("failures") or []),
                },
            )
        return detail

    @staticmethod
    def _selected_revision(
        detail: Mapping[str, Any], revision_id: str | None
    ) -> tuple[dict[str, Any], bool]:
        revisions = detail.get("revisions")
        if not isinstance(revisions, list) or not revisions:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "rewrite variant has no immutable revisions",
                details={"stage": "rewrite-revisions"},
            )
        current = revisions[-1]
        if revision_id is None:
            return _copy(current), True
        matches = [item for item in revisions if item.get("revisionId") == revision_id]
        if not matches:
            raise RewriteReviewError(
                "rewrite_review_revision_unknown",
                "rewrite revision was not found",
                status=404,
                details={"revisionId": revision_id},
            )
        if len(matches) != 1:
            raise RewriteReviewError(
                "rewrite_review_lineage_ambiguous",
                "rewrite revision identity is ambiguous",
                details={"revisionId": revision_id, "matchCount": len(matches)},
            )
        return _copy(matches[0]), matches[0].get("revisionId") == current.get(
            "revisionId"
        )

    def _branch_diff(
        self, project_id: str, revision: Mapping[str, Any]
    ) -> tuple[dict[str, Any], str]:
        candidate = revision.get("candidate")
        if not isinstance(candidate, Mapping):
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "selected rewrite revision has no exact candidate binding",
                details={"stage": "branch-diff"},
            )
        diff_id = _identifier(candidate.get("diffId"), "candidate.diffId")
        try:
            replay = self.branches.replay_diff(project_id, diff_id)
            diff = self.branches.get_diff(project_id, diff_id)
            if replay.get("valid") is not True or diff is None:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "selected rewrite BranchDiff did not replay",
                )
            exact_candidate = {
                "branchId": diff["branchId"],
                "diffId": diff["diffId"],
                "diffRecordDigest": diff["recordDigest"],
                "candidateManuscriptVersionId": diff["target"][
                    "manuscriptVersionId"
                ],
                "targetSnapshotReferenceId": diff["target"]["snapshotReferenceId"],
                "targetDigest": diff["target"]["snapshotDigest"],
                "diffArtifactReferenceId": diff["diffArtifact"]["referenceId"],
            }
            for field, expected in exact_candidate.items():
                if candidate.get(field) != expected:
                    raise BranchDiffError(
                        "branch_diff_replay_mismatch",
                        f"selected rewrite candidate {field} drifted",
                    )
            diff_content = self.rewrites.artifacts.read_text(
                project_id, diff["diffArtifact"]["referenceId"]
            )
            if digest_text(diff_content) != diff["diffArtifact"]["digest"]:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "unified diff content failed exact digest replay",
                )
        except (BranchDiffError, ArtifactStoreError, KeyError, TypeError, ValueError) as error:
            raise _domain_error("branch-diff", error) from error
        return diff, diff_content

    def _writer_provenance(
        self,
        project_id: str,
        root: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        source = root.get("sourceBinding")
        if not isinstance(source, Mapping):
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "rewrite root has no Writer source binding",
                details={"stage": "writer"},
            )
        generation_id = _identifier(
            source.get("writerGenerationId"), "sourceBinding.writerGenerationId"
        )
        variant_id = _identifier(
            source.get("writerVariantId"), "sourceBinding.writerVariantId"
        )
        try:
            replay = self.writer.replay(project_id, generation_id)
            detail = self.writer.get(project_id, generation_id)
            if replay.get("valid") is not True or detail is None:
                raise WriterGenerationError(
                    "writer_generation_replay_failed",
                    "Writer generation did not replay",
                )
            variants = [
                item for item in detail["variants"] if item.get("variantId") == variant_id
            ]
            if len(variants) != 1:
                raise RewriteReviewError(
                    "rewrite_review_lineage_ambiguous",
                    "Writer source variant must resolve exactly once",
                    details={
                        "writerVariantId": variant_id,
                        "matchCount": len(variants),
                    },
                )
            variant = variants[0]
            run = detail["run"]
            if (
                run.get("recordDigest")
                != source.get("writerGenerationRecordDigest")
                or variant.get("recordDigest")
                != source.get("writerVariantRecordDigest")
                or variant.get("generationId") != generation_id
            ):
                raise WriterGenerationError(
                    "writer_generation_replay_failed",
                    "rewrite root and Writer records disagree",
                )
            source_state = self.sentinels._source_state(
                project_id,
                variant_id,
                variant["recordDigest"],
                expected_constitution_digest=None,
                require_current=False,
            )
        except RewriteReviewError:
            raise
        except (
            WriterGenerationError,
            ContinuitySentinelError,
            BranchDiffError,
            PatchPreviewError,
            ArtifactStoreError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("writer-card-source", error) from error

        expected_cards = [
            {
                "cardId": item["cardId"],
                "cardRevisionId": item["cardRevisionId"],
                "role": item["role"],
                "protocolRunId": item["protocolRunId"],
                "recordDigest": item["recordDigest"],
            }
            for item in root.get("protocolProvenance", [])
        ]
        if expected_cards != source_state["cards"]:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "Rewrite Variant Card provenance disagrees with exact source records",
                details={"stage": "card-provenance"},
            )
        return detail, variant, source_state

    def _mode_receipt(
        self, project_id: str, root: Mapping[str, Any]
    ) -> dict[str, Any]:
        binding = root.get("modeReceipt")
        if not isinstance(binding, Mapping):
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "Mode receipt binding is missing",
                details={"stage": "mode-receipt"},
            )
        if binding.get("state") == "not-routed-through-mode-orchestrator":
            if any(
                binding.get(field) is not None
                for field in ("runId", "mode", "recordDigest", "resultDigest")
            ):
                raise RewriteReviewError(
                    "rewrite_review_lineage_invalid",
                    "unrouted Mode receipt contains fabricated identifiers",
                    details={"stage": "mode-receipt"},
                )
            return {
                "state": binding["state"],
                "receipt": None,
                "auditRecord": None,
            }
        if binding.get("state") != "bound":
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "Mode receipt state is unsupported",
                details={"stage": "mode-receipt"},
            )
        run_id = _identifier(binding.get("runId"), "modeReceipt.runId")
        row = self.db.one(
            "SELECT * FROM mode_orchestration_runs WHERE project_id=? AND run_id=?",
            (project_id, run_id),
        )
        if row is None:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "bound Mode receipt is missing",
                details={"stage": "mode-receipt", "runId": run_id},
            )
        try:
            command = validate_mode_command(json_load(row["command_json"], {}))
            result = validate_mode_execution_result(
                json_load(row["result_json"], {}), expected_mode=row["mode"]
            )
            record = json_load(row["record_json"], {})
            if (
                not isinstance(record, Mapping)
                or _mode_digest(command) != row["command_digest"]
                or result["resultDigest"] != row["result_digest"]
                or _mode_sealed(record) != row["record_digest"]
                or record.get("recordDigest") != row["record_digest"]
                or record.get("projectId") != project_id
                or record.get("runId") != run_id
                or record.get("mode") != row["mode"]
                or command.get("projectId") != project_id
                or command.get("runId") != run_id
                or command.get("mode") != row["mode"]
                or record.get("commandDigest") != row["command_digest"]
                or record.get("executionResult") != result
                or binding.get("mode") != row["mode"]
                or binding.get("recordDigest") != row["record_digest"]
                or binding.get("resultDigest") != row["result_digest"]
            ):
                raise ModeOrchestrationError(
                    "mode_replay_failed", "bound Mode receipt failed exact replay"
                )
            authority_binding = record.get("toolAuthority")
            if not isinstance(authority_binding, Mapping):
                raise ModeOrchestrationError(
                    "mode_replay_failed", "Mode receipt has no Tool Authority binding"
                )
            audit = self._bound_audit(
                project_id,
                authority_binding,
                scope="mode-run",
                action="branch",
                resource_type="mode-run",
                resource_id=run_id,
                subject_id=None,
                operation=str(row["mode"]),
                expected_state_digest=root.get("baseBinding", {}).get(
                    "manuscriptDigest"
                ),
                expected_request_binding={
                    "projectId": project_id,
                    "runId": run_id,
                    "mode": row["mode"],
                    "commandDigest": row["command_digest"],
                    "acceptedHeadVersionId": root.get("baseBinding", {}).get(
                        "manuscriptVersionId"
                    ),
                },
            )
        except (
            ModeOrchestrationError,
            ToolAuthorityError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("mode-receipt", error) from error
        return {
            "state": "bound",
            "receipt": _copy(dict(record)),
            "auditRecord": audit,
        }

    def _bound_audit(
        self,
        project_id: str,
        binding: Mapping[str, Any],
        *,
        scope: str,
        action: str,
        resource_type: str,
        resource_id: str,
        subject_id: str | None,
        operation: str,
        expected_state_digest: str | None,
        expected_request_binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        record_id = _identifier(binding.get("recordId"), "toolAuthority.recordId")
        try:
            replay = self.authority.replay(record_id, project_id=project_id)
        except ToolAuthorityError as error:
            raise _domain_error("tool-authority", error) from error
        record = replay.get("record")
        target = record.get("exactTarget") if isinstance(record, Mapping) else None
        if (
            replay.get("valid") is not True
            or not isinstance(record, Mapping)
            or not isinstance(target, Mapping)
            or record.get("decision") != "allow"
            or record.get("scope") != scope
            or record.get("action") != action
            or record.get("policyVersion") != binding.get("policyVersion")
            or record.get("targetDigest") != binding.get("targetDigest")
            or target.get("projectId") != project_id
            or target.get("resourceType") != resource_type
            or target.get("resourceId") != resource_id
            or target.get("subjectId") != subject_id
            or target.get("operation") != operation
            or target.get("expectedStateDigest") != expected_state_digest
            or target.get("requestBindingDigest")
            != _digest(expected_request_binding)
        ):
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "Tool Authority record does not bind the exact reviewed operation",
                details={
                    "stage": "tool-authority",
                    "recordId": record_id,
                    "resourceId": resource_id,
                    "operation": operation,
                },
            )
        return _copy(dict(record))

    def _rewrite_authority(
        self,
        project_id: str,
        root: Mapping[str, Any],
        revision: Mapping[str, Any],
    ) -> dict[str, Any]:
        initial = revision.get("revisionNumber") == 1
        resource_id = _identifier(
            root.get("rewriteVariantId") if initial else revision.get("revisionId"),
            "rewriteAuthority.resourceId",
        )
        subject_id = _identifier(
            (
                root.get("sourceBinding", {}).get("writerVariantId")
                if initial
                else root.get("rewriteVariantId")
            ),
            "rewriteAuthority.subjectId",
        )
        operation = _identifier(
            "capture" if initial else revision.get("action"),
            "rewriteAuthority.operation",
        )
        revision_row = self.db.one(
            """SELECT command_digest FROM rewrite_variant_revisions
               WHERE project_id=? AND rewrite_variant_id=? AND revision_id=?""",
            (
                project_id,
                root.get("rewriteVariantId"),
                revision.get("revisionId"),
            ),
        )
        if revision_row is None:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "rewrite proposal command binding is missing",
                details={"stage": "rewrite-tool-authority"},
            )
        if initial:
            expected_request_binding = {
                "commandDigest": revision_row["command_digest"],
                "rootRecordDigest": root.get("recordDigest"),
                "initialRevisionId": revision.get("revisionId"),
                "initialRevisionRecordDigest": revision.get("recordDigest"),
                "sourceGenerationId": root.get("sourceBinding", {}).get(
                    "writerGenerationId"
                ),
                "sourceWriterVariantRecordDigest": root.get(
                    "sourceBinding", {}
                ).get("writerVariantRecordDigest"),
                "modeReceipt": _copy(root.get("modeReceipt")),
            }
        else:
            expected_request_binding = {
                "commandDigest": revision_row["command_digest"],
                "rootRecordDigest": root.get("recordDigest"),
                "parentRevisionId": revision.get("parentRevisionId"),
                "parentRecordDigest": revision.get("parentRecordDigest"),
                "candidateDigest": revision.get("candidate", {}).get(
                    "targetDigest"
                ),
                "rollbackTarget": _copy(revision.get("rollbackTarget")),
                "sourceSpanSetDigest": _digest(root.get("sourceSpans")),
            }
        candidates: list[dict[str, Any]] = []
        for row in self.db.all(
            """SELECT record_json FROM tool_authority_audit
               WHERE target_project_id=? AND scope='rewrite-variant'
                 AND action='propose' AND decision='allow' ORDER BY sequence""",
            (project_id,),
        ):
            record = json_load(row["record_json"], {})
            target = record.get("exactTarget") if isinstance(record, Mapping) else None
            if (
                isinstance(target, Mapping)
                and target.get("resourceType") == "rewrite-variant"
                and target.get("resourceId") == resource_id
                and target.get("subjectId") == subject_id
                and target.get("operation") == operation
            ):
                candidates.append(dict(record))
        if len(candidates) != 1:
            raise RewriteReviewError(
                "rewrite_review_lineage_ambiguous"
                if len(candidates) > 1
                else "rewrite_review_lineage_invalid",
                "rewrite proposal must have exactly one allowing Tool Authority record",
                details={
                    "stage": "rewrite-tool-authority",
                    "resourceId": resource_id,
                    "matchCount": len(candidates),
                },
            )
        candidate = candidates[0]
        return self._bound_audit(
            project_id,
            {
                "recordId": candidate["recordId"],
                "policyVersion": candidate["policyVersion"],
                "targetDigest": candidate["targetDigest"],
            },
            scope="rewrite-variant",
            action="propose",
            resource_type="rewrite-variant",
            resource_id=resource_id,
            subject_id=subject_id,
            operation=operation,
            expected_state_digest=root.get("baseBinding", {}).get("manuscriptDigest"),
            expected_request_binding=expected_request_binding,
        )

    def _decision_state(
        self, project_id: str, diff: Mapping[str, Any]
    ) -> dict[str, Any]:
        rows = self.db.all(
            """SELECT * FROM revision_head_decisions
               WHERE project_id=? AND proposal_type='branch-diff' AND proposal_id=?
               ORDER BY sequence""",
            (project_id, diff["diffId"]),
        )
        if len(rows) > 1:
            raise RewriteReviewError(
                "rewrite_review_lineage_ambiguous",
                "candidate BranchDiff has more than one accepted-head decision",
                details={
                    "stage": "accepted-head-decision",
                    "diffId": diff["diffId"],
                    "decisionIds": [row["id"] for row in rows],
                },
            )
        attempts: list[dict[str, Any]] = []
        for row in self.db.all(
            """SELECT record_id,record_json FROM tool_authority_audit
               WHERE target_project_id=? AND scope='accepted-head'
               ORDER BY sequence""",
            (project_id,),
        ):
            record = json_load(row["record_json"], {})
            target = record.get("exactTarget") if isinstance(record, Mapping) else None
            if (
                isinstance(target, Mapping)
                and target.get("resourceType") == "accepted-head"
                and target.get("subjectId") == diff["diffId"]
            ):
                try:
                    replay = self.authority.replay(
                        row["record_id"], project_id=project_id
                    )
                except ToolAuthorityError as error:
                    raise _domain_error("accepted-head-tool-authority", error) from error
                if replay.get("valid") is not True:
                    raise RewriteReviewError(
                        "rewrite_review_lineage_invalid",
                        "accepted-head Tool Authority attempt failed replay",
                        details={
                            "stage": "accepted-head-tool-authority",
                            "recordId": row["record_id"],
                        },
                    )
                attempts.append(_copy(replay["record"]))
        if not rows:
            if any(item["decision"] == "allow" for item in attempts):
                state = "authorized-attempt-without-decision"
            elif attempts:
                state = "denied"
            else:
                state = "not-requested"
            return {
                "state": state,
                "decision": None,
                "decisionId": None,
                "decisionRecordDigest": None,
                "auditRecord": None,
                "attempts": attempts,
            }
        row = rows[0]
        try:
            replay = self.branches.replay_decision(project_id, row["id"])
            decision = self.branches.get_decision(project_id, row["id"])
            if replay.get("valid") is not True or decision is None:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted-head decision failed replay",
                )
            audit_binding = decision.get("toolAuthority")
            if not isinstance(audit_binding, Mapping):
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted-head decision has no Tool Authority binding",
                )
            audit = self._bound_audit(
                project_id,
                audit_binding,
                scope="accepted-head",
                action="merge" if decision["decision"] == "accept" else "propose",
                resource_type="accepted-head",
                resource_id=decision["decisionId"],
                subject_id=diff["diffId"],
                operation=decision["decision"],
                expected_state_digest=decision["expectedHead"]["manuscriptDigest"],
                expected_request_binding={
                    "projectId": project_id,
                    "proposalType": decision["proposalType"],
                    "proposalId": decision["proposalId"],
                    "decision": decision["decision"],
                    "expectedHead": _copy(decision["expectedHead"]),
                    "rationale": decision["rationale"],
                    "actorId": decision["actorId"],
                },
            )
        except RewriteReviewError:
            raise
        except (BranchDiffError, ToolAuthorityError, KeyError, TypeError) as error:
            raise _domain_error("accepted-head-decision", error) from error
        return {
            "state": "accepted" if decision["decision"] == "accept" else "rejected",
            "decision": decision["decision"],
            "decisionId": decision["decisionId"],
            "decisionRecordDigest": decision["recordDigest"],
            "auditRecord": audit,
            "attempts": attempts,
        }

    def _sentinel_result(
        self,
        project_id: str,
        writer_variant: Mapping[str, Any],
        selected_diff: Mapping[str, Any],
    ) -> dict[str, Any]:
        rows = self.db.all(
            """SELECT * FROM continuity_sentinel_runs
               WHERE project_id=? AND writer_variant_id=? ORDER BY sequence""",
            (project_id, writer_variant["variantId"]),
        )
        if len(rows) > 1:
            raise RewriteReviewError(
                "rewrite_review_lineage_ambiguous",
                "Writer variant has more than one Continuity Sentinel identity",
                details={
                    "stage": "continuity-sentinel",
                    "writerVariantId": writer_variant["variantId"],
                    "sentinelIds": [row["sentinel_id"] for row in rows],
                },
            )
        applies = selected_diff["diffId"] == writer_variant["branch"]["diffId"]
        if not rows:
            return {
                "state": "not-run",
                "appliesToSelectedCandidate": applies,
                "sentinelId": None,
                "revisionId": None,
                "recordDigest": None,
                "replayValid": None,
                "sourceStale": None,
                "mergeEligible": None,
                "mergeEligibility": "unknown-not-assessed",
                "result": None,
            }
        sentinel_id = rows[0]["sentinel_id"]
        try:
            replay = self.sentinels.replay(project_id, sentinel_id)
            detail = self.sentinels.get(project_id, sentinel_id)
            if replay.get("valid") is not True or detail is None:
                raise ContinuitySentinelError(
                    "continuity_sentinel_replay_failed",
                    "Continuity Sentinel did not replay",
                )
            revision = detail["revision"]
            if (
                revision.get("revisionId") != replay.get("latestRevisionId")
                or revision.get("recordDigest") is None
                or revision.get("sourceBinding", {})
                .get("writerVariant", {})
                .get("variantId")
                != writer_variant["variantId"]
            ):
                raise ContinuitySentinelError(
                    "continuity_sentinel_replay_failed",
                    "latest Continuity Sentinel binding drifted",
                )
        except (
            ContinuitySentinelError,
            BranchDiffError,
            PatchPreviewError,
            ArtifactStoreError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("continuity-sentinel", error) from error
        return {
            "state": "assessed",
            "appliesToSelectedCandidate": applies,
            "sentinelId": sentinel_id,
            "revisionId": revision["revisionId"],
            "recordDigest": revision["recordDigest"],
            "replayValid": True,
            "sourceStale": bool(detail["sourceStale"]),
            "mergeEligible": bool(revision["verdict"]["mergeEligible"]),
            "mergeEligibility": revision["verdict"]["mergeEligibility"],
            "result": _copy(revision),
        }

    def _source_preview(
        self, project_id: str, root: Mapping[str, Any], selected_diff_id: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        target = root.get("stableTarget")
        if not isinstance(target, Mapping):
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "rewrite root has no stable Patch Preview target",
                details={"stage": "patch-preview"},
            )
        proposal_id = _identifier(
            target.get("patchPreviewProposalId"),
            "stableTarget.patchPreviewProposalId",
        )
        revision_id = _identifier(
            target.get("patchPreviewRevisionId"),
            "stableTarget.patchPreviewRevisionId",
        )
        try:
            replay = self.previews.replay(project_id, proposal_id)
            preview = self.previews.preview(
                project_id, proposal_id, revision_id=revision_id
            )
            revision = preview["revision"]
            if (
                replay.get("valid") is not True
                or revision.get("recordDigest")
                != target.get("patchPreviewRevisionDigest")
                or revision.get("revisionId") != revision_id
                or revision.get("diffBinding", {}).get("diffId")
                != target.get("sourceDiffId")
                or revision.get("diffBinding", {}).get("diffRecordDigest")
                != target.get("sourceDiffRecordDigest")
            ):
                raise PatchPreviewError(
                    "patch_preview_replay_mismatch",
                    "Rewrite Variant source Patch Preview binding drifted",
                )
        except (
            PatchPreviewError,
            BranchDiffError,
            ArtifactStoreError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("patch-preview", error) from error
        binding = {
            "proposalId": proposal_id,
            "revisionId": revision_id,
            "recordDigest": revision["recordDigest"],
            "impactDigest": revision["impactDigest"],
            "sourceDiffId": revision["diffBinding"]["diffId"],
            "sourceDiffRecordDigest": revision["diffBinding"]["diffRecordDigest"],
            "appliesToSelectedCandidate": (
                revision["diffBinding"]["diffId"] == selected_diff_id
            ),
            "staleHead": bool(preview["staleHead"]),
            "storyStateStale": bool(preview["storyStateStale"]),
        }
        return binding, preview

    def _impact_projection(
        self,
        project_id: str,
        revision: Mapping[str, Any],
        diff: Mapping[str, Any],
        root: Mapping[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        operations = [
            {
                "schemaVersion": OPERATION_SCHEMA_VERSION,
                "operationId": f"op-{span['spanId']}",
                "kind": "prose-span",
                "spanId": span["spanId"],
                "selected": True,
                "rationale": "Read-only current-candidate impact projection.",
            }
            for span in diff["changedSpans"]
        ]
        projection_id = "rewrite-review-" + _digest(
            {
                "rewriteVariantId": root["rewriteVariantId"],
                "revisionId": revision["revisionId"],
                "diffRecordDigest": diff["recordDigest"],
            }
        )[:24]
        try:
            impact = self.previews._impact_snapshot(
                project_id, projection_id, diff, operations
            )
            if impact.get("impactDigest") != _patch_sealed_digest(
                impact, "impactDigest"
            ):
                raise PatchPreviewError(
                    "patch_preview_store_tampered",
                    "read-only impact projection failed digest replay",
                )
        except (
            PatchPreviewError,
            BranchDiffError,
            ArtifactStoreError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            raise _domain_error("candidate-impact", error) from error
        story_items = impact["impacts"]["storyObjects"]
        by_id = {item["itemId"]: item for item in story_items}
        if len(by_id) != len(story_items):
            raise RewriteReviewError(
                "rewrite_review_lineage_ambiguous",
                "impact projection repeats a Story Object identity",
                details={"stage": "affected-story-objects"},
            )
        missing = [
            item for item in diff["affectedStoryObjectIds"] if item not in by_id
        ]
        if missing:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "declared affected Story Objects are missing from the trusted projection",
                details={
                    "stage": "affected-story-objects",
                    "missingStoryObjectIds": missing,
                },
            )
        affected = {
            "declaredIds": _copy(diff["affectedStoryObjectIds"]),
            "declaredItems": [
                _copy(by_id[item]) for item in diff["affectedStoryObjectIds"]
            ],
            "projectedItems": _copy(story_items),
            "dependencyOnlyIds": sorted(
                set(by_id) - set(diff["affectedStoryObjectIds"])
            ),
            "count": len(story_items),
            "truthStatus": "current-read-only-impact-projection",
        }
        return impact, affected

    @staticmethod
    def _supersession_projection(
        revisions: Sequence[Mapping[str, Any]], selected_revision_id: str
    ) -> dict[str, Any]:
        if not revisions:
            raise RewriteReviewError(
                "rewrite_review_lineage_invalid",
                "rewrite supersession history is empty",
                details={"stage": "supersession"},
            )
        origins: dict[tuple[str, str], str] = {}
        history: list[dict[str, Any]] = []
        for index, revision in enumerate(revisions):
            candidate = revision["candidate"]
            key = (candidate["diffId"], candidate["targetDigest"])
            origin = origins.setdefault(key, revision["revisionId"])
            history.append(
                {
                    "revisionId": revision["revisionId"],
                    "revisionNumber": revision["revisionNumber"],
                    "recordDigest": revision["recordDigest"],
                    "action": revision["action"],
                    "parentRevisionId": revision["parentRevisionId"],
                    "rollbackTargetRevisionId": (
                        revision["rollbackTarget"]["revisionId"]
                        if revision["rollbackTarget"] is not None
                        else None
                    ),
                    "candidateDiffId": candidate["diffId"],
                    "candidateTargetDigest": candidate["targetDigest"],
                    "effectiveCandidateOriginRevisionId": origin,
                    "supersededByRevisionId": (
                        revisions[index + 1]["revisionId"]
                        if index + 1 < len(revisions)
                        else None
                    ),
                    "current": index + 1 == len(revisions),
                }
            )
        selected = next(
            item for item in history if item["revisionId"] == selected_revision_id
        )
        current = history[-1]
        return {
            "state": "append-only-current-revision-projection",
            "selectedRevisionId": selected_revision_id,
            "currentRevisionId": current["revisionId"],
            "selectedEffectiveCandidateOriginRevisionId": selected[
                "effectiveCandidateOriginRevisionId"
            ],
            "currentEffectiveCandidateOriginRevisionId": current[
                "effectiveCandidateOriginRevisionId"
            ],
            "history": history,
            "historyPreserved": True,
        }

    def _eligibility(
        self,
        project_id: str,
        diff: Mapping[str, Any],
        decision_state: Mapping[str, Any],
    ) -> dict[str, Any]:
        current_head = self.rewrites._head(project_id)
        expected_head = _copy(diff["acceptedHeadBinding"])
        if decision_state["state"] in {"accepted", "rejected"}:
            return {
                "state": decision_state["state"],
                "eligible": False,
                "reasonCode": "branch_diff_proposal_already_decided",
                "detail": "This exact BranchDiff already has an immutable human decision.",
                "expectedHead": expected_head,
                "currentHead": current_head,
                "selectedCandidateAlreadyDecided": True,
                "humanDecisionRequired": True,
            }
        if current_head != expected_head:
            return {
                "state": "blocked",
                "eligible": False,
                "reasonCode": "branch_diff_accepted_head_stale",
                "detail": "The current accepted head no longer matches this candidate's sealed base.",
                "expectedHead": expected_head,
                "currentHead": current_head,
                "selectedCandidateAlreadyDecided": False,
                "humanDecisionRequired": True,
            }
        try:
            self.branches._require_current_writer_variant_sentinel(
                project_id,
                diff,
                expected_head_version_id=expected_head["manuscriptVersionId"],
                expected_head_digest=expected_head["manuscriptDigest"],
            )
        except BranchDiffError as error:
            if error.code not in _POLICY_BLOCK_CODES:
                raise _domain_error("acceptance-eligibility", error) from error
            return {
                "state": "blocked",
                "eligible": False,
                "reasonCode": error.code,
                "detail": str(error),
                "expectedHead": expected_head,
                "currentHead": current_head,
                "selectedCandidateAlreadyDecided": False,
                "humanDecisionRequired": True,
            }
        return {
            "state": "eligible-for-separate-human-merge-review",
            "eligible": True,
            "reasonCode": None,
            "detail": (
                "The exact current server gate passed. A separate authenticated human "
                "accepted-head decision is still required."
            ),
            "expectedHead": expected_head,
            "currentHead": current_head,
            "selectedCandidateAlreadyDecided": False,
            "humanDecisionRequired": True,
        }

    @staticmethod
    def _semantic_unknowns(
        impact: Mapping[str, Any], source_preview: Mapping[str, Any]
    ) -> list[str]:
        unknowns = [
            "candidate-semantic-certification-not-performed",
            "candidate-continuity-validation-not-performed-by-impact-projection",
        ]
        if not source_preview["appliesToSelectedCandidate"]:
            unknowns.append(
                "source-patch-preview-impact-does-not-certify-selected-candidate"
            )
        for category, coverage in impact.get("coverage", {}).items():
            if coverage.get("status") in {"not-initialized", "no-bound-model-for-baseline"}:
                unknowns.append(f"{category}-coverage-{coverage['status']}")
        return sorted(set(unknowns))

    def get(
        self,
        project_id: str,
        rewrite_variant_id: str,
        *,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        rewrite_variant_id = _identifier(
            rewrite_variant_id, "rewriteVariantId"
        )
        if revision_id is not None:
            revision_id = _identifier(revision_id, "revisionId")

        detail = self._rewrite_detail(project_id, rewrite_variant_id)
        root = detail["rewriteVariant"]
        revision, is_current = self._selected_revision(detail, revision_id)
        diff, diff_content = self._branch_diff(project_id, revision)
        writer_detail, writer_variant, source_state = self._writer_provenance(
            project_id, root
        )
        mode = self._mode_receipt(project_id, root)
        source_preview, _ = self._source_preview(
            project_id, root, diff["diffId"]
        )
        impact, affected = self._impact_projection(
            project_id, revision, diff, root
        )
        supersession = self._supersession_projection(
            detail["revisions"], revision["revisionId"]
        )
        origin_id = supersession["selectedEffectiveCandidateOriginRevisionId"]
        origin_revision = next(
            item for item in detail["revisions"] if item["revisionId"] == origin_id
        )

        branch_audit = self._bound_audit(
            project_id,
            diff["toolAuthority"],
            scope="revision-branch",
            action="propose",
            resource_type="branch-diff",
            resource_id=diff["diffId"],
            subject_id=diff["branchId"],
            operation="create",
            expected_state_digest=diff["acceptedHeadBinding"]["manuscriptDigest"],
            expected_request_binding={
                "branchId": diff["branchId"],
                "diffId": diff["diffId"],
                "parentDiffId": diff["parentDiffId"],
                "parentDiffDigest": diff["parentDiffDigest"],
                "acceptedHeadVersionId": diff["acceptedHeadBinding"][
                    "manuscriptVersionId"
                ],
                "acceptedHeadDigest": diff["acceptedHeadBinding"][
                    "manuscriptDigest"
                ],
                "baseVersionId": diff["baseline"]["manuscriptVersionId"],
                "baseDigest": diff["baseline"]["snapshotDigest"],
                "targetVersionId": diff["target"]["manuscriptVersionId"],
                "targetSnapshotReferenceId": diff["target"][
                    "snapshotReferenceId"
                ],
                "targetDigest": diff["target"]["snapshotDigest"],
                "diffReferenceId": diff["diffArtifact"]["referenceId"],
                "diffArtifactDigest": diff["diffArtifact"]["digest"],
                "changedSpans": _copy(diff["changedSpans"]),
                "scope": _copy(diff["scope"]),
                "affectedStoryObjectIds": _copy(
                    diff["affectedStoryObjectIds"]
                ),
                "semanticSummaryDigest": diff["semanticSummaryDigest"],
            },
        )
        rewrite_audit = self._rewrite_authority(project_id, root, revision)
        decision_state = self._decision_state(project_id, diff)
        sentinel = self._sentinel_result(project_id, writer_variant, diff)
        eligibility = self._eligibility(project_id, diff, decision_state)

        run = writer_detail["run"]
        semantic = root["semanticProvenance"]
        aggregate = {
            "schemaVersion": SCHEMA_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "projectId": project_id,
            "rewriteVariantId": rewrite_variant_id,
            "selectedRevisionId": revision["revisionId"],
            "selectedRevisionIsCurrent": is_current,
            "rewrite": {
                "rootRecordDigest": root["recordDigest"],
                "revisionCount": detail["revisionCount"],
                "currentRevisionId": detail["currentRevision"]["revisionId"],
                "selectedRevision": {
                    "revisionId": revision["revisionId"],
                    "revisionNumber": revision["revisionNumber"],
                    "recordDigest": revision["recordDigest"],
                    "action": revision["action"],
                    "parentRevisionId": revision["parentRevisionId"],
                    "parentRecordDigest": revision["parentRecordDigest"],
                    "rollbackTarget": _copy(revision["rollbackTarget"]),
                    "title": revision["title"],
                    "summary": revision["summary"],
                    "editor": _copy(revision["editor"]),
                    "candidate": _copy(revision["candidate"]),
                },
            },
            "proseDiff": {
                "branchDiff": _copy(diff),
                "content": diff_content,
            },
            "eligibility": eligibility,
            "continuitySentinel": sentinel,
            "semanticImpact": {
                "projectionState": "derived-read-only-current-candidate",
                "impact": impact,
                "sourcePatchPreview": source_preview,
                "semanticCertification": semantic["semanticCertification"],
                "candidateContinuityValidation": impact[
                    "candidateContinuityValidation"
                ],
                "unknowns": self._semantic_unknowns(impact, source_preview),
            },
            "supersession": supersession,
            "affectedStoryObjects": affected,
            "provenance": {
                "writer": {
                    "generationId": run["generationId"],
                    "generationRecordDigest": run["recordDigest"],
                    "generationState": writer_detail["state"],
                    "requestId": run["requestId"],
                    "requestDigest": run["requestDigest"],
                    "variant": _copy(writer_variant),
                },
                "mode": mode,
                "cards": {
                    "selected": _copy(root["cardProvenance"]),
                    "protocolRuns": _copy(root["protocolProvenance"]),
                    "sourceStateVerified": source_state["cards"]
                    == [
                        {
                            "cardId": item["cardId"],
                            "cardRevisionId": item["cardRevisionId"],
                            "role": item["role"],
                            "protocolRunId": item["protocolRunId"],
                            "recordDigest": item["recordDigest"],
                        }
                        for item in root["protocolProvenance"]
                    ],
                },
                "provider": {
                    "sourceWriterImplementation": _copy(
                        root["providerProvenance"]
                    ),
                    "selectedRevisionEditor": _copy(revision["editor"]),
                    "effectiveCandidateParticipant": _copy(
                        origin_revision["editor"]
                    ),
                    "attributionState": (
                        "sealed-provider-output"
                        if origin_revision["action"] == "import-provider-variant"
                        else "requester-editor-proposal"
                    ),
                },
                "semantic": _copy(semantic),
            },
            "toolAuthority": {
                "modeRun": _copy(mode.get("auditRecord")),
                "branchProposal": branch_audit,
                "rewriteProposal": rewrite_audit,
                "acceptedHeadDecision": decision_state,
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "mutationPerformed": False,
        }
        aggregate["projectionDigest"] = _digest(aggregate)
        return aggregate


def build_rewrite_review_service(
    db: Database,
    provider: Any,
) -> RewriteReviewService:
    """Build one exact shared read graph for API and CLI review surfaces.

    The returned service receives the same object instances for artifacts,
    BranchDiff, Patch Preview, Writer, Rewrite Variant, Sentinel, and Tool
    Authority custody. Surface callers must only invoke ``get`` on it.
    """

    artifacts = ContentArtifactStore(db)
    branches = BranchDiffStore(db, artifacts)
    previews = PatchPreviewStore(db, branches)
    writer = WriterGenerationStore(
        db,
        provider,
        artifact_store=artifacts,
        branch_store=branches,
        preview_store=previews,
    )
    rewrites = RewriteVariantStore(
        db,
        writer,
        artifact_store=artifacts,
        branch_store=branches,
    )
    sentinels = ContinuitySentinelStore(
        db,
        artifacts,
        branches,
        previews,
    )
    return RewriteReviewService(
        rewrites,
        sentinels,
        preview_store=previews,
        branch_store=branches,
        writer_store=writer,
        authority_store=rewrites.tool_authority,
    )
