from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import ContentArtifactStore
from .branch_diff import BranchDiffError, BranchDiffStore, canonical_unified_diff
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .hierarchy import HierarchyError, HierarchyStore
from .narrative_threads import NarrativeThreadError, NarrativeThreadStore
from .revision_passes import NEVER_AUTHORIZED_OPERATIONS


STORE_VERSION = "hapa-patch-preview-store/1.0.0"
CREATE_REQUEST_SCHEMA_VERSION = "hapa.patch-preview-create-request.v1"
REVISION_REQUEST_SCHEMA_VERSION = "hapa.patch-preview-revision-request.v1"
OPERATION_SCHEMA_VERSION = "hapa.patch-preview-operation.v1"
REVISION_SCHEMA_VERSION = "hapa.patch-preview-revision.v1"
IMPACT_SCHEMA_VERSION = "hapa.patch-preview-impact-graph.v1"
PREVIEW_SCHEMA_VERSION = "hapa.patch-preview.v1"
TEMPLATE_SCHEMA_VERSION = "hapa.patch-preview-template.v1"
REPLAY_SCHEMA_VERSION = "hapa.patch-preview-replay.v1"

AUTHORITY = {
    "scope": "proposal-preview-and-future-trial-handoff-only",
    "proposalOnly": True,
    "humanEditableByAppend": True,
    "humanDecisionRequired": True,
    "trialCreated": False,
    "applyAllowed": False,
    "manuscriptMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "hierarchyMutationPerformed": False,
    "threadMutationPerformed": False,
    "timelineMutationPerformed": False,
    "knowledgeStateMutationPerformed": False,
    "worldStateMutationPerformed": False,
    "continuityMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInference": "not-invoked",
    "avatarParticipation": "not-invoked",
}

