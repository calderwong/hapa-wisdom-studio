from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .branch_diff import BranchDiffError, BranchDiffStore, canonical_unified_diff
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .patch_preview import PatchPreviewError, PatchPreviewStore
from .tool_authority import ToolAuthorityError, ToolAuthorityStore, authority_target


STORE_VERSION = "hapa-partial-merge-store/1.0.0"
TEMPLATE_SCHEMA_VERSION = "hapa.partial-merge-template.v1"
CREATE_REQUEST_SCHEMA_VERSION = "hapa.partial-merge-create-request.v1"
REVISION_REQUEST_SCHEMA_VERSION = "hapa.partial-merge-revision-request.v1"
SELECTION_REQUEST_SCHEMA_VERSION = "hapa.partial-merge-selection-request.v1"
SELECTION_SCHEMA_VERSION = "hapa.partial-merge-selection.v1"
FOLLOW_UP_REQUEST_SCHEMA_VERSION = "hapa.partial-merge-follow-up-ticket-request.v1"
FOLLOW_UP_SCHEMA_VERSION = "hapa.partial-merge-follow-up-ticket.v1"
PROJECTION_SCHEMA_VERSION = "hapa.partial-merge-projection.v1"
REVISION_SCHEMA_VERSION = "hapa.partial-merge-revision.v1"
VIEW_SCHEMA_VERSION = "hapa.partial-merge.v1"
REPLAY_SCHEMA_VERSION = "hapa.partial-merge-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.partial-merge-recovery.v1"

AUTHORITY = {
    "scope": "human-partial-selection-and-derived-branch-handoff-only",
    "humanSelectionRequired": True,
    "humanSelectionVerified": True,
    "selectionIsFinalForBoundPreview": True,
    "selectionAppendOnly": True,
    "separateDerivedBranchDiffRequired": True,
    "separateAcceptedHeadDecisionRequired": True,
    "originalDiffAcceptanceBlocked": True,
    "applyAllowed": False,
    "derivedBranchCreated": False,
    "derivedDiffCreated": False,
    "manuscriptMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "externalTicketMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInference": "not-invoked",
    "avatarParticipation": "not-invoked",
}

TRUTH_BOUNDARY = (
    "A partial merge is an authenticated human's explicit accept/discard selection over one exact, "
    "current Patch Preview revision and its immutable BranchDiff. The accepted subset is projected "
    "deterministically for comparison only. It is not materialized, applied, promoted to canon, or "
    "made the accepted manuscript head. Every discarded operation remains in lineage and is covered "
    "by one bounded follow-up ticket. A separately derived BranchDiff and a separate exact human "
    "accepted-head decision are required before prose can change. No provider or Avatar is invoked."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_SELECTIONS = 1024
_MAX_TICKETS = 64
_MAX_TICKET_OPERATIONS = 64
_MAX_TEXT = 8_000


class PartialMergeError(ValueError):
    """A partial-merge request violated exact lineage or authority boundaries."""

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


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _sealed_digest(value: Mapping[str, Any], field: str = "recordDigest") -> str:
    return _digest_document({key: item for key, item in value.items() if key != field})


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must be a portable identifier",
            status=400,
            details={"field": label},
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
            details={"field": label},
        )
    return value


def _text(value: Any, label: str, *, maximum: int = _MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must be text",
            status=400,
            details={"field": label},
        )
    result = value.strip()
    if (
        not result
        or len(result) > maximum
        or any(ord(character) < 32 and character not in "\t\n\r" for character in result)
    ):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} exceeds its bounded text contract",
            status=400,
            details={"field": label},
        )
    return result


