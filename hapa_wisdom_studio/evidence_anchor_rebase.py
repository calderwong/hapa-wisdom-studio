from __future__ import annotations

import copy
import difflib
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import ArtifactStoreError, ArtifactStoreOwnershipError, ContentArtifactStore
from .branch_diff import BranchDiffError, BranchDiffStore
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .hierarchy import HierarchyError, HierarchyStore


STORE_VERSION = "hapa-evidence-anchor-rebase-store/1.0.0"
ANCHOR_SCHEMA_VERSION = "hapa.evidence-anchor.v1"
PROJECTION_SCHEMA_VERSION = "hapa.evidence-anchor-projection.v1"
REBASE_SCHEMA_VERSION = "hapa.evidence-anchor-rebase.v1"
REVIEW_SCHEMA_VERSION = "hapa.evidence-anchor-rebase-review.v1"
REPLAY_SCHEMA_VERSION = "hapa.evidence-anchor-rebase-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.evidence-anchor-rebase-recovery.v1"

REBASE_STATES = ("exact", "shifted", "changed", "ambiguous", "deleted", "out-of-scope")
OWNER_TYPES = (
    "semantic-assertion",
    "semantic-distillation-candidate",
    "card-run-record",
    "story-object",
    "story-artifact",
    "wisdom-answer",
    "card-revision",
)
REVIEW_DECISIONS = ("accept-candidate", "supply-correction", "confirm-deleted", "reject-rebase")

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_QUOTE_CHARS = 8_000
_MAX_CANDIDATES = 32


class EvidenceAnchorError(ValueError):
    """An evidence anchor or rebase violated its closed, append-only contract."""

    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


class StaleEvidenceAnchorError(EvidenceAnchorError):
    def __init__(self, message: str = "evidence anchor lineage changed"):
        super().__init__("evidence_anchor_stale", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(json_dump(dict(value)).encode("utf-8")).hexdigest()


def _record_digest(value: Mapping[str, Any]) -> str:
    return _digest_document({key: item for key, item in value.items() if key != "recordDigest"})


def _projection_digest(value: Mapping[str, Any]) -> str:
    return _digest_document({key: item for key, item in value.items() if key != "projectionDigest"})


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} is not a safe identifier",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value:
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    if len(value) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in value
    ):
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} exceeds its safe text contract",
            status=400,
        )
    return value


def _human_actor(value: Any) -> str:
    actor = _identifier(value, "actorId")
    if actor != "human" and not actor.startswith("human:"):
        raise EvidenceAnchorError(
            "evidence_anchor_human_review_required",
            "evidence anchor correction requires an explicit human actorId",
            status=403,
        )
    return actor


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _offsets(start: Any, end: Any, label: str, maximum: int) -> tuple[int, int]:
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, int)
        or not isinstance(end, int)
        or start < 0
        or end <= start
        or end > maximum
    ):
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} must identify a non-empty Unicode code-point range",
            status=400,
        )
    return start, end


def _normalized_title(value: Any, unit_type: str) -> str:
    if unit_type == "book":
        return ""
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


