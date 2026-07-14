from __future__ import annotations

import copy
import difflib
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import (
    ArtifactStoreError,
    ArtifactStoreOwnershipError,
    ContentArtifactStore,
)
from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now
from .hierarchy import HierarchyStore
from .story import StoryStudio, word_count
from .tool_authority import ToolAuthorityError, ToolAuthorityStore, authority_target


STORE_VERSION = "hapa-branch-diff-store/1.0.0"
BRANCH_SCHEMA_VERSION = "hapa.revision-branch.v1"
DIFF_SCHEMA_VERSION = "hapa.revision-branch-diff.v1"
ROLLBACK_SCHEMA_VERSION = "hapa.revision-rollback-proposal.v1"
DECISION_SCHEMA_VERSION = "hapa.revision-head-decision.v1"
EVENT_SCHEMA_VERSION = "hapa.revision-branch-lineage-event.v1"
SEMANTIC_SUMMARY_SCHEMA_VERSION = "hapa.revision-semantic-diff-summary.v1"
REPLAY_SCHEMA_VERSION = "hapa.revision-branch-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.revision-branch-recovery.v1"

PROPOSAL_AUTHORITY = {
    "proposalOnly": True,
    "humanDecisionRequired": True,
    "acceptedHeadMutationPerformed": False,
    "manuscriptVersionCreated": False,
    "rollbackPerformed": False,
    "providerInference": "not-invoked",
    "avatarParticipation": "not-invoked",
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_SCOPE_RANGES = 32
_MAX_SCOPE_CHARS = 500_000
_MAX_CHANGED_SPANS = 512
_MAX_CHANGED_CHARS = 500_000


class BranchDiffError(ValueError):
    """A branch, diff, rollback, or head decision violated its closed contract."""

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
        self.details = _copy(details or {})
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": _copy(self.details),
        }


class StaleAcceptedHeadError(BranchDiffError):
    def __init__(self, message: str = "accepted manuscript head changed"):
        super().__init__("branch_diff_accepted_head_stale", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(json_dump(dict(value)).encode("utf-8")).hexdigest()


def _record_digest(value: Mapping[str, Any]) -> str:
    return _digest_document({key: item for key, item in value.items() if key != "recordDigest"})


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} is not a safe identifier",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} exceeds its safe text contract",
            status=400,
        )
    return result


def _human_actor(value: Any) -> str:
    actor = _identifier(value, "actorId")
    if actor != "human" and not actor.startswith("human:"):
        raise BranchDiffError(
            "branch_diff_human_authority_required",
            "accepted-head decisions require an explicit human actorId",
            status=403,
        )
    return actor


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _bounded_text_list(
    value: Any,
    label: str,
    *,
    maximum_items: int = 50,
    allow_empty: bool = True,
) -> list[str]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes, bytearray))
        or len(value) > maximum_items
        or (not allow_empty and not value)
    ):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} must be a bounded list",
            status=400,
        )
    result = [_text(item, f"{label}[{index}]", 1_000) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            f"{label} values must be unique",
            status=400,
        )
    return result


def validate_semantic_diff_summary(value: Mapping[str, Any]) -> dict[str, Any]:
    summary = _closed(
        value,
        {
            "schemaVersion",
            "summary",
            "intent",
            "narrativeEffects",
            "continuityRisks",
        },
        "semanticSummary",
    )
    if summary["schemaVersion"] != SEMANTIC_SUMMARY_SCHEMA_VERSION:
        raise BranchDiffError(
            "branch_diff_input_invalid",
            "semanticSummary.schemaVersion is unsupported",
            status=400,
        )
    summary["summary"] = _text(summary["summary"], "semanticSummary.summary", 2_000)
    summary["intent"] = _text(summary["intent"], "semanticSummary.intent", 2_000)
    summary["narrativeEffects"] = _bounded_text_list(
        summary["narrativeEffects"],
        "semanticSummary.narrativeEffects",
        maximum_items=20,
    )
    summary["continuityRisks"] = _bounded_text_list(
        summary["continuityRisks"],
        "semanticSummary.continuityRisks",
        maximum_items=20,
    )
    return summary


def _normalize_scope(
    value: Sequence[Mapping[str, Any]],
    base_length: int,
    affected_story_object_ids: Sequence[str],
) -> list[dict[str, Any]]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes, bytearray))
        or not value
        or len(value) > _MAX_SCOPE_RANGES
    ):
        raise BranchDiffError(
            "branch_diff_scope_invalid",
            f"scope must contain 1 to {_MAX_SCOPE_RANGES} ranges",
            status=400,
        )
    affected = set(affected_story_object_ids)
    result: list[dict[str, Any]] = []
    scope_ids: set[str] = set()
    total = 0
    previous_end = -1
    covered_objects: set[str] = set()
    for index, raw in enumerate(value):
        item = _closed(
            raw,
            {"scopeId", "baseStartOffset", "baseEndOffset", "storyObjectIds"},
            f"scope[{index}]",
        )
        scope_id = _identifier(item["scopeId"], f"scope[{index}].scopeId")
        if scope_id in scope_ids:
            raise BranchDiffError(
                "branch_diff_scope_invalid",
                "scopeId values must be unique",
                status=400,
            )
        start, end = item["baseStartOffset"], item["baseEndOffset"]
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 0
            or end <= start
            or end > base_length
        ):
            raise BranchDiffError(
                "branch_diff_scope_invalid",
                f"scope[{index}] offsets must identify a non-empty baseline range",
                status=400,
            )
        if start < previous_end:
            raise BranchDiffError(
                "branch_diff_scope_invalid",
                "scope ranges must be sorted and non-overlapping",
                status=400,
            )
        objects = _bounded_text_list(
            item["storyObjectIds"],
            f"scope[{index}].storyObjectIds",
            maximum_items=100,
            allow_empty=False,
        )
        object_set = set(objects)
        if not object_set <= affected:
            raise BranchDiffError(
                "branch_diff_scope_invalid",
                "scope storyObjectIds must be declared by affectedStoryObjectIds",
                status=400,
            )
        total += end - start
        if total > _MAX_SCOPE_CHARS:
            raise BranchDiffError(
                "branch_diff_scope_invalid",
                "combined rewrite scope exceeds the bounded-change limit",
                status=400,
            )
        scope_ids.add(scope_id)
        covered_objects.update(object_set)
        previous_end = end
        result.append(
            {
                "scopeId": scope_id,
                "baseStartOffset": start,
                "baseEndOffset": end,
                "storyObjectIds": objects,
            }
        )
    if covered_objects != affected:
        raise BranchDiffError(
            "branch_diff_scope_invalid",
            "every affected story object must be bound to at least one scope range",
            status=400,
        )
    return result