def _human_actor(value: Any) -> str:
    actor = _identifier(value, "actorId")
    if actor != "human" and not actor.startswith("human:"):
        raise PartialMergeError(
            "partial_merge_human_authority_required",
            "partial merge selection requires an authenticated human actor",
            status=403,
        )
    return actor


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must be one JSON object",
            status=400,
            details={"field": label},
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must use its closed schema",
            status=400,
            details={"field": label, "missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _id_list(value: Any, label: str, *, maximum: int) -> list[str]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes, bytearray))
        or not value
        or len(value) > maximum
    ):
        raise PartialMergeError(
            "partial_merge_input_invalid",
            f"{label} must contain 1 to {maximum} identifiers",
            status=400,
        )
    result = [_identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise PartialMergeError(
            "partial_merge_duplicate_selection",
            f"{label} must not contain duplicate identifiers",
            status=409,
        )
    return result


def _ranges_overlap(start: int, end: int, other_start: int, other_end: int) -> bool:
    if start == end and other_start == other_end:
        return start == other_start
    if start == end:
        return other_start <= start <= other_end
    if other_start == other_end:
        return start <= other_start <= end
    return start < other_end and other_start < end


class PartialMergeStore:
    """Append-only human partial-selection lineage over exact Patch Previews.

    The store deliberately projects accepted exact spans without writing a
    snapshot, branch, diff, Story Object revision, or accepted-head decision.
    The original full diff is guarded from acceptance after a partial selection
    so discarded spans cannot return through the old proposal path.
    """

    def __init__(
        self,
        db: Database,
        branch_store: BranchDiffStore | None = None,
        preview_store: PatchPreviewStore | None = None,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.branches = branch_store or BranchDiffStore(db)
        self.previews = preview_store or PatchPreviewStore(db, self.branches)
        self.tool_authority = authority_store or ToolAuthorityStore(db)
        self._init_schema()

    def _authorize_selection(
        self,
        *,
        project_id: str,
        partial_merge_id: str,
        revision_id: str,
        operation: str,
        request_id: str,
        idempotency_key: str,
        request_digest: str,
        bindings: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        target = authority_target(
            project_id=project_id,
            resource_type="partial-merge",
            resource_id=partial_merge_id,
            subject_id=revision_id,
            operation=operation,
            expected_state_digest=bindings["acceptedHead"]["manuscriptDigest"],
            request_binding={
                "requestId": request_id,
                "idempotencyKey": idempotency_key,
                "requestDigest": request_digest,
                "sourceBindings": bindings,
            },
        )
        authority_key = "partial-merge-authority-" + hashlib.sha256(
            f"{project_id}\0{idempotency_key}".encode("utf-8")
        ).hexdigest()[:32]
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action="propose",
                scope="partial-merge",
                target=target,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            human_requester = (
                actor_id == "human"
                or actor_id.startswith("human:")
                or actor_id.startswith("requester:")
            )
            raise PartialMergeError(
                (
                    "partial_merge_tool_authority_denied"
                    if human_requester
                    else "partial_merge_human_authority_required"
                ),
                (
                    "Tool Authority denied this exact partial-merge selection request."
                    if human_requester
                    else "partial merge selections require an explicit human actorId"
                ),
                status=error.status,
                details={
                    "auditRecordId": (
                        error.audit_record.get("recordId") if error.audit_record else None
                    ),
                    "reasonCode": (
                        error.audit_record.get("reasonCode") if error.audit_record else None
                    ),
                },
            ) from error

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS partial_merge_transactions (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_id TEXT NOT NULL REFERENCES revision_branches(id),
              branch_record_digest TEXT NOT NULL CHECK(length(branch_record_digest)=64),
              diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              diff_record_digest TEXT NOT NULL CHECK(length(diff_record_digest)=64),
              preview_proposal_id TEXT NOT NULL REFERENCES patch_preview_proposals(id),
              preview_revision_id TEXT NOT NULL REFERENCES patch_preview_revisions(revision_id),
              preview_record_digest TEXT NOT NULL CHECK(length(preview_record_digest)=64),
              preview_impact_digest TEXT NOT NULL CHECK(length(preview_impact_digest)=64),
              accepted_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              accepted_head_digest TEXT NOT NULL CHECK(length(accepted_head_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,preview_proposal_id,preview_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_partial_merge_transactions_project
              ON partial_merge_transactions(project_id,created_at,id);

            CREATE TABLE IF NOT EXISTS partial_merge_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              revision_id TEXT NOT NULL UNIQUE,
              partial_merge_id TEXT NOT NULL REFERENCES partial_merge_transactions(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES partial_merge_revisions(revision_id),
              parent_record_digest TEXT,
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(partial_merge_id,revision_number),
              UNIQUE(partial_merge_id,request_id),
              UNIQUE(partial_merge_id,idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_partial_merge_revision_tail
              ON partial_merge_revisions(partial_merge_id,revision_number DESC);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_partial_merge_revision_root
              ON partial_merge_revisions(partial_merge_id) WHERE parent_revision_id IS NULL;

            CREATE TRIGGER IF NOT EXISTS partial_merge_transactions_no_update
            BEFORE UPDATE ON partial_merge_transactions
            BEGIN SELECT RAISE(ABORT,'Partial merge identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_transactions_no_delete
            BEFORE DELETE ON partial_merge_transactions
            BEGIN SELECT RAISE(ABORT,'Partial merge identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_revisions_no_update
            BEFORE UPDATE ON partial_merge_revisions
            BEGIN SELECT RAISE(ABORT,'Partial merge revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_revisions_no_delete
            BEFORE DELETE ON partial_merge_revisions
            BEGIN SELECT RAISE(ABORT,'Partial merge revisions are durable'); END;

            CREATE TRIGGER IF NOT EXISTS partial_merge_blocks_source_diff_accept
            BEFORE INSERT ON revision_head_decisions
            WHEN NEW.proposal_type='branch-diff'
             AND NEW.decision='accept'
             AND EXISTS(
               SELECT 1 FROM partial_merge_transactions selection
               WHERE selection.project_id=NEW.project_id
                 AND selection.diff_id=NEW.proposal_id
             )
            BEGIN SELECT RAISE(ABORT,'partial_merge_requires_derived_branch_diff'); END;

            CREATE TRIGGER IF NOT EXISTS partial_merge_projection_blocks_direct_head_accept
            BEFORE INSERT ON revision_head_decisions
            WHEN NEW.proposal_type='branch-diff'
             AND NEW.decision='accept'
             AND EXISTS(
               SELECT 1
               FROM revision_branch_diffs candidate
               JOIN partial_merge_transactions selection
                 ON selection.project_id=candidate.project_id
               JOIN partial_merge_revisions revision
                 ON revision.partial_merge_id=selection.id
               WHERE candidate.project_id=NEW.project_id
                 AND candidate.id=NEW.proposal_id
                 AND json_extract(
                   revision.record_json,
                   '$.transactionProjection.projectedTargetDigest'
                 )=candidate.target_artifact_digest
                 AND json_extract(
                   revision.record_json,
                   '$.transactionProjection.projectedUnifiedDiffDigest'
                 )=candidate.diff_artifact_digest
             )
            BEGIN SELECT RAISE(ABORT,'partial_merge_projection_requires_reviewed_writer_lineage'); END;
            """
        )
        self.db.connection.commit()

    def _project(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if project is None:
            raise PartialMergeError(
                "partial_merge_project_unknown",
                "project does not exist",
                status=404,
            )
        return project

    def _current_head(self, project_id: str) -> dict[str, str]:
        project = self._project(project_id)
        version_id = project.get("current_manuscript_version_id")
        if not version_id:
            raise PartialMergeError(
                "partial_merge_head_unavailable",
                "project has no accepted manuscript head",
            )
        version = self.db.one(
            "SELECT id,content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if version is None or digest_text(version["content"]) != version["content_digest"]:
            raise PartialMergeError(
                "partial_merge_source_tampered",
                "accepted manuscript head failed digest replay",
            )
        return {
            "manuscriptVersionId": version["id"],
            "manuscriptDigest": version["content_digest"],
        }

    @staticmethod
    def _source_bindings_from_request(request: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "acceptedHead": {
                "manuscriptVersionId": request["expectedHeadVersionId"],
                "manuscriptDigest": request["expectedHeadDigest"],
            },
            "branch": {
                "branchId": request["branchId"],
                "branchRecordDigest": request["expectedBranchRecordDigest"],
            },
            "diff": {
                "diffId": request["diffId"],
                "diffRecordDigest": request["expectedDiffRecordDigest"],
            },
            "preview": {
                "proposalId": request["previewProposalId"],
                "revisionId": request["expectedPreviewRevisionId"],
                "recordDigest": request["expectedPreviewRecordDigest"],
                "impactDigest": request["expectedPreviewImpactDigest"],
            },
        }

    @staticmethod
    def _source_bindings_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "acceptedHead": {
                "manuscriptVersionId": row["accepted_head_version_id"],
                "manuscriptDigest": row["accepted_head_digest"],
            },
            "branch": {
                "branchId": row["branch_id"],
                "branchRecordDigest": row["branch_record_digest"],
            },
            "diff": {
                "diffId": row["diff_id"],
                "diffRecordDigest": row["diff_record_digest"],
            },
            "preview": {
                "proposalId": row["preview_proposal_id"],
                "revisionId": row["preview_revision_id"],
                "recordDigest": row["preview_record_digest"],
                "impactDigest": row["preview_impact_digest"],
            },
        }

    def _source(
        self,
        project_id: str,
        bindings: Mapping[str, Any],
        *,
        require_current: bool,
    ) -> dict[str, Any]:
        self._project(project_id)
        accepted_head = bindings["acceptedHead"]
        branch_binding = bindings["branch"]
        diff_binding = bindings["diff"]
        preview_binding = bindings["preview"]
        try:
            branch = self.branches.get_branch(
                project_id,
                branch_binding["branchId"],
                include_diffs=True,
            )
            if branch is None:
                raise PartialMergeError(
                    "partial_merge_branch_unknown",
                    "bound revision branch does not belong to the project",
                    status=404,
                )
            diff = self.branches.get_diff(project_id, diff_binding["diffId"])
            if diff is None:
                raise PartialMergeError(
                    "partial_merge_diff_unknown",
                    "bound BranchDiff does not belong to the project",
                    status=404,
                )
            self.branches.replay_diff(project_id, diff_binding["diffId"])
            current_preview = self.previews.preview(project_id, preview_binding["proposalId"])
            if current_preview["revision"]["revisionId"] == preview_binding["revisionId"]:
                exact_preview = current_preview
            else:
                exact_preview = self.previews.preview(
                    project_id,
                    preview_binding["proposalId"],
                    revision_id=preview_binding["revisionId"],
                )
        except BranchDiffError as error:
            raise PartialMergeError(
                "partial_merge_source_invalid",
                f"revision source failed replay: {error}",
                details={"sourceCode": error.code},
            ) from error
        except PatchPreviewError as error:
            raise PartialMergeError(
                "partial_merge_source_invalid",
                f"Patch Preview source failed replay: {error}",
                status=error.status,
                details={"sourceCode": error.code},
            ) from error

        if branch["recordDigest"] != branch_binding["branchRecordDigest"]:
            raise PartialMergeError(
                "partial_merge_branch_stale",
                "request does not bind the exact immutable branch record",
            )
        if (
            diff["branchId"] != branch["branchId"]
            or diff["recordDigest"] != diff_binding["diffRecordDigest"]
        ):
            raise PartialMergeError(
                "partial_merge_diff_stale",
                "request does not bind the exact immutable BranchDiff record",
            )
        revision = exact_preview["revision"]
        if (
            exact_preview["proposalId"] != preview_binding["proposalId"]
            or revision["revisionId"] != preview_binding["revisionId"]
            or revision["recordDigest"] != preview_binding["recordDigest"]
            or revision["impactDigest"] != preview_binding["impactDigest"]
        ):
            raise PartialMergeError(
                "partial_merge_preview_stale",
                "request does not bind the exact immutable Patch Preview revision",
            )
        if (
            revision["branchBinding"] != branch_binding
            or revision["diffBinding"] != diff_binding
            or revision["acceptedHeadBinding"] != accepted_head
            or diff["acceptedHeadBinding"] != accepted_head
        ):
            raise PartialMergeError(
                "partial_merge_lineage_mismatch",
                "head, branch, diff, and preview bindings do not form one exact lineage",
            )

        branch_tail = branch["diffs"][-1] if branch.get("diffs") else None
        branch_tail_moved = (
            branch_tail is None
            or branch_tail["diffId"] != diff["diffId"]
            or branch_tail["recordDigest"] != diff["recordDigest"]
        )
        preview_tail_moved = (
            current_preview["revision"]["revisionId"] != revision["revisionId"]
            or current_preview["revision"]["recordDigest"] != revision["recordDigest"]
        )
        current_head = self._current_head(project_id)
        accepted_head_moved = current_head != accepted_head
        story_state_moved = bool(exact_preview["storyStateStale"])
        status = {
            "acceptedHeadMoved": accepted_head_moved,
            "branchTailMoved": branch_tail_moved,
            "previewTailMoved": preview_tail_moved,
            "storyStateMoved": story_state_moved,
        }
        status["current"] = not any(status.values())
        if require_current and not status["current"]:
            reasons = [key for key, moved in status.items() if key != "current" and moved]
            raise PartialMergeError(
                "partial_merge_source_stale",
                "partial selection requires the exact current accepted head, branch tail, diff, preview tail, and Story Object bindings",
                details={"reasons": reasons},
            )
        return {
            "branch": branch,
            "diff": diff,
            "preview": exact_preview,
            "currentPreview": current_preview,
            "currentHead": current_head,
            "sourceStatus": status,
        }

    @staticmethod
    def _normalize_binding_fields(request: dict[str, Any]) -> None:
        for field in (
            "branchId",
            "diffId",
            "previewProposalId",
            "expectedPreviewRevisionId",
            "expectedHeadVersionId",
        ):
            request[field] = _identifier(request[field], field)
        for field in (
            "expectedBranchRecordDigest",
            "expectedDiffRecordDigest",
            "expectedPreviewRecordDigest",
            "expectedPreviewImpactDigest",
            "expectedHeadDigest",
        ):
            request[field] = _digest(request[field], field)

    def _normalize_create_request(self, value: Any) -> dict[str, Any]:
        request = _closed(
            value,
            {
                "schemaVersion",
                "partialMergeId",
                "selectionRevisionId",
                "requestId",
                "idempotencyKey",
                "branchId",
                "expectedBranchRecordDigest",
                "diffId",
                "expectedDiffRecordDigest",
                "previewProposalId",
                "expectedPreviewRevisionId",
                "expectedPreviewRecordDigest",
                "expectedPreviewImpactDigest",
                "expectedHeadVersionId",
                "expectedHeadDigest",
                "title",
                "rationale",
                "selections",
                "followUpTickets",
            },
            "partial merge create request",
        )
        if request["schemaVersion"] != CREATE_REQUEST_SCHEMA_VERSION:
            raise PartialMergeError(
                "partial_merge_input_invalid",
                "partial merge create schemaVersion is unsupported",
                status=400,
            )
        for field in ("partialMergeId", "selectionRevisionId", "requestId", "idempotencyKey"):
            request[field] = _identifier(request[field], field)
        self._normalize_binding_fields(request)
        request["title"] = _text(request["title"], "title", maximum=500)
        request["rationale"] = _text(request["rationale"], "rationale", maximum=4_000)
        return request

    def _normalize_revision_request(self, value: Any) -> dict[str, Any]:
        request = _closed(
            value,
            {
                "schemaVersion",
                "selectionRevisionId",
                "requestId",
                "idempotencyKey",
                "expectedParentRevisionId",
                "expectedParentRecordDigest",
                "branchId",
                "expectedBranchRecordDigest",
                "diffId",
                "expectedDiffRecordDigest",
                "previewProposalId",
                "expectedPreviewRevisionId",
                "expectedPreviewRecordDigest",
                "expectedPreviewImpactDigest",
                "expectedHeadVersionId",
                "expectedHeadDigest",
                "title",
                "rationale",
                "selections",
                "followUpTickets",
            },
            "partial merge revision request",
        )
        if request["schemaVersion"] != REVISION_REQUEST_SCHEMA_VERSION:
            raise PartialMergeError(
                "partial_merge_input_invalid",
                "partial merge revision schemaVersion is unsupported",
                status=400,
            )
        for field in (
            "selectionRevisionId",
            "requestId",
            "idempotencyKey",
            "expectedParentRevisionId",
        ):
            request[field] = _identifier(request[field], field)
        request["expectedParentRecordDigest"] = _digest(
            request["expectedParentRecordDigest"],
            "expectedParentRecordDigest",
        )
        self._normalize_binding_fields(request)
        request["title"] = _text(request["title"], "title", maximum=500)
        request["rationale"] = _text(request["rationale"], "rationale", maximum=4_000)
        return request

    def template(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        proposal_id = _identifier(proposal_id, "proposalId")
        try:
            preview = self.previews.preview(project_id, proposal_id)
            diff = self.branches.get_diff(project_id, preview["revision"]["diffBinding"]["diffId"])
            branch = self.branches.get_branch(
                project_id,
                preview["revision"]["branchBinding"]["branchId"],
                include_diffs=True,
            )
        except (PatchPreviewError, BranchDiffError) as error:
            code = getattr(error, "code", "source_invalid")
            raise PartialMergeError(
                "partial_merge_source_invalid",
                f"cannot build a partial merge template: {error}",
                details={"sourceCode": code},
            ) from error
        if branch is None or diff is None:
            raise PartialMergeError(
                "partial_merge_source_invalid",
                "Patch Preview branch or diff is unavailable",
            )
        record = preview["revision"]
        bindings = {
            "acceptedHead": _copy(record["acceptedHeadBinding"]),
            "branch": _copy(record["branchBinding"]),
            "diff": _copy(record["diffBinding"]),
            "preview": {
                "proposalId": proposal_id,
                "revisionId": record["revisionId"],
                "recordDigest": record["recordDigest"],
                "impactDigest": record["impactDigest"],
            },
        }
        source = self._source(project_id, bindings, require_current=False)
        spans = {item["operationId"]: item for item in preview["exactDiff"]["changedSpans"]}
        story = {item["operationId"]: item for item in preview["storyStateOperations"]}
        items: list[dict[str, Any]] = []
        for operation in record["operations"]:
            item = {
                "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
                "operationId": operation["operationId"],
                "kind": operation["kind"],
                "previewSelected": operation["selected"],
                "disposition": "undecided",
                "allowedDispositions": (
                    ["accept", "discard"] if operation["selected"] else ["discard"]
                ),
                "rationale": "Human decision required; no disposition is implied.",
            }
            if operation["kind"] == "prose-span":
                exact = spans[operation["operationId"]]
                item["sourceBinding"] = _copy(operation["sourceBinding"])
                item["beforeText"] = exact["beforeText"]
                item["afterText"] = exact["afterText"]
            else:
                exact = story[operation["operationId"]]
                item["storyObjectBinding"] = _copy(operation["storyObjectBinding"])
                item["path"] = operation["path"]
                item["currentValue"] = _copy(exact["currentValue"])
                item["proposedValue"] = _copy(operation["proposedValue"])
            items.append(item)
        prose = [item for item in items if item["kind"] == "prose-span"]
        selected_prose = [item for item in prose if item["previewSelected"]]
        readiness_reasons: list[str] = []
        if len(prose) < 2:
            readiness_reasons.append("fewer-than-two-exact-prose-spans")
        if not selected_prose:
            readiness_reasons.append("no-preview-selected-prose-span")
        for key, moved in source["sourceStatus"].items():
            if key != "current" and moved:
                readiness_reasons.append(key)
        return {
            "schemaVersion": TEMPLATE_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "sourceBindings": bindings,
            "title": record["title"],
            "rationale": "Classify every operation explicitly, then route every discard to one bounded follow-up ticket.",
            "selectionItems": sorted(items, key=lambda item: item["operationId"]),
            "followUpTicketContract": {
                "maximumTickets": _MAX_TICKETS,
                "maximumOperationsPerTicket": _MAX_TICKET_OPERATIONS,
                "discardCoverageRequired": True,
                "acceptedOperationsForbidden": True,
                "externalTicketMutationPerformed": False,
            },
            "readiness": {
                "eligible": not readiness_reasons,
                "reasons": readiness_reasons,
                "proseSpanCount": len(prose),
                "previewSelectedProseSpanCount": len(selected_prose),
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def _normalize_selections(
        self,
        source: Mapping[str, Any],
        value: Any,
    ) -> list[dict[str, Any]]:
        if (
            not isinstance(value, Sequence)
            or isinstance(value, (str, bytes, bytearray))
            or not value
            or len(value) > _MAX_SELECTIONS
        ):
            raise PartialMergeError(
                "partial_merge_input_invalid",
                f"selections must contain 1 to {_MAX_SELECTIONS} closed decisions",
                status=400,
            )
        operations = {
            item["operationId"]: item
            for item in source["preview"]["revision"]["operations"]
        }
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, raw in enumerate(value):
            item = _closed(
                raw,
                {"schemaVersion", "operationId", "disposition", "rationale"},
                f"selections[{index}]",
            )
            if item["schemaVersion"] != SELECTION_REQUEST_SCHEMA_VERSION:
                raise PartialMergeError(
                    "partial_merge_input_invalid",
                    f"selections[{index}].schemaVersion is unsupported",
                    status=400,
                )
            operation_id = _identifier(item["operationId"], f"selections[{index}].operationId")
            if operation_id in seen:
                raise PartialMergeError(
                    "partial_merge_duplicate_selection",
                    "each exact Patch Preview operation must be classified once",
                    details={"operationId": operation_id},
                )
            seen.add(operation_id)
            operation = operations.get(operation_id)
            if operation is None:
                raise PartialMergeError(
                    "partial_merge_unknown_operation",
                    "selection does not bind an exact Patch Preview operation",
                    status=400,
                    details={"operationId": operation_id},
                )
            disposition = item["disposition"]
            if disposition not in {"accept", "discard"}:
                raise PartialMergeError(
                    "partial_merge_implicit_selection_forbidden",
                    "every operation disposition must be exactly accept or discard",
                    status=400,
                    details={"operationId": operation_id},
                )
            if disposition == "accept" and operation["selected"] is not True:
                raise PartialMergeError(
                    "partial_merge_preview_exclusion_conflict",
                    "an operation excluded by the bound Patch Preview cannot be accepted; append a new preview revision first",
                    details={"operationId": operation_id},
                )
            expanded = {
                "schemaVersion": SELECTION_SCHEMA_VERSION,
                "operationId": operation_id,
                "kind": operation["kind"],
                "disposition": disposition,
                "rationale": _text(item["rationale"], f"selections[{index}].rationale", maximum=2_000),
                "previewSelected": operation["selected"],
                "operationRecordDigest": _digest_document(operation),
            }
            if operation["kind"] == "prose-span":
                expanded["sourceBinding"] = _copy(operation["sourceBinding"])
            else:
                expanded["storyObjectBinding"] = _copy(operation["storyObjectBinding"])
                expanded["path"] = operation["path"]
                expanded["currentValueDigest"] = operation["currentValueDigest"]
                expanded["proposedValueDigest"] = operation["proposedValueDigest"]
            expanded["selectionDigest"] = _sealed_digest(expanded, "selectionDigest")
            result.append(expanded)
        missing = sorted(set(operations) - seen)
        if missing:
            raise PartialMergeError(
                "partial_merge_implicit_selection_forbidden",
                "every exact Patch Preview operation must be explicitly accepted or discarded",
                details={"missingOperationIds": missing},
            )
        accepted_prose = [
            item for item in result
            if item["kind"] == "prose-span" and item["disposition"] == "accept"
        ]
        discarded_prose = [
            item for item in result
            if item["kind"] == "prose-span" and item["disposition"] == "discard"
        ]
        if not accepted_prose or not discarded_prose:
            raise PartialMergeError(
                "partial_merge_not_partial",
                "partial merge requires at least one accepted and one discarded exact prose span",
                status=400,
            )
        prose = [item for item in result if item["kind"] == "prose-span"]
        for index, item in enumerate(prose):
            binding = item["sourceBinding"]
            for other in prose[index + 1:]:
                other_binding = other["sourceBinding"]
                if (
                    _ranges_overlap(
                        binding["baseStartOffset"], binding["baseEndOffset"],
                        other_binding["baseStartOffset"], other_binding["baseEndOffset"],
                    )
                    or _ranges_overlap(
                        binding["targetStartOffset"], binding["targetEndOffset"],
                        other_binding["targetStartOffset"], other_binding["targetEndOffset"],
                    )
                ):
                    raise PartialMergeError(
                        "partial_merge_overlap_forbidden",
                        "exact prose selections overlap and cannot be causally separated",
                        details={"operationIds": sorted([item["operationId"], other["operationId"]])},
                    )
        story = [item for item in result if item["kind"] == "story-state"]
        for index, item in enumerate(story):
            for other in story[index + 1:]:
                if item["storyObjectBinding"]["storyObjectId"] == other["storyObjectBinding"]["storyObjectId"]:
                    path, other_path = item["path"], other["path"]
                    if path == other_path or path.startswith(other_path + "/") or other_path.startswith(path + "/"):
                        raise PartialMergeError(
                            "partial_merge_overlap_forbidden",
                            "Story Object selection paths overlap and cannot be causally separated",
                            details={"operationIds": sorted([item["operationId"], other["operationId"]])},
                        )
        return sorted(result, key=lambda item: item["operationId"])

    def _normalize_follow_up_tickets(
        self,
        selections: Sequence[Mapping[str, Any]],
        value: Any,
    ) -> list[dict[str, Any]]:
        if (
            not isinstance(value, Sequence)
            or isinstance(value, (str, bytes, bytearray))
            or not value
            or len(value) > _MAX_TICKETS
        ):
            raise PartialMergeError(
                "partial_merge_follow_up_invalid",
                f"followUpTickets must contain 1 to {_MAX_TICKETS} bounded tickets",
                status=400,
            )
        by_id = {item["operationId"]: item for item in selections}
        discarded = {
            item["operationId"] for item in selections if item["disposition"] == "discard"
        }
        accepted = set(by_id) - discarded
        covered: set[str] = set()
        ticket_ids: set[str] = set()
        result: list[dict[str, Any]] = []
        for index, raw in enumerate(value):
            item = _closed(
                raw,
                {
                    "schemaVersion",
                    "ticketId",
                    "title",
                    "action",
                    "owner",
                    "operationIds",
                    "reason",
                    "completionCriteria",
                },
                f"followUpTickets[{index}]",
            )
            if item["schemaVersion"] != FOLLOW_UP_REQUEST_SCHEMA_VERSION:
                raise PartialMergeError(
                    "partial_merge_follow_up_invalid",
                    f"followUpTickets[{index}].schemaVersion is unsupported",
                    status=400,
                )
            ticket_id = _identifier(item["ticketId"], f"followUpTickets[{index}].ticketId")
            if ticket_id in ticket_ids:
                raise PartialMergeError(
                    "partial_merge_follow_up_invalid",
                    "follow-up ticket IDs must be unique",
                    details={"ticketId": ticket_id},
                )
            ticket_ids.add(ticket_id)
            operation_ids = _id_list(
                item["operationIds"],
                f"followUpTickets[{index}].operationIds",
                maximum=_MAX_TICKET_OPERATIONS,
            )
            unknown = sorted(set(operation_ids) - set(by_id))
            forbidden = sorted(set(operation_ids) & accepted)
            duplicates = sorted(set(operation_ids) & covered)
            if unknown or forbidden or duplicates:
                raise PartialMergeError(
                    "partial_merge_follow_up_invalid",
                    "follow-up tickets may cover each discarded operation exactly once and no accepted operation",
                    details={
                        "unknownOperationIds": unknown,
                        "acceptedOperationIds": forbidden,
                        "duplicateOperationIds": duplicates,
                    },
                )
            action = item["action"]
            if action not in {"revise", "reconsider", "retire"}:
                raise PartialMergeError(
                    "partial_merge_follow_up_invalid",
                    "follow-up action must be revise, reconsider, or retire",
                    status=400,
                )
            covered.update(operation_ids)
            ticket = {
                "schemaVersion": FOLLOW_UP_SCHEMA_VERSION,
                "ticketId": ticket_id,
                "title": _text(item["title"], f"followUpTickets[{index}].title", maximum=500),
                "action": action,
                "owner": _identifier(item["owner"], f"followUpTickets[{index}].owner"),
                "operationIds": sorted(operation_ids),
                "operationSelectionDigests": [
                    {
                        "operationId": operation_id,
                        "selectionDigest": by_id[operation_id]["selectionDigest"],
                    }
                    for operation_id in sorted(operation_ids)
                ],
                "reason": _text(item["reason"], f"followUpTickets[{index}].reason", maximum=2_000),
                "completionCriteria": _text(
                    item["completionCriteria"],
                    f"followUpTickets[{index}].completionCriteria",
                    maximum=2_000,
                ),
                "status": "recorded-not-dispatched",
                "externalTicketMutationPerformed": False,
            }
            ticket["ticketDigest"] = _sealed_digest(ticket, "ticketDigest")
            result.append(ticket)
        missing = sorted(discarded - covered)
        if missing:
            raise PartialMergeError(
                "partial_merge_follow_up_incomplete",
                "every discarded operation must be covered by exactly one bounded follow-up ticket",
                details={"missingOperationIds": missing},
            )
        return sorted(result, key=lambda item: item["ticketId"])

    def _projection(
        self,
        project_id: str,
        source: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, str]]:
        preview = source["preview"]
        diff = source["diff"]
        base_reference_id = diff["baseline"]["snapshotReferenceId"]
        target_reference_id = diff["target"]["snapshotReferenceId"]
        try:
            base_text = self.branches.artifacts.read_text(project_id, base_reference_id)
            target_text = self.branches.artifacts.read_text(project_id, target_reference_id)
        except Exception as error:
            raise PartialMergeError(
                "partial_merge_source_invalid",
                "bound manuscript snapshots failed exact content replay",
            ) from error
        if (
            digest_text(base_text) != diff["baseline"]["snapshotDigest"]
            or digest_text(target_text) != diff["target"]["snapshotDigest"]
        ):
            raise PartialMergeError(
                "partial_merge_source_tampered",
                "bound baseline or target snapshot digest does not replay",
            )
        exact_by_operation = {
            item["operationId"]: item for item in preview["exactDiff"]["changedSpans"]
        }
        accepted_prose = [
            item for item in selections
            if item["kind"] == "prose-span" and item["disposition"] == "accept"
        ]
        ordered_accepted_prose = sorted(
            accepted_prose,
            key=lambda item: (
                item["sourceBinding"]["baseStartOffset"],
                item["sourceBinding"]["baseEndOffset"],
                item["operationId"],
            ),
        )
        projected_parts: list[str] = []
        cursor = 0
        for selection in ordered_accepted_prose:
            binding = selection["sourceBinding"]
            exact = exact_by_operation.get(selection["operationId"])
            if exact is None:
                raise PartialMergeError(
                    "partial_merge_source_tampered",
                    "accepted span disappeared from the exact Patch Preview projection",
                )
            before = base_text[binding["baseStartOffset"]:binding["baseEndOffset"]]
            after = exact["afterText"]
            if digest_text(before) != binding["beforeDigest"] or digest_text(after) != binding["afterDigest"]:
                raise PartialMergeError(
                    "partial_merge_source_tampered",
                    "accepted span text no longer matches its sealed exact digests",
                    details={"operationId": selection["operationId"]},
                )
            if binding["baseStartOffset"] < cursor:
                raise PartialMergeError(
                    "partial_merge_overlap_forbidden",
                    "accepted exact spans overlap during deterministic projection",
                    details={"operationId": selection["operationId"]},
                )
            projected_parts.append(base_text[cursor:binding["baseStartOffset"]])
            projected_parts.append(after)
            cursor = binding["baseEndOffset"]
        projected_parts.append(base_text[cursor:])
        projected = "".join(projected_parts)
        projected_digest = digest_text(projected)
        projected_diff = canonical_unified_diff(
            base_text,
            projected,
            diff["baseline"]["snapshotDigest"],
            projected_digest,
        )
        accepted = [item for item in selections if item["disposition"] == "accept"]
        discarded = [item for item in selections if item["disposition"] == "discard"]
        summary = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "mode": "deterministic-read-only-exact-span-projection",
            "baselineSnapshot": {
                "referenceId": base_reference_id,
                "digest": diff["baseline"]["snapshotDigest"],
            },
            "originalTargetSnapshot": {
                "referenceId": target_reference_id,
                "digest": diff["target"]["snapshotDigest"],
            },
            "acceptedOperationIds": [item["operationId"] for item in accepted],
            "discardedOperationIds": [item["operationId"] for item in discarded],
            "acceptedSpanIds": [
                item["sourceBinding"]["spanId"] for item in accepted if item["kind"] == "prose-span"
            ],
            "discardedSpanIds": [
                item["sourceBinding"]["spanId"] for item in discarded if item["kind"] == "prose-span"
            ],
            "acceptedStoryStateOperationIds": [
                item["operationId"] for item in accepted if item["kind"] == "story-state"
            ],
            "discardedStoryStateOperationIds": [
                item["operationId"] for item in discarded if item["kind"] == "story-state"
            ],
            "projectedTargetDigest": projected_digest,
            "projectedUnifiedDiffDigest": digest_text(projected_diff),
            "materialization": {
                "state": "inert-not-materialized",
                "candidateSnapshotReferenceId": None,
                "candidateBranchId": None,
                "candidateDiffId": None,
                "originalDiffDirectAcceptanceAllowed": False,
                "separateDerivedBranchDiffRequired": True,
                "separateAcceptedHeadDecisionRequired": True,
                "acceptedHeadDecisionPerformed": False,
                "manuscriptMutationPerformed": False,
                "storyStateMutationPerformed": False,
            },
        }
        summary["projectionDigest"] = _sealed_digest(summary, "projectionDigest")
        return summary, {
            "baselineText": base_text,
            "originalTargetText": target_text,
            "projectedTargetText": projected,
            "projectedUnifiedDiff": projected_diff,
        }

    @staticmethod
    def _causal_chain(
        source_bindings: Mapping[str, Any],
        selection_digest: str,
        follow_up_digest: str,
        projection_digest: str,
    ) -> list[dict[str, Any]]:
        facts = [
            (
                "accepted-head-observed",
                _digest_document(source_bindings["acceptedHead"]),
                "The human decision binds the exact current accepted manuscript head.",
            ),
            (
                "branch-bound",
                source_bindings["branch"]["branchRecordDigest"],
                "The immutable branch identity is fixed.",
            ),
            (
                "diff-bound",
                source_bindings["diff"]["diffRecordDigest"],
                "The immutable BranchDiff identity and exact changed spans are fixed.",
            ),
            (
                "preview-bound",
                source_bindings["preview"]["recordDigest"],
                "The exact current Patch Preview revision is fixed.",
            ),
            (
                "human-selection-recorded",
                selection_digest,
                "Every operation is explicitly accepted or discarded by an authenticated human.",
            ),
            (
                "discard-follow-up-routed",
                follow_up_digest,
                "Every discarded operation is retained and covered by one bounded follow-up ticket.",
            ),
            (
                "accepted-subset-projected",
                projection_digest,
                "The accepted subset is projected read-only and awaits a separate derived BranchDiff and head decision.",
            ),
        ]
        chain: list[dict[str, Any]] = []
        previous: str | None = None
        for ordinal, (step_type, evidence_digest, statement) in enumerate(facts, start=1):
            step = {
                "ordinal": ordinal,
                "stepType": step_type,
                "causedByStepDigest": previous,
                "evidenceDigest": evidence_digest,
                "statement": statement,
            }
            step["stepDigest"] = _sealed_digest(step, "stepDigest")
            chain.append(step)
            previous = step["stepDigest"]
        return chain

    def _build_record(
        self,
        *,
        partial_merge_id: str,
        project_id: str,
        revision_id: str,
        revision_number: int,
        parent_revision_id: str | None,
        parent_record_digest: str | None,
        title: str,
        rationale: str,
        source_bindings: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
        tickets: Sequence[Mapping[str, Any]],
        projection: Mapping[str, Any],
        request_id: str,
        idempotency_key: str,
        request_digest: str,
        tool_authority: Mapping[str, Any],
        actor_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        selection_digest = _digest_document({"items": selections})
        follow_up_digest = _digest_document({"items": tickets})
        causal_chain = self._causal_chain(
            source_bindings,
            selection_digest,
            follow_up_digest,
            projection["projectionDigest"],
        )
        record = {
            "schemaVersion": REVISION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "partialMergeId": partial_merge_id,
            "projectId": project_id,
            "revisionId": revision_id,
            "revisionNumber": revision_number,
            "parentRevisionId": parent_revision_id,
            "parentRecordDigest": parent_record_digest,
            "title": title,
            "rationale": rationale,
            "sourceBindings": _copy(source_bindings),
            "decision": {
                "decisionType": "partial-merge",
                "status": "human-final-for-exact-preview",
                "selections": _copy(list(selections)),
                "selectionDigest": selection_digest,
            },
            "followUpTickets": _copy(list(tickets)),
            "followUpDigest": follow_up_digest,
            "transactionProjection": _copy(dict(projection)),
            "causalChain": causal_chain,
            "causalTailDigest": causal_chain[-1]["stepDigest"],
            "request": {
                "requestId": request_id,
                "idempotencyKey": idempotency_key,
                "requestDigest": request_digest,
            },
            "authority": _copy(AUTHORITY),
            "toolAuthority": {
                "recordId": tool_authority["recordId"],
                "decision": tool_authority["decision"],
                "policyVersion": tool_authority["policyVersion"],
                "targetDigest": tool_authority["targetDigest"],
            },
            "truthBoundary": TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        record["recordDigest"] = _sealed_digest(record)
        return record

    def _transaction_row(self, project_id: str, partial_merge_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        partial_merge_id = _identifier(partial_merge_id, "partialMergeId")
        row = self.db.one(
            "SELECT * FROM partial_merge_transactions WHERE id=? AND project_id=?",
            (partial_merge_id, project_id),
        )
        if row is None:
            raise PartialMergeError(
                "partial_merge_unknown",
                "partial merge does not belong to the project",
                status=404,
            )
        return row

    def _tail_row(self, partial_merge_id: str) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM partial_merge_revisions WHERE partial_merge_id=? ORDER BY revision_number DESC LIMIT 1",
            (partial_merge_id,),
        )

    def _revision_row(
        self,
        partial_merge_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        if revision_id is None:
            row = self._tail_row(partial_merge_id)
        else:
            row = self.db.one(
                "SELECT * FROM partial_merge_revisions WHERE partial_merge_id=? AND revision_id=?",
                (partial_merge_id, _identifier(revision_id, "revisionId")),
            )
        if row is None:
            raise PartialMergeError(
                "partial_merge_revision_unknown",
                "partial merge revision does not exist",
                status=404,
            )
        return row

    @staticmethod
    def _verify_causal_chain(record: Mapping[str, Any]) -> None:
        chain = record.get("causalChain")
        if not isinstance(chain, list) or len(chain) != 7:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "causal chain is missing or has an invalid length",
            )
        previous = None
        for ordinal, step in enumerate(chain, start=1):
            if (
                not isinstance(step, dict)
                or step.get("ordinal") != ordinal
                or step.get("causedByStepDigest") != previous
                or step.get("stepDigest") != _sealed_digest(step, "stepDigest")
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "causal chain failed deterministic digest replay",
                )
            previous = step["stepDigest"]
        if record.get("causalTailDigest") != previous:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "causal tail digest drifted",
            )

    @staticmethod
    def _verify_selections_against_source(
        source: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
    ) -> None:
        operations = {
            item["operationId"]: item
            for item in source["preview"]["revision"]["operations"]
        }
        if {item.get("operationId") for item in selections} != set(operations):
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "stored decisions no longer cover every exact Patch Preview operation",
            )
        for selection in selections:
            operation = operations[selection["operationId"]]
            if (
                selection.get("kind") != operation["kind"]
                or selection.get("previewSelected") != operation["selected"]
                or selection.get("operationRecordDigest") != _digest_document(operation)
                or (
                    selection.get("disposition") == "accept"
                    and operation["selected"] is not True
                )
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored disposition drifted from its exact Patch Preview operation",
                    details={"operationId": selection["operationId"]},
                )
            if operation["kind"] == "prose-span":
                exact = selection.get("sourceBinding") == operation["sourceBinding"]
            else:
                exact = (
                    selection.get("storyObjectBinding") == operation["storyObjectBinding"]
                    and selection.get("path") == operation["path"]
                    and selection.get("currentValueDigest") == operation["currentValueDigest"]
                    and selection.get("proposedValueDigest") == operation["proposedValueDigest"]
                )
            if not exact:
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored exact source binding drifted from its sealed Patch Preview operation",
                    details={"operationId": selection["operationId"]},
                )

    def _stored_revision(
        self,
        row: Mapping[str, Any],
        transaction: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        if (
            not isinstance(record, dict)
            or record.get("schemaVersion") != REVISION_SCHEMA_VERSION
            or record.get("storeVersion") != STORE_VERSION
            or record.get("revisionId") != row.get("revision_id")
            or record.get("partialMergeId") != row.get("partial_merge_id")
            or record.get("revisionNumber") != row.get("revision_number")
            or record.get("parentRevisionId") != row.get("parent_revision_id")
            or record.get("parentRecordDigest") != row.get("parent_record_digest")
            or record.get("request", {}).get("requestId") != row.get("request_id")
            or record.get("request", {}).get("idempotencyKey") != row.get("idempotency_key")
            or record.get("request", {}).get("requestDigest") != row.get("request_digest")
            or record.get("actorId") != row.get("actor_id")
            or record.get("createdAt") != row.get("created_at")
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed_digest(record)
            or record.get("authority") != AUTHORITY
            or record.get("truthBoundary") != TRUTH_BOUNDARY
        ):
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "partial merge revision failed immutable record verification",
                details={"revisionId": row.get("revision_id")},
            )
        if transaction is not None:
            if (
                record.get("projectId") != transaction["project_id"]
                or record.get("sourceBindings") != self._source_bindings_from_row(transaction)
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "partial merge identity columns drifted from the sealed record",
                )
        decision = record.get("decision") or {}
        selections = decision.get("selections")
        tickets = record.get("followUpTickets")
        projection = record.get("transactionProjection")
        if (
            decision.get("decisionType") != "partial-merge"
            or decision.get("status") != "human-final-for-exact-preview"
            or not isinstance(selections, list)
            or not isinstance(tickets, list)
            or not isinstance(projection, dict)
            or decision.get("selectionDigest") != _digest_document({"items": selections})
            or record.get("followUpDigest") != _digest_document({"items": tickets})
            or projection.get("projectionDigest") != _sealed_digest(projection, "projectionDigest")
        ):
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "selection, follow-up, or projection digest failed replay",
            )
        operation_ids: set[str] = set()
        accepted: set[str] = set()
        discarded: set[str] = set()
        accepted_prose = discarded_prose = 0
        for selection in selections:
            if (
                not isinstance(selection, dict)
                or selection.get("selectionDigest") != _sealed_digest(selection, "selectionDigest")
                or selection.get("operationId") in operation_ids
                or selection.get("disposition") not in {"accept", "discard"}
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored selection set is duplicated or digest-invalid",
                )
            operation_id = selection["operationId"]
            operation_ids.add(operation_id)
            (accepted if selection["disposition"] == "accept" else discarded).add(operation_id)
            if selection.get("kind") == "prose-span":
                if selection["disposition"] == "accept":
                    accepted_prose += 1
                else:
                    discarded_prose += 1
        if not accepted_prose or not discarded_prose:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "stored decision is not a genuine partial prose selection",
            )
        selection_digests = {
            item["operationId"]: item["selectionDigest"] for item in selections
        }
        covered: set[str] = set()
        for ticket in tickets:
            if not isinstance(ticket, dict):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored follow-up ticket is not a closed record",
                )
            operation_ids = ticket.get("operationIds") or []
            if (
                not isinstance(operation_ids, list)
                or any(operation_id not in selection_digests for operation_id in operation_ids)
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored follow-up ticket references an unknown selection",
                )
            expected_selection_digests = [
                {
                    "operationId": operation_id,
                    "selectionDigest": selection_digests[operation_id],
                }
                for operation_id in sorted(operation_ids)
            ]
            if (
                ticket.get("ticketDigest") != _sealed_digest(ticket, "ticketDigest")
                or operation_ids != sorted(operation_ids)
                or ticket.get("operationSelectionDigests") != expected_selection_digests
                or set(operation_ids) & accepted
                or set(operation_ids) & covered
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "stored follow-up tickets failed exact discard coverage replay",
                )
            covered.update(operation_ids)
        if covered != discarded:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "stored follow-up tickets do not cover exactly the discarded operations",
            )
        self._verify_causal_chain(record)
        expected_chain = self._causal_chain(
            record["sourceBindings"],
            decision["selectionDigest"],
            record["followUpDigest"],
            projection["projectionDigest"],
        )
        if record["causalChain"] != expected_chain:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "stored causal statements drifted from exact transaction evidence",
            )
        return _copy(record)

    @staticmethod
    def _request_digest(
        request: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
        tickets: Sequence[Mapping[str, Any]],
    ) -> str:
        material = {
            key: _copy(value)
            for key, value in request.items()
            if key not in {"selections", "followUpTickets"}
        }
        material["selections"] = _copy(list(selections))
        material["followUpTickets"] = _copy(list(tickets))
        return _digest_document(material)

    @staticmethod
    def _recheck_append_sources(
        connection: sqlite3.Connection,
        project_id: str,
        bindings: Mapping[str, Any],
    ) -> None:
        project = connection.execute(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        ).fetchone()
        version = connection.execute(
            "SELECT content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (bindings["acceptedHead"]["manuscriptVersionId"], project_id),
        ).fetchone()
        branch = connection.execute(
            "SELECT record_digest FROM revision_branches WHERE id=? AND project_id=?",
            (bindings["branch"]["branchId"], project_id),
        ).fetchone()
        diff = connection.execute(
            "SELECT record_digest FROM revision_branch_diffs WHERE id=? AND project_id=?",
            (bindings["diff"]["diffId"], project_id),
        ).fetchone()
        branch_tail = connection.execute(
            """SELECT d.id,d.record_digest FROM revision_branch_diffs d
               LEFT JOIN revision_branch_diffs child ON child.parent_diff_id=d.id
               WHERE d.branch_id=? AND child.id IS NULL LIMIT 1""",
            (bindings["branch"]["branchId"],),
        ).fetchone()
        preview_tail = connection.execute(
            "SELECT revision_id,record_digest FROM patch_preview_revisions WHERE proposal_id=? ORDER BY revision_number DESC LIMIT 1",
            (bindings["preview"]["proposalId"],),
        ).fetchone()
        if (
            project is None
            or version is None
            or project["current_manuscript_version_id"] != bindings["acceptedHead"]["manuscriptVersionId"]
            or version["content_digest"] != bindings["acceptedHead"]["manuscriptDigest"]
            or branch is None
            or branch["record_digest"] != bindings["branch"]["branchRecordDigest"]
            or diff is None
            or diff["record_digest"] != bindings["diff"]["diffRecordDigest"]
            or branch_tail is None
            or branch_tail["id"] != bindings["diff"]["diffId"]
            or branch_tail["record_digest"] != bindings["diff"]["diffRecordDigest"]
            or preview_tail is None
            or preview_tail["revision_id"] != bindings["preview"]["revisionId"]
            or preview_tail["record_digest"] != bindings["preview"]["recordDigest"]
        ):
            raise PartialMergeError(
                "partial_merge_source_stale",
                "partial merge source moved during the append transaction",
            )

    def create(self, project_id: str, value: Any, *, actor_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _identifier(actor_id, "actorId")
        request = self._normalize_create_request(value)
        existing = self.db.one(
            "SELECT * FROM partial_merge_transactions WHERE id=?",
            (request["partialMergeId"],),
        )
        if existing is not None and existing["project_id"] != project_id:
            raise PartialMergeError(
                "partial_merge_idempotency_conflict",
                "partialMergeId belongs to another project",
            )
        bindings = self._source_bindings_from_request(request)
        source = self._source(
            project_id,
            bindings,
            require_current=existing is None,
        )
        selections = self._normalize_selections(source, request["selections"])
        tickets = self._normalize_follow_up_tickets(selections, request["followUpTickets"])
        projection, _ = self._projection(project_id, source, selections)
        request_digest = self._request_digest(request, selections, tickets)

        if existing is not None:
            prior = self.db.one(
                "SELECT * FROM partial_merge_revisions WHERE partial_merge_id=? AND request_id=?",
                (request["partialMergeId"], request["requestId"]),
            )
            if prior is not None and prior["request_digest"] == request_digest:
                return {
                    "schemaVersion": "hapa.partial-merge-put-result.v1",
                    "partialMerge": self.get(
                        project_id,
                        request["partialMergeId"],
                        revision_id=prior["revision_id"],
                    ),
                    "idempotentReplay": True,
                    "acceptedHeadMutationPerformed": False,
                }
            raise PartialMergeError(
                "partial_merge_idempotency_conflict",
                "partialMergeId already exists with different immutable input",
            )
        duplicate = self.db.one(
            """SELECT id FROM partial_merge_transactions
               WHERE project_id=? AND preview_proposal_id=? AND preview_revision_id=?""",
            (project_id, request["previewProposalId"], request["expectedPreviewRevisionId"]),
        )
        if duplicate is not None:
            raise PartialMergeError(
                "partial_merge_preview_already_decided",
                "the exact Patch Preview revision already has a partial-merge decision chain",
                details={"partialMergeId": duplicate["id"]},
            )
        tool_authority = self._authorize_selection(
            project_id=project_id,
            partial_merge_id=request["partialMergeId"],
            revision_id=request["selectionRevisionId"],
            operation="create",
            request_id=request["requestId"],
            idempotency_key=request["idempotencyKey"],
            request_digest=request_digest,
            bindings=bindings,
            actor_id=actor_id,
        )
        created_at = utc_now()
        record = self._build_record(
            partial_merge_id=request["partialMergeId"],
            project_id=project_id,
            revision_id=request["selectionRevisionId"],
            revision_number=1,
            parent_revision_id=None,
            parent_record_digest=None,
            title=request["title"],
            rationale=request["rationale"],
            source_bindings=bindings,
            selections=selections,
            tickets=tickets,
            projection=projection,
            request_id=request["requestId"],
            idempotency_key=request["idempotencyKey"],
            request_digest=request_digest,
            tool_authority=tool_authority,
            actor_id=actor_id,
            created_at=created_at,
        )
        try:
            with self.db.transaction() as connection:
                self._recheck_append_sources(connection, project_id, bindings)
                connection.execute(
                    """INSERT INTO partial_merge_transactions(
                       id,project_id,branch_id,branch_record_digest,diff_id,diff_record_digest,
                       preview_proposal_id,preview_revision_id,preview_record_digest,
                       preview_impact_digest,accepted_head_version_id,accepted_head_digest,
                       actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        request["partialMergeId"], project_id,
                        bindings["branch"]["branchId"], bindings["branch"]["branchRecordDigest"],
                        bindings["diff"]["diffId"], bindings["diff"]["diffRecordDigest"],
                        bindings["preview"]["proposalId"], bindings["preview"]["revisionId"],
                        bindings["preview"]["recordDigest"], bindings["preview"]["impactDigest"],
                        bindings["acceptedHead"]["manuscriptVersionId"],
                        bindings["acceptedHead"]["manuscriptDigest"], actor_id, created_at,
                    ),
                )
                connection.execute(
                    """INSERT INTO partial_merge_revisions(
                       revision_id,partial_merge_id,revision_number,parent_revision_id,
                       parent_record_digest,request_id,idempotency_key,request_digest,
                       record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], record["partialMergeId"], 1, None, None,
                        request["requestId"], request["idempotencyKey"], request_digest,
                        json_dump(record), record["recordDigest"], actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "partial-merge.selection-appended",
                    "partial-merge",
                    request["partialMergeId"],
                    {
                        "partialMergeId": request["partialMergeId"],
                        "revisionId": record["revisionId"],
                        "revisionNumber": 1,
                        "branchId": bindings["branch"]["branchId"],
                        "branchRecordDigest": bindings["branch"]["branchRecordDigest"],
                        "diffId": bindings["diff"]["diffId"],
                        "diffRecordDigest": bindings["diff"]["diffRecordDigest"],
                        "previewProposalId": bindings["preview"]["proposalId"],
                        "previewRevisionId": bindings["preview"]["revisionId"],
                        "previewRecordDigest": bindings["preview"]["recordDigest"],
                        "recordDigest": record["recordDigest"],
                        "selectionDigest": record["decision"]["selectionDigest"],
                        "followUpDigest": record["followUpDigest"],
                        "projectionDigest": projection["projectionDigest"],
                        "acceptedOperationCount": len(projection["acceptedOperationIds"]),
                        "discardedOperationCount": len(projection["discardedOperationIds"]),
                        "followUpTicketCount": len(tickets),
                        "acceptedHeadMutationPerformed": False,
                        "providerInference": "not-invoked",
                        "avatarParticipation": "not-invoked",
                    },
                    actor_id=actor_id,
                    correlation_id=request["partialMergeId"],
                    connection=connection,
                )
                self._recheck_append_sources(connection, project_id, bindings)
        except sqlite3.IntegrityError as error:
            raise PartialMergeError(
                "partial_merge_append_conflict",
                "partial merge creation lost an append-only concurrency race",
            ) from error
        return {
            "schemaVersion": "hapa.partial-merge-put-result.v1",
            "partialMerge": self.get(project_id, request["partialMergeId"]),
            "idempotentReplay": False,
            "acceptedHeadMutationPerformed": False,
        }

    def revise(
        self,
        project_id: str,
        partial_merge_id: str,
        value: Any,
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        partial_merge_id = _identifier(partial_merge_id, "partialMergeId")
        actor_id = _identifier(actor_id, "actorId")
        transaction = self._transaction_row(project_id, partial_merge_id)
        request = self._normalize_revision_request(value)
        bindings = self._source_bindings_from_request(request)
        if bindings != self._source_bindings_from_row(transaction):
            raise PartialMergeError(
                "partial_merge_lineage_mismatch",
                "revision request must repeat the exact immutable head, branch, diff, and preview bindings",
            )
        existing = self.db.one(
            """SELECT * FROM partial_merge_revisions
               WHERE partial_merge_id=? AND (request_id=? OR idempotency_key=?)""",
            (partial_merge_id, request["requestId"], request["idempotencyKey"]),
        )
        source = self._source(
            project_id,
            bindings,
            require_current=existing is None,
        )
        selections = self._normalize_selections(source, request["selections"])
        tickets = self._normalize_follow_up_tickets(selections, request["followUpTickets"])
        projection, _ = self._projection(project_id, source, selections)
        request_digest = self._request_digest(request, selections, tickets)
        if existing is not None:
            if existing["request_digest"] != request_digest:
                raise PartialMergeError(
                    "partial_merge_idempotency_conflict",
                    "requestId or idempotencyKey was reused with different input",
                )
            return {
                "schemaVersion": "hapa.partial-merge-revision-put-result.v1",
                "partialMerge": self.get(
                    project_id,
                    partial_merge_id,
                    revision_id=existing["revision_id"],
                ),
                "idempotentReplay": True,
                "acceptedHeadMutationPerformed": False,
            }
        tail_row = self._tail_row(partial_merge_id)
        if tail_row is None:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "partial merge has no root selection revision",
            )
        tail = self._stored_revision(tail_row, transaction)
        if (
            request["expectedParentRevisionId"] != tail["revisionId"]
            or request["expectedParentRecordDigest"] != tail["recordDigest"]
        ):
            raise PartialMergeError(
                "partial_merge_parent_stale",
                "expected parent is not the current append-only selection revision",
                details={
                    "currentRevisionId": tail["revisionId"],
                    "currentRecordDigest": tail["recordDigest"],
                },
            )
        tool_authority = self._authorize_selection(
            project_id=project_id,
            partial_merge_id=partial_merge_id,
            revision_id=request["selectionRevisionId"],
            operation="revise",
            request_id=request["requestId"],
            idempotency_key=request["idempotencyKey"],
            request_digest=request_digest,
            bindings=bindings,
            actor_id=actor_id,
        )
        created_at = utc_now()
        record = self._build_record(
            partial_merge_id=partial_merge_id,
            project_id=project_id,
            revision_id=request["selectionRevisionId"],
            revision_number=tail["revisionNumber"] + 1,
            parent_revision_id=tail["revisionId"],
            parent_record_digest=tail["recordDigest"],
            title=request["title"],
            rationale=request["rationale"],
            source_bindings=bindings,
            selections=selections,
            tickets=tickets,
            projection=projection,
            request_id=request["requestId"],
            idempotency_key=request["idempotencyKey"],
            request_digest=request_digest,
            tool_authority=tool_authority,
            actor_id=actor_id,
            created_at=created_at,
        )
        try:
            with self.db.transaction() as connection:
                self._recheck_append_sources(connection, project_id, bindings)
                current = connection.execute(
                    """SELECT revision_id,record_digest FROM partial_merge_revisions
                       WHERE partial_merge_id=? ORDER BY revision_number DESC LIMIT 1""",
                    (partial_merge_id,),
                ).fetchone()
                if (
                    current is None
                    or current["revision_id"] != tail["revisionId"]
                    or current["record_digest"] != tail["recordDigest"]
                ):
                    raise PartialMergeError(
                        "partial_merge_parent_stale",
                        "selection chain changed while the revision was prepared",
                    )
                connection.execute(
                    """INSERT INTO partial_merge_revisions(
                       revision_id,partial_merge_id,revision_number,parent_revision_id,
                       parent_record_digest,request_id,idempotency_key,request_digest,
                       record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], partial_merge_id, record["revisionNumber"],
                        tail["revisionId"], tail["recordDigest"], request["requestId"],
                        request["idempotencyKey"], request_digest, json_dump(record),
                        record["recordDigest"], actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "partial-merge.selection-appended",
                    "partial-merge",
                    partial_merge_id,
                    {
                        "partialMergeId": partial_merge_id,
                        "revisionId": record["revisionId"],
                        "revisionNumber": record["revisionNumber"],
                        "parentRevisionId": tail["revisionId"],
                        "recordDigest": record["recordDigest"],
                        "selectionDigest": record["decision"]["selectionDigest"],
                        "followUpDigest": record["followUpDigest"],
                        "projectionDigest": projection["projectionDigest"],
                        "acceptedOperationCount": len(projection["acceptedOperationIds"]),
                        "discardedOperationCount": len(projection["discardedOperationIds"]),
                        "followUpTicketCount": len(tickets),
                        "acceptedHeadMutationPerformed": False,
                        "providerInference": "not-invoked",
                        "avatarParticipation": "not-invoked",
                    },
                    actor_id=actor_id,
                    causation_id=tail["revisionId"],
                    correlation_id=partial_merge_id,
                    connection=connection,
                )
                self._recheck_append_sources(connection, project_id, bindings)
        except sqlite3.IntegrityError as error:
            raise PartialMergeError(
                "partial_merge_append_conflict",
                "partial merge revision lost an append-only concurrency race",
            ) from error
        return {
            "schemaVersion": "hapa.partial-merge-revision-put-result.v1",
            "partialMerge": self.get(project_id, partial_merge_id),
            "idempotentReplay": False,
            "acceptedHeadMutationPerformed": False,
        }

    def get(
        self,
        project_id: str,
        partial_merge_id: str,
        *,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        partial_merge_id = _identifier(partial_merge_id, "partialMergeId")
        transaction = self._transaction_row(project_id, partial_merge_id)
        record = self._stored_revision(
            self._revision_row(partial_merge_id, revision_id),
            transaction,
        )
        source = self._source(
            project_id,
            record["sourceBindings"],
            require_current=False,
        )
        self._verify_selections_against_source(
            source,
            record["decision"]["selections"],
        )
        projection, text_projection = self._projection(
            project_id,
            source,
            record["decision"]["selections"],
        )
        if projection != record["transactionProjection"]:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "stored accepted-subset projection failed deterministic replay",
            )
        by_operation = {
            item["operationId"]: item for item in record["decision"]["selections"]
        }
        comparisons = []
        for span in source["preview"]["exactDiff"]["changedSpans"]:
            selection = by_operation[span["operationId"]]
            comparisons.append(
                {
                    "operationId": span["operationId"],
                    "spanId": span["spanId"],
                    "operation": span["operation"],
                    "baseStartOffset": span["baseStartOffset"],
                    "baseEndOffset": span["baseEndOffset"],
                    "targetStartOffset": span["targetStartOffset"],
                    "targetEndOffset": span["targetEndOffset"],
                    "beforeDigest": span["beforeDigest"],
                    "afterDigest": span["afterDigest"],
                    "beforeText": span["beforeText"],
                    "afterText": span["afterText"],
                    "disposition": selection["disposition"],
                    "rationale": selection["rationale"],
                    "selectionDigest": selection["selectionDigest"],
                }
            )
        story_by_operation = {
            item["operationId"]: item for item in source["preview"]["storyStateOperations"]
        }
        story_comparisons = []
        for selection in record["decision"]["selections"]:
            if selection["kind"] != "story-state":
                continue
            operation = story_by_operation[selection["operationId"]]
            story_comparisons.append(
                {
                    "operationId": selection["operationId"],
                    "storyObjectBinding": _copy(operation["storyObjectBinding"]),
                    "path": operation["path"],
                    "currentValue": _copy(operation["currentValue"]),
                    "proposedValue": _copy(operation["proposedValue"]),
                    "disposition": selection["disposition"],
                    "rationale": selection["rationale"],
                    "storyStateStale": operation["storyStateStale"],
                    "mutationPerformed": False,
                }
            )
        source_status = source["sourceStatus"]
        return {
            "schemaVersion": VIEW_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "partialMergeId": partial_merge_id,
            "revision": record,
            "sourceStatus": source_status,
            "proseComparisons": comparisons,
            "storyStateComparisons": story_comparisons,
            "projectedCandidate": {
                **text_projection,
                "projectedTargetDigest": projection["projectedTargetDigest"],
                "projectedUnifiedDiffDigest": projection["projectedUnifiedDiffDigest"],
                "projectionDigest": projection["projectionDigest"],
                "materialization": _copy(projection["materialization"]),
            },
            "followUpTickets": _copy(record["followUpTickets"]),
            "derivedBranchReadiness": {
                "eligible": source_status["current"],
                "state": (
                    "eligible-for-separate-derived-branch-diff"
                    if source_status["current"]
                    else "blocked-source-moved"
                ),
                "separateAcceptedHeadDecisionRequired": True,
                "acceptedHeadDecisionPerformed": False,
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project(project_id)
        rows = self.db.all(
            """SELECT t.id AS transaction_id,t.project_id,t.branch_id,
                      t.branch_record_digest,t.diff_id,t.diff_record_digest,
                      t.preview_proposal_id,t.preview_revision_id,
                      t.preview_record_digest,t.preview_impact_digest,
                      t.accepted_head_version_id,t.accepted_head_digest,
                      t.created_at AS transaction_created_at,r.*
               FROM partial_merge_transactions t
               JOIN partial_merge_revisions r ON r.partial_merge_id=t.id
               WHERE t.project_id=? AND NOT EXISTS(
                 SELECT 1 FROM partial_merge_revisions newer
                 WHERE newer.partial_merge_id=r.partial_merge_id
                   AND newer.revision_number>r.revision_number
               ) ORDER BY t.created_at,t.id""",
            (project_id,),
        )
        current_head = self._current_head(project_id)
        items = []
        for row in rows:
            record = self._stored_revision(row, row)
            accepted = record["transactionProjection"]["acceptedOperationIds"]
            discarded = record["transactionProjection"]["discardedOperationIds"]
            preview_tail = self.db.one(
                "SELECT revision_id,record_digest FROM patch_preview_revisions WHERE proposal_id=? ORDER BY revision_number DESC LIMIT 1",
                (row["preview_proposal_id"],),
            )
            branch_tail = self.db.one(
                """SELECT d.id,d.record_digest FROM revision_branch_diffs d
                   LEFT JOIN revision_branch_diffs child ON child.parent_diff_id=d.id
                   WHERE d.branch_id=? AND child.id IS NULL LIMIT 1""",
                (row["branch_id"],),
            )
            items.append(
                {
                    "partialMergeId": row["transaction_id"],
                    "revisionId": row["revision_id"],
                    "revisionNumber": row["revision_number"],
                    "recordDigest": row["record_digest"],
                    "title": record["title"],
                    "branchId": row["branch_id"],
                    "diffId": row["diff_id"],
                    "previewProposalId": row["preview_proposal_id"],
                    "previewRevisionId": row["preview_revision_id"],
                    "acceptedOperationCount": len(accepted),
                    "discardedOperationCount": len(discarded),
                    "followUpTicketCount": len(record["followUpTickets"]),
                    "acceptedHeadMoved": current_head != record["sourceBindings"]["acceptedHead"],
                    "branchTailMoved": (
                        branch_tail is None
                        or branch_tail["id"] != row["diff_id"]
                        or branch_tail["record_digest"] != row["diff_record_digest"]
                    ),
                    "previewTailMoved": (
                        preview_tail is None
                        or preview_tail["revision_id"] != row["preview_revision_id"]
                        or preview_tail["record_digest"] != row["preview_record_digest"]
                    ),
                    "createdAt": row["transaction_created_at"],
                    "revisedAt": row["created_at"],
                }
            )
        return {
            "schemaVersion": "hapa.partial-merge-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "authority": _copy(AUTHORITY),
        }

    def replay(self, project_id: str, partial_merge_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        partial_merge_id = _identifier(partial_merge_id, "partialMergeId")
        transaction = self._transaction_row(project_id, partial_merge_id)
        rows = self.db.all(
            "SELECT * FROM partial_merge_revisions WHERE partial_merge_id=? ORDER BY revision_number",
            (partial_merge_id,),
        )
        if not rows:
            raise PartialMergeError(
                "partial_merge_store_tampered",
                "partial merge has no selection revisions",
            )
        revisions = []
        parent_id = parent_digest = None
        source = None
        for number, row in enumerate(rows, start=1):
            record = self._stored_revision(row, transaction)
            if (
                record["revisionNumber"] != number
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "partial merge parent chain failed deterministic replay",
                )
            if source is None:
                source = self._source(
                    project_id,
                    record["sourceBindings"],
                    require_current=False,
                )
            self._verify_selections_against_source(
                source,
                record["decision"]["selections"],
            )
            projection, _ = self._projection(
                project_id,
                source,
                record["decision"]["selections"],
            )
            if projection != record["transactionProjection"]:
                raise PartialMergeError(
                    "partial_merge_store_tampered",
                    "partial merge projection failed deterministic replay",
                )
            revisions.append(record)
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        assert source is not None
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "partialMergeId": partial_merge_id,
            "revisionCount": len(revisions),
            "revisionDigests": [
                {"revisionId": item["revisionId"], "recordDigest": item["recordDigest"]}
                for item in revisions
            ],
            "sourceBindings": _copy(revisions[-1]["sourceBindings"]),
            "latestSelectionDigest": revisions[-1]["decision"]["selectionDigest"],
            "latestFollowUpDigest": revisions[-1]["followUpDigest"],
            "latestProjectionDigest": revisions[-1]["transactionProjection"]["projectionDigest"],
            "latestCausalTailDigest": revisions[-1]["causalTailDigest"],
            "sourceStatus": _copy(source["sourceStatus"]),
            "valid": True,
            "readOnly": True,
            "acceptedHeadMutationPerformed": False,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project(project_id)
        ids = [
            row["id"]
            for row in self.db.all(
                "SELECT id FROM partial_merge_transactions WHERE project_id=? ORDER BY created_at,id",
                (project_id,),
            )
        ]
        items = []
        for partial_merge_id in ids:
            replay = self.replay(project_id, partial_merge_id)
            items.append(
                {
                    "partialMergeId": partial_merge_id,
                    "revisionCount": replay["revisionCount"],
                    "latestProjectionDigest": replay["latestProjectionDigest"],
                    "sourceStatus": replay["sourceStatus"],
                    "replayDigest": replay["replayDigest"],
                }
            )
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "valid": True,
            "readOnly": True,
            "acceptedHeadMutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }
        result["recoveryDigest"] = _sealed_digest(result, "recoveryDigest")
        return result


__all__ = [
    "AUTHORITY",
    "CREATE_REQUEST_SCHEMA_VERSION",
    "FOLLOW_UP_REQUEST_SCHEMA_VERSION",
    "FOLLOW_UP_SCHEMA_VERSION",
    "PartialMergeError",
    "PartialMergeStore",
    "PROJECTION_SCHEMA_VERSION",
    "RECOVERY_SCHEMA_VERSION",
    "REPLAY_SCHEMA_VERSION",
    "REVISION_REQUEST_SCHEMA_VERSION",
    "REVISION_SCHEMA_VERSION",
    "SELECTION_REQUEST_SCHEMA_VERSION",
    "SELECTION_SCHEMA_VERSION",
    "STORE_VERSION",
    "TEMPLATE_SCHEMA_VERSION",
    "TRUTH_BOUNDARY",
    "VIEW_SCHEMA_VERSION",
]