class EvidenceAnchorRebaseStore:
    """Immutable evidence anchors with deterministic, review-gated rebasing.

    Original anchors, rebase analyses, and human reviews are separate sealed
    records. Nothing in this store mutates an owner record or an accepted head.
    """

    def __init__(
        self,
        db: Database,
        artifact_store: ContentArtifactStore | None = None,
        branch_store: BranchDiffStore | None = None,
    ):
        self.db = db
        self.artifacts = artifact_store or ContentArtifactStore(db)
        self.branches = branch_store or BranchDiffStore(db, self.artifacts)
        self.hierarchies = HierarchyStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS evidence_anchors (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              anchor_key TEXT NOT NULL,
              owner_type TEXT NOT NULL,
              owner_id TEXT NOT NULL,
              owner_revision_id TEXT NOT NULL,
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest) = 64),
              hierarchy_unit_id TEXT NOT NULL,
              unit_digest TEXT NOT NULL CHECK(length(unit_digest) = 64),
              quote_digest TEXT NOT NULL CHECK(length(quote_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, owner_type, owner_id, owner_revision_id, anchor_key)
            );
            CREATE INDEX IF NOT EXISTS idx_evidence_anchors_owner
              ON evidence_anchors(project_id, owner_type, owner_id, owner_revision_id);

            CREATE TABLE IF NOT EXISTS evidence_anchor_rebases (
              id TEXT PRIMARY KEY,
              anchor_id TEXT NOT NULL REFERENCES evidence_anchors(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_rebase_id TEXT REFERENCES evidence_anchor_rebases(id),
              parent_rebase_digest TEXT,
              source_anchor_digest TEXT NOT NULL CHECK(length(source_anchor_digest) = 64),
              transition_kind TEXT NOT NULL CHECK(transition_kind IN ('branch-diff','head-decision')),
              transition_id TEXT NOT NULL,
              transition_record_digest TEXT NOT NULL CHECK(length(transition_record_digest) = 64),
              target_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              target_version_digest TEXT NOT NULL CHECK(length(target_version_digest) = 64),
              state TEXT NOT NULL CHECK(state IN ('exact','shifted','changed','ambiguous','deleted','out-of-scope')),
              confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
              auto_rebased INTEGER NOT NULL CHECK(auto_rebased IN (0,1)),
              review_required INTEGER NOT NULL CHECK(review_required IN (0,1)),
              candidate_matches_json TEXT NOT NULL,
              candidate_matches_digest TEXT NOT NULL CHECK(length(candidate_matches_digest) = 64),
              resolved_anchor_json TEXT,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(anchor_id, sequence),
              UNIQUE(parent_rebase_id),
              UNIQUE(anchor_id, transition_kind, transition_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_anchor_rebase_root
              ON evidence_anchor_rebases(anchor_id) WHERE parent_rebase_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_evidence_anchor_rebase_tail
              ON evidence_anchor_rebases(anchor_id, sequence DESC);

            CREATE TABLE IF NOT EXISTS evidence_anchor_rebase_reviews (
              id TEXT PRIMARY KEY,
              rebase_id TEXT NOT NULL REFERENCES evidence_anchor_rebases(id),
              anchor_id TEXT NOT NULL REFERENCES evidence_anchors(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_review_id TEXT REFERENCES evidence_anchor_rebase_reviews(id),
              parent_review_digest TEXT,
              rebase_record_digest TEXT NOT NULL CHECK(length(rebase_record_digest) = 64),
              decision TEXT NOT NULL CHECK(decision IN (
                'accept-candidate','supply-correction','confirm-deleted','reject-rebase'
              )),
              selected_candidate_id TEXT,
              resolved_anchor_json TEXT,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(rebase_id, sequence),
              UNIQUE(parent_review_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_anchor_review_root
              ON evidence_anchor_rebase_reviews(rebase_id) WHERE parent_review_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_evidence_anchor_review_tail
              ON evidence_anchor_rebase_reviews(rebase_id, sequence DESC);

            CREATE TRIGGER IF NOT EXISTS evidence_anchors_no_update
            BEFORE UPDATE ON evidence_anchors
            BEGIN SELECT RAISE(ABORT, 'evidence anchors are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS evidence_anchors_no_delete
            BEFORE DELETE ON evidence_anchors
            BEGIN SELECT RAISE(ABORT, 'evidence anchors are durable'); END;
            CREATE TRIGGER IF NOT EXISTS evidence_anchor_rebases_no_update
            BEFORE UPDATE ON evidence_anchor_rebases
            BEGIN SELECT RAISE(ABORT, 'evidence anchor rebases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS evidence_anchor_rebases_no_delete
            BEFORE DELETE ON evidence_anchor_rebases
            BEGIN SELECT RAISE(ABORT, 'evidence anchor rebases are durable'); END;
            CREATE TRIGGER IF NOT EXISTS evidence_anchor_reviews_no_update
            BEFORE UPDATE ON evidence_anchor_rebase_reviews
            BEGIN SELECT RAISE(ABORT, 'evidence anchor reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS evidence_anchor_reviews_no_delete
            BEFORE DELETE ON evidence_anchor_rebase_reviews
            BEGIN SELECT RAISE(ABORT, 'evidence anchor reviews are durable'); END;
            """
        )
        self.db.connection.commit()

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

    def _stored_document(
        self,
        row: Mapping[str, Any],
        schema_version: str,
        label: str,
    ) -> dict[str, Any]:
        document = json_load(str(row["record_json"]), None)
        if not isinstance(document, dict) or document.get("schemaVersion") != schema_version:
            raise EvidenceAnchorError(
                "evidence_anchor_store_tampered",
                f"stored {label} record is not a supported JSON document",
            )
        calculated = _record_digest(document)
        if document.get("recordDigest") != calculated or row["record_digest"] != calculated:
            raise EvidenceAnchorError(
                "evidence_anchor_store_tampered",
                f"stored {label} record digest does not replay",
            )
        return document

    def _anchor_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, ANCHOR_SCHEMA_VERSION, "anchor")
        owner = document.get("owner") or {}
        manuscript = document.get("manuscript") or {}
        hierarchy = document.get("hierarchy") or {}
        quote = document.get("quote") or {}
        if (
            document.get("anchorId") != row["id"]
            or document.get("projectId") != row["project_id"]
            or document.get("anchorKey") != row["anchor_key"]
            or owner.get("ownerType") != row["owner_type"]
            or owner.get("recordId") != row["owner_id"]
            or owner.get("revisionId") != row["owner_revision_id"]
            or manuscript.get("manuscriptVersionId") != row["manuscript_version_id"]
            or manuscript.get("manuscriptDigest") != row["manuscript_digest"]
            or hierarchy.get("hierarchyUnitId") != row["hierarchy_unit_id"]
            or hierarchy.get("unitDigest") != row["unit_digest"]
            or quote.get("quoteDigest") != row["quote_digest"]
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or document.get("immutable") is not True
            or document.get("offsetUnit") != "unicode-code-point"
        ):
            raise EvidenceAnchorError(
                "evidence_anchor_store_tampered",
                "stored anchor columns drifted from its sealed record",
            )
        return document

    def _rebase_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, REBASE_SCHEMA_VERSION, "rebase")
        transition = document.get("transition") or {}
        target = transition.get("target") or {}
        candidates = document.get("candidateMatches")
        if (
            document.get("rebaseId") != row["id"]
            or document.get("anchorId") != row["anchor_id"]
            or document.get("projectId") != row["project_id"]
            or document.get("sequence") != row["sequence"]
            or document.get("parentRebaseId") != row["parent_rebase_id"]
            or document.get("parentRebaseDigest") != row["parent_rebase_digest"]
            or document.get("sourceAnchorDigest") != row["source_anchor_digest"]
            or transition.get("kind") != row["transition_kind"]
            or transition.get("transitionId") != row["transition_id"]
            or transition.get("transitionRecordDigest") != row["transition_record_digest"]
            or target.get("manuscriptVersionId") != row["target_version_id"]
            or target.get("manuscriptDigest") != row["target_version_digest"]
            or document.get("state") != row["state"]
            or document.get("confidence") != row["confidence"]
            or document.get("autoRebased") != bool(row["auto_rebased"])
            or document.get("reviewRequired") != bool(row["review_required"])
            or candidates != json_load(str(row["candidate_matches_json"]), None)
            or document.get("candidateMatchesDigest") != row["candidate_matches_digest"]
            or _digest_document({"items": candidates}) != row["candidate_matches_digest"]
            or document.get("resolvedAnchor") != json_load(row["resolved_anchor_json"], None)
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or (document.get("authority") or {}).get("ownerMutationPerformed") is not False
        ):
            raise EvidenceAnchorError(
                "evidence_anchor_store_tampered",
                "stored rebase columns drifted from its sealed record",
            )
        return document

    def _review_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        document = self._stored_document(row, REVIEW_SCHEMA_VERSION, "review")
        if (
            document.get("reviewId") != row["id"]
            or document.get("rebaseId") != row["rebase_id"]
            or document.get("anchorId") != row["anchor_id"]
            or document.get("projectId") != row["project_id"]
            or document.get("sequence") != row["sequence"]
            or document.get("parentReviewId") != row["parent_review_id"]
            or document.get("parentReviewDigest") != row["parent_review_digest"]
            or document.get("rebaseRecordDigest") != row["rebase_record_digest"]
            or document.get("decision") != row["decision"]
            or document.get("selectedCandidateId") != row["selected_candidate_id"]
            or document.get("resolvedAnchor") != json_load(row["resolved_anchor_json"], None)
            or document.get("actorId") != row["actor_id"]
            or document.get("createdAt") != row["created_at"]
            or (document.get("authority") or {}).get("ownerMutationPerformed") is not False
        ):
            raise EvidenceAnchorError(
                "evidence_anchor_store_tampered",
                "stored review columns drifted from its sealed record",
            )
        return document

    def _owner_binding(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        owner_type: str,
        owner_id: str,
        owner_revision_id: str,
        manuscript_version_id: str,
    ) -> dict[str, str]:
        if owner_type not in OWNER_TYPES:
            raise EvidenceAnchorError(
                "evidence_anchor_owner_invalid",
                "ownerType is not supported",
                status=400,
            )
        owner_id = _identifier(owner_id, "ownerId")
        owner_revision_id = _identifier(owner_revision_id, "ownerRevisionId")
        row: dict[str, Any] | None
        if owner_type == "semantic-assertion":
            row = self._one(
                connection,
                """SELECT s.project_id,r.manuscript_version_id
                   FROM semantic_assertions s JOIN semantic_assertion_revisions r
                     ON r.semantic_id=s.id
                   WHERE s.id=? AND r.id=?""",
                (owner_id, owner_revision_id),
            )
        elif owner_type == "semantic-distillation-candidate":
            row = self._one(
                connection,
                """SELECT project_id,manuscript_version_id
                   FROM semantic_distillation_candidates
                   WHERE candidate_id=? AND revision_id=?""",
                (owner_id, owner_revision_id),
            )
        elif owner_type == "card-run-record":
            row = self._one(
                connection,
                """SELECT a.project_id,NULL AS manuscript_version_id
                   FROM card_run_records c JOIN analysis_runs a ON a.id=c.run_id
                   WHERE c.id=? AND c.card_revision_id=?""",
                (owner_id, owner_revision_id),
            )
        elif owner_type == "story-object":
            row = self._one(
                connection,
                """SELECT o.project_id,NULL AS manuscript_version_id
                   FROM story_objects o JOIN story_object_revisions r
                     ON r.story_object_id=o.id
                   WHERE o.id=? AND r.id=?""",
                (owner_id, owner_revision_id),
            )
        elif owner_type == "story-artifact":
            row = self._one(
                connection,
                """SELECT a.project_id,NULL AS manuscript_version_id
                   FROM story_artifacts a JOIN story_artifact_revisions r
                     ON r.artifact_id=a.id
                   WHERE a.id=? AND r.id=?""",
                (owner_id, owner_revision_id),
            )
        elif owner_type == "wisdom-answer":
            row = self._one(
                connection,
                """SELECT project_id,NULL AS manuscript_version_id
                   FROM wisdom_answers WHERE id=? AND id=?""",
                (owner_id, owner_revision_id),
            )
        else:
            row = self._one(
                connection,
                """SELECT ? AS project_id,NULL AS manuscript_version_id
                   FROM card_revisions WHERE card_id=? AND id=?""",
                (project_id, owner_id, owner_revision_id),
            )
        if row is None or row["project_id"] != project_id:
            raise EvidenceAnchorError(
                "evidence_anchor_owner_ownership_failed",
                "owner record/revision does not belong to the project",
                status=404,
            )
        bound_version = row.get("manuscript_version_id")
        if bound_version is not None and bound_version != manuscript_version_id:
            raise EvidenceAnchorError(
                "evidence_anchor_owner_version_mismatch",
                "owner revision is bound to a different manuscript version",
            )
        return {
            "ownerType": owner_type,
            "recordId": owner_id,
            "revisionId": owner_revision_id,
        }

    def _version(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        version_id: str,
        expected_digest: str,
    ) -> dict[str, Any]:
        row = self._one(
            connection,
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if row is None:
            raise EvidenceAnchorError(
                "evidence_anchor_version_ownership_failed",
                "manuscript version does not belong to the project",
                status=404,
            )
        if row["content_digest"] != expected_digest or digest_text(str(row["content"])) != expected_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_source_tampered",
                "manuscript content does not match its expected digest",
            )
        return row

    def _snapshot(
        self,
        project_id: str,
        reference_id: str,
        expected_digest: str,
    ) -> tuple[dict[str, Any], str]:
        reference_id = _identifier(reference_id, "snapshotReferenceId")
        try:
            reference = self.artifacts.get_reference(project_id, reference_id)
            if reference is None:
                raise ArtifactStoreOwnershipError()
            if (
                reference["classification"]["artifactKind"] != "manuscript-snapshot"
                or reference["classification"]["encoding"] != "utf-8"
                or reference["artifact"]["digest"] != expected_digest
            ):
                raise EvidenceAnchorError(
                    "evidence_anchor_artifact_invalid",
                    "source artifact is not the exact UTF-8 manuscript snapshot",
                )
            content = self.artifacts.read_text(project_id, reference_id)
        except ArtifactStoreOwnershipError as error:
            raise EvidenceAnchorError(
                "evidence_anchor_artifact_ownership_failed",
                "snapshot reference does not belong to the project",
                status=404,
            ) from error
        except ArtifactStoreError as error:
            raise EvidenceAnchorError(
                "evidence_anchor_artifact_invalid",
                f"snapshot reference failed verification: {error}",
            ) from error
        if digest_text(content) != expected_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_artifact_invalid",
                "snapshot bytes do not replay to the manuscript digest",
            )
        return reference, content

    def _hierarchy(
        self,
        project_id: str,
        version_id: str,
        expected_digest: str,
    ) -> dict[str, Any]:
        if self.db.one(
            "SELECT id FROM hierarchy_manifests WHERE project_id=? AND manuscript_version_id=?",
            (project_id, version_id),
        ) is None:
            raise EvidenceAnchorError(
                "evidence_anchor_hierarchy_missing",
                "manuscript version has no sealed hierarchy manifest",
            )
        try:
            hierarchy = self.hierarchies.inspect(project_id, version_id)
        except (HierarchyError, KeyError, ValueError) as error:
            raise EvidenceAnchorError(
                "evidence_anchor_hierarchy_invalid",
                f"hierarchy did not replay: {error}",
            ) from error
        if hierarchy["manuscriptDigest"] != expected_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_hierarchy_invalid",
                "hierarchy is bound to a different manuscript digest",
            )
        return hierarchy

    @staticmethod
    def _unit(hierarchy: Mapping[str, Any], unit_id: str) -> dict[str, Any]:
        matches = [dict(item) for item in hierarchy["units"] if item["unitId"] == unit_id]
        if len(matches) != 1:
            raise EvidenceAnchorError(
                "evidence_anchor_unit_unknown",
                "hierarchy unit is not uniquely active in the selected version",
                status=404,
            )
        return matches[0]

    @staticmethod
    def _structural_path(
        hierarchy: Mapping[str, Any],
        unit: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        by_id = {item["unitId"]: item for item in hierarchy["units"]}
        path: list[dict[str, Any]] = []
        for unit_id in unit["path"]:
            item = by_id.get(unit_id)
            if item is None:
                raise EvidenceAnchorError(
                    "evidence_anchor_hierarchy_invalid",
                    "hierarchy path contains an inactive unit",
                )
            path.append(
                {
                    "unitType": item["type"],
                    "ordinal": int(item["ordinal"]),
                    "titleKey": _normalized_title(item.get("title"), str(item["type"])),
                }
            )
        return path

    def _source_chunk_refs(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        version_id: str,
        unit: Mapping[str, Any],
        start: int,
        end: int,
    ) -> list[dict[str, Any]]:
        rows = self._all(
            connection,
            """SELECT * FROM chunks WHERE project_id=? AND manuscript_version_id=?
               AND start_offset<? AND end_offset>? ORDER BY ordinal""",
            (project_id, version_id, end, start),
        )
        allowed = set(unit.get("sourceChunkIds", []))
        references: list[dict[str, Any]] = []
        for row in rows:
            if row["id"] not in allowed or digest_text(str(row["content"])) != row["content_digest"]:
                raise EvidenceAnchorError(
                    "evidence_anchor_chunk_invalid",
                    "source chunk does not replay inside the hierarchy unit",
                )
            references.append(
                {
                    "chunkId": row["id"],
                    "chunkDigest": row["content_digest"],
                    "chunkStartOffset": int(row["start_offset"]),
                    "chunkEndOffset": int(row["end_offset"]),
                    "intersectionStartOffset": max(start, int(row["start_offset"])),
                    "intersectionEndOffset": min(end, int(row["end_offset"])),
                }
            )
        if not references:
            raise EvidenceAnchorError(
                "evidence_anchor_chunk_missing",
                "evidence range does not intersect a source chunk",
            )
        return references

    def _position_binding(
        self,
        *,
        project_id: str,
        owner: Mapping[str, Any],
        version: Mapping[str, Any],
        hierarchy: Mapping[str, Any],
        unit: Mapping[str, Any],
        snapshot_reference_id: str,
        snapshot_digest: str,
        start: int,
        end: int,
        quote: str,
    ) -> dict[str, Any]:
        content = str(version["content"])
        start, end = _offsets(start, end, "evidence offsets", len(content))
        quote = _text(quote, "quote", _MAX_QUOTE_CHARS)
        if content[start:end] != quote:
            raise EvidenceAnchorError(
                "evidence_anchor_quote_mismatch",
                "quote does not match the manuscript at the declared offsets",
            )
        unit_start, unit_end = int(unit["startOffset"]), int(unit["endOffset"])
        if start < unit_start or end > unit_end:
            raise EvidenceAnchorError(
                "evidence_anchor_unit_scope_mismatch",
                "evidence offsets fall outside the declared hierarchy unit",
            )
        if digest_text(content[unit_start:unit_end]) != unit["contentDigest"]:
            raise EvidenceAnchorError(
                "evidence_anchor_unit_tampered",
                "hierarchy unit content no longer matches its digest",
            )
        return {
            "projectId": project_id,
            "owner": _copy(dict(owner)),
            "manuscript": {
                "manuscriptVersionId": version["id"],
                "manuscriptDigest": version["content_digest"],
                "snapshotReferenceId": snapshot_reference_id,
                "snapshotDigest": snapshot_digest,
            },
            "hierarchy": {
                "manifestId": hierarchy["manifestId"],
                "projectionDigest": hierarchy["projectionDigest"],
                "hierarchyUnitId": unit["unitId"],
                "unitType": unit["type"],
                "unitDigest": unit["contentDigest"],
                "structuralPath": self._structural_path(hierarchy, unit),
            },
            "offsetUnit": "unicode-code-point",
            "offsets": {
                "manuscriptStartOffset": start,
                "manuscriptEndOffset": end,
                "unitStartOffset": start - unit_start,
                "unitEndOffset": end - unit_start,
            },
            "quote": {"text": quote, "quoteDigest": digest_text(quote)},
            "sourceChunkRefs": self._source_chunk_refs(
                self.db.connection,
                project_id,
                str(version["id"]),
                unit,
                start,
                end,
            ),
            "truthStatus": "source-text",
        }

    @staticmethod
    def _binding_digest(binding: Mapping[str, Any]) -> str:
        if binding.get("schemaVersion") == ANCHOR_SCHEMA_VERSION:
            return str(binding["recordDigest"])
        return str(binding["projectionDigest"])

    def _projection(
        self,
        binding: Mapping[str, Any],
        *,
        source_anchor_id: str,
        supersedes_digest: str,
        rebase_id: str,
        review_id: str | None,
    ) -> dict[str, Any]:
        identity = {
            "sourceAnchorId": source_anchor_id,
            "supersedesAnchorDigest": supersedes_digest,
            "rebaseId": rebase_id,
            "reviewId": review_id,
            "manuscriptVersionId": binding["manuscript"]["manuscriptVersionId"],
            "hierarchyUnitId": binding["hierarchy"]["hierarchyUnitId"],
            "quoteDigest": binding["quote"]["quoteDigest"],
            "offsets": binding["offsets"],
        }
        document = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "projectionId": f"eaproj-{_digest_document(identity)[:24]}",
            "sourceAnchorId": source_anchor_id,
            "supersedesAnchorDigest": supersedes_digest,
            "producedBy": {"rebaseId": rebase_id, "reviewId": review_id},
            **_copy(dict(binding)),
        }
        document["projectionDigest"] = _projection_digest(document)
        return document

    def create_anchor(
        self,
        project_id: str,
        anchor_id: str,
        anchor_key: str,
        *,
        owner_type: str,
        owner_id: str,
        owner_revision_id: str,
        manuscript_version_id: str,
        expected_manuscript_digest: str,
        hierarchy_unit_id: str,
        expected_unit_digest: str,
        source_snapshot_reference_id: str,
        expected_snapshot_digest: str,
        manuscript_start_offset: int,
        manuscript_end_offset: int,
        quote: str,
        expected_quote_digest: str,
        actor_id: str = "system:evidence-anchor",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        anchor_id = _identifier(anchor_id, "anchorId")
        anchor_key = _identifier(anchor_key, "anchorKey")
        actor_id = _identifier(actor_id, "actorId")
        manuscript_version_id = _identifier(manuscript_version_id, "manuscriptVersionId")
        hierarchy_unit_id = _identifier(hierarchy_unit_id, "hierarchyUnitId")
        expected_manuscript_digest = _digest(expected_manuscript_digest, "expectedManuscriptDigest")
        expected_unit_digest = _digest(expected_unit_digest, "expectedUnitDigest")
        expected_snapshot_digest = _digest(expected_snapshot_digest, "expectedSnapshotDigest")
        expected_quote_digest = _digest(expected_quote_digest, "expectedQuoteDigest")
        if expected_snapshot_digest != expected_manuscript_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_artifact_invalid",
                "snapshot and manuscript digests must be identical",
                status=400,
            )
        quote = _text(quote, "quote", _MAX_QUOTE_CHARS)
        if digest_text(quote) != expected_quote_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_quote_mismatch",
                "expectedQuoteDigest does not match quote",
                status=400,
            )
        existing_row = self.db.one("SELECT * FROM evidence_anchors WHERE id=?", (anchor_id,))
        version = self._version(
            self.db.connection,
            project_id,
            manuscript_version_id,
            expected_manuscript_digest,
        )
        owner = self._owner_binding(
            self.db.connection,
            project_id,
            owner_type,
            owner_id,
            owner_revision_id,
            manuscript_version_id,
        )
        reference, snapshot_content = self._snapshot(
            project_id,
            source_snapshot_reference_id,
            expected_snapshot_digest,
        )
        if snapshot_content != version["content"]:
            raise EvidenceAnchorError(
                "evidence_anchor_artifact_invalid",
                "snapshot content differs from the bound manuscript version",
            )
        hierarchy = self._hierarchy(project_id, manuscript_version_id, expected_manuscript_digest)
        unit = self._unit(hierarchy, hierarchy_unit_id)
        if unit["contentDigest"] != expected_unit_digest:
            raise EvidenceAnchorError(
                "evidence_anchor_unit_tampered",
                "expectedUnitDigest does not match the active hierarchy unit",
            )
        binding = self._position_binding(
            project_id=project_id,
            owner=owner,
            version=version,
            hierarchy=hierarchy,
            unit=unit,
            snapshot_reference_id=source_snapshot_reference_id,
            snapshot_digest=reference["artifact"]["digest"],
            start=manuscript_start_offset,
            end=manuscript_end_offset,
            quote=quote,
        )
        created_at = utc_now()
        document = {
            "schemaVersion": ANCHOR_SCHEMA_VERSION,
            "anchorId": anchor_id,
            "anchorKey": anchor_key,
            **binding,
            "immutable": True,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)
        identity_fields = {
            key: document[key]
            for key in (
                "anchorId", "anchorKey", "projectId", "owner", "manuscript",
                "hierarchy", "offsetUnit", "offsets", "quote", "sourceChunkRefs",
                "truthStatus", "immutable", "actorId",
            )
        }
        if existing_row is not None:
            stored = self._anchor_document(existing_row)
            if any(stored.get(key) != value for key, value in identity_fields.items()):
                raise EvidenceAnchorError(
                    "evidence_anchor_idempotency_conflict",
                    "anchorId already exists with different immutable inputs",
                )
            self.replay_anchor(project_id, anchor_id)
            return {
                "schemaVersion": "hapa.evidence-anchor-put-result.v1",
                "storeVersion": STORE_VERSION,
                "anchor": stored,
                "idempotentReplay": True,
                "ownerMutationPerformed": False,
            }
        with self.db.transaction() as connection:
            concurrent = self._one(connection, "SELECT * FROM evidence_anchors WHERE id=?", (anchor_id,))
            if concurrent is not None:
                stored = self._anchor_document(concurrent)
                if any(stored.get(key) != value for key, value in identity_fields.items()):
                    raise EvidenceAnchorError(
                        "evidence_anchor_idempotency_conflict",
                        "anchorId already exists with different immutable inputs",
                    )
                return {
                    "schemaVersion": "hapa.evidence-anchor-put-result.v1",
                    "storeVersion": STORE_VERSION,
                    "anchor": stored,
                    "idempotentReplay": True,
                    "ownerMutationPerformed": False,
                }
            self._version(connection, project_id, manuscript_version_id, expected_manuscript_digest)
            self._owner_binding(
                connection,
                project_id,
                owner_type,
                owner_id,
                owner_revision_id,
                manuscript_version_id,
            )
            connection.execute(
                """INSERT INTO evidence_anchors(
                   id,project_id,anchor_key,owner_type,owner_id,owner_revision_id,
                   manuscript_version_id,manuscript_digest,hierarchy_unit_id,unit_digest,
                   quote_digest,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    anchor_id,
                    project_id,
                    anchor_key,
                    owner_type,
                    owner_id,
                    owner_revision_id,
                    manuscript_version_id,
                    expected_manuscript_digest,
                    hierarchy_unit_id,
                    expected_unit_digest,
                    expected_quote_digest,
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "evidence-anchor.created",
                "evidence-anchor",
                anchor_id,
                {
                    "projectId": project_id,
                    "ownerType": owner_type,
                    "ownerId": owner_id,
                    "ownerRevisionId": owner_revision_id,
                    "manuscriptVersionId": manuscript_version_id,
                    "manuscriptDigest": expected_manuscript_digest,
                    "hierarchyUnitId": hierarchy_unit_id,
                    "unitDigest": expected_unit_digest,
                    "quoteDigest": expected_quote_digest,
                    "recordDigest": document["recordDigest"],
                    "contentInline": False,
                },
                actor_id=actor_id,
                correlation_id=anchor_id,
                connection=connection,
            )
        return {
            "schemaVersion": "hapa.evidence-anchor-put-result.v1",
            "storeVersion": STORE_VERSION,
            "anchor": document,
            "idempotentReplay": False,
            "ownerMutationPerformed": False,
        }

    def _transition(
        self,
        project_id: str,
        transition_kind: str,
        transition_id: str,
        transition_record_digest: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        transition_id = _identifier(transition_id, "transitionId")
        transition_record_digest = _digest(transition_record_digest, "transitionRecordDigest")
        try:
            if transition_kind == "branch-diff":
                diff = self.branches.get_diff(project_id, transition_id)
                if diff is None:
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_unknown",
                        "branch diff does not belong to the project",
                        status=404,
                    )
                if diff["recordDigest"] != transition_record_digest:
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_stale",
                        "branch diff record digest does not match",
                    )
                self.branches.replay_diff(project_id, transition_id)
                target = _copy(diff["target"])
                decision_id = None
                decision_digest = None
            elif transition_kind == "head-decision":
                decision = self.branches.get_decision(project_id, transition_id)
                if decision is None:
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_unknown",
                        "head decision does not belong to the project",
                        status=404,
                    )
                if decision["recordDigest"] != transition_record_digest:
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_stale",
                        "head decision record digest does not match",
                    )
                if decision["decision"] != "accept" or decision["proposalType"] != "branch-diff":
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_invalid",
                        "only an accepted branch-diff head decision can rebase evidence",
                    )
                self.branches.replay_decision(project_id, transition_id)
                diff = self.branches.get_diff(project_id, decision["proposalId"])
                if diff is None:
                    raise EvidenceAnchorError(
                        "evidence_anchor_transition_invalid",
                        "accepted head decision has no replayable branch diff",
                    )
                self.branches.replay_diff(project_id, diff["diffId"])
                target = {
                    "manuscriptVersionId": decision["resultingHead"]["manuscriptVersionId"],
                    "manuscriptDigest": decision["resultingHead"]["manuscriptDigest"],
                    "snapshotReferenceId": diff["target"]["snapshotReferenceId"],
                    "snapshotDigest": diff["target"]["snapshotDigest"],
                }
                decision_id = decision["decisionId"]
                decision_digest = decision["recordDigest"]
            else:
                raise EvidenceAnchorError(
                    "evidence_anchor_input_invalid",
                    "transitionKind must be branch-diff or head-decision",
                    status=400,
                )
        except BranchDiffError as error:
            raise EvidenceAnchorError(
                "evidence_anchor_transition_invalid",
                f"branch transition did not replay: {error}",
                status=error.status,
            ) from error
        if target["manuscriptDigest"] != target["snapshotDigest"]:
            raise EvidenceAnchorError(
                "evidence_anchor_transition_invalid",
                "transition target manuscript and snapshot digests differ",
            )
        target_version = self._version(
            self.db.connection,
            project_id,
            target["manuscriptVersionId"],
            target["manuscriptDigest"],
        )
        _, target_snapshot = self._snapshot(
            project_id,
            target["snapshotReferenceId"],
            target["snapshotDigest"],
        )
        if target_snapshot != target_version["content"]:
            raise EvidenceAnchorError(
                "evidence_anchor_transition_invalid",
                "transition target snapshot differs from its manuscript materialization",
            )
        transition = {
            "kind": transition_kind,
            "transitionId": transition_id,
            "transitionRecordDigest": transition_record_digest,
            "branchDiffId": diff["diffId"],
            "branchDiffRecordDigest": diff["recordDigest"],
            "headDecisionId": decision_id,
            "headDecisionRecordDigest": decision_digest,
            "source": {
                "manuscriptVersionId": diff["baseline"]["manuscriptVersionId"],
                "manuscriptDigest": diff["baseline"]["manuscriptDigest"],
                "snapshotReferenceId": diff["baseline"]["snapshotReferenceId"],
                "snapshotDigest": diff["baseline"]["snapshotDigest"],
            },
            "target": target,
            "changedSpansDigest": _digest_document({"items": diff["changedSpans"]}),
            "scopeDigest": _digest_document({"items": diff["scope"]}),
        }
        return transition, diff

    @staticmethod
    def _span_overlaps(span: Mapping[str, Any], start: int, end: int) -> bool:
        left, right = int(span["baseStartOffset"]), int(span["baseEndOffset"])
        if left == right:
            return start < left < end
        return max(start, left) < min(end, right)

    @staticmethod
    def _exact_occurrences(content: str, quote: str, start: int, end: int) -> list[int]:
        occurrences: list[int] = []
        cursor = start
        while cursor <= end - len(quote):
            found = content.find(quote, cursor, end)
            if found < 0:
                break
            occurrences.append(found)
            if len(occurrences) >= _MAX_CANDIDATES:
                break
            cursor = found + 1
        return occurrences

    def _target_unit_matches(
        self,
        hierarchy: Mapping[str, Any],
        structural_path: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in hierarchy["units"]:
            if self._structural_path(hierarchy, item) == list(structural_path):
                result.append(dict(item))
        return result

    def _candidate_match(
        self,
        *,
        rebase_id: str,
        source_anchor_id: str,
        source_anchor_digest: str,
        match_kind: str,
        confidence: float,
        changed_span_ids: Sequence[str],
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        projection = self._projection(
            binding,
            source_anchor_id=source_anchor_id,
            supersedes_digest=source_anchor_digest,
            rebase_id=rebase_id,
            review_id=None,
        )
        identity = {
            "rebaseId": rebase_id,
            "matchKind": match_kind,
            "projectionDigest": projection["projectionDigest"],
            "changedSpanIds": list(changed_span_ids),
        }
        return {
            "candidateMatchId": f"eamatch-{_digest_document(identity)[:24]}",
            "matchKind": match_kind,
            "confidence": round(float(confidence), 6),
            "structurallyBounded": True,
            "changedSpanIds": list(changed_span_ids),
            "anchor": projection,
        }

    def _compute_rebase(
        self,
        *,
        anchor: Mapping[str, Any],
        source_binding: Mapping[str, Any],
        source_anchor_digest: str,
        rebase_id: str,
        transition: Mapping[str, Any],
        diff: Mapping[str, Any],
    ) -> dict[str, Any]:
        source_manuscript = source_binding["manuscript"]
        if (
            source_manuscript["manuscriptVersionId"] != transition["source"]["manuscriptVersionId"]
            or source_manuscript["manuscriptDigest"] != transition["source"]["manuscriptDigest"]
            or source_manuscript["snapshotDigest"] != transition["source"]["snapshotDigest"]
        ):
            raise StaleEvidenceAnchorError(
                "transition baseline does not match the current effective anchor"
            )
        target = transition["target"]
        version = self._version(
            self.db.connection,
            anchor["projectId"],
            target["manuscriptVersionId"],
            target["manuscriptDigest"],
        )
        self._snapshot(
            anchor["projectId"],
            target["snapshotReferenceId"],
            target["snapshotDigest"],
        )
        hierarchy = self._hierarchy(
            anchor["projectId"],
            target["manuscriptVersionId"],
            target["manuscriptDigest"],
        )
        source_start = int(source_binding["offsets"]["manuscriptStartOffset"])
        source_end = int(source_binding["offsets"]["manuscriptEndOffset"])
        original_quote = str(source_binding["quote"]["text"])
        overlapping = [
            span for span in diff["changedSpans"]
            if self._span_overlaps(span, source_start, source_end)
        ]
        changed_spans = [
            {
                "spanId": span["spanId"],
                "operation": span["operation"],
                "baseStartOffset": span["baseStartOffset"],
                "baseEndOffset": span["baseEndOffset"],
                "targetStartOffset": span["targetStartOffset"],
                "targetEndOffset": span["targetEndOffset"],
                "beforeDigest": span["beforeDigest"],
                "afterDigest": span["afterDigest"],
                "overlapsSourceAnchor": self._span_overlaps(span, source_start, source_end),
            }
            for span in diff["changedSpans"]
        ]
        target_units = self._target_unit_matches(
            hierarchy,
            source_binding["hierarchy"]["structuralPath"],
        )
        candidates: list[dict[str, Any]] = []
        if len(target_units) != 1:
            return {
                "state": "out-of-scope",
                "confidence": 0.0,
                "candidateMatches": [],
                "resolvedAnchor": None,
                "autoRebased": False,
                "reviewRequired": True,
                "analysis": {
                    "changedSpans": changed_spans,
                    "overlappingChangedSpanIds": [span["spanId"] for span in overlapping],
                    "structuralTargetUnitCount": len(target_units),
                    "uniqueExactStructurallyBoundedMatch": False,
                },
            }
        target_unit = target_units[0]
        target_content = str(version["content"])
        unit_start, unit_end = int(target_unit["startOffset"]), int(target_unit["endOffset"])
        exact_starts = self._exact_occurrences(target_content, original_quote, unit_start, unit_end)
        changed_ids = [span["spanId"] for span in overlapping]
        for start in exact_starts:
            binding = self._position_binding(
                project_id=anchor["projectId"],
                owner=anchor["owner"],
                version=version,
                hierarchy=hierarchy,
                unit=target_unit,
                snapshot_reference_id=target["snapshotReferenceId"],
                snapshot_digest=target["snapshotDigest"],
                start=start,
                end=start + len(original_quote),
                quote=original_quote,
            )
            candidates.append(
                self._candidate_match(
                    rebase_id=rebase_id,
                    source_anchor_id=anchor["anchorId"],
                    source_anchor_digest=source_anchor_digest,
                    match_kind="exact-quote",
                    confidence=0.95 if overlapping else (1.0 if start == source_start else 0.99),
                    changed_span_ids=changed_ids,
                    binding=binding,
                )
            )
        if len(candidates) == 1:
            candidate_start = candidates[0]["anchor"]["offsets"]["manuscriptStartOffset"]
            state = "changed" if overlapping else ("exact" if candidate_start == source_start else "shifted")
            return {
                "state": state,
                "confidence": candidates[0]["confidence"],
                "candidateMatches": candidates,
                "resolvedAnchor": candidates[0]["anchor"],
                "autoRebased": True,
                "reviewRequired": False,
                "analysis": {
                    "changedSpans": changed_spans,
                    "overlappingChangedSpanIds": changed_ids,
                    "structuralTargetUnitCount": 1,
                    "uniqueExactStructurallyBoundedMatch": True,
                },
            }
        if len(candidates) > 1:
            return {
                "state": "ambiguous",
                "confidence": 0.5,
                "candidateMatches": candidates,
                "resolvedAnchor": None,
                "autoRebased": False,
                "reviewRequired": True,
                "analysis": {
                    "changedSpans": changed_spans,
                    "overlappingChangedSpanIds": changed_ids,
                    "structuralTargetUnitCount": 1,
                    "uniqueExactStructurallyBoundedMatch": False,
                },
            }
        approximate_ranges: list[tuple[int, int, list[str]]] = []
        for span in overlapping:
            start, end = int(span["targetStartOffset"]), int(span["targetEndOffset"])
            if start < end and unit_start <= start and end <= unit_end:
                approximate_ranges.append((start, end, [span["spanId"]]))
        if not approximate_ranges and not overlapping:
            delta = sum(
                (int(span["targetEndOffset"]) - int(span["targetStartOffset"]))
                - (int(span["baseEndOffset"]) - int(span["baseStartOffset"]))
                for span in diff["changedSpans"]
                if int(span["baseEndOffset"]) <= source_start
            )
            start = source_start + delta
            end = min(unit_end, start + len(original_quote))
            if unit_start <= start < end <= unit_end:
                approximate_ranges.append((start, end, []))
        seen_ranges: set[tuple[int, int]] = set()
        for start, end, span_ids in approximate_ranges:
            if (start, end) in seen_ranges:
                continue
            seen_ranges.add((start, end))
            candidate_quote = target_content[start:end]
            if not candidate_quote:
                continue
            similarity = difflib.SequenceMatcher(None, original_quote, candidate_quote, autojunk=False).ratio()
            confidence = min(0.89, max(0.1, similarity * 0.89))
            binding = self._position_binding(
                project_id=anchor["projectId"],
                owner=anchor["owner"],
                version=version,
                hierarchy=hierarchy,
                unit=target_unit,
                snapshot_reference_id=target["snapshotReferenceId"],
                snapshot_digest=target["snapshotDigest"],
                start=start,
                end=end,
                quote=candidate_quote,
            )
            candidates.append(
                self._candidate_match(
                    rebase_id=rebase_id,
                    source_anchor_id=anchor["anchorId"],
                    source_anchor_digest=source_anchor_digest,
                    match_kind="changed-span",
                    confidence=confidence,
                    changed_span_ids=span_ids,
                    binding=binding,
                )
            )
        candidates.sort(
            key=lambda item: (
                -float(item["confidence"]),
                int(item["anchor"]["offsets"]["manuscriptStartOffset"]),
                item["candidateMatchId"],
            )
        )
        state = "changed" if candidates else "deleted"
        return {
            "state": state,
            "confidence": candidates[0]["confidence"] if candidates else 0.0,
            "candidateMatches": candidates,
            "resolvedAnchor": None,
            "autoRebased": False,
            "reviewRequired": True,
            "analysis": {
                "changedSpans": changed_spans,
                "overlappingChangedSpanIds": changed_ids,
                "structuralTargetUnitCount": 1,
                "uniqueExactStructurallyBoundedMatch": False,
            },
        }

    def _ordered_rebases(self, anchor_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM evidence_anchor_rebases WHERE anchor_id=? ORDER BY sequence",
            (anchor_id,),
        )
        documents = [self._rebase_document(row) for row in rows]
        previous_id: str | None = None
        previous_digest: str | None = None
        for sequence, document in enumerate(documents, start=1):
            if (
                document["sequence"] != sequence
                or document["parentRebaseId"] != previous_id
                or document["parentRebaseDigest"] != previous_digest
            ):
                raise EvidenceAnchorError(
                    "evidence_anchor_replay_mismatch",
                    "rebase lineage is not a contiguous digest-linked chain",
                )
            previous_id = document["rebaseId"]
            previous_digest = document["recordDigest"]
        return documents

    def _ordered_reviews(self, rebase_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM evidence_anchor_rebase_reviews WHERE rebase_id=? ORDER BY sequence",
            (rebase_id,),
        )
        documents = [self._review_document(row) for row in rows]
        previous_id: str | None = None
        previous_digest: str | None = None
        for sequence, document in enumerate(documents, start=1):
            if (
                document["sequence"] != sequence
                or document["parentReviewId"] != previous_id
                or document["parentReviewDigest"] != previous_digest
            ):
                raise EvidenceAnchorError(
                    "evidence_anchor_replay_mismatch",
                    "review lineage is not a contiguous digest-linked chain",
                )
            previous_id = document["reviewId"]
            previous_digest = document["recordDigest"]
        return documents

    def _rebase_resolution(
        self,
        rebase: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        resolved = rebase.get("resolvedAnchor") if rebase.get("autoRebased") else None
        status = "active" if resolved is not None else "unresolved"
        for review in self._ordered_reviews(str(rebase["rebaseId"])):
            if review["decision"] in {"accept-candidate", "supply-correction"}:
                resolved = review["resolvedAnchor"]
                status = "active"
            elif review["decision"] == "confirm-deleted":
                resolved = None
                status = "deleted"
            else:
                resolved = None
                status = "unresolved"
        return (_copy(resolved) if resolved is not None else None), status

    def _effective_anchor(
        self,
        anchor: Mapping[str, Any],
        *,
        stop_before_rebase_id: str | None = None,
    ) -> dict[str, Any]:
        current: dict[str, Any] | None = _copy(dict(anchor))
        current_digest = str(anchor["recordDigest"])
        status = "active"
        previous_id: str | None = None
        previous_digest: str | None = None
        for rebase in self._ordered_rebases(str(anchor["anchorId"])):
            if rebase["rebaseId"] == stop_before_rebase_id:
                break
            if (
                rebase["parentRebaseId"] != previous_id
                or rebase["parentRebaseDigest"] != previous_digest
                or rebase["sourceAnchorDigest"] != current_digest
                or current is None
                or status != "active"
            ):
                raise EvidenceAnchorError(
                    "evidence_anchor_replay_mismatch",
                    "rebase source does not match the preceding effective anchor",
                )
            current, status = self._rebase_resolution(rebase)
            if current is not None:
                current_digest = self._binding_digest(current)
            previous_id = rebase["rebaseId"]
            previous_digest = rebase["recordDigest"]
        return {
            "binding": current,
            "bindingDigest": current_digest,
            "status": status,
            "tailRebaseId": previous_id,
            "tailRebaseDigest": previous_digest,
        }

    def propose_rebase(
        self,
        project_id: str,
        anchor_id: str,
        rebase_id: str,
        *,
        transition_kind: str,
        transition_id: str,
        transition_record_digest: str,
        expected_parent_rebase_id: str | None,
        expected_source_anchor_digest: str,
        actor_id: str = "system:evidence-anchor-rebase",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        anchor_id = _identifier(anchor_id, "anchorId")
        rebase_id = _identifier(rebase_id, "rebaseId")
        actor_id = _identifier(actor_id, "actorId")
        if expected_parent_rebase_id is not None:
            expected_parent_rebase_id = _identifier(expected_parent_rebase_id, "expectedParentRebaseId")
        expected_source_anchor_digest = _digest(
            expected_source_anchor_digest,
            "expectedSourceAnchorDigest",
        )
        anchor_row = self.db.one(
            "SELECT * FROM evidence_anchors WHERE id=? AND project_id=?",
            (anchor_id, project_id),
        )
        if anchor_row is None:
            raise EvidenceAnchorError(
                "evidence_anchor_unknown",
                "anchor does not belong to the project",
                status=404,
            )
        anchor = self._anchor_document(anchor_row)
        existing_row = self.db.one("SELECT * FROM evidence_anchor_rebases WHERE id=?", (rebase_id,))
        if existing_row is not None:
            stored = self._rebase_document(existing_row)
            expected = {
                "projectId": project_id,
                "anchorId": anchor_id,
                "parentRebaseId": expected_parent_rebase_id,
                "sourceAnchorDigest": expected_source_anchor_digest,
                "transitionKind": transition_kind,
                "transitionId": transition_id,
                "transitionRecordDigest": transition_record_digest,
                "actorId": actor_id,
            }
            actual = {
                "projectId": stored["projectId"],
                "anchorId": stored["anchorId"],
                "parentRebaseId": stored["parentRebaseId"],
                "sourceAnchorDigest": stored["sourceAnchorDigest"],
                "transitionKind": stored["transition"]["kind"],
                "transitionId": stored["transition"]["transitionId"],
                "transitionRecordDigest": stored["transition"]["transitionRecordDigest"],
                "actorId": stored["actorId"],
            }
            if actual != expected:
                raise EvidenceAnchorError(
                    "evidence_anchor_idempotency_conflict",
                    "rebaseId already exists with different immutable inputs",
                )
            self.replay_rebase(project_id, rebase_id)
            return {
                "schemaVersion": "hapa.evidence-anchor-rebase-result.v1",
                "storeVersion": STORE_VERSION,
                "rebase": stored,
                "idempotentReplay": True,
                "ownerMutationPerformed": False,
            }
        effective = self._effective_anchor(anchor)
        if effective["tailRebaseId"] != expected_parent_rebase_id:
            raise StaleEvidenceAnchorError("expected parent rebase is not the current tail")
        if effective["bindingDigest"] != expected_source_anchor_digest:
            raise StaleEvidenceAnchorError("expected source anchor digest is not current")
        if effective["binding"] is None or effective["status"] != "active":
            raise EvidenceAnchorError(
                "evidence_anchor_review_unresolved",
                "current anchor requires a human resolution before another rebase",
            )
        transition, diff = self._transition(
            project_id,
            transition_kind,
            transition_id,
            transition_record_digest,
        )
        computed = self._compute_rebase(
            anchor=anchor,
            source_binding=effective["binding"],
            source_anchor_digest=expected_source_anchor_digest,
            rebase_id=rebase_id,
            transition=transition,
            diff=diff,
        )
        sequence = len(self._ordered_rebases(anchor_id)) + 1
        created_at = utc_now()
        candidates_digest = _digest_document({"items": computed["candidateMatches"]})
        authority = {
            "automaticRebaseAllowed": computed["autoRebased"],
            "uniqueExactStructurallyBoundedMatchRequired": True,
            "humanReviewRequired": computed["reviewRequired"],
            "originalAnchorMutationPerformed": False,
            "ownerMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        document = {
            "schemaVersion": REBASE_SCHEMA_VERSION,
            "rebaseId": rebase_id,
            "anchorId": anchor_id,
            "projectId": project_id,
            "sequence": sequence,
            "parentRebaseId": effective["tailRebaseId"],
            "parentRebaseDigest": effective["tailRebaseDigest"],
            "sourceAnchorDigest": expected_source_anchor_digest,
            "transition": transition,
            "state": computed["state"],
            "confidence": computed["confidence"],
            "analysis": computed["analysis"],
            "candidateMatches": computed["candidateMatches"],
            "candidateMatchesDigest": candidates_digest,
            "resolvedAnchor": computed["resolvedAnchor"],
            "autoRebased": computed["autoRebased"],
            "reviewRequired": computed["reviewRequired"],
            "authority": authority,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)
        with self.db.transaction() as connection:
            concurrent = self._one(connection, "SELECT * FROM evidence_anchor_rebases WHERE id=?", (rebase_id,))
            if concurrent is not None:
                raise EvidenceAnchorError(
                    "evidence_anchor_idempotency_race",
                    "rebaseId appeared while the rebase was being prepared",
                )
            current_anchor_row = self._one(
                connection,
                "SELECT * FROM evidence_anchors WHERE id=? AND project_id=?",
                (anchor_id, project_id),
            )
            if current_anchor_row is None or self._anchor_document(current_anchor_row) != anchor:
                raise EvidenceAnchorError(
                    "evidence_anchor_store_tampered",
                    "source anchor changed while the rebase was being prepared",
                )
            current_effective = self._effective_anchor(anchor)
            if (
                current_effective["tailRebaseId"] != expected_parent_rebase_id
                or current_effective["bindingDigest"] != expected_source_anchor_digest
                or current_effective["status"] != "active"
            ):
                raise StaleEvidenceAnchorError()
            connection.execute(
                """INSERT INTO evidence_anchor_rebases(
                   id,anchor_id,project_id,sequence,parent_rebase_id,parent_rebase_digest,
                   source_anchor_digest,transition_kind,transition_id,transition_record_digest,
                   target_version_id,target_version_digest,state,confidence,auto_rebased,
                   review_required,candidate_matches_json,candidate_matches_digest,
                   resolved_anchor_json,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rebase_id,
                    anchor_id,
                    project_id,
                    sequence,
                    document["parentRebaseId"],
                    document["parentRebaseDigest"],
                    expected_source_anchor_digest,
                    transition_kind,
                    transition_id,
                    transition_record_digest,
                    transition["target"]["manuscriptVersionId"],
                    transition["target"]["manuscriptDigest"],
                    document["state"],
                    document["confidence"],
                    1 if document["autoRebased"] else 0,
                    1 if document["reviewRequired"] else 0,
                    json_dump(document["candidateMatches"]),
                    candidates_digest,
                    json_dump(document["resolvedAnchor"]) if document["resolvedAnchor"] is not None else None,
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "evidence-anchor.rebase-appended",
                "evidence-anchor",
                anchor_id,
                {
                    "projectId": project_id,
                    "rebaseId": rebase_id,
                    "rebaseRecordDigest": document["recordDigest"],
                    "sourceAnchorDigest": expected_source_anchor_digest,
                    "transitionKind": transition_kind,
                    "transitionId": transition_id,
                    "transitionRecordDigest": transition_record_digest,
                    "targetManuscriptVersionId": transition["target"]["manuscriptVersionId"],
                    "targetManuscriptDigest": transition["target"]["manuscriptDigest"],
                    "state": document["state"],
                    "confidence": document["confidence"],
                    "candidateMatchesDigest": candidates_digest,
                    "candidateMatchCount": len(document["candidateMatches"]),
                    "autoRebased": document["autoRebased"],
                    "reviewRequired": document["reviewRequired"],
                    "contentInline": False,
                },
                actor_id=actor_id,
                correlation_id=anchor_id,
                causation_id=transition_id,
                connection=connection,
            )
        return {
            "schemaVersion": "hapa.evidence-anchor-rebase-result.v1",
            "storeVersion": STORE_VERSION,
            "rebase": document,
            "idempotentReplay": False,
            "ownerMutationPerformed": False,
        }

    def _review_resolution(
        self,
        *,
        anchor: Mapping[str, Any],
        rebase: Mapping[str, Any],
        review_id: str,
        decision: str,
        selected_candidate_id: str | None,
        correction: Mapping[str, Any] | None,
        supersedes_digest: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if decision not in REVIEW_DECISIONS:
            raise EvidenceAnchorError(
                "evidence_anchor_input_invalid",
                "review decision is unsupported",
                status=400,
            )
        target = rebase["transition"]["target"]
        version = self._version(
            self.db.connection,
            anchor["projectId"],
            target["manuscriptVersionId"],
            target["manuscriptDigest"],
        )
        hierarchy = self._hierarchy(
            anchor["projectId"],
            target["manuscriptVersionId"],
            target["manuscriptDigest"],
        )
        checked_correction: dict[str, Any] | None = None
        binding: dict[str, Any] | None = None
        if decision == "accept-candidate":
            if correction is not None or selected_candidate_id is None:
                raise EvidenceAnchorError(
                    "evidence_anchor_input_invalid",
                    "accept-candidate requires only selectedCandidateId",
                    status=400,
                )
            selected_candidate_id = _identifier(selected_candidate_id, "selectedCandidateId")
            candidates = [
                item for item in rebase["candidateMatches"]
                if item["candidateMatchId"] == selected_candidate_id
            ]
            if len(candidates) != 1:
                raise EvidenceAnchorError(
                    "evidence_anchor_candidate_unknown",
                    "selected candidate does not belong to the rebase",
                    status=404,
                )
            candidate = candidates[0]["anchor"]
            unit = self._unit(hierarchy, candidate["hierarchy"]["hierarchyUnitId"])
            binding = self._position_binding(
                project_id=anchor["projectId"],
                owner=anchor["owner"],
                version=version,
                hierarchy=hierarchy,
                unit=unit,
                snapshot_reference_id=target["snapshotReferenceId"],
                snapshot_digest=target["snapshotDigest"],
                start=candidate["offsets"]["manuscriptStartOffset"],
                end=candidate["offsets"]["manuscriptEndOffset"],
                quote=candidate["quote"]["text"],
            )
        elif decision == "supply-correction":
            if selected_candidate_id is not None:
                raise EvidenceAnchorError(
                    "evidence_anchor_input_invalid",
                    "supply-correction does not accept selectedCandidateId",
                    status=400,
                )
            checked_correction = _closed(
                correction,
                {
                    "hierarchyUnitId", "expectedUnitDigest", "manuscriptStartOffset",
                    "manuscriptEndOffset", "quote", "expectedQuoteDigest",
                },
                "correction",
            )
            unit_id = _identifier(checked_correction["hierarchyUnitId"], "correction.hierarchyUnitId")
            unit_digest = _digest(checked_correction["expectedUnitDigest"], "correction.expectedUnitDigest")
            quote = _text(checked_correction["quote"], "correction.quote", _MAX_QUOTE_CHARS)
            quote_digest = _digest(checked_correction["expectedQuoteDigest"], "correction.expectedQuoteDigest")
            if digest_text(quote) != quote_digest:
                raise EvidenceAnchorError(
                    "evidence_anchor_quote_mismatch",
                    "correction expectedQuoteDigest does not match quote",
                    status=400,
                )
            unit = self._unit(hierarchy, unit_id)
            if unit["contentDigest"] != unit_digest:
                raise EvidenceAnchorError(
                    "evidence_anchor_unit_tampered",
                    "correction expectedUnitDigest does not match the target hierarchy unit",
                )
            binding = self._position_binding(
                project_id=anchor["projectId"],
                owner=anchor["owner"],
                version=version,
                hierarchy=hierarchy,
                unit=unit,
                snapshot_reference_id=target["snapshotReferenceId"],
                snapshot_digest=target["snapshotDigest"],
                start=checked_correction["manuscriptStartOffset"],
                end=checked_correction["manuscriptEndOffset"],
                quote=quote,
            )
        else:
            if selected_candidate_id is not None or correction is not None:
                raise EvidenceAnchorError(
                    "evidence_anchor_input_invalid",
                    f"{decision} accepts neither a candidate nor correction",
                    status=400,
                )
            if decision == "confirm-deleted" and rebase["state"] not in {
                "deleted", "changed", "ambiguous", "out-of-scope"
            }:
                raise EvidenceAnchorError(
                    "evidence_anchor_review_invalid",
                    "confirm-deleted is not valid for an exact automatic rebase",
                )
        resolved = (
            self._projection(
                binding,
                source_anchor_id=anchor["anchorId"],
                supersedes_digest=supersedes_digest,
                rebase_id=rebase["rebaseId"],
                review_id=review_id,
            )
            if binding is not None
            else None
        )
        return resolved, checked_correction

    def review_rebase(
        self,
        project_id: str,
        anchor_id: str,
        rebase_id: str,
        review_id: str,
        decision: str,
        *,
        expected_rebase_record_digest: str,
        expected_parent_review_id: str | None,
        rationale: str,
        actor_id: str,
        selected_candidate_id: str | None = None,
        correction: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        anchor_id = _identifier(anchor_id, "anchorId")
        rebase_id = _identifier(rebase_id, "rebaseId")
        review_id = _identifier(review_id, "reviewId")
        actor_id = _human_actor(actor_id)
        expected_rebase_record_digest = _digest(
            expected_rebase_record_digest,
            "expectedRebaseRecordDigest",
        )
        if expected_parent_review_id is not None:
            expected_parent_review_id = _identifier(expected_parent_review_id, "expectedParentReviewId")
        rationale = _text(rationale, "rationale", 4_000)
        anchor_row = self.db.one(
            "SELECT * FROM evidence_anchors WHERE id=? AND project_id=?",
            (anchor_id, project_id),
        )
        rebase_row = self.db.one(
            "SELECT * FROM evidence_anchor_rebases WHERE id=? AND anchor_id=? AND project_id=?",
            (rebase_id, anchor_id, project_id),
        )
        if anchor_row is None or rebase_row is None:
            raise EvidenceAnchorError(
                "evidence_anchor_rebase_unknown",
                "anchor rebase does not belong to the project",
                status=404,
            )
        anchor = self._anchor_document(anchor_row)
        rebase = self._rebase_document(rebase_row)
        if rebase["recordDigest"] != expected_rebase_record_digest:
            raise StaleEvidenceAnchorError("expected rebase record digest is stale")
        existing_row = self.db.one(
            "SELECT * FROM evidence_anchor_rebase_reviews WHERE id=?",
            (review_id,),
        )
        if existing_row is not None:
            stored = self._review_document(existing_row)
            expected = {
                "projectId": project_id,
                "anchorId": anchor_id,
                "rebaseId": rebase_id,
                "decision": decision,
                "selectedCandidateId": selected_candidate_id,
                "correction": _copy(correction),
                "rationale": rationale,
                "actorId": actor_id,
                "parentReviewId": expected_parent_review_id,
                "rebaseRecordDigest": expected_rebase_record_digest,
            }
            if any(stored.get(key) != value for key, value in expected.items()):
                raise EvidenceAnchorError(
                    "evidence_anchor_idempotency_conflict",
                    "reviewId already exists with different immutable inputs",
                )
            self.replay_review(project_id, review_id)
            return {
                "schemaVersion": "hapa.evidence-anchor-review-result.v1",
                "storeVersion": STORE_VERSION,
                "review": stored,
                "idempotentReplay": True,
                "ownerMutationPerformed": False,
            }
        reviews = self._ordered_reviews(rebase_id)
        tail = reviews[-1] if reviews else None
        if (tail["reviewId"] if tail else None) != expected_parent_review_id:
            raise StaleEvidenceAnchorError("expected parent review is not the current tail")
        supersedes_digest = rebase["sourceAnchorDigest"]
        if rebase.get("resolvedAnchor") is not None:
            supersedes_digest = rebase["resolvedAnchor"]["projectionDigest"]
        if tail is not None and tail.get("resolvedAnchor") is not None:
            supersedes_digest = tail["resolvedAnchor"]["projectionDigest"]
        resolved, checked_correction = self._review_resolution(
            anchor=anchor,
            rebase=rebase,
            review_id=review_id,
            decision=decision,
            selected_candidate_id=selected_candidate_id,
            correction=correction,
            supersedes_digest=supersedes_digest,
        )
        created_at = utc_now()
        document = {
            "schemaVersion": REVIEW_SCHEMA_VERSION,
            "reviewId": review_id,
            "projectId": project_id,
            "anchorId": anchor_id,
            "rebaseId": rebase_id,
            "rebaseRecordDigest": expected_rebase_record_digest,
            "sequence": len(reviews) + 1,
            "parentReviewId": tail["reviewId"] if tail else None,
            "parentReviewDigest": tail["recordDigest"] if tail else None,
            "decision": decision,
            "selectedCandidateId": selected_candidate_id,
            "correction": checked_correction,
            "rationale": rationale,
            "resolvedAnchor": resolved,
            "authority": {
                "humanReviewVerified": True,
                "originalAnchorMutationPerformed": False,
                "ownerMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            },
            "actorId": actor_id,
            "createdAt": created_at,
        }
        document["recordDigest"] = _record_digest(document)
        with self.db.transaction() as connection:
            current_rebase = self._one(
                connection,
                "SELECT * FROM evidence_anchor_rebases WHERE id=? AND anchor_id=? AND project_id=?",
                (rebase_id, anchor_id, project_id),
            )
            if current_rebase is None or self._rebase_document(current_rebase)["recordDigest"] != expected_rebase_record_digest:
                raise StaleEvidenceAnchorError("rebase changed while review was being prepared")
            current_tail = self._one(
                connection,
                """SELECT * FROM evidence_anchor_rebase_reviews
                   WHERE rebase_id=? ORDER BY sequence DESC LIMIT 1""",
                (rebase_id,),
            )
            if (current_tail["id"] if current_tail else None) != expected_parent_review_id:
                raise StaleEvidenceAnchorError("review tail changed while review was being prepared")
            connection.execute(
                """INSERT INTO evidence_anchor_rebase_reviews(
                   id,rebase_id,anchor_id,project_id,sequence,parent_review_id,
                   parent_review_digest,rebase_record_digest,decision,selected_candidate_id,
                   resolved_anchor_json,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    review_id,
                    rebase_id,
                    anchor_id,
                    project_id,
                    document["sequence"],
                    document["parentReviewId"],
                    document["parentReviewDigest"],
                    expected_rebase_record_digest,
                    decision,
                    selected_candidate_id,
                    json_dump(resolved) if resolved is not None else None,
                    json_dump(document),
                    document["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "evidence-anchor.review-appended",
                "evidence-anchor",
                anchor_id,
                {
                    "projectId": project_id,
                    "rebaseId": rebase_id,
                    "rebaseRecordDigest": expected_rebase_record_digest,
                    "reviewId": review_id,
                    "reviewRecordDigest": document["recordDigest"],
                    "decision": decision,
                    "selectedCandidateId": selected_candidate_id,
                    "resolvedAnchorDigest": resolved["projectionDigest"] if resolved else None,
                    "contentInline": False,
                },
                actor_id=actor_id,
                correlation_id=anchor_id,
                causation_id=rebase_id,
                connection=connection,
            )
        return {
            "schemaVersion": "hapa.evidence-anchor-review-result.v1",
            "storeVersion": STORE_VERSION,
            "review": document,
            "idempotentReplay": False,
            "ownerMutationPerformed": False,
        }

    def get_anchor(self, project_id: str, anchor_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        anchor_id = _identifier(anchor_id, "anchorId")
        row = self.db.one(
            "SELECT * FROM evidence_anchors WHERE id=? AND project_id=?",
            (anchor_id, project_id),
        )
        return self._anchor_document(row) if row is not None else None

    def get_rebase(self, project_id: str, rebase_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        rebase_id = _identifier(rebase_id, "rebaseId")
        row = self.db.one(
            "SELECT * FROM evidence_anchor_rebases WHERE id=? AND project_id=?",
            (rebase_id, project_id),
        )
        return self._rebase_document(row) if row is not None else None

    def get_review(self, project_id: str, review_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        review_id = _identifier(review_id, "reviewId")
        row = self.db.one(
            "SELECT * FROM evidence_anchor_rebase_reviews WHERE id=? AND project_id=?",
            (review_id, project_id),
        )
        return self._review_document(row) if row is not None else None

    def current_projection(self, project_id: str, anchor_id: str) -> dict[str, Any]:
        anchor = self.get_anchor(project_id, anchor_id)
        if anchor is None:
            raise EvidenceAnchorError(
                "evidence_anchor_unknown",
                "anchor does not belong to the project",
                status=404,
            )
        effective = self._effective_anchor(anchor)
        return {
            "schemaVersion": "hapa.evidence-anchor-current-projection.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "anchorId": anchor_id,
            "originalAnchorRecordDigest": anchor["recordDigest"],
            "tailRebaseId": effective["tailRebaseId"],
            "tailRebaseDigest": effective["tailRebaseDigest"],
            "status": effective["status"],
            "effectiveAnchor": effective["binding"],
            "effectiveAnchorDigest": effective["bindingDigest"] if effective["binding"] else None,
            "originalAnchorMutated": False,
            "ownerMutated": False,
        }

    def replay_anchor(self, project_id: str, anchor_id: str) -> dict[str, Any]:
        anchor = self.get_anchor(project_id, anchor_id)
        if anchor is None:
            raise EvidenceAnchorError(
                "evidence_anchor_unknown",
                "anchor does not belong to the project",
                status=404,
            )
        manuscript = anchor["manuscript"]
        hierarchy_binding = anchor["hierarchy"]
        quote_binding = anchor["quote"]
        version = self._version(
            self.db.connection,
            project_id,
            manuscript["manuscriptVersionId"],
            manuscript["manuscriptDigest"],
        )
        owner = self._owner_binding(
            self.db.connection,
            project_id,
            anchor["owner"]["ownerType"],
            anchor["owner"]["recordId"],
            anchor["owner"]["revisionId"],
            manuscript["manuscriptVersionId"],
        )
        reference, snapshot_content = self._snapshot(
            project_id,
            manuscript["snapshotReferenceId"],
            manuscript["snapshotDigest"],
        )
        if snapshot_content != version["content"] or reference["artifact"]["digest"] != manuscript["manuscriptDigest"]:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "anchor snapshot does not replay to its manuscript version",
            )
        hierarchy = self._hierarchy(
            project_id,
            manuscript["manuscriptVersionId"],
            manuscript["manuscriptDigest"],
        )
        unit = self._unit(hierarchy, hierarchy_binding["hierarchyUnitId"])
        if unit["contentDigest"] != hierarchy_binding["unitDigest"]:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "anchor hierarchy unit digest does not replay",
            )
        rebuilt = self._position_binding(
            project_id=project_id,
            owner=owner,
            version=version,
            hierarchy=hierarchy,
            unit=unit,
            snapshot_reference_id=manuscript["snapshotReferenceId"],
            snapshot_digest=manuscript["snapshotDigest"],
            start=anchor["offsets"]["manuscriptStartOffset"],
            end=anchor["offsets"]["manuscriptEndOffset"],
            quote=quote_binding["text"],
        )
        for field in (
            "projectId", "owner", "manuscript", "hierarchy", "offsetUnit",
            "offsets", "quote", "sourceChunkRefs", "truthStatus",
        ):
            if rebuilt[field] != anchor[field]:
                raise EvidenceAnchorError(
                    "evidence_anchor_replay_mismatch",
                    f"anchor {field} does not replay from source custody",
                )
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "anchorId": anchor_id,
            "recordDigest": anchor["recordDigest"],
            "replayType": "anchor",
            "valid": True,
            "writePerformed": False,
        }

    def replay_rebase(self, project_id: str, rebase_id: str) -> dict[str, Any]:
        rebase = self.get_rebase(project_id, rebase_id)
        if rebase is None:
            raise EvidenceAnchorError(
                "evidence_anchor_rebase_unknown",
                "rebase does not belong to the project",
                status=404,
            )
        anchor = self.get_anchor(project_id, rebase["anchorId"])
        if anchor is None:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "rebase source anchor is missing",
            )
        before = self._effective_anchor(anchor, stop_before_rebase_id=rebase_id)
        if (
            before["tailRebaseId"] != rebase["parentRebaseId"]
            or before["tailRebaseDigest"] != rebase["parentRebaseDigest"]
            or before["bindingDigest"] != rebase["sourceAnchorDigest"]
            or before["binding"] is None
            or before["status"] != "active"
        ):
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "rebase source lineage does not replay",
            )
        transition, diff = self._transition(
            project_id,
            rebase["transition"]["kind"],
            rebase["transition"]["transitionId"],
            rebase["transition"]["transitionRecordDigest"],
        )
        computed = self._compute_rebase(
            anchor=anchor,
            source_binding=before["binding"],
            source_anchor_digest=before["bindingDigest"],
            rebase_id=rebase_id,
            transition=transition,
            diff=diff,
        )
        expected = {
            "transition": transition,
            "state": computed["state"],
            "confidence": computed["confidence"],
            "analysis": computed["analysis"],
            "candidateMatches": computed["candidateMatches"],
            "candidateMatchesDigest": _digest_document({"items": computed["candidateMatches"]}),
            "resolvedAnchor": computed["resolvedAnchor"],
            "autoRebased": computed["autoRebased"],
            "reviewRequired": computed["reviewRequired"],
        }
        if any(rebase.get(key) != value for key, value in expected.items()):
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "stored rebase does not match deterministic recomputation",
            )
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "anchorId": rebase["anchorId"],
            "rebaseId": rebase_id,
            "recordDigest": rebase["recordDigest"],
            "replayType": "rebase",
            "state": rebase["state"],
            "valid": True,
            "writePerformed": False,
        }

    def replay_review(self, project_id: str, review_id: str) -> dict[str, Any]:
        review = self.get_review(project_id, review_id)
        if review is None:
            raise EvidenceAnchorError(
                "evidence_anchor_review_unknown",
                "review does not belong to the project",
                status=404,
            )
        anchor = self.get_anchor(project_id, review["anchorId"])
        rebase = self.get_rebase(project_id, review["rebaseId"])
        if anchor is None or rebase is None or rebase["recordDigest"] != review["rebaseRecordDigest"]:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "review's anchor or rebase binding does not replay",
            )
        reviews = self._ordered_reviews(review["rebaseId"])
        index = next((i for i, item in enumerate(reviews) if item["reviewId"] == review_id), None)
        if index is None:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "review is disconnected from its chain",
            )
        prior = reviews[index - 1] if index > 0 else None
        if (
            review["parentReviewId"] != (prior["reviewId"] if prior else None)
            or review["parentReviewDigest"] != (prior["recordDigest"] if prior else None)
        ):
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "review parent digest does not replay",
            )
        supersedes_digest = rebase["sourceAnchorDigest"]
        if rebase.get("resolvedAnchor") is not None:
            supersedes_digest = rebase["resolvedAnchor"]["projectionDigest"]
        if prior is not None and prior.get("resolvedAnchor") is not None:
            supersedes_digest = prior["resolvedAnchor"]["projectionDigest"]
        rebuilt, checked_correction = self._review_resolution(
            anchor=anchor,
            rebase=rebase,
            review_id=review_id,
            decision=review["decision"],
            selected_candidate_id=review["selectedCandidateId"],
            correction=review["correction"],
            supersedes_digest=supersedes_digest,
        )
        if rebuilt != review["resolvedAnchor"] or checked_correction != review["correction"]:
            raise EvidenceAnchorError(
                "evidence_anchor_replay_mismatch",
                "human review resolution does not replay",
            )
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "anchorId": review["anchorId"],
            "rebaseId": review["rebaseId"],
            "reviewId": review_id,
            "recordDigest": review["recordDigest"],
            "replayType": "review",
            "decision": review["decision"],
            "valid": True,
            "writePerformed": False,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise EvidenceAnchorError(
                "evidence_anchor_project_unknown",
                "project does not exist",
                status=404,
            )
        errors: list[dict[str, str]] = []
        anchor_rows = self.db.all(
            "SELECT id FROM evidence_anchors WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        rebase_count = 0
        review_count = 0
        active_count = 0
        unresolved_count = 0
        deleted_count = 0
        for row in anchor_rows:
            anchor_id = row["id"]
            try:
                self.replay_anchor(project_id, anchor_id)
                for rebase in self._ordered_rebases(anchor_id):
                    self.replay_rebase(project_id, rebase["rebaseId"])
                    rebase_count += 1
                    for review in self._ordered_reviews(rebase["rebaseId"]):
                        self.replay_review(project_id, review["reviewId"])
                        review_count += 1
                projection = self.current_projection(project_id, anchor_id)
                if projection["status"] == "active":
                    active_count += 1
                elif projection["status"] == "deleted":
                    deleted_count += 1
                else:
                    unresolved_count += 1
            except EvidenceAnchorError as error:
                errors.append(
                    {
                        "anchorId": anchor_id,
                        "code": error.code,
                        "error": str(error),
                    }
                )
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "anchorCount": len(anchor_rows),
            "rebaseCount": rebase_count,
            "reviewCount": review_count,
            "activeCount": active_count,
            "unresolvedCount": unresolved_count,
            "deletedCount": deleted_count,
            "errors": errors,
            "valid": not errors,
            "writePerformed": False,
        }