def compute_changed_spans(
    base_content: str,
    target_content: str,
    scope: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    matcher = difflib.SequenceMatcher(None, base_content, target_content, autojunk=False)
    spans: list[dict[str, Any]] = []
    changed_chars = 0
    for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        operation = {"replace": "replace", "delete": "delete", "insert": "insert"}[tag]
        matching_scope_ids = [
            str(item["scopeId"])
            for item in scope
            if (
                int(item["baseStartOffset"]) <= left_start <= int(item["baseEndOffset"])
                if left_start == left_end
                else int(item["baseStartOffset"]) <= left_start
                and left_end <= int(item["baseEndOffset"])
            )
        ]
        if not matching_scope_ids:
            raise BranchDiffError(
                "branch_diff_out_of_scope",
                f"changed baseline span {left_start}:{left_end} is outside the declared scope",
            )
        before = base_content[left_start:left_end]
        after = target_content[right_start:right_end]
        changed_chars += len(before) + len(after)
        if changed_chars > _MAX_CHANGED_CHARS:
            raise BranchDiffError(
                "branch_diff_change_too_large",
                "combined changed material exceeds the bounded-change limit",
                status=413,
            )
        ordinal = len(spans) + 1
        span_identity = {
            "ordinal": ordinal,
            "operation": operation,
            "baseStartOffset": left_start,
            "baseEndOffset": left_end,
            "targetStartOffset": right_start,
            "targetEndOffset": right_end,
            "beforeDigest": digest_text(before),
            "afterDigest": digest_text(after),
            "scopeIds": matching_scope_ids,
        }
        spans.append(
            {
                "spanId": f"span-{_digest_document(span_identity)[:24]}",
                **span_identity,
            }
        )
        if len(spans) > _MAX_CHANGED_SPANS:
            raise BranchDiffError(
                "branch_diff_change_too_large",
                f"diff exceeds the {_MAX_CHANGED_SPANS}-span limit",
                status=413,
            )
    if not spans:
        raise BranchDiffError(
            "branch_diff_no_change",
            "target snapshot is identical to the immutable baseline",
            status=400,
        )
    return spans


def canonical_unified_diff(
    base_content: str,
    target_content: str,
    base_digest: str,
    target_digest: str,
) -> str:
    return "".join(
        difflib.unified_diff(
            base_content.splitlines(keepends=True),
            target_content.splitlines(keepends=True),
            fromfile=f"sha256:{base_digest}",
            tofile=f"sha256:{target_digest}",
            lineterm="\n",
        )
    )


class BranchDiffStore:
    """Append-only branch, bounded diff, rollback, and accepted-head control.

    Novel bodies cross this boundary only through verified ContentArtifactStore
    references. Branch and rollback proposals are inert. The one mutation path
    for the accepted manuscript pointer is an explicit, sealed human decision.
    """

    def __init__(
        self,
        db: Database,
        artifact_store: ContentArtifactStore | None = None,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.artifacts = artifact_store or ContentArtifactStore(db)
        self.hierarchies = HierarchyStore(db)
        self._story = StoryStudio(db)
        self.tool_authority = authority_store or ToolAuthorityStore(db)
        self._init_schema()

    def _authorize_tool(
        self,
        *,
        project_id: str,
        resource_type: str,
        resource_id: str,
        subject_id: str | None,
        operation: str,
        action: str,
        expected_head_digest: str,
        request_binding: Mapping[str, Any],
        idempotency_material: str,
        actor_id: str,
        human_required: bool = False,
    ) -> dict[str, Any]:
        target = authority_target(
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            subject_id=subject_id,
            operation=operation,
            expected_state_digest=expected_head_digest,
            request_binding=request_binding,
        )
        authority_key = "branch-authority-" + hashlib.sha256(
            f"{project_id}\0{idempotency_material}".encode("utf-8")
        ).hexdigest()[:32]
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action=action,
                scope=("accepted-head" if resource_type == "accepted-head" else "revision-branch"),
                target=target,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            human_actor = (
                actor_id == "human"
                or actor_id.startswith("human:")
                or actor_id.startswith("requester:")
            )
            raise BranchDiffError(
                (
                    "branch_diff_human_authority_required"
                    if human_required and not human_actor
                    else "branch_diff_tool_authority_denied"
                ),
                (
                    "accepted-head decisions require an explicit human actorId"
                    if human_required and not human_actor
                    else "Tool Authority denied this exact branch or accepted-head request."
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
            CREATE TABLE IF NOT EXISTS revision_branches (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_key TEXT NOT NULL,
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              baseline_reference_id TEXT NOT NULL,
              baseline_artifact_digest TEXT NOT NULL CHECK(length(baseline_artifact_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, branch_key)
            );
            CREATE INDEX IF NOT EXISTS idx_revision_branches_project
              ON revision_branches(project_id, branch_key);

            CREATE TABLE IF NOT EXISTS revision_branch_diffs (
              id TEXT PRIMARY KEY,
              branch_id TEXT NOT NULL REFERENCES revision_branches(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              parent_diff_id TEXT REFERENCES revision_branch_diffs(id),
              parent_diff_digest TEXT,
              accepted_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              accepted_head_digest TEXT NOT NULL CHECK(length(accepted_head_digest) = 64),
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              candidate_version_id TEXT NOT NULL UNIQUE REFERENCES manuscript_versions(id),
              target_reference_id TEXT NOT NULL,
              target_artifact_digest TEXT NOT NULL CHECK(length(target_artifact_digest) = 64),
              diff_reference_id TEXT NOT NULL,
              diff_artifact_digest TEXT NOT NULL CHECK(length(diff_artifact_digest) = 64),
              changed_spans_json TEXT NOT NULL,
              changed_spans_digest TEXT NOT NULL CHECK(length(changed_spans_digest) = 64),
              scope_json TEXT NOT NULL,
              scope_digest TEXT NOT NULL CHECK(length(scope_digest) = 64),
              affected_story_object_ids_json TEXT NOT NULL,
              semantic_summary_json TEXT NOT NULL,
              semantic_summary_digest TEXT NOT NULL CHECK(length(semantic_summary_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(parent_diff_id),
              UNIQUE(branch_id, record_digest)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_branch_diff_root
              ON revision_branch_diffs(branch_id) WHERE parent_diff_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_revision_branch_diff_tail
              ON revision_branch_diffs(branch_id, created_at, id);

            CREATE TABLE IF NOT EXISTS revision_rollback_proposals (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              target_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              target_version_digest TEXT NOT NULL CHECK(length(target_version_digest) = 64),
              target_reference_id TEXT NOT NULL,
              target_artifact_digest TEXT NOT NULL CHECK(length(target_artifact_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_revision_rollback_project
              ON revision_rollback_proposals(project_id, created_at, id);

            CREATE TABLE IF NOT EXISTS revision_head_decisions (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              previous_decision_id TEXT REFERENCES revision_head_decisions(id),
              previous_decision_digest TEXT,
              proposal_type TEXT NOT NULL CHECK(proposal_type IN ('branch-diff','rollback')),
              proposal_id TEXT NOT NULL,
              decision TEXT NOT NULL CHECK(decision IN ('accept','reject')),
              expected_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              expected_head_digest TEXT NOT NULL CHECK(length(expected_head_digest) = 64),
              resulting_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              resulting_head_digest TEXT NOT NULL CHECK(length(resulting_head_digest) = 64),
              created_version_id TEXT REFERENCES manuscript_versions(id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, sequence),
              UNIQUE(proposal_type, proposal_id),
              UNIQUE(previous_decision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_head_decision_root
              ON revision_head_decisions(project_id) WHERE previous_decision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_revision_head_decision_tail
              ON revision_head_decisions(project_id, sequence DESC);

            CREATE TABLE IF NOT EXISTS revision_branch_lineage_events (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_id TEXT REFERENCES revision_branches(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              previous_event_id TEXT REFERENCES revision_branch_lineage_events(id),
              previous_event_digest TEXT,
              event_type TEXT NOT NULL CHECK(event_type IN (
                'branch-created','diff-proposed','rollback-proposed','head-decision'
              )),
              aggregate_id TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, sequence),
              UNIQUE(previous_event_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_branch_event_root
              ON revision_branch_lineage_events(project_id) WHERE previous_event_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_revision_branch_event_tail
              ON revision_branch_lineage_events(project_id, sequence DESC);

            CREATE TRIGGER IF NOT EXISTS revision_branches_no_update
            BEFORE UPDATE ON revision_branches
            BEGIN SELECT RAISE(ABORT, 'revision branches are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_branches_no_delete
            BEFORE DELETE ON revision_branches
            BEGIN SELECT RAISE(ABORT, 'revision branches are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_branch_diffs_no_update
            BEFORE UPDATE ON revision_branch_diffs
            BEGIN SELECT RAISE(ABORT, 'revision branch diffs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_branch_diffs_no_delete
            BEFORE DELETE ON revision_branch_diffs
            BEGIN SELECT RAISE(ABORT, 'revision branch diffs are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_rollbacks_no_update
            BEFORE UPDATE ON revision_rollback_proposals
            BEGIN SELECT RAISE(ABORT, 'rollback proposals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_rollbacks_no_delete
            BEFORE DELETE ON revision_rollback_proposals
            BEGIN SELECT RAISE(ABORT, 'rollback proposals are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_head_decisions_no_update
            BEFORE UPDATE ON revision_head_decisions
            BEGIN SELECT RAISE(ABORT, 'accepted-head decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_head_decisions_no_delete
            BEFORE DELETE ON revision_head_decisions
            BEGIN SELECT RAISE(ABORT, 'accepted-head decisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_branch_events_no_update
            BEFORE UPDATE ON revision_branch_lineage_events
            BEGIN SELECT RAISE(ABORT, 'revision branch lineage events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_branch_events_no_delete
            BEFORE DELETE ON revision_branch_lineage_events
            BEGIN SELECT RAISE(ABORT, 'revision branch lineage events are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_control_manuscript_versions_no_update
            BEFORE UPDATE ON manuscript_versions
            BEGIN SELECT RAISE(ABORT, 'manuscript versions are immutable under revision control'); END;
            CREATE TRIGGER IF NOT EXISTS revision_control_manuscript_versions_no_delete
            BEFORE DELETE ON manuscript_versions
            BEGIN SELECT RAISE(ABORT, 'manuscript versions are durable under revision control'); END;
            CREATE TRIGGER IF NOT EXISTS revision_control_chunks_no_update
            BEFORE UPDATE ON chunks
            BEGIN SELECT RAISE(ABORT, 'manuscript chunks are immutable under revision control'); END;
            CREATE TRIGGER IF NOT EXISTS revision_control_chunks_no_delete
            BEFORE DELETE ON chunks
            BEGIN SELECT RAISE(ABORT, 'manuscript chunks are durable under revision control'); END;
            """
        )
        self.db.connection.commit()

    def _rewrite_lineage_for_acceptance(
        self,
        project_id: str,
        proposal: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Classify exact WIS142 custody without trusting its eligibility flag.

        The first imported revision points at the original Writer diff and must
        remain governed by that Writer record.  Edits materialize a new diff;
        rollback-to-edit reuses that same diff.  Those diffs are not Writer
        variants and remain ineligible until a future adapter creates a new,
        separately reviewed Writer candidate.
        """

        rewrite_tables = self.db.all(
            """SELECT name FROM sqlite_master
               WHERE type='table' AND name IN
                 ('rewrite_variants','rewrite_variant_revisions')"""
        )
        if {row["name"] for row in rewrite_tables} != {
            "rewrite_variants",
            "rewrite_variant_revisions",
        }:
            return {"present": False, "editOrigin": False, "revisionIds": []}
        rows = self.db.all(
            """SELECT r.*,v.record_json AS root_record_json,
                      v.record_digest AS root_record_digest,
                      v.source_writer_variant_id AS root_source_writer_variant_id,
                      v.source_generation_id AS root_source_generation_id
               FROM rewrite_variant_revisions r
               JOIN rewrite_variants v
                 ON v.rewrite_variant_id=r.rewrite_variant_id
                AND v.project_id=r.project_id
               WHERE r.project_id=? AND r.diff_id=?
               ORDER BY r.sequence""",
            (project_id, proposal["diffId"]),
        )
        if not rows:
            return {"present": False, "editOrigin": False, "revisionIds": []}

        edit_origin = False
        revision_ids: list[str] = []
        source_writer_variant_ids: set[str] = set()
        for row in rows:
            revision = json_load(row.get("record_json"), None)
            root = json_load(row.get("root_record_json"), None)
            command = json_load(row.get("command_json"), None)
            candidate = (
                revision.get("candidate") if isinstance(revision, Mapping) else None
            )
            lineage = (
                revision.get("lineage") if isinstance(revision, Mapping) else None
            )
            eligibility = (
                revision.get("sentinelEligibility")
                if isinstance(revision, Mapping)
                else None
            )
            editor = (
                revision.get("editor") if isinstance(revision, Mapping) else None
            )
            root_source = (
                root.get("sourceBinding") if isinstance(root, Mapping) else None
            )
            parent_row = (
                self.db.one(
                    """SELECT record_digest FROM rewrite_variant_revisions
                       WHERE revision_id=? AND rewrite_variant_id=? AND project_id=?""",
                    (
                        row["parent_revision_id"],
                        row["rewrite_variant_id"],
                        project_id,
                    ),
                )
                if row["parent_revision_id"] is not None
                else None
            )
            rollback_row = (
                self.db.one(
                    """SELECT record_digest FROM rewrite_variant_revisions
                       WHERE revision_id=? AND rewrite_variant_id=? AND project_id=?""",
                    (
                        row["rollback_target_revision_id"],
                        row["rewrite_variant_id"],
                        project_id,
                    ),
                )
                if row["rollback_target_revision_id"] is not None
                else None
            )
            rollback_target = (
                revision.get("rollbackTarget")
                if isinstance(revision, Mapping)
                else None
            )
            action_valid = (
                (
                    row["action"] == "import-provider-variant"
                    and row["revision_number"] == 1
                    and row["parent_revision_id"] is None
                    and row["rollback_target_revision_id"] is None
                    and rollback_target is None
                    and editor.get("participantType") == "provider-model"
                )
                or (
                    row["action"] == "edit"
                    and row["revision_number"] > 1
                    and parent_row is not None
                    and row["rollback_target_revision_id"] is None
                    and rollback_target is None
                    and editor.get("participantType") == "requester-editor"
                )
                or (
                    row["action"] == "rollback"
                    and row["revision_number"] > 1
                    and parent_row is not None
                    and rollback_row is not None
                    and isinstance(rollback_target, Mapping)
                    and rollback_target.get("revisionId")
                    == row["rollback_target_revision_id"]
                    and rollback_target.get("recordDigest")
                    == rollback_row["record_digest"]
                    and editor.get("participantType") == "requester-editor"
                )
            ) if isinstance(editor, Mapping) else False
            valid = (
                isinstance(revision, Mapping)
                and isinstance(root, Mapping)
                and isinstance(command, Mapping)
                and isinstance(candidate, Mapping)
                and isinstance(lineage, Mapping)
                and isinstance(eligibility, Mapping)
                and isinstance(editor, Mapping)
                and isinstance(root_source, Mapping)
                and action_valid
                and _digest_document(command) == row["command_digest"]
                and revision.get("recordDigest") == row["record_digest"]
                and _record_digest(revision) == row["record_digest"]
                and revision.get("revisionId") == row["revision_id"]
                and revision.get("rewriteVariantId") == row["rewrite_variant_id"]
                and revision.get("revisionNumber") == row["revision_number"]
                and revision.get("parentRevisionId") == row["parent_revision_id"]
                and revision.get("parentRecordDigest")
                == (parent_row["record_digest"] if parent_row is not None else None)
                and revision.get("action") == row["action"]
                and editor.get("recordedBy") == row["actor_id"]
                and revision.get("createdAt") == row["created_at"]
                and candidate.get("branchId") == row["branch_id"]
                and candidate.get("diffId") == row["diff_id"]
                and candidate.get("targetDigest") == row["candidate_digest"]
                and candidate.get("branchId") == proposal["branchId"]
                and candidate.get("diffId") == proposal["diffId"]
                and candidate.get("diffRecordDigest") == proposal["recordDigest"]
                and candidate.get("candidateManuscriptVersionId")
                == proposal["target"]["manuscriptVersionId"]
                and candidate.get("targetSnapshotReferenceId")
                == proposal["target"]["snapshotReferenceId"]
                and candidate.get("targetDigest")
                == proposal["target"]["snapshotDigest"]
                and candidate.get("diffArtifactReferenceId")
                == proposal["diffArtifact"]["referenceId"]
                and root.get("recordDigest") == row["root_record_digest"]
                and _record_digest(root) == row["root_record_digest"]
                and root.get("rewriteVariantId") == row["rewrite_variant_id"]
                and root.get("projectId") == project_id
                and root_source.get("writerVariantId")
                == row["root_source_writer_variant_id"]
                and root_source.get("writerGenerationId")
                == row["root_source_generation_id"]
                and lineage.get("rootRecordDigest") == row["root_record_digest"]
                and lineage.get("sourceWriterVariantId")
                == root_source.get("writerVariantId")
                and lineage.get("sourceWriterVariantRecordDigest")
                == root_source.get("writerVariantRecordDigest")
                and lineage.get("sourceGenerationId")
                == root_source.get("writerGenerationId")
                and lineage.get("sourceGenerationRecordDigest")
                == root_source.get("writerGenerationRecordDigest")
                and eligibility.get("rewriteRevisionEligible") is False
                and eligibility.get("sourceWriterVariantLineageAvailable") is True
                and eligibility.get("sourceWriterVariantId")
                == root_source.get("writerVariantId")
                and eligibility.get("sourceWriterVariantRecordDigest")
                == root_source.get("writerVariantRecordDigest")
            )
            if not valid:
                raise BranchDiffError(
                    "branch_diff_generated_lineage_invalid",
                    "rewrite revision provenance failed sealed-record replay",
                    details={"revisionId": row.get("revision_id")},
                )
            revision_ids.append(str(row["revision_id"]))
            source_writer_variant_ids.add(str(root_source["writerVariantId"]))
            edit_origin = edit_origin or row["action"] == "edit"
        return {
            "present": True,
            "editOrigin": edit_origin,
            "revisionIds": revision_ids,
            "sourceWriterVariantIds": sorted(source_writer_variant_ids),
        }

    def _partial_projection_lineage_for_acceptance(
        self,
        project_id: str,
        proposal: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Recognize an exact WIS074 projection even before its adapter exists.

        WIS074 intentionally records no derived BranchDiff identity yet.  The
        sealed projected target and canonical unified-diff digests are therefore
        the strongest available identity.  A matching candidate is generated
        lineage and cannot fall through the ordinary manual-diff path.
        """

        partial_tables = self.db.all(
            """SELECT name FROM sqlite_master
               WHERE type='table' AND name IN
                 ('partial_merge_transactions','partial_merge_revisions')"""
        )
        if {row["name"] for row in partial_tables} != {
            "partial_merge_transactions",
            "partial_merge_revisions",
        }:
            return {"present": False, "revisionIds": []}
        rows = self.db.all(
            """SELECT r.*,t.project_id,t.branch_id AS source_branch_id,
                      t.branch_record_digest,t.diff_id AS source_diff_id,
                      t.diff_record_digest,t.preview_proposal_id,
                      t.preview_revision_id,t.preview_record_digest,
                      t.preview_impact_digest,t.accepted_head_version_id,
                      t.accepted_head_digest
               FROM partial_merge_revisions r
               JOIN partial_merge_transactions t ON t.id=r.partial_merge_id
               WHERE t.project_id=? ORDER BY r.sequence""",
            (project_id,),
        )
        matching: list[str] = []
        for row in rows:
            record = json_load(row.get("record_json"), None)
            projection = (
                record.get("transactionProjection")
                if isinstance(record, Mapping)
                else None
            )
            if (
                not isinstance(projection, Mapping)
                or projection.get("projectedTargetDigest")
                != proposal["target"]["snapshotDigest"]
            ):
                continue
            source = record.get("sourceBindings")
            request = record.get("request")
            source_branch = source.get("branch") if isinstance(source, Mapping) else None
            source_diff = source.get("diff") if isinstance(source, Mapping) else None
            source_preview = source.get("preview") if isinstance(source, Mapping) else None
            projection_digest = _digest_document(
                {
                    key: value
                    for key, value in projection.items()
                    if key != "projectionDigest"
                }
            )
            valid = (
                isinstance(source, Mapping)
                and isinstance(request, Mapping)
                and isinstance(source_branch, Mapping)
                and isinstance(source_diff, Mapping)
                and isinstance(source_preview, Mapping)
                and record.get("recordDigest") == row["record_digest"]
                and _record_digest(record) == row["record_digest"]
                and record.get("projectId") == project_id
                and record.get("partialMergeId") == row["partial_merge_id"]
                and record.get("revisionId") == row["revision_id"]
                and record.get("revisionNumber") == row["revision_number"]
                and record.get("parentRevisionId") == row["parent_revision_id"]
                and record.get("parentRecordDigest") == row["parent_record_digest"]
                and record.get("actorId") == row["actor_id"]
                and record.get("createdAt") == row["created_at"]
                and request.get("requestId") == row["request_id"]
                and request.get("idempotencyKey") == row["idempotency_key"]
                and request.get("requestDigest") == row["request_digest"]
                and projection.get("projectionDigest") == projection_digest
                and projection.get("projectedUnifiedDiffDigest")
                == proposal["diffArtifact"]["digest"]
                and projection.get("baselineSnapshot")
                == {
                    "referenceId": proposal["baseline"]["snapshotReferenceId"],
                    "digest": proposal["baseline"]["snapshotDigest"],
                }
                and source.get("acceptedHead")
                == {
                    "manuscriptVersionId": row["accepted_head_version_id"],
                    "manuscriptDigest": row["accepted_head_digest"],
                }
                and source.get("acceptedHead") == proposal["acceptedHeadBinding"]
                and source_branch.get("branchId") == row["source_branch_id"]
                and source_branch.get("branchRecordDigest")
                == row["branch_record_digest"]
                and source_diff.get("diffId") == row["source_diff_id"]
                and source_diff.get("diffRecordDigest") == row["diff_record_digest"]
                and source_preview.get("proposalId") == row["preview_proposal_id"]
                and source_preview.get("revisionId") == row["preview_revision_id"]
                and source_preview.get("recordDigest") == row["preview_record_digest"]
                and source_preview.get("impactDigest") == row["preview_impact_digest"]
            )
            if not valid:
                raise BranchDiffError(
                    "branch_diff_generated_lineage_invalid",
                    "partial-merge projection provenance failed sealed-record replay",
                    details={"revisionId": row.get("revision_id")},
                )
            matching.append(str(row["revision_id"]))
        return {"present": bool(matching), "revisionIds": matching}

    def _trusted_partial_materialization_lineage_for_acceptance(
        self,
        project_id: str,
        proposal: Mapping[str, Any],
        *,
        expected_head_version_id: str,
        expected_head_digest: str,
        decision_id: str | None = None,
        decision_actor_id: str | None = None,
        decision_rationale: str | None = None,
    ) -> dict[str, Any]:
        """Replay the positive WIS143 adapter before allowing a derived subset.

        A target/diff digest collision with a WIS074 projection is intentionally
        insufficient.  The derived BranchDiff must have one immutable adapter
        row that binds the current human partial selection, current Rewrite
        revision, original Writer variant, latest passing source Sentinel, exact
        branch/diff Tool Authority audits, and accepted-head CAS state.
        """

        table = self.db.one(
            """SELECT 1 AS present FROM sqlite_master
               WHERE type='table' AND name='partial_merge_acceptance_materializations'"""
        )
        if table is None:
            return {"present": False}
        rows = self.db.all(
            """SELECT * FROM partial_merge_acceptance_materializations
               WHERE project_id=? AND diff_id=?""",
            (project_id, proposal["diffId"]),
        )
        if not rows:
            return {"present": False}
        if len(rows) != 1:
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived candidate has ambiguous adapter lineage",
            )
        row = rows[0]
        record = json_load(row.get("record_json"), None)
        partial_row = self.db.one(
            """SELECT r.*,t.project_id,t.diff_id AS source_diff_id
               FROM partial_merge_revisions r
               JOIN partial_merge_transactions t ON t.id=r.partial_merge_id
               WHERE r.revision_id=? AND t.project_id=?""",
            (row["partial_merge_revision_id"], project_id),
        )
        rewrite_row = self.db.one(
            """SELECT * FROM rewrite_variant_revisions
               WHERE revision_id=? AND rewrite_variant_id=? AND project_id=?""",
            (
                row["rewrite_revision_id"],
                row["rewrite_variant_id"],
                project_id,
            ),
        )
        partial_tail = self.db.one(
            """SELECT revision_id,record_digest FROM partial_merge_revisions
               WHERE partial_merge_id=? ORDER BY revision_number DESC LIMIT 1""",
            (row["partial_merge_id"],),
        )
        rewrite_tail = self.db.one(
            """SELECT revision_id,record_digest FROM rewrite_variant_revisions
               WHERE rewrite_variant_id=? AND project_id=?
               ORDER BY revision_number DESC LIMIT 1""",
            (row["rewrite_variant_id"], project_id),
        )
        writer_row = self.db.one(
            """SELECT * FROM writer_generation_variants
               WHERE variant_id=? AND project_id=?""",
            (row["writer_variant_id"], project_id),
        )
        sentinel_row = self.db.one(
            """SELECT r.*,s.writer_variant_id
               FROM continuity_sentinel_revisions r
               JOIN continuity_sentinel_runs s ON s.sentinel_id=r.sentinel_id
               WHERE r.revision_id=? AND s.sentinel_id=? AND r.project_id=?""",
            (row["sentinel_revision_id"], row["sentinel_id"], project_id),
        )
        if any(
            item is None
            for item in (
                partial_row,
                rewrite_row,
                partial_tail,
                rewrite_tail,
                writer_row,
                sentinel_row,
            )
        ):
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived adapter source lineage is incomplete",
            )
        partial_record = json_load(partial_row.get("record_json"), None)
        rewrite_record = json_load(rewrite_row.get("record_json"), None)
        writer_record = json_load(writer_row.get("record_json"), None)
        sentinel_record = json_load(sentinel_row.get("record_json"), None)
        source = (
            partial_record.get("sourceBindings")
            if isinstance(partial_record, Mapping)
            else None
        )
        projection = (
            partial_record.get("transactionProjection")
            if isinstance(partial_record, Mapping)
            else None
        )
        source_diff_binding = source.get("diff") if isinstance(source, Mapping) else None
        rewrite_candidate = (
            rewrite_record.get("candidate")
            if isinstance(rewrite_record, Mapping)
            else None
        )
        derived = (
            record.get("derivedCandidate") if isinstance(record, Mapping) else None
        )
        decision_binding = record.get("decision") if isinstance(record, Mapping) else None
        expected_head = {
            "manuscriptVersionId": expected_head_version_id,
            "manuscriptDigest": expected_head_digest,
        }
        valid = (
            isinstance(record, Mapping)
            and isinstance(partial_record, Mapping)
            and isinstance(rewrite_record, Mapping)
            and isinstance(writer_record, Mapping)
            and isinstance(sentinel_record, Mapping)
            and isinstance(source, Mapping)
            and isinstance(projection, Mapping)
            and isinstance(source_diff_binding, Mapping)
            and isinstance(rewrite_candidate, Mapping)
            and isinstance(derived, Mapping)
            and isinstance(decision_binding, Mapping)
            and record.get("schemaVersion") == "hapa.partial-merge-materialization.v1"
            and record.get("storeVersion") == "hapa-partial-merge-acceptance/1.0.0"
            and record.get("acceptanceId") == row["acceptance_id"]
            and record.get("projectId") == project_id
            and record.get("recordDigest") == row["record_digest"]
            and _record_digest(record) == row["record_digest"]
            and record.get("expectedHead") == expected_head
            and row["expected_head_version_id"] == expected_head_version_id
            and row["expected_head_digest"] == expected_head_digest
            and decision_id is not None
            and decision_actor_id is not None
            and decision_rationale is not None
            and row["decision_id"] == decision_id
            and decision_binding
            == {
                "decisionId": decision_id,
                "proposalType": "branch-diff",
                "proposalId": proposal["diffId"],
                "decision": "accept",
                "expectedHead": expected_head,
                "actorId": decision_actor_id,
                "rationale": decision_rationale,
                "requestDigest": row["request_digest"],
                "state": "explicit-decision-requested-not-yet-recorded",
            }
            and derived.get("branchId") == proposal["branchId"] == row["branch_id"]
            and derived.get("branchRecordDigest") == row["branch_record_digest"]
            and derived.get("diffId") == proposal["diffId"] == row["diff_id"]
            and derived.get("diffRecordDigest")
            == proposal["recordDigest"]
            == row["diff_record_digest"]
            and derived.get("candidateManuscriptVersionId")
            == proposal["target"]["manuscriptVersionId"]
            and derived.get("targetSnapshotReferenceId")
            == proposal["target"]["snapshotReferenceId"]
            and derived.get("targetDigest")
            == proposal["target"]["snapshotDigest"]
            == projection.get("projectedTargetDigest")
            and derived.get("diffArtifactReferenceId")
            == proposal["diffArtifact"]["referenceId"]
            and derived.get("diffArtifactDigest")
            == proposal["diffArtifact"]["digest"]
            == projection.get("projectedUnifiedDiffDigest")
            and partial_record.get("recordDigest")
            == row["partial_merge_record_digest"]
            == partial_row["record_digest"]
            and _record_digest(partial_record) == partial_row["record_digest"]
            and record.get("partialMerge", {}).get("partialMergeId")
            == row["partial_merge_id"]
            and record.get("partialMerge", {}).get("revisionId")
            == row["partial_merge_revision_id"]
            and record.get("partialMerge", {}).get("recordDigest")
            == row["partial_merge_record_digest"]
            and partial_tail["revision_id"] == row["partial_merge_revision_id"]
            and partial_tail["record_digest"] == row["partial_merge_record_digest"]
            and record.get("partialMerge", {}).get("projectionDigest")
            == projection.get("projectionDigest")
            and source.get("acceptedHead") == expected_head
            and source_diff_binding.get("diffId") == partial_row["source_diff_id"]
            and rewrite_record.get("recordDigest")
            == row["rewrite_revision_record_digest"]
            == rewrite_row["record_digest"]
            and _record_digest(rewrite_record) == rewrite_row["record_digest"]
            and rewrite_record.get("rewriteVariantId") == row["rewrite_variant_id"]
            and rewrite_record.get("revisionId") == row["rewrite_revision_id"]
            and rewrite_tail["revision_id"] == row["rewrite_revision_id"]
            and rewrite_tail["record_digest"] == row["rewrite_revision_record_digest"]
            and rewrite_record.get("action") in {"import-provider-variant", "rollback"}
            and rewrite_candidate.get("diffId") == source_diff_binding.get("diffId")
            and rewrite_candidate.get("diffRecordDigest")
            == source_diff_binding.get("diffRecordDigest")
            and writer_record.get("recordDigest")
            == row["writer_variant_record_digest"]
            == writer_row["record_digest"]
            and _record_digest(writer_record) == writer_row["record_digest"]
            and writer_record.get("variantId") == row["writer_variant_id"]
            and writer_record.get("branch", {}).get("diffId")
            == source_diff_binding.get("diffId")
            and sentinel_record.get("recordDigest")
            == row["sentinel_record_digest"]
            == sentinel_row["record_digest"]
            and _record_digest(sentinel_record) == sentinel_row["record_digest"]
            and sentinel_record.get("revisionId") == row["sentinel_revision_id"]
            and sentinel_record.get("sentinelId") == row["sentinel_id"]
            and sentinel_row["writer_variant_id"] == row["writer_variant_id"]
            and bool(sentinel_row["merge_eligible"])
        )
        if not valid:
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived adapter failed sealed-record replay",
                details={"acceptanceId": row.get("acceptance_id")},
            )
        source_proposal_row = self.db.one(
            "SELECT * FROM revision_branch_diffs WHERE id=? AND project_id=?",
            (source_diff_binding["diffId"], project_id),
        )
        if source_proposal_row is None:
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived adapter source BranchDiff is missing",
            )
        source_proposal = self._diff_document(source_proposal_row)
        if source_proposal["recordDigest"] != source_diff_binding["diffRecordDigest"]:
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived adapter source BranchDiff digest drifted",
            )
        self.replay_diff(project_id, source_proposal["diffId"])
        provenance = self._require_current_writer_variant_sentinel(
            project_id,
            source_proposal,
            expected_head_version_id=expected_head_version_id,
            expected_head_digest=expected_head_digest,
        )
        if (
            not isinstance(provenance, Mapping)
            or provenance.get("writerVariantId") != row["writer_variant_id"]
            or provenance.get("writerVariantRecordDigest")
            != row["writer_variant_record_digest"]
            or provenance.get("sentinelId") != row["sentinel_id"]
            or provenance.get("sentinelRevisionId") != row["sentinel_revision_id"]
            or provenance.get("sentinelRecordDigest") != row["sentinel_record_digest"]
        ):
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "partial-derived adapter Writer or Sentinel provenance is stale",
            )
        for label, binding, expected in (
            (
                "branch",
                record.get("toolAuthority", {}).get("branch"),
                {
                    "scope": "revision-branch",
                    "action": "branch",
                    "resourceType": "revision-branch",
                    "resourceId": proposal["branchId"],
                    "subjectId": None,
                    "operation": "create",
                },
            ),
            (
                "diff",
                record.get("toolAuthority", {}).get("diff"),
                {
                    "scope": "revision-branch",
                    "action": "propose",
                    "resourceType": "branch-diff",
                    "resourceId": proposal["diffId"],
                    "subjectId": proposal["branchId"],
                    "operation": "create",
                },
            ),
        ):
            try:
                replay = (
                    self.tool_authority.replay(binding.get("recordId"), project_id=project_id)
                    if isinstance(binding, Mapping)
                    else {"valid": False}
                )
            except ToolAuthorityError:
                replay = {"valid": False}
            authority = replay.get("record", {})
            target = authority.get("exactTarget", {}) if isinstance(authority, Mapping) else {}
            if (
                replay.get("valid") is not True
                or authority.get("recordDigest") != binding.get("recordDigest")
                or authority.get("decision") != "allow"
                or authority.get("scope") != expected["scope"]
                or authority.get("action") != expected["action"]
                or authority.get("policyVersion") != binding.get("policyVersion")
                or authority.get("targetDigest") != binding.get("targetDigest")
                or target.get("resourceType") != expected["resourceType"]
                or target.get("resourceId") != expected["resourceId"]
                or target.get("subjectId") != expected["subjectId"]
                or target.get("operation") != expected["operation"]
                or target.get("expectedStateDigest") != expected_head_digest
            ):
                raise BranchDiffError(
                    "branch_diff_generated_lineage_invalid",
                    f"partial-derived {label} Tool Authority linkage failed replay",
                )
        return {
            "present": True,
            "acceptanceId": row["acceptance_id"],
            **dict(provenance),
        }

    def _require_current_writer_variant_sentinel(
        self,
        project_id: str,
        proposal: Mapping[str, Any],
        *,
        expected_head_version_id: str,
        expected_head_digest: str,
        decision_id: str | None = None,
        decision_actor_id: str | None = None,
        decision_rationale: str | None = None,
    ) -> dict[str, Any] | None:
        """Fail closed before accepting a generated Writer variant.

        Manual BranchDiffs are unchanged. Generated variants must have a latest,
        integrity-valid Continuity Sentinel revision that passes against this
        exact variant, diff, accepted base, and current constitution.
        """

        trusted_partial = self._trusted_partial_materialization_lineage_for_acceptance(
            project_id,
            proposal,
            expected_head_version_id=expected_head_version_id,
            expected_head_digest=expected_head_digest,
            decision_id=decision_id,
            decision_actor_id=decision_actor_id,
            decision_rationale=decision_rationale,
        )
        if trusted_partial["present"]:
            return trusted_partial
        rewrite_lineage = self._rewrite_lineage_for_acceptance(project_id, proposal)
        partial_lineage = self._partial_projection_lineage_for_acceptance(
            project_id, proposal
        )
        if rewrite_lineage["editOrigin"]:
            raise BranchDiffError(
                "branch_diff_rewrite_revision_ineligible",
                "rewrite edits and rollback-to-edit candidates require a new reviewed Writer lineage before accepted-head review",
                details={"revisionIds": rewrite_lineage["revisionIds"]},
            )

        writer_table = self.db.one(
            "SELECT 1 AS present FROM sqlite_master WHERE type='table' AND name='writer_generation_variants'"
        )
        if writer_table is None:
            if rewrite_lineage["present"] or partial_lineage["present"]:
                raise BranchDiffError(
                    "branch_diff_reviewed_writer_lineage_required",
                    "generated rewrite candidates require an explicit reviewed Writer lineage before accepted-head review",
                )
            return None
        variant_rows = self.db.all(
            "SELECT * FROM writer_generation_variants WHERE project_id=? AND diff_id=?",
            (project_id, proposal["diffId"]),
        )
        if not variant_rows:
            if rewrite_lineage["present"] or partial_lineage["present"]:
                raise BranchDiffError(
                    "branch_diff_reviewed_writer_lineage_required",
                    "generated rewrite candidates require an explicit reviewed Writer lineage before accepted-head review",
                    details={
                        "rewriteRevisionIds": rewrite_lineage["revisionIds"],
                        "partialMergeRevisionIds": partial_lineage["revisionIds"],
                    },
                )
            return None
        if len(variant_rows) != 1:
            raise BranchDiffError(
                "branch_diff_generated_lineage_invalid",
                "branch diff is ambiguously bound to more than one Writer variant",
            )
        variant_row = variant_rows[0]
        variant = json_load(variant_row["record_json"], {})
        if (
            not isinstance(variant, Mapping)
            or _record_digest(variant) != variant_row["record_digest"]
            or variant.get("recordDigest") != variant_row["record_digest"]
            or variant.get("variantId") != variant_row["variant_id"]
            or variant.get("generationId") != variant_row["generation_id"]
            or variant.get("projectId") != project_id
            or variant.get("branch", {}).get("branchId") != proposal["branchId"]
            or variant.get("branch", {}).get("diffId") != proposal["diffId"]
            or variant.get("branch", {}).get("diffRecordDigest")
            != proposal["recordDigest"]
            or variant.get("branch", {}).get("candidateManuscriptVersionId")
            != proposal["target"]["manuscriptVersionId"]
            or variant.get("branch", {}).get("targetSnapshotReferenceId")
            != proposal["target"]["snapshotReferenceId"]
            or variant.get("branch", {}).get("targetDigest")
            != proposal["target"]["snapshotDigest"]
            or variant.get("branch", {}).get("diffArtifactReferenceId")
            != proposal["diffArtifact"]["referenceId"]
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "generated Writer variant failed sealed-record replay",
            )
        sentinel_table = self.db.one(
            "SELECT 1 AS present FROM sqlite_master WHERE type='table' AND name='continuity_sentinel_revisions'"
        )
        if sentinel_table is None:
            raise BranchDiffError(
                "branch_diff_continuity_sentinel_required",
                "generated Writer variants require a passing Continuity Sentinel before human acceptance",
            )
        sentinel_row = self.db.one(
            """SELECT r.* FROM continuity_sentinel_runs s
               JOIN continuity_sentinel_revisions r ON r.sentinel_id=s.sentinel_id
               WHERE s.project_id=? AND s.writer_variant_id=?
               ORDER BY r.revision_number DESC LIMIT 1""",
            (project_id, variant_row["variant_id"]),
        )
        if sentinel_row is None:
            raise BranchDiffError(
                "branch_diff_continuity_sentinel_required",
                "generated Writer variant has no Continuity Sentinel assessment",
            )
        sentinel = json_load(sentinel_row["record_json"], {})
        source = sentinel.get("sourceBinding") if isinstance(sentinel, Mapping) else None
        verdict = sentinel.get("verdict") if isinstance(sentinel, Mapping) else None
        try:
            # Import lazily to keep the proposal store's module boundary acyclic.
            # Full Sentinel replay recomputes source lineage, evidence, domain
            # coverage, propagation, canon coverage, and the independent verdict;
            # a merely well-shaped or re-sealed database row is not sufficient.
            from .continuity_sentinel import ContinuitySentinelError, ContinuitySentinelStore
            from .patch_preview import PatchPreviewError, PatchPreviewStore

            sentinel_replay = ContinuitySentinelStore(
                self.db,
                self.artifacts,
                self,
                PatchPreviewStore(self.db, self),
            ).replay(project_id, sentinel_row["sentinel_id"])
        except (ContinuitySentinelError, PatchPreviewError, ArtifactStoreError, BranchDiffError):
            sentinel_replay = {"valid": False}
        project = self.db.one("SELECT constitution_json FROM projects WHERE id=?", (project_id,)) or {}
        constitution = json_load(project.get("constitution_json"), {})
        valid = (
            isinstance(source, Mapping)
            and isinstance(verdict, Mapping)
            and sentinel_replay.get("valid") is True
            and sentinel_replay.get("latestRevisionId") == sentinel_row["revision_id"]
            and sentinel_replay.get("latestMergeEligible") is True
            and _record_digest(sentinel) == sentinel_row["record_digest"]
            and sentinel.get("recordDigest") == sentinel_row["record_digest"]
            and bool(sentinel_row["merge_eligible"])
            and verdict.get("mergeEligible") is True
            and verdict.get("mergeEligibility") == "eligible-for-separate-human-merge-review"
            and source.get("writerVariant") == {
                "variantId": variant_row["variant_id"],
                "recordDigest": variant_row["record_digest"],
                "generationId": variant["generationId"],
                "generationRecordDigest": source.get("writerVariant", {}).get("generationRecordDigest"),
            }
            and source.get("branchDiff", {}).get("branchId") == proposal["branchId"]
            and source.get("branchDiff", {}).get("diffId") == proposal["diffId"]
            and source.get("branchDiff", {}).get("diffRecordDigest") == proposal["recordDigest"]
            and source.get("branchDiff", {}).get("targetDigest") == proposal["target"]["snapshotDigest"]
            and source.get("acceptedBase") == {
                "manuscriptVersionId": expected_head_version_id,
                "manuscriptDigest": expected_head_digest,
            }
            and isinstance(constitution, Mapping)
            and source.get("constitution", {}).get("recordDigest") == _digest_document(constitution)
        )
        if not valid:
            raise BranchDiffError(
                "branch_diff_continuity_sentinel_invalid",
                "latest Continuity Sentinel is blocked, stale, or failed integrity replay",
            )
        return {
            "writerVariantId": variant_row["variant_id"],
            "writerVariantRecordDigest": variant_row["record_digest"],
            "sentinelId": sentinel_row["sentinel_id"],
            "sentinelRevisionId": sentinel_row["revision_id"],
            "sentinelRecordDigest": sentinel_row["record_digest"],
        }

    @staticmethod
    def _one(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _all(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        return [dict(row) for row in connection.execute(query, params).fetchall()]

    def _current_head(
        self,
        connection: sqlite3.Connection,
        project_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        row = self._one(
            connection,
            """SELECT p.id AS project_id,p.current_manuscript_version_id AS version_id,
                      m.content_digest AS digest,m.content,m.branch_name,m.accepted
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise BranchDiffError(
                "branch_diff_project_unknown",
                "project does not exist",
                status=404,
            )
        if not row["version_id"] or not row["digest"] or row["content"] is None:
            raise BranchDiffError(
                "branch_diff_accepted_head_missing",
                "project has no accepted manuscript head",
            )
        if not bool(row["accepted"]):
            raise BranchDiffError(
                "branch_diff_accepted_head_invalid",
                "project current manuscript is not marked accepted",
            )
        if digest_text(str(row["content"])) != row["digest"]:
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "accepted manuscript head content no longer matches its digest",
            )
        return {
            "projectId": project_id,
            "versionId": str(row["version_id"]),
            "digest": str(row["digest"]),
            "branchName": str(row["branch_name"]),
        }

    @staticmethod
    def _assert_expected_head(
        head: Mapping[str, Any],
        expected_version_id: str,
        expected_digest: str,
    ) -> None:
        expected_version_id = _identifier(expected_version_id, "expectedHeadVersionId")
        expected_digest = _digest(expected_digest, "expectedHeadDigest")
        if (
            head["versionId"] != expected_version_id
            or head["digest"] != expected_digest
        ):
            raise StaleAcceptedHeadError()

    def _version(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        version_id: str,
    ) -> dict[str, Any]:
        version_id = _identifier(version_id, "manuscriptVersionId")
        row = self._one(
            connection,
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if row is None:
            raise BranchDiffError(
                "branch_diff_version_ownership_failed",
                "manuscript version does not belong to the project",
                status=404,
            )
        if digest_text(str(row["content"])) != row["content_digest"]:
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "manuscript version content no longer matches its digest",
            )
        return row

    def _snapshot_reference(
        self,
        project_id: str,
        reference_id: str,
    ) -> tuple[dict[str, Any], str]:
        reference_id = _identifier(reference_id, "snapshotReferenceId")
        try:
            reference = self.artifacts.get_reference(project_id, reference_id)
            if reference is None:
                raise ArtifactStoreOwnershipError()
            if (
                reference["classification"]["artifactKind"] != "manuscript-snapshot"
                or reference["classification"]["encoding"] != "utf-8"
            ):
                raise BranchDiffError(
                    "branch_diff_artifact_invalid",
                    "snapshot reference must be a UTF-8 manuscript-snapshot",
                )
            content = self.artifacts.read_text(project_id, reference_id)
        except ArtifactStoreOwnershipError as error:
            raise BranchDiffError(
                "branch_diff_artifact_ownership_failed",
                "artifact reference does not belong to the project",
                status=404,
            ) from error
        except ArtifactStoreError as error:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                f"artifact reference failed verification: {error}",
            ) from error
        if digest_text(content) != reference["artifact"]["digest"]:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "snapshot content does not replay to its artifact digest",
            )
        return reference, content

    def _diff_reference(
        self,
        project_id: str,
        reference_id: str,
    ) -> tuple[dict[str, Any], str]:
        reference_id = _identifier(reference_id, "diffReferenceId")
        try:
            reference = self.artifacts.get_reference(project_id, reference_id)
            if reference is None:
                raise ArtifactStoreOwnershipError()
            if (
                reference["classification"]["artifactKind"] != "manuscript-diff"
                or reference["classification"]["encoding"] != "utf-8"
            ):
                raise BranchDiffError(
                    "branch_diff_artifact_invalid",
                    "diff reference must be a UTF-8 manuscript-diff",
                )
            content = self.artifacts.read_text(project_id, reference_id)
        except ArtifactStoreOwnershipError as error:
            raise BranchDiffError(
                "branch_diff_artifact_ownership_failed",
                "artifact reference does not belong to the project",
                status=404,
            ) from error
        except ArtifactStoreError as error:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                f"artifact reference failed verification: {error}",
            ) from error
        if digest_text(content) != reference["artifact"]["digest"]:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "diff content does not replay to its artifact digest",
            )
        return reference, content

    @staticmethod
    def _stored_document(
        row: Mapping[str, Any],
        schema_version: str,
        label: str,
    ) -> dict[str, Any]:
        document = json_load(str(row["record_json"]), None)
        if not isinstance(document, dict):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                f"stored {label} record is not JSON",
            )
        if document.get("schemaVersion") != schema_version:
            raise BranchDiffError(
                "branch_diff_store_tampered",
                f"stored {label} schemaVersion is unsupported",
            )
        calculated = _record_digest(document)
        if (
            document.get("recordDigest") != calculated
            or row["record_digest"] != calculated
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                f"stored {label} record digest does not replay",
            )
        return document

    def _branch_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, BRANCH_SCHEMA_VERSION, "branch")
        baseline = document.get("baseline") or {}
        if (
            document.get("branchId") != row["id"]
            or document.get("projectId") != row["project_id"]
            or document.get("branchKey") != row["branch_key"]
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or baseline.get("manuscriptVersionId") != row["base_version_id"]
            or baseline.get("manuscriptDigest") != row["base_version_digest"]
            or baseline.get("snapshotReferenceId") != row["baseline_reference_id"]
            or baseline.get("snapshotDigest") != row["baseline_artifact_digest"]
            or document.get("authority") != PROPOSAL_AUTHORITY
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "stored branch columns drifted from its sealed record",
            )
        return document

    def _diff_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, DIFF_SCHEMA_VERSION, "branch diff")
        accepted_head = document.get("acceptedHeadBinding") or {}
        baseline = document.get("baseline") or {}
        target = document.get("target") or {}
        diff_artifact = document.get("diffArtifact") or {}
        if (
            document.get("diffId") != row["id"]
            or document.get("branchId") != row["branch_id"]
            or document.get("projectId") != row["project_id"]
            or document.get("parentDiffId") != row["parent_diff_id"]
            or document.get("parentDiffDigest") != row["parent_diff_digest"]
            or accepted_head.get("manuscriptVersionId") != row["accepted_head_version_id"]
            or accepted_head.get("manuscriptDigest") != row["accepted_head_digest"]
            or baseline.get("manuscriptVersionId") != row["base_version_id"]
            or baseline.get("manuscriptDigest") != row["base_version_digest"]
            or target.get("manuscriptVersionId") != row["candidate_version_id"]
            or target.get("snapshotReferenceId") != row["target_reference_id"]
            or target.get("snapshotDigest") != row["target_artifact_digest"]
            or diff_artifact.get("referenceId") != row["diff_reference_id"]
            or diff_artifact.get("digest") != row["diff_artifact_digest"]
            or _digest_document({"items": document.get("changedSpans")}) != row["changed_spans_digest"]
            or _digest_document({"items": document.get("scope")}) != row["scope_digest"]
            or _digest_document(document.get("semanticSummary") or {}) != row["semantic_summary_digest"]
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or document.get("authority") != PROPOSAL_AUTHORITY
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "stored branch diff columns drifted from its sealed record",
            )
        for field, expected in (
            ("changed_spans_json", document.get("changedSpans")),
            ("scope_json", document.get("scope")),
            ("affected_story_object_ids_json", document.get("affectedStoryObjectIds")),
            ("semantic_summary_json", document.get("semanticSummary")),
        ):
            if json_load(str(row[field]), None) != expected:
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "stored branch diff projections drifted from its sealed record",
                )
        return document

    def _rollback_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, ROLLBACK_SCHEMA_VERSION, "rollback proposal")
        base = document.get("expectedHead") or {}
        target = document.get("target") or {}
        if (
            document.get("rollbackId") != row["id"]
            or document.get("projectId") != row["project_id"]
            or base.get("manuscriptVersionId") != row["base_version_id"]
            or base.get("manuscriptDigest") != row["base_version_digest"]
            or target.get("manuscriptVersionId") != row["target_version_id"]
            or target.get("manuscriptDigest") != row["target_version_digest"]
            or target.get("snapshotReferenceId") != row["target_reference_id"]
            or target.get("snapshotDigest") != row["target_artifact_digest"]
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or document.get("authority") != PROPOSAL_AUTHORITY
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "stored rollback columns drifted from its sealed record",
            )
        return document

    def _decision_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, DECISION_SCHEMA_VERSION, "head decision")
        expected = document.get("expectedHead") or {}
        resulting = document.get("resultingHead") or {}
        authority = document.get("authority") or {}
        if (
            document.get("decisionId") != row["id"]
            or document.get("projectId") != row["project_id"]
            or document.get("sequence") != row["sequence"]
            or document.get("previousDecisionId") != row["previous_decision_id"]
            or document.get("previousDecisionDigest") != row["previous_decision_digest"]
            or document.get("proposalType") != row["proposal_type"]
            or document.get("proposalId") != row["proposal_id"]
            or document.get("decision") != row["decision"]
            or expected.get("manuscriptVersionId") != row["expected_head_version_id"]
            or expected.get("manuscriptDigest") != row["expected_head_digest"]
            or resulting.get("manuscriptVersionId") != row["resulting_head_version_id"]
            or resulting.get("manuscriptDigest") != row["resulting_head_digest"]
            or document.get("createdManuscriptVersionId") != row["created_version_id"]
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or authority.get("humanDecisionVerified") is not True
            or authority.get("acceptedHeadMutationPerformed") != (row["decision"] == "accept")
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "stored head decision columns drifted from its sealed record",
            )
        return document

    def _append_lineage_event(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        branch_id: str | None,
        event_type: str,
        aggregate_id: str,
        payload: Mapping[str, Any],
        actor_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        previous = self._one(
            connection,
            """SELECT * FROM revision_branch_lineage_events
               WHERE project_id=? ORDER BY sequence DESC LIMIT 1""",
            (project_id,),
        )
        sequence = int(previous["sequence"]) + 1 if previous else 1
        event_id = new_id("rev-event")
        checked_payload = _copy(dict(payload))
        checked_payload["contentInline"] = False
        payload_digest = _digest_document(checked_payload)
        document = {
            "schemaVersion": EVENT_SCHEMA_VERSION,
            "eventId": event_id,
            "projectId": project_id,
            "branchId": branch_id,
            "sequence": sequence,
            "previousEventId": previous["id"] if previous else None,
            "previousEventDigest": previous["record_digest"] if previous else None,
            "eventType": event_type,
            "aggregateId": aggregate_id,
            "payload": checked_payload,
            "payloadDigest": payload_digest,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)
        connection.execute(
            """INSERT INTO revision_branch_lineage_events(
               id,project_id,branch_id,sequence,previous_event_id,previous_event_digest,
               event_type,aggregate_id,payload_json,payload_digest,record_json,record_digest,
               actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                event_id,
                project_id,
                branch_id,
                sequence,
                document["previousEventId"],
                document["previousEventDigest"],
                event_type,
                aggregate_id,
                json_dump(checked_payload),
                payload_digest,
                json_dump(document),
                document["recordDigest"],
                actor_id,
                created_at,
            ),
        )
        self.db.append_event(
            f"revision-branch.{event_type}",
            "revision-branch" if branch_id else "revision-head",
            aggregate_id,
            {
                "projectId": project_id,
                "branchId": branch_id,
                "lineageEventId": event_id,
                "lineageEventDigest": document["recordDigest"],
                **checked_payload,
            },
            actor_id=actor_id,
            correlation_id=branch_id or project_id,
            connection=connection,
        )
        return document

    def _append_manuscript_materialization(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        version_id: str,
        parent_version_id: str,
        branch_name: str,
        content: str,
        content_digest: str,
        snapshot_reference_id: str,
        source_name: str,
        change_summary: str,
        actor_id: str,
        accepted: bool,
        created_at: str,
    ) -> dict[str, Any]:
        if digest_text(content) != content_digest:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "materialized manuscript content does not match its sealed snapshot digest",
            )
        document_id = new_id("doc")
        chunks = [
            {**item, "id": new_id("chunk")}
            for item in self._story.split_chunks(content)
        ]
        connection.execute(
            """INSERT INTO source_documents(
               id,project_id,source_name,media_type,source_path,content_digest,
               byte_count,word_count,imported_by,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                document_id,
                project_id,
                source_name,
                "text/markdown",
                None,
                content_digest,
                len(content.encode("utf-8")),
                word_count(content),
                actor_id,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO manuscript_versions(
               id,project_id,parent_version_id,source_document_id,branch_name,content,
               content_digest,word_count,change_summary,created_by,accepted,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                version_id,
                project_id,
                parent_version_id,
                document_id,
                branch_name,
                content,
                content_digest,
                word_count(content),
                change_summary,
                actor_id,
                1 if accepted else 0,
                created_at,
            ),
        )
        for item in chunks:
            connection.execute(
                """INSERT INTO chunks(
                   id,project_id,manuscript_version_id,ordinal,unit_type,title,content,
                   content_digest,start_offset,end_offset,word_count,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["id"],
                    project_id,
                    version_id,
                    item["ordinal"],
                    item["unitType"],
                    item["title"],
                    item["content"],
                    digest_text(item["content"]),
                    item["startOffset"],
                    item["endOffset"],
                    word_count(item["content"]),
                    created_at,
                ),
            )
        hierarchy = self.hierarchies.append_base_manifest(
            project_id,
            version_id,
            content_digest,
            content,
            source_name,
            [
                {
                    "id": item["id"],
                    "start_offset": item["startOffset"],
                    "end_offset": item["endOffset"],
                }
                for item in chunks
            ],
            actor_id,
            connection,
        )
        self.db.append_event(
            "manuscript.accepted-from-revision-control"
            if accepted
            else "manuscript.branch-candidate-created",
            "manuscript-version",
            version_id,
            {
                "projectId": project_id,
                "parentVersionId": parent_version_id,
                "snapshotReferenceId": snapshot_reference_id,
                "contentDigest": content_digest,
                "accepted": accepted,
                "wordCount": word_count(content),
                "chunkCount": len(chunks),
                "hierarchyManifestId": hierarchy["manifestId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                "contentInline": False,
            },
            actor_id=actor_id,
            correlation_id=project_id,
            connection=connection,
        )
        return {
            "documentId": document_id,
            "manuscriptVersionId": version_id,
            "contentDigest": content_digest,
            "chunkCount": len(chunks),
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
        }

    def create_branch(
        self,
        project_id: str,
        branch_id: str,
        branch_key: str,
        *,
        baseline_snapshot_reference_id: str,
        expected_head_version_id: str,
        expected_head_digest: str,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        branch_id = _identifier(branch_id, "branchId")
        branch_key = _identifier(branch_key, "branchKey")
        actor_id = _identifier(actor_id, "actorId")
        expected_head_version_id = _identifier(
            expected_head_version_id,
            "expectedHeadVersionId",
        )
        expected_head_digest = _digest(expected_head_digest, "expectedHeadDigest")
        baseline_reference, baseline_content = self._snapshot_reference(
            project_id,
            baseline_snapshot_reference_id,
        )
        baseline_digest = baseline_reference["artifact"]["digest"]
        if baseline_digest != expected_head_digest or digest_text(baseline_content) != expected_head_digest:
            raise BranchDiffError(
                "branch_diff_baseline_mismatch",
                "baseline snapshot does not match the expected accepted manuscript head",
            )
        existing_before = self.db.one(
            "SELECT * FROM revision_branches WHERE id=?",
            (branch_id,),
        )
        if existing_before is not None:
            stored = self._branch_document(existing_before)
            if (
                stored["projectId"] != project_id
                or stored["branchKey"] != branch_key
                or stored["baseline"]["manuscriptVersionId"] != expected_head_version_id
                or stored["baseline"]["manuscriptDigest"] != expected_head_digest
                or stored["baseline"]["snapshotReferenceId"] != baseline_snapshot_reference_id
                or stored["actorId"] != actor_id
            ):
                raise BranchDiffError(
                    "branch_diff_idempotency_conflict",
                    "branchId already exists with different immutable inputs",
                )
            return {
                "schemaVersion": "hapa.revision-branch-put-result.v1",
                "storeVersion": STORE_VERSION,
                "branch": stored,
                "idempotentReplay": True,
                "headMutationPerformed": False,
                "lineageEvent": None,
            }
        tool_authority = self._authorize_tool(
            project_id=project_id,
            resource_type="revision-branch",
            resource_id=branch_id,
            subject_id=None,
            operation="create",
            action="branch",
            expected_head_digest=expected_head_digest,
            request_binding={
                "branchId": branch_id,
                "branchKey": branch_key,
                "baselineSnapshotReferenceId": baseline_snapshot_reference_id,
                "expectedHeadVersionId": expected_head_version_id,
                "expectedHeadDigest": expected_head_digest,
            },
            idempotency_material=f"branch:{branch_id}",
            actor_id=actor_id,
        )
        with self.db.transaction() as connection:
            existing = self._one(
                connection,
                "SELECT * FROM revision_branches WHERE id=?",
                (branch_id,),
            )
            if existing is not None:
                document = self._branch_document(existing)
                if (
                    document["projectId"] != project_id
                    or document["branchKey"] != branch_key
                    or document["baseline"]["manuscriptVersionId"] != expected_head_version_id
                    or document["baseline"]["manuscriptDigest"] != expected_head_digest
                    or document["baseline"]["snapshotReferenceId"] != baseline_snapshot_reference_id
                    or document["actorId"] != actor_id
                ):
                    raise BranchDiffError(
                        "branch_diff_idempotency_conflict",
                        "branchId already exists with different immutable inputs",
                    )
                return {
                    "schemaVersion": "hapa.revision-branch-put-result.v1",
                    "storeVersion": STORE_VERSION,
                    "branch": document,
                    "idempotentReplay": True,
                    "headMutationPerformed": False,
                    "lineageEvent": None,
                }
            same_key = self._one(
                connection,
                "SELECT id FROM revision_branches WHERE project_id=? AND branch_key=?",
                (project_id, branch_key),
            )
            if same_key is not None:
                raise BranchDiffError(
                    "branch_diff_branch_conflict",
                    "branchKey already identifies another immutable branch",
                )
            head = self._current_head(connection, project_id)
            self._assert_expected_head(head, expected_head_version_id, expected_head_digest)
            version = self._version(connection, project_id, expected_head_version_id)
            if version["content_digest"] != expected_head_digest:
                raise BranchDiffError(
                    "branch_diff_baseline_mismatch",
                    "accepted manuscript version digest does not match the branch baseline",
                )
            created_at = utc_now()
            document = {
                "schemaVersion": BRANCH_SCHEMA_VERSION,
                "branchId": branch_id,
                "projectId": project_id,
                "branchKey": branch_key,
                "baseline": {
                    "manuscriptVersionId": expected_head_version_id,
                    "manuscriptDigest": expected_head_digest,
                    "snapshotReferenceId": baseline_snapshot_reference_id,
                    "snapshotDigest": baseline_digest,
                },
                "authority": _copy(PROPOSAL_AUTHORITY),
                "toolAuthority": {
                    "recordId": tool_authority["recordId"],
                    "decision": tool_authority["decision"],
                    "policyVersion": tool_authority["policyVersion"],
                    "targetDigest": tool_authority["targetDigest"],
                },
                "actorId": actor_id,
                "createdAt": created_at,
            }
            document["recordDigest"] = _record_digest(document)
            connection.execute(
                """INSERT INTO revision_branches(
                   id,project_id,branch_key,base_version_id,base_version_digest,
                   baseline_reference_id,baseline_artifact_digest,record_json,record_digest,
                   actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    branch_id,
                    project_id,
                    branch_key,
                    expected_head_version_id,
                    expected_head_digest,
                    baseline_snapshot_reference_id,
                    baseline_digest,
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            lineage = self._append_lineage_event(
                connection,
                project_id=project_id,
                branch_id=branch_id,
                event_type="branch-created",
                aggregate_id=branch_id,
                payload={
                    "branchKey": branch_key,
                    "baseVersionId": expected_head_version_id,
                    "baseVersionDigest": expected_head_digest,
                    "baselineSnapshotReferenceId": baseline_snapshot_reference_id,
                    "branchRecordDigest": document["recordDigest"],
                    "toolAuthorityRecordId": tool_authority["recordId"],
                },
                actor_id=actor_id,
                created_at=created_at,
            )
        return {
            "schemaVersion": "hapa.revision-branch-put-result.v1",
            "storeVersion": STORE_VERSION,
            "branch": document,
            "idempotentReplay": False,
            "headMutationPerformed": False,
            "lineageEvent": lineage,
        }

    def propose_diff(
        self,
        project_id: str,
        branch_id: str,
        diff_id: str,
        *,
        target_snapshot_reference_id: str,
        diff_reference_id: str,
        expected_head_version_id: str,
        expected_head_digest: str,
        expected_parent_diff_id: str | None,
        scope: Sequence[Mapping[str, Any]],
        affected_story_object_ids: Sequence[str],
        semantic_summary: Mapping[str, Any],
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        branch_id = _identifier(branch_id, "branchId")
        diff_id = _identifier(diff_id, "diffId")
        actor_id = _identifier(actor_id, "actorId")
        expected_head_version_id = _identifier(
            expected_head_version_id,
            "expectedHeadVersionId",
        )
        expected_head_digest = _digest(expected_head_digest, "expectedHeadDigest")
        if expected_parent_diff_id is not None:
            expected_parent_diff_id = _identifier(expected_parent_diff_id, "expectedParentDiffId")
        raw_affected = _bounded_text_list(
            affected_story_object_ids,
            "affectedStoryObjectIds",
            maximum_items=100,
            allow_empty=False,
        )
        affected = [_identifier(item, "affectedStoryObjectIds[]") for item in raw_affected]
        checked_summary = validate_semantic_diff_summary(semantic_summary)
        target_reference, target_content = self._snapshot_reference(
            project_id,
            target_snapshot_reference_id,
        )
        diff_reference, supplied_diff = self._diff_reference(project_id, diff_reference_id)

        branch_row = self.db.one(
            "SELECT * FROM revision_branches WHERE id=? AND project_id=?",
            (branch_id, project_id),
        )
        if branch_row is None:
            raise BranchDiffError(
                "branch_diff_branch_unknown",
                "branch does not belong to the project",
                status=404,
            )
        branch = self._branch_document(branch_row)
        if (
            branch["baseline"]["manuscriptVersionId"] != expected_head_version_id
            or branch["baseline"]["manuscriptDigest"] != expected_head_digest
        ):
            raise StaleAcceptedHeadError(
                "branch baseline does not match the caller's expected accepted head"
            )
        existing_row = self.db.one(
            "SELECT * FROM revision_branch_diffs WHERE id=?",
            (diff_id,),
        )
        if existing_row is not None:
            stored = self._diff_document(existing_row)
            if stored["projectId"] != project_id or stored["branchId"] != branch_id:
                raise BranchDiffError(
                    "branch_diff_idempotency_conflict",
                    "diffId already belongs to a different project or branch",
                )
            stored_base_reference, stored_base_content = self._snapshot_reference(
                project_id,
                stored["baseline"]["snapshotReferenceId"],
            )
            checked_scope = _normalize_scope(
                scope,
                len(stored_base_content),
                affected,
            )
            target_digest = target_reference["artifact"]["digest"]
            diff_artifact_digest = diff_reference["artifact"]["digest"]
            immutable_inputs = {
                "parentDiffId": expected_parent_diff_id,
                "acceptedHeadBinding": {
                    "manuscriptVersionId": expected_head_version_id,
                    "manuscriptDigest": expected_head_digest,
                },
                "target": {
                    "snapshotReferenceId": target_snapshot_reference_id,
                    "snapshotDigest": target_digest,
                },
                "diffArtifact": {
                    "referenceId": diff_reference_id,
                    "digest": diff_artifact_digest,
                },
                "scope": checked_scope,
                "affectedStoryObjectIds": affected,
                "semanticSummary": checked_summary,
                "actorId": actor_id,
            }
            stored_inputs = {
                "parentDiffId": stored["parentDiffId"],
                "acceptedHeadBinding": stored["acceptedHeadBinding"],
                "target": {
                    "snapshotReferenceId": stored["target"]["snapshotReferenceId"],
                    "snapshotDigest": stored["target"]["snapshotDigest"],
                },
                "diffArtifact": {
                    "referenceId": stored["diffArtifact"]["referenceId"],
                    "digest": stored["diffArtifact"]["digest"],
                },
                "scope": stored["scope"],
                "affectedStoryObjectIds": stored["affectedStoryObjectIds"],
                "semanticSummary": stored["semanticSummary"],
                "actorId": stored["actorId"],
            }
            if stored_inputs != immutable_inputs:
                raise BranchDiffError(
                    "branch_diff_idempotency_conflict",
                    "diffId already exists with different immutable inputs",
                )
            if (
                stored_base_reference["artifact"]["digest"]
                != stored["baseline"]["snapshotDigest"]
            ):
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "stored branch diff baseline artifact no longer matches its digest",
                )
            self.replay_diff(project_id, diff_id)
            return {
                "schemaVersion": "hapa.revision-branch-diff-put-result.v1",
                "storeVersion": STORE_VERSION,
                "diff": stored,
                "idempotentReplay": True,
                "candidateCreated": False,
                "headMutationPerformed": False,
                "lineageEvent": None,
            }
        tail_row = self.db.one(
            """SELECT d.* FROM revision_branch_diffs d
               LEFT JOIN revision_branch_diffs child ON child.parent_diff_id=d.id
               WHERE d.branch_id=? AND child.id IS NULL LIMIT 1""",
            (branch_id,),
        )
        if tail_row is None:
            parent_diff = None
            base_version_id = branch["baseline"]["manuscriptVersionId"]
            base_digest = branch["baseline"]["manuscriptDigest"]
            base_reference_id = branch["baseline"]["snapshotReferenceId"]
        else:
            parent_diff = self._diff_document(tail_row)
            base_version_id = parent_diff["target"]["manuscriptVersionId"]
            base_digest = parent_diff["target"]["snapshotDigest"]
            base_reference_id = parent_diff["target"]["snapshotReferenceId"]
        actual_parent_id = parent_diff["diffId"] if parent_diff else None
        if expected_parent_diff_id != actual_parent_id:
            raise BranchDiffError(
                "branch_diff_parent_stale",
                "expectedParentDiffId is not the current branch tail",
            )
        base_reference, base_content = self._snapshot_reference(project_id, base_reference_id)
        if (
            base_reference["artifact"]["digest"] != base_digest
            or digest_text(base_content) != base_digest
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "branch tail snapshot no longer matches its sealed digest",
            )
        target_digest = target_reference["artifact"]["digest"]
        checked_scope = _normalize_scope(scope, len(base_content), affected)
        changed_spans = compute_changed_spans(base_content, target_content, checked_scope)
        expected_diff = canonical_unified_diff(
            base_content,
            target_content,
            base_digest,
            target_digest,
        )
        if supplied_diff != expected_diff:
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "diff artifact is not the canonical replay of its base and target snapshots",
            )
        attributes = diff_reference["attributes"]
        if (
            attributes["baseArtifactDigest"] != base_digest
            or attributes["targetArtifactDigest"] != target_digest
        ):
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "diff artifact attributes do not bind the exact base and target snapshots",
            )
        diff_artifact_digest = diff_reference["artifact"]["digest"]
        candidate_version_id = f"msv-{hashlib.sha256((project_id + ':' + diff_id).encode('utf-8')).hexdigest()[:16]}"
        semantic_summary_digest = _digest_document(checked_summary)
        parent_digest = parent_diff["recordDigest"] if parent_diff else None
        tool_authority = self._authorize_tool(
            project_id=project_id,
            resource_type="branch-diff",
            resource_id=diff_id,
            subject_id=branch_id,
            operation="create",
            action="propose",
            expected_head_digest=expected_head_digest,
            request_binding={
                "branchId": branch_id,
                "diffId": diff_id,
                "parentDiffId": actual_parent_id,
                "parentDiffDigest": parent_digest,
                "acceptedHeadVersionId": expected_head_version_id,
                "acceptedHeadDigest": expected_head_digest,
                "baseVersionId": base_version_id,
                "baseDigest": base_digest,
                "targetVersionId": candidate_version_id,
                "targetSnapshotReferenceId": target_snapshot_reference_id,
                "targetDigest": target_digest,
                "diffReferenceId": diff_reference_id,
                "diffArtifactDigest": diff_artifact_digest,
                "changedSpans": changed_spans,
                "scope": checked_scope,
                "affectedStoryObjectIds": affected,
                "semanticSummaryDigest": semantic_summary_digest,
            },
            idempotency_material=f"diff:{branch_id}:{diff_id}",
            actor_id=actor_id,
        )
        created_at = utc_now()
        document = {
            "schemaVersion": DIFF_SCHEMA_VERSION,
            "diffId": diff_id,
            "projectId": project_id,
            "branchId": branch_id,
            "parentDiffId": actual_parent_id,
            "parentDiffDigest": parent_digest,
            "acceptedHeadBinding": {
                "manuscriptVersionId": expected_head_version_id,
                "manuscriptDigest": expected_head_digest,
            },
            "baseline": {
                "manuscriptVersionId": base_version_id,
                "manuscriptDigest": base_digest,
                "snapshotReferenceId": base_reference_id,
                "snapshotDigest": base_digest,
            },
            "target": {
                "manuscriptVersionId": candidate_version_id,
                "manuscriptDigest": target_digest,
                "snapshotReferenceId": target_snapshot_reference_id,
                "snapshotDigest": target_digest,
            },
            "diffArtifact": {
                "referenceId": diff_reference_id,
                "digest": diff_artifact_digest,
                "format": "unified-diff",
            },
            "offsetUnit": "unicode-code-point",
            "changedSpans": changed_spans,
            "scope": checked_scope,
            "affectedStoryObjectIds": affected,
            "semanticSummary": checked_summary,
            "semanticSummaryDigest": semantic_summary_digest,
            "authority": _copy(PROPOSAL_AUTHORITY),
            "toolAuthority": {
                "recordId": tool_authority["recordId"],
                "decision": tool_authority["decision"],
                "policyVersion": tool_authority["policyVersion"],
                "targetDigest": tool_authority["targetDigest"],
            },
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)

        with self.db.transaction() as connection:
            existing = self._one(
                connection,
                "SELECT * FROM revision_branch_diffs WHERE id=?",
                (diff_id,),
            )
            if existing is not None:
                stored = self._diff_document(existing)
                identity_fields = {
                    key: document[key]
                    for key in (
                        "diffId", "projectId", "branchId", "parentDiffId",
                        "parentDiffDigest", "acceptedHeadBinding", "baseline", "target",
                        "diffArtifact", "offsetUnit", "changedSpans", "scope",
                        "affectedStoryObjectIds", "semanticSummary", "semanticSummaryDigest",
                        "authority", "toolAuthority", "actorId",
                    )
                }
                if any(stored.get(key) != value for key, value in identity_fields.items()):
                    raise BranchDiffError(
                        "branch_diff_idempotency_conflict",
                        "diffId already exists with different immutable inputs",
                    )
                return {
                    "schemaVersion": "hapa.revision-branch-diff-put-result.v1",
                    "storeVersion": STORE_VERSION,
                    "diff": stored,
                    "idempotentReplay": True,
                    "candidateCreated": False,
                    "headMutationPerformed": False,
                    "lineageEvent": None,
                }
            head = self._current_head(connection, project_id)
            self._assert_expected_head(head, expected_head_version_id, expected_head_digest)
            current_branch = self._one(
                connection,
                "SELECT * FROM revision_branches WHERE id=? AND project_id=?",
                (branch_id, project_id),
            )
            if current_branch is None or self._branch_document(current_branch) != branch:
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "branch changed while its diff was being prepared",
                )
            current_tail = self._one(
                connection,
                """SELECT d.* FROM revision_branch_diffs d
                   LEFT JOIN revision_branch_diffs child ON child.parent_diff_id=d.id
                   WHERE d.branch_id=? AND child.id IS NULL LIMIT 1""",
                (branch_id,),
            )
            current_tail_id = current_tail["id"] if current_tail else None
            if current_tail_id != actual_parent_id:
                raise BranchDiffError(
                    "branch_diff_parent_stale",
                    "branch tail changed while the diff was being prepared",
                )
            base_version = self._version(connection, project_id, base_version_id)
            if base_version["content_digest"] != base_digest:
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "branch base version digest drifted from its snapshot",
                )
            rows = self._all(
                connection,
                "SELECT id FROM story_objects WHERE project_id=? AND id IN (%s)"
                % ",".join("?" for _ in affected),
                (project_id, *affected),
            )
            if {row["id"] for row in rows} != set(affected):
                raise BranchDiffError(
                    "branch_diff_story_object_ownership_failed",
                    "one or more affected story objects do not belong to the project",
                    status=404,
                )
            if self._one(connection, "SELECT id FROM manuscript_versions WHERE id=?", (candidate_version_id,)):
                raise BranchDiffError(
                    "branch_diff_candidate_conflict",
                    "deterministic candidate manuscript identity already exists",
                )
            self._append_manuscript_materialization(
                connection,
                project_id=project_id,
                version_id=candidate_version_id,
                parent_version_id=base_version_id,
                branch_name=branch["branchKey"],
                content=target_content,
                content_digest=target_digest,
                snapshot_reference_id=target_snapshot_reference_id,
                source_name=f"branch-{branch_id}-{diff_id}.md",
                change_summary=checked_summary["summary"],
                actor_id=actor_id,
                accepted=False,
                created_at=created_at,
            )
            connection.execute(
                """INSERT INTO revision_branch_diffs(
                   id,branch_id,project_id,parent_diff_id,parent_diff_digest,
                   accepted_head_version_id,accepted_head_digest,base_version_id,
                   base_version_digest,candidate_version_id,target_reference_id,
                   target_artifact_digest,diff_reference_id,diff_artifact_digest,
                   changed_spans_json,changed_spans_digest,scope_json,scope_digest,
                   affected_story_object_ids_json,semantic_summary_json,semantic_summary_digest,
                   record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    diff_id,
                    branch_id,
                    project_id,
                    actual_parent_id,
                    parent_digest,
                    expected_head_version_id,
                    expected_head_digest,
                    base_version_id,
                    base_digest,
                    candidate_version_id,
                    target_snapshot_reference_id,
                    target_digest,
                    diff_reference_id,
                    diff_artifact_digest,
                    json_dump(changed_spans),
                    _digest_document({"items": changed_spans}),
                    json_dump(checked_scope),
                    _digest_document({"items": checked_scope}),
                    json_dump(affected),
                    json_dump(checked_summary),
                    document["semanticSummaryDigest"],
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            lineage = self._append_lineage_event(
                connection,
                project_id=project_id,
                branch_id=branch_id,
                event_type="diff-proposed",
                aggregate_id=diff_id,
                payload={
                    "parentDiffId": actual_parent_id,
                    "candidateVersionId": candidate_version_id,
                    "targetSnapshotReferenceId": target_snapshot_reference_id,
                    "diffReferenceId": diff_reference_id,
                    "changedSpanCount": len(changed_spans),
                    "affectedStoryObjectIds": affected,
                    "semanticSummaryDigest": document["semanticSummaryDigest"],
                    "diffRecordDigest": document["recordDigest"],
                    "toolAuthorityRecordId": tool_authority["recordId"],
                },
                actor_id=actor_id,
                created_at=created_at,
            )
        return {
            "schemaVersion": "hapa.revision-branch-diff-put-result.v1",
            "storeVersion": STORE_VERSION,
            "diff": document,
            "idempotentReplay": False,
            "candidateCreated": True,
            "headMutationPerformed": False,
            "lineageEvent": lineage,
        }

    def propose_rollback(
        self,
        project_id: str,
        rollback_id: str,
        target_version_id: str,
        *,
        target_snapshot_reference_id: str,
        expected_head_version_id: str,
        expected_head_digest: str,
        reason: str,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        rollback_id = _identifier(rollback_id, "rollbackId")
        target_version_id = _identifier(target_version_id, "targetVersionId")
        expected_head_version_id = _identifier(
            expected_head_version_id,
            "expectedHeadVersionId",
        )
        expected_head_digest = _digest(expected_head_digest, "expectedHeadDigest")
        actor_id = _identifier(actor_id, "actorId")
        reason = _text(reason, "reason", 4_000)
        target_reference, target_content = self._snapshot_reference(
            project_id,
            target_snapshot_reference_id,
        )
        target_digest = target_reference["artifact"]["digest"]
        tool_authority = self._authorize_tool(
            project_id=project_id,
            resource_type="rollback-proposal",
            resource_id=rollback_id,
            subject_id=target_version_id,
            operation="create",
            action="propose",
            expected_head_digest=expected_head_digest,
            request_binding={
                "rollbackId": rollback_id,
                "expectedHeadVersionId": expected_head_version_id,
                "expectedHeadDigest": expected_head_digest,
                "targetVersionId": target_version_id,
                "targetSnapshotReferenceId": target_snapshot_reference_id,
                "targetDigest": target_digest,
                "reason": reason,
            },
            idempotency_material=f"rollback:{rollback_id}",
            actor_id=actor_id,
        )
        created_at = utc_now()
        document = {
            "schemaVersion": ROLLBACK_SCHEMA_VERSION,
            "rollbackId": rollback_id,
            "projectId": project_id,
            "expectedHead": {
                "manuscriptVersionId": expected_head_version_id,
                "manuscriptDigest": expected_head_digest,
            },
            "target": {
                "manuscriptVersionId": target_version_id,
                "manuscriptDigest": target_digest,
                "snapshotReferenceId": target_snapshot_reference_id,
                "snapshotDigest": target_digest,
            },
            "reason": reason,
            "authority": _copy(PROPOSAL_AUTHORITY),
            "toolAuthority": {
                "recordId": tool_authority["recordId"],
                "decision": tool_authority["decision"],
                "policyVersion": tool_authority["policyVersion"],
                "targetDigest": tool_authority["targetDigest"],
            },
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)
        with self.db.transaction() as connection:
            existing = self._one(
                connection,
                "SELECT * FROM revision_rollback_proposals WHERE id=?",
                (rollback_id,),
            )
            if existing is not None:
                stored = self._rollback_document(existing)
                for key in (
                    "rollbackId", "projectId", "expectedHead", "target", "reason",
                    "authority", "toolAuthority", "actorId",
                ):
                    if stored.get(key) != document.get(key):
                        raise BranchDiffError(
                            "branch_diff_idempotency_conflict",
                            "rollbackId already exists with different immutable inputs",
                        )
                return {
                    "schemaVersion": "hapa.revision-rollback-put-result.v1",
                    "storeVersion": STORE_VERSION,
                    "rollback": stored,
                    "idempotentReplay": True,
                    "headMutationPerformed": False,
                    "lineageEvent": None,
                }
            head = self._current_head(connection, project_id)
            self._assert_expected_head(head, expected_head_version_id, expected_head_digest)
            target_version = self._version(connection, project_id, target_version_id)
            if not bool(target_version["accepted"]):
                raise BranchDiffError(
                    "branch_diff_rollback_target_invalid",
                    "rollback target must be a previously accepted manuscript version",
                )
            if target_version_id == expected_head_version_id:
                raise BranchDiffError(
                    "branch_diff_rollback_target_invalid",
                    "rollback target is already the current accepted head",
                    status=400,
                )
            if (
                target_version["content_digest"] != target_digest
                or digest_text(target_content) != target_digest
            ):
                raise BranchDiffError(
                    "branch_diff_rollback_target_invalid",
                    "rollback snapshot does not match the selected accepted manuscript version",
                )
            connection.execute(
                """INSERT INTO revision_rollback_proposals(
                   id,project_id,base_version_id,base_version_digest,target_version_id,
                   target_version_digest,target_reference_id,target_artifact_digest,
                   record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rollback_id,
                    project_id,
                    expected_head_version_id,
                    expected_head_digest,
                    target_version_id,
                    target_digest,
                    target_snapshot_reference_id,
                    target_digest,
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            lineage = self._append_lineage_event(
                connection,
                project_id=project_id,
                branch_id=None,
                event_type="rollback-proposed",
                aggregate_id=rollback_id,
                payload={
                    "expectedHeadVersionId": expected_head_version_id,
                    "expectedHeadDigest": expected_head_digest,
                    "targetVersionId": target_version_id,
                    "targetVersionDigest": target_digest,
                    "targetSnapshotReferenceId": target_snapshot_reference_id,
                    "rollbackRecordDigest": document["recordDigest"],
                    "toolAuthorityRecordId": tool_authority["recordId"],
                },
                actor_id=actor_id,
                created_at=created_at,
            )
        return {
            "schemaVersion": "hapa.revision-rollback-put-result.v1",
            "storeVersion": STORE_VERSION,
            "rollback": document,
            "idempotentReplay": False,
            "headMutationPerformed": False,
            "lineageEvent": lineage,
        }

    def decide_head(
        self,
        project_id: str,
        decision_id: str,
        proposal_type: str,
        proposal_id: str,
        decision: str,
        *,
        expected_head_version_id: str,
        expected_head_digest: str,
        rationale: str,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        decision_id = _identifier(decision_id, "decisionId")
        proposal_id = _identifier(proposal_id, "proposalId")
        actor_id = _identifier(actor_id, "actorId")
        expected_head_version_id = _identifier(
            expected_head_version_id,
            "expectedHeadVersionId",
        )
        expected_head_digest = _digest(expected_head_digest, "expectedHeadDigest")
        rationale = _text(rationale, "rationale", 4_000)
        if proposal_type not in {"branch-diff", "rollback"}:
            raise BranchDiffError(
                "branch_diff_input_invalid",
                "proposalType must be branch-diff or rollback",
                status=400,
            )
        if decision not in {"accept", "reject"}:
            raise BranchDiffError(
                "branch_diff_input_invalid",
                "decision must be accept or reject",
                status=400,
            )

        expected_identity = {
            "projectId": project_id,
            "proposalType": proposal_type,
            "proposalId": proposal_id,
            "decision": decision,
            "expectedHead": {
                "manuscriptVersionId": expected_head_version_id,
                "manuscriptDigest": expected_head_digest,
            },
            "rationale": rationale,
            "actorId": actor_id,
        }
        existing = self.db.one(
            "SELECT * FROM revision_head_decisions WHERE id=?",
            (decision_id,),
        )
        if existing is not None:
            stored = self._decision_document(existing)
            if any(stored.get(key) != value for key, value in expected_identity.items()):
                raise BranchDiffError(
                    "branch_diff_idempotency_conflict",
                    "decisionId already exists with different immutable inputs",
                )
            self.replay_decision(project_id, decision_id)
            return {
                "schemaVersion": "hapa.revision-head-decision-result.v1",
                "storeVersion": STORE_VERSION,
                "decision": stored,
                "idempotentReplay": True,
                "lineageEvent": None,
            }

        branch_id: str | None = None
        target_version_id: str
        target_digest: str
        target_reference_id: str
        if proposal_type == "branch-diff":
            proposal_row = self.db.one(
                "SELECT * FROM revision_branch_diffs WHERE id=? AND project_id=?",
                (proposal_id, project_id),
            )
            if proposal_row is None:
                raise BranchDiffError(
                    "branch_diff_proposal_unknown",
                    "branch diff does not belong to the project",
                    status=404,
                )
            proposal = self._diff_document(proposal_row)
            if decision == "accept":
                self.replay_diff(project_id, proposal_id)
                self._require_current_writer_variant_sentinel(
                    project_id,
                    proposal,
                    expected_head_version_id=expected_head_version_id,
                    expected_head_digest=expected_head_digest,
                    decision_id=decision_id,
                    decision_actor_id=actor_id,
                    decision_rationale=rationale,
                )
            branch_id = proposal["branchId"]
            proposal_expected = proposal["acceptedHeadBinding"]
            target_version_id = proposal["target"]["manuscriptVersionId"]
            target_digest = proposal["target"]["snapshotDigest"]
            target_reference_id = proposal["target"]["snapshotReferenceId"]
        else:
            proposal_row = self.db.one(
                "SELECT * FROM revision_rollback_proposals WHERE id=? AND project_id=?",
                (proposal_id, project_id),
            )
            if proposal_row is None:
                raise BranchDiffError(
                    "branch_diff_proposal_unknown",
                    "rollback proposal does not belong to the project",
                    status=404,
                )
            proposal = self._rollback_document(proposal_row)
            proposal_expected = proposal["expectedHead"]
            target_version_id = proposal["target"]["manuscriptVersionId"]
            target_digest = proposal["target"]["snapshotDigest"]
            target_reference_id = proposal["target"]["snapshotReferenceId"]
        if proposal_expected != {
            "manuscriptVersionId": expected_head_version_id,
            "manuscriptDigest": expected_head_digest,
        }:
            raise StaleAcceptedHeadError(
                "proposal is not bound to the caller's expected accepted head"
            )
        target_reference, target_content = self._snapshot_reference(
            project_id,
            target_reference_id,
        )
        if (
            target_reference["artifact"]["digest"] != target_digest
            or digest_text(target_content) != target_digest
        ):
            raise BranchDiffError(
                "branch_diff_artifact_invalid",
                "proposal target snapshot no longer matches its sealed digest",
            )

        tool_authority = self._authorize_tool(
            project_id=project_id,
            resource_type="accepted-head",
            resource_id=decision_id,
            subject_id=proposal_id,
            operation=decision,
            action="merge" if decision == "accept" else "propose",
            expected_head_digest=expected_head_digest,
            request_binding=expected_identity,
            idempotency_material=f"head-decision:{decision_id}",
            actor_id=actor_id,
            human_required=True,
        )

        with self.db.transaction() as connection:
            concurrent_existing = self._one(
                connection,
                "SELECT * FROM revision_head_decisions WHERE id=?",
                (decision_id,),
            )
            if concurrent_existing is not None:
                stored = self._decision_document(concurrent_existing)
                if any(
                    stored.get(key) != value
                    for key, value in expected_identity.items()
                ):
                    raise BranchDiffError(
                        "branch_diff_idempotency_conflict",
                        "decisionId already exists with different immutable inputs",
                    )
                self.replay_decision(project_id, decision_id)
                return {
                    "schemaVersion": "hapa.revision-head-decision-result.v1",
                    "storeVersion": STORE_VERSION,
                    "decision": stored,
                    "idempotentReplay": True,
                    "lineageEvent": None,
                }
            duplicate = self._one(
                connection,
                """SELECT id FROM revision_head_decisions
                   WHERE proposal_type=? AND proposal_id=?""",
                (proposal_type, proposal_id),
            )
            if duplicate is not None:
                raise BranchDiffError(
                    "branch_diff_proposal_already_decided",
                    "proposal already has an immutable accepted-head decision",
                )
            partial_merge_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='partial_merge_transactions'"
            ).fetchone()
            if (
                proposal_type == "branch-diff"
                and decision == "accept"
                and partial_merge_table is not None
                and self._one(
                    connection,
                    """SELECT id FROM partial_merge_transactions
                       WHERE project_id=? AND diff_id=? LIMIT 1""",
                    (project_id, proposal_id),
                )
                is not None
            ):
                raise BranchDiffError(
                    "branch_diff_partial_merge_requires_derived_diff",
                    "this full BranchDiff has a human partial selection; materialize its accepted subset as a derived BranchDiff before a separate accepted-head decision",
                )
            if proposal_type == "branch-diff" and decision == "accept":
                # Re-run every generated-lineage gate inside the same SQLite
                # transaction that will append the decision and accepted version.
                # The earlier replay is useful for fast failure, but this check is
                # the authoritative CAS against concurrent Partial Merge, Rewrite,
                # Sentinel, Tool Authority, and accepted-head state changes.
                self._require_current_writer_variant_sentinel(
                    project_id,
                    proposal,
                    expected_head_version_id=expected_head_version_id,
                    expected_head_digest=expected_head_digest,
                    decision_id=decision_id,
                    decision_actor_id=actor_id,
                    decision_rationale=rationale,
                )
            head = self._current_head(connection, project_id)
            self._assert_expected_head(head, expected_head_version_id, expected_head_digest)
            current_target = self._version(connection, project_id, target_version_id)
            if current_target["content_digest"] != target_digest:
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "proposal target manuscript digest drifted from its sealed snapshot",
                )
            if proposal_type == "branch-diff" and bool(current_target["accepted"]):
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "branch candidate was marked accepted outside the decision path",
                )
            if proposal_type == "rollback" and not bool(current_target["accepted"]):
                raise BranchDiffError(
                    "branch_diff_rollback_target_invalid",
                    "rollback target is no longer a previously accepted version",
                )
            previous = self._one(
                connection,
                """SELECT * FROM revision_head_decisions
                   WHERE project_id=? ORDER BY sequence DESC LIMIT 1""",
                (project_id,),
            )
            sequence = int(previous["sequence"]) + 1 if previous else 1
            created_at = utc_now()
            created_version_id: str | None = None
            resulting_version_id = head["versionId"]
            resulting_digest = head["digest"]
            if decision == "accept":
                created_version_id = (
                    "msv-"
                    + hashlib.sha256(
                        (project_id + ":" + decision_id + ":accepted").encode("utf-8")
                    ).hexdigest()[:16]
                )
                if self._one(
                    connection,
                    "SELECT id FROM manuscript_versions WHERE id=?",
                    (created_version_id,),
                ):
                    raise BranchDiffError(
                        "branch_diff_accepted_version_conflict",
                        "deterministic accepted manuscript identity already exists",
                    )
                self._append_manuscript_materialization(
                    connection,
                    project_id=project_id,
                    version_id=created_version_id,
                    parent_version_id=head["versionId"],
                    branch_name=head["branchName"],
                    content=target_content,
                    content_digest=target_digest,
                    snapshot_reference_id=target_reference_id,
                    source_name=(
                        f"accepted-{proposal_id}.md"
                        if proposal_type == "branch-diff"
                        else f"rollback-{proposal_id}.md"
                    ),
                    change_summary=rationale,
                    actor_id=actor_id,
                    accepted=True,
                    created_at=created_at,
                )
                resulting_version_id = created_version_id
                resulting_digest = target_digest

            authority = {
                "proposalOnly": False,
                "humanDecisionRequired": True,
                "humanDecisionVerified": True,
                "acceptedHeadMutationPerformed": decision == "accept",
                "manuscriptVersionCreated": decision == "accept",
                "rollbackPerformed": proposal_type == "rollback" and decision == "accept",
                "providerInference": "not-invoked",
                "avatarParticipation": "not-invoked",
            }
            document = {
                "schemaVersion": DECISION_SCHEMA_VERSION,
                "decisionId": decision_id,
                "projectId": project_id,
                "sequence": sequence,
                "previousDecisionId": previous["id"] if previous else None,
                "previousDecisionDigest": previous["record_digest"] if previous else None,
                "proposalType": proposal_type,
                "proposalId": proposal_id,
                "decision": decision,
                "expectedHead": {
                    "manuscriptVersionId": expected_head_version_id,
                    "manuscriptDigest": expected_head_digest,
                },
                "resultingHead": {
                    "manuscriptVersionId": resulting_version_id,
                    "manuscriptDigest": resulting_digest,
                },
                "createdManuscriptVersionId": created_version_id,
                "rationale": rationale,
                "authority": authority,
                "toolAuthority": {
                    "recordId": tool_authority["recordId"],
                    "recordDigest": tool_authority["recordDigest"],
                    "decision": tool_authority["decision"],
                    "policyVersion": tool_authority["policyVersion"],
                    "targetDigest": tool_authority["targetDigest"],
                },
                "actorId": actor_id,
                "createdAt": created_at,
            }
            document["recordDigest"] = _record_digest(document)
            try:
                connection.execute(
                    """INSERT INTO revision_head_decisions(
                       id,project_id,sequence,previous_decision_id,previous_decision_digest,
                       proposal_type,proposal_id,decision,expected_head_version_id,
                       expected_head_digest,resulting_head_version_id,resulting_head_digest,
                       created_version_id,record_json,record_digest,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        decision_id,
                        project_id,
                        sequence,
                        document["previousDecisionId"],
                        document["previousDecisionDigest"],
                        proposal_type,
                        proposal_id,
                        decision,
                        expected_head_version_id,
                        expected_head_digest,
                        resulting_version_id,
                        resulting_digest,
                        created_version_id,
                        json_dump(document),
                        document["recordDigest"],
                        actor_id,
                        created_at,
                    ),
                )
            except sqlite3.IntegrityError as error:
                if "partial_merge_projection_requires_reviewed_writer_lineage" in str(error):
                    raise BranchDiffError(
                        "branch_diff_generated_lineage_invalid",
                        "partial-derived adapter lineage changed before the accepted-head decision committed",
                    ) from error
                raise
            if decision == "accept":
                connection.execute(
                    "UPDATE projects SET current_manuscript_version_id=?,updated_at=? WHERE id=?",
                    (resulting_version_id, created_at, project_id),
                )
            lineage = self._append_lineage_event(
                connection,
                project_id=project_id,
                branch_id=branch_id,
                event_type="head-decision",
                aggregate_id=decision_id,
                payload={
                    "proposalType": proposal_type,
                    "proposalId": proposal_id,
                    "decision": decision,
                    "expectedHeadVersionId": expected_head_version_id,
                    "expectedHeadDigest": expected_head_digest,
                    "resultingHeadVersionId": resulting_version_id,
                    "resultingHeadDigest": resulting_digest,
                    "createdManuscriptVersionId": created_version_id,
                    "targetSnapshotReferenceId": target_reference_id,
                    "decisionRecordDigest": document["recordDigest"],
                    "toolAuthorityRecordId": tool_authority["recordId"],
                    "humanDecisionVerified": True,
                },
                actor_id=actor_id,
                created_at=created_at,
            )
        return {
            "schemaVersion": "hapa.revision-head-decision-result.v1",
            "storeVersion": STORE_VERSION,
            "decision": document,
            "idempotentReplay": False,
            "lineageEvent": lineage,
        }

    def _ordered_branch_diff_documents(
        self,
        branch_id: str,
    ) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM revision_branch_diffs WHERE branch_id=?",
            (branch_id,),
        )
        if not rows:
            return []
        documents = [self._diff_document(row) for row in rows]
        by_id = {document["diffId"]: document for document in documents}
        roots = [document for document in documents if document["parentDiffId"] is None]
        if len(roots) != 1:
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "branch diff chain must contain exactly one root",
            )
        children: dict[str, dict[str, Any]] = {}
        for document in documents:
            parent_id = document["parentDiffId"]
            if parent_id is None:
                continue
            if parent_id not in by_id or parent_id in children:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "branch diff chain contains a missing or ambiguous parent",
                )
            children[parent_id] = document
        ordered: list[dict[str, Any]] = []
        seen: set[str] = set()
        current: dict[str, Any] | None = roots[0]
        while current is not None:
            diff_id = current["diffId"]
            if diff_id in seen:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "branch diff chain contains a cycle",
                )
            seen.add(diff_id)
            ordered.append(current)
            current = children.get(diff_id)
        if len(ordered) != len(documents):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "branch diff chain contains disconnected lineage",
            )
        return ordered

    def get_branch(
        self,
        project_id: str,
        branch_id: str,
        *,
        include_diffs: bool = True,
    ) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        branch_id = _identifier(branch_id, "branchId")
        row = self.db.one(
            "SELECT * FROM revision_branches WHERE id=? AND project_id=?",
            (branch_id, project_id),
        )
        if row is None:
            return None
        branch = self._branch_document(row)
        if include_diffs:
            branch["diffs"] = self._ordered_branch_diff_documents(branch_id)
        return branch

    def list_branches(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise BranchDiffError(
                "branch_diff_project_unknown",
                "project does not exist",
                status=404,
            )
        items = [
            self._branch_document(row)
            for row in self.db.all(
                "SELECT * FROM revision_branches WHERE project_id=? ORDER BY created_at,id",
                (project_id,),
            )
        ]
        return {
            "schemaVersion": "hapa.revision-branch-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
        }

    def get_diff(self, project_id: str, diff_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        diff_id = _identifier(diff_id, "diffId")
        row = self.db.one(
            "SELECT * FROM revision_branch_diffs WHERE id=? AND project_id=?",
            (diff_id, project_id),
        )
        return self._diff_document(row) if row is not None else None

    def get_rollback(self, project_id: str, rollback_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        rollback_id = _identifier(rollback_id, "rollbackId")
        row = self.db.one(
            "SELECT * FROM revision_rollback_proposals WHERE id=? AND project_id=?",
            (rollback_id, project_id),
        )
        return self._rollback_document(row) if row is not None else None

    def get_decision(self, project_id: str, decision_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        decision_id = _identifier(decision_id, "decisionId")
        row = self.db.one(
            "SELECT * FROM revision_head_decisions WHERE id=? AND project_id=?",
            (decision_id, project_id),
        )
        return self._decision_document(row) if row is not None else None

    def replay_diff(self, project_id: str, diff_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        diff_id = _identifier(diff_id, "diffId")
        row = self.db.one(
            "SELECT * FROM revision_branch_diffs WHERE id=? AND project_id=?",
            (diff_id, project_id),
        )
        if row is None:
            raise BranchDiffError(
                "branch_diff_diff_unknown",
                "branch diff does not belong to the project",
                status=404,
            )
        document = self._diff_document(row)
        base_reference, base_content = self._snapshot_reference(
            project_id,
            document["baseline"]["snapshotReferenceId"],
        )
        target_reference, target_content = self._snapshot_reference(
            project_id,
            document["target"]["snapshotReferenceId"],
        )
        diff_reference, diff_content = self._diff_reference(
            project_id,
            document["diffArtifact"]["referenceId"],
        )
        if (
            base_reference["artifact"]["digest"] != document["baseline"]["snapshotDigest"]
            or target_reference["artifact"]["digest"] != document["target"]["snapshotDigest"]
            or diff_reference["artifact"]["digest"] != document["diffArtifact"]["digest"]
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "artifact digests do not replay to the stored branch diff",
            )
        expected_diff = canonical_unified_diff(
            base_content,
            target_content,
            document["baseline"]["snapshotDigest"],
            document["target"]["snapshotDigest"],
        )
        if diff_content != expected_diff:
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "stored diff artifact no longer replays from its snapshots",
            )
        normalized_scope = _normalize_scope(
            document["scope"],
            len(base_content),
            document["affectedStoryObjectIds"],
        )
        spans = compute_changed_spans(base_content, target_content, normalized_scope)
        if spans != document["changedSpans"]:
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "stored changed spans do not replay from the sealed snapshots",
            )
        if validate_semantic_diff_summary(document["semanticSummary"]) != document["semanticSummary"]:
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "semantic diff summary failed exact replay",
            )
        candidate = self._version(
            self.db.connection,
            project_id,
            document["target"]["manuscriptVersionId"],
        )
        if (
            candidate["content_digest"] != document["target"]["snapshotDigest"]
            or bool(candidate["accepted"])
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "candidate manuscript materialization drifted from its proposal",
            )
        parent_id = document["parentDiffId"]
        if parent_id is not None:
            parent = self.db.one(
                "SELECT * FROM revision_branch_diffs WHERE id=? AND branch_id=?",
                (parent_id, document["branchId"]),
            )
            if parent is None or self._diff_document(parent)["recordDigest"] != document["parentDiffDigest"]:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "branch diff parent digest does not replay",
                )
        return {
            "schemaVersion": "hapa.revision-branch-diff-replay.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "branchId": document["branchId"],
            "diffId": diff_id,
            "recordDigest": document["recordDigest"],
            "changedSpanCount": len(spans),
            "candidateVersionId": document["target"]["manuscriptVersionId"],
            "valid": True,
            "writePerformed": False,
        }

    def replay_decision(self, project_id: str, decision_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        decision_id = _identifier(decision_id, "decisionId")
        row = self.db.one(
            "SELECT * FROM revision_head_decisions WHERE id=? AND project_id=?",
            (decision_id, project_id),
        )
        if row is None:
            raise BranchDiffError(
                "branch_diff_decision_unknown",
                "accepted-head decision does not belong to the project",
                status=404,
            )
        document = self._decision_document(row)
        authority_binding = document.get("toolAuthority")
        try:
            authority_replay = self.tool_authority.replay(
                authority_binding.get("recordId"), project_id=project_id
            ) if isinstance(authority_binding, Mapping) else {"valid": False}
        except ToolAuthorityError:
            authority_replay = {"valid": False}
        authority_record = authority_replay.get("record", {})
        expected_authority_action = (
            "merge" if document["decision"] == "accept" else "propose"
        )
        if (
            authority_replay.get("valid") is not True
            or authority_record.get("decision") != "allow"
            or authority_record.get("scope") != "accepted-head"
            or authority_record.get("action") != expected_authority_action
            or authority_record.get("policyVersion")
            != authority_binding.get("policyVersion")
            or (
                authority_binding.get("recordDigest") is not None
                and authority_record.get("recordDigest")
                != authority_binding.get("recordDigest")
            )
            or authority_record.get("targetDigest")
            != authority_binding.get("targetDigest")
            or authority_record.get("exactTarget", {}).get("resourceType")
            != "accepted-head"
            or authority_record.get("exactTarget", {}).get("resourceId")
            != decision_id
            or authority_record.get("exactTarget", {}).get("subjectId")
            != document["proposalId"]
            or authority_record.get("exactTarget", {}).get("operation")
            != document["decision"]
            or authority_record.get("exactTarget", {}).get("expectedStateDigest")
            != document["expectedHead"]["manuscriptDigest"]
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "accepted-head decision Tool Authority audit linkage does not replay",
            )
        if document["previousDecisionId"] is not None:
            parent = self.db.one(
                "SELECT * FROM revision_head_decisions WHERE id=? AND project_id=?",
                (document["previousDecisionId"], project_id),
            )
            if (
                parent is None
                or self._decision_document(parent)["recordDigest"]
                != document["previousDecisionDigest"]
            ):
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted-head decision parent digest does not replay",
                )
        if document["proposalType"] == "branch-diff":
            proposal = self.get_diff(project_id, document["proposalId"])
            if proposal is None:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted-head decision branch diff is missing",
                )
            self.replay_diff(project_id, document["proposalId"])
            target = proposal["target"]
        else:
            proposal = self.get_rollback(project_id, document["proposalId"])
            if proposal is None:
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted-head decision rollback proposal is missing",
                )
            target = proposal["target"]
        target_reference, target_content = self._snapshot_reference(
            project_id,
            target["snapshotReferenceId"],
        )
        if (
            target_reference["artifact"]["digest"] != target["snapshotDigest"]
            or digest_text(target_content) != target["snapshotDigest"]
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "accepted-head decision target snapshot does not replay",
            )
        if document["decision"] == "accept":
            resulting = self._version(
                self.db.connection,
                project_id,
                document["resultingHead"]["manuscriptVersionId"],
            )
            if (
                not bool(resulting["accepted"])
                or resulting["parent_version_id"] != document["expectedHead"]["manuscriptVersionId"]
                or resulting["content_digest"] != target["snapshotDigest"]
                or resulting["content_digest"] != document["resultingHead"]["manuscriptDigest"]
                or document["createdManuscriptVersionId"] != resulting["id"]
            ):
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "accepted manuscript materialization does not replay from the human decision",
                )
        elif (
            document["resultingHead"] != document["expectedHead"]
            or document["createdManuscriptVersionId"] is not None
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "rejected decision incorrectly claims an accepted-head change",
            )
        return {
            "schemaVersion": "hapa.revision-head-decision-replay.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "decisionId": decision_id,
            "recordDigest": document["recordDigest"],
            "decision": document["decision"],
            "resultingHead": document["resultingHead"],
            "valid": True,
            "writePerformed": False,
        }

    def _replay_lineage_events(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT * FROM revision_branch_lineage_events
               WHERE project_id=? ORDER BY sequence""",
            (project_id,),
        )
        previous_id: str | None = None
        previous_digest: str | None = None
        documents: list[dict[str, Any]] = []
        for expected_sequence, row in enumerate(rows, start=1):
            document = self._stored_document(row, EVENT_SCHEMA_VERSION, "lineage event")
            payload = json_load(row["payload_json"], None)
            if (
                document.get("eventId") != row["id"]
                or document.get("projectId") != project_id
                or document.get("branchId") != row["branch_id"]
                or document.get("sequence") != expected_sequence
                or row["sequence"] != expected_sequence
                or document.get("previousEventId") != previous_id
                or row["previous_event_id"] != previous_id
                or document.get("previousEventDigest") != previous_digest
                or row["previous_event_digest"] != previous_digest
                or document.get("eventType") != row["event_type"]
                or document.get("aggregateId") != row["aggregate_id"]
                or document.get("payload") != payload
                or document.get("payloadDigest") != _digest_document(payload or {})
                or row["payload_digest"] != document.get("payloadDigest")
                or document.get("actorId") != row["actor_id"]
                or document.get("createdAt") != row["created_at"]
                or (payload or {}).get("contentInline") is not False
            ):
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "revision branch lineage event chain does not replay",
                )
            documents.append(document)
            previous_id = document["eventId"]
            previous_digest = document["recordDigest"]
        return documents

    def replay_branch(self, project_id: str, branch_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        branch_id = _identifier(branch_id, "branchId")
        row = self.db.one(
            "SELECT * FROM revision_branches WHERE id=? AND project_id=?",
            (branch_id, project_id),
        )
        if row is None:
            raise BranchDiffError(
                "branch_diff_branch_unknown",
                "branch does not belong to the project",
                status=404,
            )
        branch = self._branch_document(row)
        version = self._version(
            self.db.connection,
            project_id,
            branch["baseline"]["manuscriptVersionId"],
        )
        reference, content = self._snapshot_reference(
            project_id,
            branch["baseline"]["snapshotReferenceId"],
        )
        if (
            version["content_digest"] != branch["baseline"]["manuscriptDigest"]
            or reference["artifact"]["digest"] != branch["baseline"]["snapshotDigest"]
            or digest_text(content) != branch["baseline"]["manuscriptDigest"]
        ):
            raise BranchDiffError(
                "branch_diff_replay_mismatch",
                "immutable branch baseline does not replay",
            )
        documents = self._ordered_branch_diff_documents(branch_id)
        previous_id: str | None = None
        previous_digest: str | None = None
        for document in documents:
            if (
                document["parentDiffId"] != previous_id
                or document["parentDiffDigest"] != previous_digest
            ):
                raise BranchDiffError(
                    "branch_diff_replay_mismatch",
                    "branch diff chain is not linear",
                )
            self.replay_diff(project_id, document["diffId"])
            previous_id = document["diffId"]
            previous_digest = document["recordDigest"]
        events = self._replay_lineage_events(project_id)
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "branchId": branch_id,
            "branchRecordDigest": branch["recordDigest"],
            "diffCount": len(documents),
            "terminalDiffId": previous_id,
            "terminalDiffDigest": previous_digest,
            "projectLineageEventCount": len(events),
            "valid": True,
            "writePerformed": False,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise BranchDiffError(
                "branch_diff_project_unknown",
                "project does not exist",
                status=404,
            )
        errors: list[dict[str, str]] = []
        branch_rows = self.db.all(
            "SELECT id FROM revision_branches WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        diff_count = 0
        for row in branch_rows:
            try:
                replay = self.replay_branch(project_id, row["id"])
                diff_count += replay["diffCount"]
            except BranchDiffError as error:
                errors.append({"aggregateType": "branch", "aggregateId": row["id"], "code": error.code, "error": str(error)})
        rollback_rows = self.db.all(
            "SELECT * FROM revision_rollback_proposals WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        for row in rollback_rows:
            try:
                proposal = self._rollback_document(row)
                version = self._version(
                    self.db.connection,
                    project_id,
                    proposal["target"]["manuscriptVersionId"],
                )
                reference, content = self._snapshot_reference(
                    project_id,
                    proposal["target"]["snapshotReferenceId"],
                )
                if (
                    not bool(version["accepted"])
                    or version["content_digest"] != proposal["target"]["manuscriptDigest"]
                    or reference["artifact"]["digest"] != proposal["target"]["snapshotDigest"]
                    or digest_text(content) != proposal["target"]["snapshotDigest"]
                ):
                    raise BranchDiffError(
                        "branch_diff_replay_mismatch",
                        "rollback proposal target does not replay",
                    )
            except BranchDiffError as error:
                errors.append({"aggregateType": "rollback", "aggregateId": row["id"], "code": error.code, "error": str(error)})
        decision_rows = self.db.all(
            "SELECT id FROM revision_head_decisions WHERE project_id=? ORDER BY sequence",
            (project_id,),
        )
        for row in decision_rows:
            try:
                self.replay_decision(project_id, row["id"])
            except BranchDiffError as error:
                errors.append({"aggregateType": "head-decision", "aggregateId": row["id"], "code": error.code, "error": str(error)})
        try:
            events = self._replay_lineage_events(project_id)
        except BranchDiffError as error:
            events = []
            errors.append({"aggregateType": "lineage", "aggregateId": project_id, "code": error.code, "error": str(error)})
        try:
            head = self._current_head(self.db.connection, project_id)
        except BranchDiffError as error:
            head = None
            errors.append({"aggregateType": "accepted-head", "aggregateId": project_id, "code": error.code, "error": str(error)})
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "valid": not errors,
            "branchCount": len(branch_rows),
            "diffCount": diff_count,
            "rollbackProposalCount": len(rollback_rows),
            "decisionCount": len(decision_rows),
            "lineageEventCount": len(events),
            "acceptedHead": head,
            "errors": errors,
            "writePerformed": False,
        }