TRUTH_BOUNDARY = (
    "Impacts are independently derived from exact source, hierarchy, Story Object, thread, "
    "and accepted-head state dependencies. Candidate continuity is unknown until separately "
    "analyzed; declared BranchDiff effects remain declared-only evidence."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_RESERVED_PATH_SEGMENTS = frozenset(
    {
        "accepted", "acceptedHead", "actorId", "authority", "canon", "canonical",
        "canonStatus", "createdAt", "currentRevisionId", "decisionState", "id",
        "manuscriptVersionId", "projectId", "recordDigest", "revisionId", "truthStatus",
    }
)
_MAX_OPERATIONS = 1024
_MAX_TEXT = 8_000
_MAX_VALUE_BYTES = 64 * 1024
_MAX_VALUE_DEPTH = 16
_MAX_VALUE_ITEMS = 2_000


class PatchPreviewError(ValueError):
    """A patch preview violated its closed, proposal-only contract."""

    def __init__(self, code: str, message: str, *, status: int = 409, details: Mapping[str, Any] | None = None):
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
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise PatchPreviewError(
            "patch_preview_input_invalid",
            f"{label} is not a safe identifier",
            status=400,
            details={"field": label},
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise PatchPreviewError(
            "patch_preview_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
            details={"field": label},
        )
    return value


def _text(value: Any, label: str, *, maximum: int = _MAX_TEXT, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise PatchPreviewError(
            "patch_preview_input_invalid", f"{label} must be text", status=400,
            details={"field": label},
        )
    result = value.strip()
    if (not allow_empty and not result) or len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise PatchPreviewError(
            "patch_preview_input_invalid", f"{label} exceeds its bounded text contract", status=400,
            details={"field": label},
        )
    return result


def _human_actor(value: Any) -> str:
    actor = _identifier(value, "actorId")
    if actor != "human" and not actor.startswith("human:"):
        raise PatchPreviewError(
            "patch_preview_human_authority_required",
            "patch preview creation and revision require an authenticated human actor",
            status=403,
        )
    return actor


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise PatchPreviewError(
            "patch_preview_input_invalid", f"{label} must be one JSON object", status=400,
            details={"field": label},
        )
    unknown = sorted(set(value) - fields)
    missing = sorted(fields - set(value))
    if unknown or missing:
        raise PatchPreviewError(
            "patch_preview_input_invalid",
            f"{label} must use its closed schema",
            status=400,
            details={"field": label, "unsupportedFields": unknown, "missingFields": missing},
        )
    return _copy(dict(value))


def _validate_json_value(value: Any, *, depth: int = 0, item_count: list[int] | None = None) -> Any:
    if item_count is None:
        item_count = [0]
    if depth > _MAX_VALUE_DEPTH:
        raise PatchPreviewError(
            "patch_preview_story_state_invalid", "proposedValue exceeds the maximum nesting depth", status=400,
        )
    item_count[0] += 1
    if item_count[0] > _MAX_VALUE_ITEMS:
        raise PatchPreviewError(
            "patch_preview_story_state_invalid", "proposedValue contains too many items", status=400,
        )
    if value is None or isinstance(value, (str, bool, int)):
        checked = value
    elif isinstance(value, float):
        if value != value or value in {float("inf"), float("-inf")}:
            raise PatchPreviewError(
                "patch_preview_story_state_invalid", "proposedValue cannot contain non-finite numbers", status=400,
            )
        checked = value
    elif isinstance(value, list):
        checked = [_validate_json_value(item, depth=depth + 1, item_count=item_count) for item in value]
    elif isinstance(value, Mapping):
        checked = {}
        for raw_key, raw_value in value.items():
            if not isinstance(raw_key, str) or not raw_key or len(raw_key) > 128:
                raise PatchPreviewError(
                    "patch_preview_story_state_invalid", "proposedValue object keys must be bounded text", status=400,
                )
            checked[raw_key] = _validate_json_value(raw_value, depth=depth + 1, item_count=item_count)
    else:
        raise PatchPreviewError(
            "patch_preview_story_state_invalid", "proposedValue must be JSON-compatible", status=400,
        )
    if len(json_dump(checked).encode("utf-8")) > _MAX_VALUE_BYTES:
        raise PatchPreviewError(
            "patch_preview_story_state_invalid", "proposedValue exceeds the 64 KiB limit", status=413,
        )
    return checked


def _validate_path(value: Any) -> tuple[str, list[str]]:
    path = _text(value, "operations[].path", maximum=1_000)
    if not path.startswith("/payload/"):
        raise PatchPreviewError(
            "patch_preview_forbidden_operation",
            "story-state operations may target only a field below /payload/",
            status=403,
            details={"path": path},
        )
    raw_segments = path.split("/")[2:]
    if not raw_segments or any(not _PATH_SEGMENT_RE.fullmatch(segment) for segment in raw_segments):
        raise PatchPreviewError(
            "patch_preview_story_state_invalid", "story-state path segments are invalid", status=400,
            details={"path": path},
        )
    if any(segment in _RESERVED_PATH_SEGMENTS for segment in raw_segments):
        raise PatchPreviewError(
            "patch_preview_forbidden_operation",
            "story-state operations cannot alter identity, authority, truth, canon, or accepted-head fields",
            status=403,
            details={"path": path},
        )
    return path, raw_segments


def _path_value(payload: Any, segments: Sequence[str]) -> tuple[bool, Any]:
    current = payload
    for segment in segments:
        if not isinstance(current, Mapping) or segment not in current:
            return False, None
        current = current[segment]
    return True, _copy(current)


def _ranges_overlap(start: int, end: int, other_start: int, other_end: int) -> bool:
    if start == end:
        return other_start <= start <= other_end
    if other_start == other_end:
        return start <= other_start <= end
    return start < other_end and other_start < end


def _story_revision_digest(row: Mapping[str, Any]) -> str:
    return _digest_document(
        {
            key: row.get(key)
            for key in (
                "id", "story_object_id", "revision_number", "parent_revision_id",
                "payload_json", "source_refs_json", "truth_status", "confidence",
                "derived_by", "actor_id", "created_at",
            )
        }
    )


def _table_exists(db: Database, table: str) -> bool:
    return db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)) is not None


class PatchPreviewStore:
    """Append-only, exact-diff patch previews with no apply or acceptance path."""

    def __init__(self, db: Database, branch_store: BranchDiffStore | None = None):
        self.db = db
        self.branches = branch_store or BranchDiffStore(db, ContentArtifactStore(db))
        self.hierarchies = HierarchyStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS patch_preview_proposals (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_id TEXT NOT NULL REFERENCES revision_branches(id),
              diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              diff_record_digest TEXT NOT NULL CHECK(length(diff_record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,diff_id,id)
            );
            CREATE INDEX IF NOT EXISTS idx_patch_preview_proposals_project
              ON patch_preview_proposals(project_id,created_at,id);

            CREATE TABLE IF NOT EXISTS patch_preview_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              revision_id TEXT NOT NULL UNIQUE,
              proposal_id TEXT NOT NULL REFERENCES patch_preview_proposals(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES patch_preview_revisions(revision_id),
              parent_record_digest TEXT,
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(proposal_id,revision_number),
              UNIQUE(proposal_id,request_id),
              UNIQUE(proposal_id,idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_patch_preview_revision_tail
              ON patch_preview_revisions(proposal_id,revision_number DESC);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_patch_preview_revision_root
              ON patch_preview_revisions(proposal_id) WHERE parent_revision_id IS NULL;

            CREATE TRIGGER IF NOT EXISTS patch_preview_proposals_no_update
            BEFORE UPDATE ON patch_preview_proposals
            BEGIN SELECT RAISE(ABORT,'Patch preview proposal identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS patch_preview_proposals_no_delete
            BEFORE DELETE ON patch_preview_proposals
            BEGIN SELECT RAISE(ABORT,'Patch preview proposal identities are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS patch_preview_revisions_no_update
            BEFORE UPDATE ON patch_preview_revisions
            BEGIN SELECT RAISE(ABORT,'Patch preview revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS patch_preview_revisions_no_delete
            BEFORE DELETE ON patch_preview_revisions
            BEGIN SELECT RAISE(ABORT,'Patch preview revisions are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _project(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if project is None:
            raise PatchPreviewError(
                "patch_preview_project_unknown", "project does not exist", status=404,
            )
        return project

    def _current_head(self, project_id: str) -> dict[str, str]:
        project = self._project(project_id)
        version_id = project.get("current_manuscript_version_id")
        if not version_id:
            raise PatchPreviewError(
                "patch_preview_head_unavailable", "project has no accepted manuscript head", status=409,
            )
        version = self.db.one(
            "SELECT id,content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if version is None or digest_text(version["content"]) != version["content_digest"]:
            raise PatchPreviewError(
                "patch_preview_source_tampered", "accepted manuscript head failed digest verification",
            )
        return {"manuscriptVersionId": version["id"], "manuscriptDigest": version["content_digest"]}

    def _diff(self, project_id: str, diff_id: str) -> dict[str, Any]:
        diff_id = _identifier(diff_id, "diffId")
        item = self.branches.get_diff(project_id, diff_id)
        if item is None:
            raise PatchPreviewError(
                "patch_preview_diff_unknown", "branch diff does not belong to the project", status=404,
            )
        try:
            self.branches.replay_diff(project_id, diff_id)
        except BranchDiffError as error:
            raise PatchPreviewError(
                "patch_preview_diff_invalid", f"branch diff failed exact replay: {error}",
                details={"branchDiffCode": error.code},
            ) from error
        return item

    @staticmethod
    def _assert_fresh_head(diff: Mapping[str, Any], current_head: Mapping[str, Any], expected_version: str, expected_digest: str) -> None:
        expected = {
            "manuscriptVersionId": _identifier(expected_version, "expectedHeadVersionId"),
            "manuscriptDigest": _digest(expected_digest, "expectedHeadDigest"),
        }
        if expected != diff["acceptedHeadBinding"] or current_head != expected:
            raise PatchPreviewError(
                "patch_preview_stale_head",
                "patch preview must bind the exact current accepted head and exact BranchDiff head binding",
                status=409,
                details={
                    "expectedHead": expected,
                    "diffHead": _copy(diff["acceptedHeadBinding"]),
                    "currentHead": _copy(current_head),
                },
            )

    def _story_rows(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            """SELECT o.id AS story_object_id,o.object_type,o.stable_key,o.current_revision_id,
                      r.id,r.revision_number,r.parent_revision_id,r.payload_json,r.source_refs_json,
                      r.truth_status,r.confidence,r.derived_by,r.actor_id,r.created_at
               FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=? ORDER BY o.object_type,o.stable_key,o.id""",
            (project_id,),
        )

    def _story_binding(self, project_id: str, story_object_id: str) -> dict[str, Any]:
        story_object_id = _identifier(story_object_id, "storyObjectId")
        row = self.db.one(
            """SELECT o.id AS story_object_id,o.object_type,o.stable_key,o.current_revision_id,
                      r.id,r.revision_number,r.parent_revision_id,r.payload_json,r.source_refs_json,
                      r.truth_status,r.confidence,r.derived_by,r.actor_id,r.created_at
               FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=? AND o.id=?""",
            (project_id, story_object_id),
        )
        if row is None:
            raise PatchPreviewError(
                "patch_preview_story_object_unknown",
                "story object does not belong to the project",
                status=404,
                details={"storyObjectId": story_object_id},
            )
        payload = json_load(row["payload_json"], None)
        refs = json_load(row["source_refs_json"], None)
        if not isinstance(payload, dict) or not isinstance(refs, list):
            raise PatchPreviewError(
                "patch_preview_source_tampered", "story object revision JSON is invalid",
                details={"storyObjectId": story_object_id},
            )
        return {
            "storyObjectId": story_object_id,
            "objectType": row["object_type"],
            "stableKey": row["stable_key"],
            "revisionId": row["id"],
            "revisionNumber": row["revision_number"],
            "revisionDigest": _story_revision_digest(row),
            "payload": payload,
            "sourceRefs": refs,
            "truthStatus": row["truth_status"],
        }

    def template(self, project_id: str, diff_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        diff = self._diff(project_id, diff_id)
        current_head = self._current_head(project_id)
        stale = current_head != diff["acceptedHeadBinding"]
        story_objects = [
            self._story_binding(project_id, story_object_id)
            for story_object_id in diff["affectedStoryObjectIds"]
        ]
        operations = [
            {
                "schemaVersion": OPERATION_SCHEMA_VERSION,
                "operationId": f"op-{span['spanId']}",
                "kind": "prose-span",
                "spanId": span["spanId"],
                "selected": True,
                "rationale": "Include this exact BranchDiff span in the future trial handoff.",
            }
            for span in diff["changedSpans"]
        ]
        return {
            "schemaVersion": TEMPLATE_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "branchId": diff["branchId"],
            "diffId": diff["diffId"],
            "diffRecordDigest": diff["recordDigest"],
            "acceptedHeadBinding": _copy(diff["acceptedHeadBinding"]),
            "currentAcceptedHead": current_head,
            "staleHead": stale,
            "defaultTitle": diff["semanticSummary"]["summary"],
            "defaultRationale": "Human review of exact diff impact before any future bounded trial.",
            "operations": operations,
            "affectedStoryObjects": story_objects,
            "forbiddenOperations": sorted(NEVER_AUTHORIZED_OPERATIONS),
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def _validate_operations(
        self,
        project_id: str,
        diff: Mapping[str, Any],
        value: Any,
    ) -> list[dict[str, Any]]:
        if (
            not isinstance(value, Sequence)
            or isinstance(value, (str, bytes, bytearray))
            or not value
            or len(value) > _MAX_OPERATIONS
        ):
            raise PatchPreviewError(
                "patch_preview_input_invalid",
                f"operations must contain 1 to {_MAX_OPERATIONS} closed operations",
                status=400,
            )
        spans = {item["spanId"]: item for item in diff["changedSpans"]}
        seen_ids: set[str] = set()
        seen_spans: set[str] = set()
        story_paths: list[tuple[str, str]] = []
        result: list[dict[str, Any]] = []
        for index, raw in enumerate(value):
            if not isinstance(raw, Mapping):
                raise PatchPreviewError(
                    "patch_preview_input_invalid", f"operations[{index}] must be one JSON object", status=400,
                )
            kind = raw.get("kind")
            if kind in NEVER_AUTHORIZED_OPERATIONS or kind not in {"prose-span", "story-state"}:
                raise PatchPreviewError(
                    "patch_preview_forbidden_operation",
                    "operation kind is outside the proposal-only patch-preview authority",
                    status=403,
                    details={"operationIndex": index, "operationKind": kind},
                )
            if kind == "prose-span":
                item = _closed(
                    raw,
                    {"schemaVersion", "operationId", "kind", "spanId", "selected", "rationale"},
                    f"operations[{index}]",
                )
                span_id = _identifier(item["spanId"], f"operations[{index}].spanId")
                span = spans.get(span_id)
                if span is None:
                    raise PatchPreviewError(
                        "patch_preview_scope_invalid",
                        "prose-span operation does not bind an exact changed span",
                        status=400,
                        details={"spanId": span_id},
                    )
                if span_id in seen_spans:
                    raise PatchPreviewError(
                        "patch_preview_overlap_forbidden",
                        "each exact changed span must appear once",
                        status=409,
                        details={"spanId": span_id},
                    )
                seen_spans.add(span_id)
                expanded = {
                    "schemaVersion": OPERATION_SCHEMA_VERSION,
                    "operationId": _identifier(item["operationId"], f"operations[{index}].operationId"),
                    "kind": "prose-span",
                    "selected": item["selected"],
                    "rationale": _text(item["rationale"], f"operations[{index}].rationale", maximum=2_000),
                    "sourceBinding": {
                        "spanId": span_id,
                        "operation": span["operation"],
                        "baseStartOffset": span["baseStartOffset"],
                        "baseEndOffset": span["baseEndOffset"],
                        "targetStartOffset": span["targetStartOffset"],
                        "targetEndOffset": span["targetEndOffset"],
                        "beforeDigest": span["beforeDigest"],
                        "afterDigest": span["afterDigest"],
                        "scopeIds": _copy(span["scopeIds"]),
                    },
                }
            else:
                item = _closed(
                    raw,
                    {
                        "schemaVersion", "operationId", "kind", "storyObjectId",
                        "expectedRevisionId", "expectedRevisionDigest", "path",
                        "proposedValue", "selected", "rationale",
                    },
                    f"operations[{index}]",
                )
                story_object_id = _identifier(item["storyObjectId"], f"operations[{index}].storyObjectId")
                if story_object_id not in set(diff["affectedStoryObjectIds"]):
                    raise PatchPreviewError(
                        "patch_preview_scope_invalid",
                        "story-state operation must target a project-owned object in the exact BranchDiff scope",
                        status=403,
                        details={"storyObjectId": story_object_id},
                    )
                binding = self._story_binding(project_id, story_object_id)
                expected_revision_id = _identifier(
                    item["expectedRevisionId"], f"operations[{index}].expectedRevisionId"
                )
                expected_revision_digest = _digest(
                    item["expectedRevisionDigest"], f"operations[{index}].expectedRevisionDigest"
                )
                if (
                    binding["revisionId"] != expected_revision_id
                    or binding["revisionDigest"] != expected_revision_digest
                ):
                    raise PatchPreviewError(
                        "patch_preview_story_state_stale",
                        "story-state operation does not bind the exact current Story Object revision",
                        status=409,
                        details={"storyObjectId": story_object_id},
                    )
                path, segments = _validate_path(item["path"])
                story_paths.append((story_object_id, path))
                exists, current_value = _path_value(binding["payload"], segments)
                proposed_value = _validate_json_value(item["proposedValue"])
                expanded = {
                    "schemaVersion": OPERATION_SCHEMA_VERSION,
                    "operationId": _identifier(item["operationId"], f"operations[{index}].operationId"),
                    "kind": "story-state",
                    "selected": item["selected"],
                    "rationale": _text(item["rationale"], f"operations[{index}].rationale", maximum=2_000),
                    "storyObjectBinding": {
                        "storyObjectId": story_object_id,
                        "objectType": binding["objectType"],
                        "revisionId": binding["revisionId"],
                        "revisionNumber": binding["revisionNumber"],
                        "revisionDigest": binding["revisionDigest"],
                    },
                    "path": path,
                    "currentValueExists": exists,
                    "currentValueDigest": _digest_document(current_value),
                    "proposedValue": proposed_value,
                    "proposedValueDigest": _digest_document(proposed_value),
                }
            if item.get("schemaVersion") != OPERATION_SCHEMA_VERSION:
                raise PatchPreviewError(
                    "patch_preview_input_invalid",
                    f"operations[{index}].schemaVersion is unsupported",
                    status=400,
                )
            if not isinstance(expanded["selected"], bool):
                raise PatchPreviewError(
                    "patch_preview_input_invalid", f"operations[{index}].selected must be boolean", status=400,
                )
            operation_id = expanded["operationId"]
            if operation_id in seen_ids:
                raise PatchPreviewError(
                    "patch_preview_overlap_forbidden", "operationId values must be unique", status=409,
                    details={"operationId": operation_id},
                )
            seen_ids.add(operation_id)
            result.append(expanded)
        missing_spans = sorted(set(spans) - seen_spans)
        if missing_spans:
            raise PatchPreviewError(
                "patch_preview_hidden_span_forbidden",
                "every exact BranchDiff changed span must remain visible as one selected or excluded operation",
                status=409,
                details={"missingSpanIds": missing_spans},
            )
        for index, (object_id, path) in enumerate(story_paths):
            for other_object, other_path in story_paths[index + 1:]:
                if object_id == other_object and (
                    path == other_path or path.startswith(other_path + "/") or other_path.startswith(path + "/")
                ):
                    raise PatchPreviewError(
                        "patch_preview_overlap_forbidden",
                        "story-state paths cannot duplicate or contain one another",
                        status=409,
                        details={"storyObjectId": object_id, "paths": sorted({path, other_path})},
                    )
        return sorted(result, key=lambda item: item["operationId"])

    def _hierarchy(self, project_id: str, version_id: str) -> dict[str, Any]:
        try:
            hierarchy = self.hierarchies.inspect(project_id, version_id)
        except (HierarchyError, KeyError, ValueError) as error:
            raise PatchPreviewError(
                "patch_preview_hierarchy_unavailable",
                "exact manuscript hierarchy is unavailable for patch impact derivation",
                details={"manuscriptVersionId": version_id},
            ) from error
        return hierarchy

    @staticmethod
    def _impacted_units(
        hierarchy: Mapping[str, Any],
        spans: Sequence[Mapping[str, Any]],
        prefix: str,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for unit in hierarchy.get("units", []):
            matching = []
            for span in spans:
                start = int(span[f"{prefix}StartOffset"])
                end = int(span[f"{prefix}EndOffset"])
                if _ranges_overlap(start, end, int(unit["startOffset"]), int(unit["endOffset"])):
                    matching.append(span["spanId"])
            if matching:
                items.append(
                    {
                        "unitId": unit["unitId"],
                        "unitType": unit["type"],
                        "title": unit.get("title") or unit["type"],
                        "startOffset": unit["startOffset"],
                        "endOffset": unit["endOffset"],
                        "contentDigest": unit["contentDigest"],
                        "sourceChunkIds": _copy(unit.get("sourceChunkIds", [])),
                        "spanIds": sorted(matching),
                    }
                )
        return sorted(items, key=lambda item: (item["startOffset"], item["endOffset"], item["unitId"]))

    @staticmethod
    def _source_ref_chunks(refs: Sequence[Mapping[str, Any]]) -> set[str]:
        return {
            str(item["chunkId"])
            for item in refs
            if isinstance(item, Mapping) and isinstance(item.get("chunkId"), str)
        }

    @staticmethod
    def _story_impact_entry(row: Mapping[str, Any], reasons: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        payload = json_load(row["payload_json"], {})
        label = payload.get("name") or payload.get("title") or row["stable_key"]
        return {
            "itemId": row["story_object_id"],
            "itemType": row["object_type"],
            "label": str(label),
            "recordId": row["id"],
            "recordDigest": _story_revision_digest(row),
            "truthStatus": row["truth_status"],
            "reasons": _copy(list(reasons)),
        }

    @staticmethod
    def _scan_dependency(
        value: Any,
        tokens: set[str],
        spans: Sequence[Mapping[str, Any]],
        manuscript_version_id: str,
    ) -> tuple[set[str], list[dict[str, Any]]]:
        matched: set[str] = set()
        matched_spans: list[dict[str, Any]] = []

        def visit(item: Any) -> None:
            if isinstance(item, Mapping):
                start = item.get("startOffset")
                end = item.get("endOffset")
                version = item.get("manuscriptVersionId")
                if (
                    isinstance(start, int) and not isinstance(start, bool)
                    and isinstance(end, int) and not isinstance(end, bool)
                    and (version is None or version == manuscript_version_id)
                ):
                    for span in spans:
                        if _ranges_overlap(
                            start, end,
                            int(span["baseStartOffset"]), int(span["baseEndOffset"]),
                        ):
                            matched_spans.append(
                                {"spanId": span["spanId"], "startOffset": start, "endOffset": end}
                            )
                for key, nested in item.items():
                    if isinstance(key, str) and key in tokens:
                        matched.add(key)
                    visit(nested)
            elif isinstance(item, list):
                for nested in item:
                    visit(nested)
            elif isinstance(item, str) and item in tokens:
                matched.add(item)

        visit(value)
        unique_spans = {
            (item["spanId"], item["startOffset"], item["endOffset"]): item
            for item in matched_spans
        }
        return matched, [unique_spans[key] for key in sorted(unique_spans)]

    def _model_impacts(
        self,
        *,
        project_id: str,
        version_id: str,
        revision_table: str,
        ticket_table: str | None,
        category: str,
        item_type: str,
        tokens: set[str],
        spans: Sequence[Mapping[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        if not _table_exists(self.db, revision_table):
            return [], {
                "category": category,
                "status": "not-initialized",
                "candidateValidation": "not-performed",
                "detail": f"{category} store is not initialized; absence is not a safety finding.",
            }
        rows = self.db.all(
            f"""SELECT r.* FROM {revision_table} r
                WHERE r.project_id=? AND r.manuscript_version_id=?
                AND NOT EXISTS(
                  SELECT 1 FROM {revision_table} newer
                  WHERE newer.model_id=r.model_id AND newer.sequence>r.sequence
                )
                ORDER BY r.model_id,r.sequence""",
            (project_id, version_id),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            record = json_load(row.get("record_json"), None)
            if not isinstance(record, dict) or record.get("recordDigest") != row.get("record_digest"):
                raise PatchPreviewError(
                    "patch_preview_state_source_invalid",
                    f"{category} revision failed stored record verification",
                    details={"revisionId": row.get("revision_id")},
                )
            matched, source_spans = self._scan_dependency(record, tokens, spans, version_id)
            reasons = []
            if matched:
                reasons.append({"code": "exact-dependency-id", "ids": sorted(matched)})
            if source_spans:
                reasons.append({"code": "exact-source-overlap", "spans": source_spans})
            if not reasons:
                reasons.append(
                    {
                        "code": "accepted-head-bound-review",
                        "detail": "The state revision is bound to the changed accepted head but exposes no narrower dependency match.",
                    }
                )
            items.append(
                {
                    "itemId": row["revision_id"],
                    "itemType": item_type,
                    "label": f"{row['model_id']} · revision {row['sequence']}",
                    "recordId": row["revision_id"],
                    "recordDigest": row["record_digest"],
                    "modelId": row["model_id"],
                    "manuscriptVersionId": row["manuscript_version_id"],
                    "impactClass": "verified-direct" if (matched or source_spans) else "accepted-head-bound-review",
                    "reasons": reasons,
                }
            )
            if ticket_table and _table_exists(self.db, ticket_table):
                ticket_rows = self.db.all(
                    f"SELECT * FROM {ticket_table} WHERE model_revision_id=? ORDER BY id",
                    (row["revision_id"],),
                )
                for ticket_row in ticket_rows:
                    ticket = json_load(ticket_row.get("record_json"), None)
                    ticket_digest = ticket_row.get("ticket_digest")
                    if not isinstance(ticket, dict) or not isinstance(ticket_digest, str):
                        raise PatchPreviewError(
                            "patch_preview_state_source_invalid",
                            f"{category} ticket failed stored record verification",
                            details={"ticketId": ticket_row.get("id")},
                        )
                    ticket_matches, ticket_spans = self._scan_dependency(ticket, tokens, spans, version_id)
                    items.append(
                        {
                            "itemId": ticket_row["id"],
                            "itemType": f"{item_type}-ticket",
                            "label": f"{ticket.get('domain') or ticket.get('conflictType') or 'state'} ticket",
                            "recordId": ticket_row["id"],
                            "recordDigest": ticket_digest,
                            "modelId": row["model_id"],
                            "manuscriptVersionId": row["manuscript_version_id"],
                            "impactClass": "verified-direct" if (ticket_matches or ticket_spans) else "model-bound-review",
                            "reasons": (
                                ([{"code": "exact-dependency-id", "ids": sorted(ticket_matches)}] if ticket_matches else [])
                                + ([{"code": "exact-source-overlap", "spans": ticket_spans}] if ticket_spans else [])
                                + ([{"code": "model-bound-review", "modelRevisionId": row["revision_id"]}]
                                   if not ticket_matches and not ticket_spans else [])
                            ),
                        }
                    )
        status = "complete-for-bound-baseline" if rows else "no-bound-model-for-baseline"
        return items, {
            "category": category,
            "status": status,
            "boundManuscriptVersionId": version_id,
            "revisionCount": len(rows),
            "candidateValidation": "not-performed",
            "detail": "Candidate state is unknown; entries are baseline dependency risks only.",
        }

    def _impact_snapshot(
        self,
        project_id: str,
        proposal_id: str,
        diff: Mapping[str, Any],
        operations: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        base_hierarchy = self._hierarchy(project_id, diff["baseline"]["manuscriptVersionId"])
        target_hierarchy = self._hierarchy(project_id, diff["target"]["manuscriptVersionId"])
        base_units = self._impacted_units(base_hierarchy, diff["changedSpans"], "base")
        target_units = self._impacted_units(target_hierarchy, diff["changedSpans"], "target")
        impacted_chunk_ids = {
            chunk_id for unit in base_units for chunk_id in unit.get("sourceChunkIds", [])
        }
        story_rows = self._story_rows(project_id)
        declared = set(diff["affectedStoryObjectIds"])
        reasons_by_object: dict[str, list[dict[str, Any]]] = {}
        for row in story_rows:
            reasons: list[dict[str, Any]] = []
            if row["story_object_id"] in declared:
                reasons.append({"code": "declared-branch-scope", "evidenceClass": "declared-only"})
            refs = json_load(row["source_refs_json"], [])
            matching_chunks = sorted(self._source_ref_chunks(refs) & impacted_chunk_ids)
            if matching_chunks:
                reasons.append(
                    {"code": "exact-source-chunk-overlap", "evidenceClass": "verified-direct", "chunkIds": matching_chunks}
                )
            if reasons:
                reasons_by_object[row["story_object_id"]] = reasons

        if reasons_by_object:
            edges = self.db.all(
                """SELECT id,source_object_id,target_object_id,relationship
                   FROM story_edges WHERE project_id=? AND status='active' ORDER BY id""",
                (project_id,),
            )
            direct = set(reasons_by_object)
            for edge in edges:
                source, target = edge["source_object_id"], edge["target_object_id"]
                if source in direct and target not in reasons_by_object:
                    reasons_by_object[target] = [{
                        "code": "active-story-edge-dependency", "evidenceClass": "dependency-projected",
                        "edgeId": edge["id"], "relationship": edge["relationship"], "fromStoryObjectId": source,
                    }]
                elif target in direct and source not in reasons_by_object:
                    reasons_by_object[source] = [{
                        "code": "active-story-edge-dependency", "evidenceClass": "dependency-projected",
                        "edgeId": edge["id"], "relationship": edge["relationship"], "fromStoryObjectId": target,
                    }]

        story_impacts = [
            self._story_impact_entry(row, reasons_by_object[row["story_object_id"]])
            for row in story_rows
            if row["story_object_id"] in reasons_by_object
        ]
        characters = [item for item in story_impacts if item["itemType"] == "character"]
        scenes = [item for item in story_impacts if item["itemType"] == "scene"]

        threads: list[dict[str, Any]] = []
        thread_coverage: dict[str, Any]
        if not _table_exists(self.db, "narrative_thread_records"):
            thread_coverage = {
                "category": "threads", "status": "not-initialized",
                "detail": "Narrative thread ledger is not initialized; absence is not a closed-loop proof.",
            }
        else:
            try:
                projection = NarrativeThreadStore(self.db).projection(project_id)
            except NarrativeThreadError as error:
                raise PatchPreviewError(
                    "patch_preview_thread_source_invalid", f"narrative thread projection failed replay: {error}",
                    details={"narrativeThreadCode": error.code},
                ) from error
            impacted_scene_ids = {item["itemId"] for item in scenes}
            for thread in projection["threads"]:
                if thread["sceneId"] in impacted_scene_ids:
                    threads.append(
                        {
                            "itemId": thread["threadId"],
                            "itemType": "narrative-thread",
                            "label": thread.get("title") or thread["threadId"],
                            "recordId": thread["recordId"],
                            "recordDigest": thread["recordDigest"],
                            "state": thread["state"],
                            "sceneId": thread["sceneId"],
                            "reasons": [{
                                "code": "impacted-scene-binding", "evidenceClass": "dependency-projected",
                                "sceneId": thread["sceneId"],
                            }],
                        }
                    )
            thread_coverage = {
                "category": "threads",
                "status": "scene-dependency-projected",
                "headRecordId": projection["headRecordId"],
                "headRecordDigest": projection["headRecordDigest"],
                "projectionDigest": projection["projectionDigest"],
                "threadCount": len(projection["threads"]),
                "detail": "Thread impact is derived from exact current Scene bindings; candidate payoff truth is not evaluated.",
            }

        tokens = {
            *(item["unitId"] for item in base_units),
            *(item["unitId"] for item in target_units),
            *impacted_chunk_ids,
            *reasons_by_object.keys(),
        }
        accepted_version = diff["acceptedHeadBinding"]["manuscriptVersionId"]
        timeline, timeline_coverage = self._model_impacts(
            project_id=project_id, version_id=accepted_version,
            revision_table="temporal_model_revisions", ticket_table="temporal_conflict_tickets",
            category="timelineStates", item_type="timeline-state", tokens=tokens, spans=diff["changedSpans"],
        )
        knowledge, knowledge_coverage = self._model_impacts(
            project_id=project_id, version_id=accepted_version,
            revision_table="knowledge_state_revisions", ticket_table="knowledge_state_conflict_tickets",
            category="knowledgeStates", item_type="knowledge-state", tokens=tokens, spans=diff["changedSpans"],
        )
        world, world_coverage = self._model_impacts(
            project_id=project_id, version_id=accepted_version,
            revision_table="world_system_revisions", ticket_table="world_system_conflict_tickets",
            category="worldStates", item_type="world-state", tokens=tokens, spans=diff["changedSpans"],
        )
        continuity, continuity_coverage = self._model_impacts(
            project_id=project_id, version_id=accepted_version,
            revision_table="continuity_revisions", ticket_table="continuity_defect_tickets",
            category="continuityStates", item_type="continuity-state", tokens=tokens, spans=diff["changedSpans"],
        )

        impacts = {
            "characters": sorted(characters, key=lambda item: item["itemId"]),
            "scenes": sorted(scenes, key=lambda item: item["itemId"]),
            "threads": sorted(threads, key=lambda item: item["itemId"]),
            "storyObjects": sorted(story_impacts, key=lambda item: (item["itemType"], item["itemId"])),
            "timelineStates": sorted(timeline, key=lambda item: (item["itemType"], item["itemId"])),
            "knowledgeStates": sorted(knowledge, key=lambda item: (item["itemType"], item["itemId"])),
            "worldStates": sorted(world, key=lambda item: (item["itemType"], item["itemId"])),
            "continuityStates": sorted(continuity, key=lambda item: (item["itemType"], item["itemId"])),
        }
        nodes = [
            {
                "nodeId": f"operation:{item['operationId']}",
                "nodeType": "patch-operation",
                "label": item["operationId"],
            }
            for item in operations
        ]
        for category, category_items in impacts.items():
            for item in category_items:
                nodes.append(
                    {
                        "nodeId": f"impact:{category}:{item['itemId']}",
                        "nodeType": category,
                        "label": item["label"],
                    }
                )
        edges: list[dict[str, Any]] = []
        selected_ids = [item["operationId"] for item in operations if item["selected"]]
        for operation_id in selected_ids:
            for category, category_items in impacts.items():
                for item in category_items:
                    edges.append(
                        {
                            "edgeId": _digest_document([operation_id, category, item["itemId"]])[:24],
                            "sourceNodeId": f"operation:{operation_id}",
                            "targetNodeId": f"impact:{category}:{item['itemId']}",
                            "relationship": "requires-impact-review",
                        }
                    )
        coverage = {
            "characters": {
                "category": "characters", "status": "verified-direct-and-one-hop-dependency",
                "impactedCount": len(characters), "sourceStoryObjectCount": sum(row["object_type"] == "character" for row in story_rows),
            },
            "scenes": {
                "category": "scenes", "status": "verified-direct-and-declared-scope",
                "impactedCount": len(scenes), "sourceStoryObjectCount": sum(row["object_type"] == "scene" for row in story_rows),
            },
            "threads": thread_coverage,
            "timelineStates": timeline_coverage,
            "knowledgeStates": knowledge_coverage,
            "worldStates": world_coverage,
            "continuityStates": continuity_coverage,
        }
        snapshot = {
            "schemaVersion": IMPACT_SCHEMA_VERSION,
            "projectId": project_id,
            "proposalId": proposal_id,
            "diffId": diff["diffId"],
            "diffRecordDigest": diff["recordDigest"],
            "baselineHierarchy": {
                "manuscriptVersionId": base_hierarchy["manuscriptVersionId"],
                "manifestId": base_hierarchy["manifestId"],
                "projectionDigest": base_hierarchy["projectionDigest"],
                "impactedUnits": base_units,
            },
            "targetHierarchy": {
                "manuscriptVersionId": target_hierarchy["manuscriptVersionId"],
                "manifestId": target_hierarchy["manifestId"],
                "projectionDigest": target_hierarchy["projectionDigest"],
                "impactedUnits": target_units,
            },
            "impacts": impacts,
            "coverage": coverage,
            "graph": {
                "nodes": sorted(nodes, key=lambda item: item["nodeId"]),
                "edges": sorted(edges, key=lambda item: item["edgeId"]),
            },
            "declaredEffects": {
                "affectedStoryObjectIds": _copy(diff["affectedStoryObjectIds"]),
                "semanticSummary": _copy(diff["semanticSummary"]),
                "evidenceClass": "declared-only",
            },
            "candidateContinuityValidation": "not-performed",
            "truthBoundary": TRUTH_BOUNDARY,
        }
        snapshot["impactDigest"] = _sealed_digest(snapshot, "impactDigest")
        return snapshot

    def _normalize_create_request(self, value: Any) -> dict[str, Any]:
        request = _closed(
            value,
            {
                "schemaVersion", "proposalId", "revisionId", "requestId", "idempotencyKey",
                "branchId", "diffId", "expectedDiffRecordDigest", "expectedHeadVersionId",
                "expectedHeadDigest", "title", "rationale", "operations",
            },
            "patch preview create request",
        )
        if request["schemaVersion"] != CREATE_REQUEST_SCHEMA_VERSION:
            raise PatchPreviewError(
                "patch_preview_input_invalid", "patch preview create schemaVersion is unsupported", status=400,
            )
        for field in ("proposalId", "revisionId", "requestId", "idempotencyKey", "branchId", "diffId"):
            request[field] = _identifier(request[field], field)
        request["expectedDiffRecordDigest"] = _digest(
            request["expectedDiffRecordDigest"], "expectedDiffRecordDigest"
        )
        request["expectedHeadVersionId"] = _identifier(
            request["expectedHeadVersionId"], "expectedHeadVersionId"
        )
        request["expectedHeadDigest"] = _digest(request["expectedHeadDigest"], "expectedHeadDigest")
        request["title"] = _text(request["title"], "title", maximum=500)
        request["rationale"] = _text(request["rationale"], "rationale", maximum=4_000)
        return request

    def _normalize_revision_request(self, value: Any) -> dict[str, Any]:
        request = _closed(
            value,
            {
                "schemaVersion", "revisionId", "requestId", "idempotencyKey",
                "expectedParentRevisionId", "expectedParentRecordDigest", "title", "rationale", "operations",
            },
            "patch preview revision request",
        )
        if request["schemaVersion"] != REVISION_REQUEST_SCHEMA_VERSION:
            raise PatchPreviewError(
                "patch_preview_input_invalid", "patch preview revision schemaVersion is unsupported", status=400,
            )
        for field in ("revisionId", "requestId", "idempotencyKey", "expectedParentRevisionId"):
            request[field] = _identifier(request[field], field)
        request["expectedParentRecordDigest"] = _digest(
            request["expectedParentRecordDigest"], "expectedParentRecordDigest"
        )
        request["title"] = _text(request["title"], "title", maximum=500)
        request["rationale"] = _text(request["rationale"], "rationale", maximum=4_000)
        return request

    def _stored_revision(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        if (
            not isinstance(record, dict)
            or record.get("schemaVersion") != REVISION_SCHEMA_VERSION
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed_digest(record)
            or record.get("revisionId") != row.get("revision_id")
            or record.get("proposalId") != row.get("proposal_id")
            or record.get("revisionNumber") != row.get("revision_number")
            or record.get("parentRevisionId") != row.get("parent_revision_id")
            or record.get("parentRecordDigest") != row.get("parent_record_digest")
            or record.get("request", {}).get("requestId") != row.get("request_id")
            or record.get("request", {}).get("idempotencyKey") != row.get("idempotency_key")
            or record.get("request", {}).get("requestDigest") != row.get("request_digest")
            or record.get("authority") != AUTHORITY
            or record.get("truthBoundary") != TRUTH_BOUNDARY
        ):
            raise PatchPreviewError(
                "patch_preview_store_tampered", "patch preview revision failed immutable record verification",
                details={"revisionId": row.get("revision_id")},
            )
        impact = record.get("impactSnapshot")
        if (
            not isinstance(impact, dict)
            or impact.get("impactDigest") != record.get("impactDigest")
            or impact.get("impactDigest") != _sealed_digest(impact, "impactDigest")
        ):
            raise PatchPreviewError(
                "patch_preview_store_tampered", "stored patch impact snapshot failed digest verification",
                details={"revisionId": row.get("revision_id")},
            )
        return _copy(record)

    def _proposal_row(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        proposal_id = _identifier(proposal_id, "proposalId")
        row = self.db.one(
            "SELECT * FROM patch_preview_proposals WHERE id=? AND project_id=?",
            (proposal_id, project_id),
        )
        if row is None:
            raise PatchPreviewError(
                "patch_preview_unknown", "patch preview does not belong to the project", status=404,
            )
        return row

    def _tail_row(self, proposal_id: str) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM patch_preview_revisions WHERE proposal_id=? ORDER BY revision_number DESC LIMIT 1",
            (proposal_id,),
        )

    def create(self, project_id: str, value: Any, *, actor_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _human_actor(actor_id)
        request = self._normalize_create_request(value)
        diff = self._diff(project_id, request["diffId"])
        if diff["branchId"] != request["branchId"] or diff["recordDigest"] != request["expectedDiffRecordDigest"]:
            raise PatchPreviewError(
                "patch_preview_diff_stale",
                "create request does not bind the exact immutable branch diff",
                status=409,
            )
        current_head = self._current_head(project_id)
        self._assert_fresh_head(
            diff, current_head, request["expectedHeadVersionId"], request["expectedHeadDigest"]
        )
        operations = self._validate_operations(project_id, diff, request["operations"])
        request_digest = _digest_document({**request, "operations": operations})
        existing = self.db.one(
            "SELECT * FROM patch_preview_proposals WHERE id=?",
            (request["proposalId"],),
        )
        if existing is not None:
            if existing["project_id"] != project_id:
                raise PatchPreviewError(
                    "patch_preview_idempotency_conflict", "proposalId belongs to another project", status=409,
                )
            tail = self._tail_row(request["proposalId"])
            if tail and tail["request_id"] == request["requestId"] and tail["request_digest"] == request_digest:
                return {
                    "schemaVersion": "hapa.patch-preview-put-result.v1",
                    "preview": self.preview(project_id, request["proposalId"]),
                    "idempotentReplay": True,
                    "headMutationPerformed": False,
                    "trialCreated": False,
                }
            raise PatchPreviewError(
                "patch_preview_idempotency_conflict", "proposalId already exists with different immutable input", status=409,
            )
        impact = self._impact_snapshot(project_id, request["proposalId"], diff, operations)
        created_at = utc_now()
        record = {
            "schemaVersion": REVISION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "proposalId": request["proposalId"],
            "projectId": project_id,
            "revisionId": request["revisionId"],
            "revisionNumber": 1,
            "parentRevisionId": None,
            "parentRecordDigest": None,
            "branchBinding": {
                "branchId": diff["branchId"],
                "branchRecordDigest": self.branches.get_branch(project_id, diff["branchId"], include_diffs=False)["recordDigest"],
            },
            "diffBinding": {"diffId": diff["diffId"], "diffRecordDigest": diff["recordDigest"]},
            "acceptedHeadBinding": _copy(diff["acceptedHeadBinding"]),
            "baseline": _copy(diff["baseline"]),
            "target": _copy(diff["target"]),
            "diffArtifact": _copy(diff["diffArtifact"]),
            "offsetUnit": diff["offsetUnit"],
            "title": request["title"],
            "rationale": request["rationale"],
            "operations": operations,
            "impactSnapshot": impact,
            "impactDigest": impact["impactDigest"],
            "safety": {
                "schemaVersion": "hapa.patch-preview-safety.v1",
                "forbiddenOperations": sorted(NEVER_AUTHORIZED_OPERATIONS),
                "unknownOperationsBlocked": True,
                "overlappingOperationsBlocked": True,
                "staleHeadBlocked": True,
                "canonAndAuthorityPathsBlocked": True,
                "eligibleForFutureTrial": any(item["selected"] for item in operations),
                "trialCreated": False,
            },
            "request": {
                "requestId": request["requestId"],
                "idempotencyKey": request["idempotencyKey"],
                "requestDigest": request_digest,
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        record["recordDigest"] = _sealed_digest(record)
        try:
            with self.db.transaction() as connection:
                head_before = connection.execute(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
                ).fetchone()["current_manuscript_version_id"]
                connection.execute(
                    """INSERT INTO patch_preview_proposals(
                       id,project_id,branch_id,diff_id,diff_record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        request["proposalId"], project_id, diff["branchId"], diff["diffId"],
                        diff["recordDigest"], actor_id, created_at,
                    ),
                )
                connection.execute(
                    """INSERT INTO patch_preview_revisions(
                       revision_id,proposal_id,revision_number,parent_revision_id,parent_record_digest,
                       request_id,idempotency_key,request_digest,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], record["proposalId"], 1, None, None,
                        request["requestId"], request["idempotencyKey"], request_digest,
                        json_dump(record), record["recordDigest"], actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "patch-preview.revision-appended", "patch-preview", request["proposalId"],
                    {
                        "proposalId": request["proposalId"], "revisionId": record["revisionId"],
                        "revisionNumber": 1, "diffId": diff["diffId"],
                        "diffRecordDigest": diff["recordDigest"], "recordDigest": record["recordDigest"],
                        "impactDigest": record["impactDigest"],
                        "selectedOperationCount": sum(item["selected"] for item in operations),
                        "headMutationPerformed": False, "trialCreated": False,
                    },
                    actor_id=actor_id, correlation_id=request["proposalId"], connection=connection,
                )
                head_after = connection.execute(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
                ).fetchone()["current_manuscript_version_id"]
                if head_after != head_before:
                    raise PatchPreviewError(
                        "patch_preview_authority_violation", "accepted head changed during proposal append",
                    )
        except sqlite3.IntegrityError as error:
            raise PatchPreviewError(
                "patch_preview_append_conflict", "patch preview create lost an append-only concurrency race",
            ) from error
        return {
            "schemaVersion": "hapa.patch-preview-put-result.v1",
            "preview": self.preview(project_id, request["proposalId"]),
            "idempotentReplay": False,
            "headMutationPerformed": False,
            "trialCreated": False,
        }

    def revise(self, project_id: str, proposal_id: str, value: Any, *, actor_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        proposal_id = _identifier(proposal_id, "proposalId")
        actor_id = _human_actor(actor_id)
        proposal = self._proposal_row(project_id, proposal_id)
        request = self._normalize_revision_request(value)
        diff = self._diff(project_id, proposal["diff_id"])
        if diff["recordDigest"] != proposal["diff_record_digest"]:
            raise PatchPreviewError(
                "patch_preview_diff_stale", "stored proposal no longer binds the exact BranchDiff record",
            )
        current_head = self._current_head(project_id)
        self._assert_fresh_head(
            diff, current_head,
            diff["acceptedHeadBinding"]["manuscriptVersionId"],
            diff["acceptedHeadBinding"]["manuscriptDigest"],
        )
        operations = self._validate_operations(project_id, diff, request["operations"])
        request_digest = _digest_document({**request, "operations": operations})
        existing = self.db.one(
            "SELECT * FROM patch_preview_revisions WHERE proposal_id=? AND (request_id=? OR idempotency_key=?)",
            (proposal_id, request["requestId"], request["idempotencyKey"]),
        )
        if existing is not None:
            if existing["request_digest"] != request_digest:
                raise PatchPreviewError(
                    "patch_preview_idempotency_conflict", "requestId or idempotencyKey was reused with different input",
                )
            return {
                "schemaVersion": "hapa.patch-preview-revision-put-result.v1",
                "preview": self.preview(project_id, proposal_id, revision_id=existing["revision_id"]),
                "idempotentReplay": True,
                "headMutationPerformed": False,
                "trialCreated": False,
            }
        tail_row = self._tail_row(proposal_id)
        if tail_row is None:
            raise PatchPreviewError("patch_preview_store_tampered", "proposal has no root revision")
        tail = self._stored_revision(tail_row)
        if (
            request["expectedParentRevisionId"] != tail["revisionId"]
            or request["expectedParentRecordDigest"] != tail["recordDigest"]
        ):
            raise PatchPreviewError(
                "patch_preview_parent_stale",
                "expected parent is not the current append-only proposal revision",
                status=409,
                details={"currentRevisionId": tail["revisionId"], "currentRecordDigest": tail["recordDigest"]},
            )
        impact = self._impact_snapshot(project_id, proposal_id, diff, operations)
        created_at = utc_now()
        record = {
            **{
                key: _copy(tail[key])
                for key in (
                    "schemaVersion", "storeVersion", "proposalId", "projectId", "branchBinding",
                    "diffBinding", "acceptedHeadBinding", "baseline", "target", "diffArtifact", "offsetUnit",
                )
            },
            "revisionId": request["revisionId"],
            "revisionNumber": tail["revisionNumber"] + 1,
            "parentRevisionId": tail["revisionId"],
            "parentRecordDigest": tail["recordDigest"],
            "title": request["title"],
            "rationale": request["rationale"],
            "operations": operations,
            "impactSnapshot": impact,
            "impactDigest": impact["impactDigest"],
            "safety": {
                **_copy(tail["safety"]),
                "eligibleForFutureTrial": any(item["selected"] for item in operations),
                "trialCreated": False,
            },
            "request": {
                "requestId": request["requestId"], "idempotencyKey": request["idempotencyKey"],
                "requestDigest": request_digest,
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        record["recordDigest"] = _sealed_digest(record)
        try:
            with self.db.transaction() as connection:
                current = connection.execute(
                    "SELECT * FROM patch_preview_revisions WHERE proposal_id=? ORDER BY revision_number DESC LIMIT 1",
                    (proposal_id,),
                ).fetchone()
                if current is None or current["revision_id"] != tail["revisionId"] or current["record_digest"] != tail["recordDigest"]:
                    raise PatchPreviewError(
                        "patch_preview_parent_stale", "proposal changed while the revision was being prepared",
                    )
                head_before = connection.execute(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
                ).fetchone()["current_manuscript_version_id"]
                connection.execute(
                    """INSERT INTO patch_preview_revisions(
                       revision_id,proposal_id,revision_number,parent_revision_id,parent_record_digest,
                       request_id,idempotency_key,request_digest,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"], proposal_id, record["revisionNumber"], tail["revisionId"],
                        tail["recordDigest"], request["requestId"], request["idempotencyKey"], request_digest,
                        json_dump(record), record["recordDigest"], actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "patch-preview.revision-appended", "patch-preview", proposal_id,
                    {
                        "proposalId": proposal_id, "revisionId": record["revisionId"],
                        "revisionNumber": record["revisionNumber"], "parentRevisionId": tail["revisionId"],
                        "diffId": diff["diffId"], "diffRecordDigest": diff["recordDigest"],
                        "recordDigest": record["recordDigest"], "impactDigest": record["impactDigest"],
                        "selectedOperationCount": sum(item["selected"] for item in operations),
                        "headMutationPerformed": False, "trialCreated": False,
                    },
                    actor_id=actor_id, correlation_id=proposal_id, connection=connection,
                )
                head_after = connection.execute(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
                ).fetchone()["current_manuscript_version_id"]
                if head_after != head_before:
                    raise PatchPreviewError(
                        "patch_preview_authority_violation", "accepted head changed during proposal revision",
                    )
        except sqlite3.IntegrityError as error:
            raise PatchPreviewError(
                "patch_preview_append_conflict", "patch preview revision lost an append-only concurrency race",
            ) from error
        return {
            "schemaVersion": "hapa.patch-preview-revision-put-result.v1",
            "preview": self.preview(project_id, proposal_id),
            "idempotentReplay": False,
            "headMutationPerformed": False,
            "trialCreated": False,
        }

    def _revision_row(self, proposal_id: str, revision_id: str | None = None) -> dict[str, Any]:
        if revision_id is None:
            row = self._tail_row(proposal_id)
        else:
            row = self.db.one(
                "SELECT * FROM patch_preview_revisions WHERE proposal_id=? AND revision_id=?",
                (proposal_id, _identifier(revision_id, "revisionId")),
            )
        if row is None:
            raise PatchPreviewError(
                "patch_preview_revision_unknown", "patch preview revision does not exist", status=404,
            )
        return row

    def _story_operation_preview(self, project_id: str, operation: Mapping[str, Any]) -> dict[str, Any]:
        binding = operation["storyObjectBinding"]
        row = self.db.one(
            """SELECT o.id AS story_object_id,o.object_type,o.stable_key,o.current_revision_id,
                      r.id,r.revision_number,r.parent_revision_id,r.payload_json,r.source_refs_json,
                      r.truth_status,r.confidence,r.derived_by,r.actor_id,r.created_at
               FROM story_objects o JOIN story_object_revisions r ON r.story_object_id=o.id
               WHERE o.project_id=? AND o.id=? AND r.id=?""",
            (project_id, binding["storyObjectId"], binding["revisionId"]),
        )
        if row is None or _story_revision_digest(row) != binding["revisionDigest"]:
            raise PatchPreviewError(
                "patch_preview_story_state_source_invalid",
                "bound Story Object revision failed immutable replay",
                details={"storyObjectId": binding["storyObjectId"], "revisionId": binding["revisionId"]},
            )
        payload = json_load(row["payload_json"], None)
        if not isinstance(payload, dict):
            raise PatchPreviewError(
                "patch_preview_story_state_source_invalid", "bound Story Object payload is invalid",
            )
        _, segments = _validate_path(operation["path"])
        exists, current_value = _path_value(payload, segments)
        if (
            exists != operation["currentValueExists"]
            or _digest_document(current_value) != operation["currentValueDigest"]
        ):
            raise PatchPreviewError(
                "patch_preview_story_state_source_invalid", "bound Story Object field failed digest replay",
            )
        current_binding = self._story_binding(project_id, binding["storyObjectId"])
        return {
            **_copy(operation),
            "currentValue": current_value,
            "storyStateStale": (
                current_binding["revisionId"] != binding["revisionId"]
                or current_binding["revisionDigest"] != binding["revisionDigest"]
            ),
            "mutationPerformed": False,
        }

    def preview(self, project_id: str, proposal_id: str, *, revision_id: str | None = None) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        proposal_id = _identifier(proposal_id, "proposalId")
        proposal = self._proposal_row(project_id, proposal_id)
        record = self._stored_revision(self._revision_row(proposal_id, revision_id))
        diff = self._diff(project_id, proposal["diff_id"])
        if (
            diff["recordDigest"] != proposal["diff_record_digest"]
            or record["diffBinding"] != {"diffId": diff["diffId"], "diffRecordDigest": diff["recordDigest"]}
        ):
            raise PatchPreviewError(
                "patch_preview_diff_stale", "patch preview no longer binds its exact BranchDiff record",
            )
        base_reference, base_content = self.branches._snapshot_reference(
            project_id, diff["baseline"]["snapshotReferenceId"]
        )
        target_reference, target_content = self.branches._snapshot_reference(
            project_id, diff["target"]["snapshotReferenceId"]
        )
        diff_reference, supplied_diff = self.branches._diff_reference(
            project_id, diff["diffArtifact"]["referenceId"]
        )
        exact_diff = canonical_unified_diff(
            base_content, target_content,
            diff["baseline"]["snapshotDigest"], diff["target"]["snapshotDigest"],
        )
        if supplied_diff != exact_diff:
            raise PatchPreviewError(
                "patch_preview_diff_invalid", "canonical unified diff failed exact artifact replay",
            )
        operation_by_span = {
            item["sourceBinding"]["spanId"]: item
            for item in record["operations"] if item["kind"] == "prose-span"
        }
        exact_spans = []
        for span in diff["changedSpans"]:
            before = base_content[span["baseStartOffset"]:span["baseEndOffset"]]
            after = target_content[span["targetStartOffset"]:span["targetEndOffset"]]
            if digest_text(before) != span["beforeDigest"] or digest_text(after) != span["afterDigest"]:
                raise PatchPreviewError(
                    "patch_preview_diff_invalid", "changed span text failed exact digest replay",
                    details={"spanId": span["spanId"]},
                )
            operation = operation_by_span[span["spanId"]]
            exact_spans.append(
                {
                    **_copy(span), "beforeText": before, "afterText": after,
                    "operationId": operation["operationId"], "selected": operation["selected"],
                    "rationale": operation["rationale"],
                }
            )
        story_operations = [
            self._story_operation_preview(project_id, operation)
            for operation in record["operations"] if operation["kind"] == "story-state"
        ]
        current_head = self._current_head(project_id)
        stale_head = current_head != record["acceptedHeadBinding"]
        story_state_stale = any(item["storyStateStale"] for item in story_operations)
        selected_count = sum(item["selected"] for item in record["operations"])
        eligible = bool(selected_count) and not stale_head and not story_state_stale
        return {
            "schemaVersion": PREVIEW_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "proposalId": proposal_id,
            "revision": record,
            "exactDiff": {
                "format": "unified-diff",
                "content": exact_diff,
                "artifactReferenceId": diff_reference["referenceId"],
                "artifactDigest": diff_reference["artifact"]["digest"],
                "baselineSnapshotReferenceId": base_reference["referenceId"],
                "baselineSnapshotDigest": base_reference["artifact"]["digest"],
                "targetSnapshotReferenceId": target_reference["referenceId"],
                "targetSnapshotDigest": target_reference["artifact"]["digest"],
                "offsetUnit": "unicode-code-point",
                "changedSpans": exact_spans,
            },
            "storyStateOperations": story_operations,
            "impact": _copy(record["impactSnapshot"]),
            "currentAcceptedHead": current_head,
            "staleHead": stale_head,
            "storyStateStale": story_state_stale,
            "trialReadiness": {
                "state": "eligible-for-future-trial-handoff" if eligible else "blocked",
                "eligible": eligible,
                "selectedOperationCount": selected_count,
                "reasons": (
                    (["accepted-head-moved"] if stale_head else [])
                    + (["story-state-binding-moved"] if story_state_stale else [])
                    + (["no-selected-operations"] if not selected_count else [])
                ),
                "trialCreated": False,
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project(project_id)
        rows = self.db.all(
            """SELECT p.*,r.proposal_id,r.revision_id,r.revision_number,r.parent_revision_id,
                      r.parent_record_digest,r.request_id,r.idempotency_key,r.request_digest,
                      r.record_digest,r.actor_id AS revision_actor_id,r.created_at AS revised_at,
                      r.record_json
               FROM patch_preview_proposals p
               JOIN patch_preview_revisions r ON r.proposal_id=p.id
               WHERE p.project_id=? AND NOT EXISTS(
                 SELECT 1 FROM patch_preview_revisions newer
                 WHERE newer.proposal_id=r.proposal_id AND newer.revision_number>r.revision_number
               ) ORDER BY p.created_at,p.id""",
            (project_id,),
        )
        items = []
        current_head = self._current_head(project_id)
        for row in rows:
            record = self._stored_revision(row)
            items.append(
                {
                    "proposalId": row["id"], "projectId": project_id,
                    "branchId": row["branch_id"], "diffId": row["diff_id"],
                    "diffRecordDigest": row["diff_record_digest"],
                    "revisionId": row["revision_id"], "revisionNumber": row["revision_number"],
                    "recordDigest": row["record_digest"], "title": record["title"],
                    "selectedOperationCount": sum(item["selected"] for item in record["operations"]),
                    "impactCounts": {
                        key: len(value) for key, value in record["impactSnapshot"]["impacts"].items()
                    },
                    "staleHead": current_head != record["acceptedHeadBinding"],
                    "createdAt": row["created_at"], "revisedAt": row["revised_at"],
                }
            )
        return {
            "schemaVersion": "hapa.patch-preview-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "authority": _copy(AUTHORITY),
        }

    def replay(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        proposal_id = _identifier(proposal_id, "proposalId")
        proposal = self._proposal_row(project_id, proposal_id)
        diff = self._diff(project_id, proposal["diff_id"])
        if diff["recordDigest"] != proposal["diff_record_digest"]:
            raise PatchPreviewError(
                "patch_preview_store_tampered", "proposal identity drifted from exact BranchDiff record",
            )
        rows = self.db.all(
            "SELECT * FROM patch_preview_revisions WHERE proposal_id=? ORDER BY revision_number",
            (proposal_id,),
        )
        if not rows:
            raise PatchPreviewError("patch_preview_store_tampered", "proposal has no revisions")
        revisions = []
        parent_id = parent_digest = None
        for expected_number, row in enumerate(rows, start=1):
            record = self._stored_revision(row)
            if (
                record["revisionNumber"] != expected_number
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
                or record["projectId"] != project_id
                or record["proposalId"] != proposal_id
                or record["diffBinding"]["diffRecordDigest"] != diff["recordDigest"]
            ):
                raise PatchPreviewError(
                    "patch_preview_store_tampered", "patch preview parent chain failed deterministic replay",
                )
            revisions.append(record)
            parent_id, parent_digest = record["revisionId"], record["recordDigest"]
        rendered = self.preview(project_id, proposal_id)
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "proposalId": proposal_id,
            "revisionCount": len(revisions),
            "revisionDigests": [
                {"revisionId": item["revisionId"], "recordDigest": item["recordDigest"]}
                for item in revisions
            ],
            "diffId": diff["diffId"],
            "diffRecordDigest": diff["recordDigest"],
            "latestExactDiffDigest": digest_text(rendered["exactDiff"]["content"]),
            "latestImpactDigest": revisions[-1]["impactDigest"],
            "staleHead": rendered["staleHead"],
            "valid": True,
            "headMutationPerformed": False,
            "trialCreated": False,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result


__all__ = [
    "AUTHORITY", "CREATE_REQUEST_SCHEMA_VERSION", "IMPACT_SCHEMA_VERSION",
    "OPERATION_SCHEMA_VERSION", "PatchPreviewError", "PatchPreviewStore",
    "PREVIEW_SCHEMA_VERSION", "REPLAY_SCHEMA_VERSION", "REVISION_REQUEST_SCHEMA_VERSION",
    "REVISION_SCHEMA_VERSION", "STORE_VERSION", "TEMPLATE_SCHEMA_VERSION", "TRUTH_BOUNDARY",
]
