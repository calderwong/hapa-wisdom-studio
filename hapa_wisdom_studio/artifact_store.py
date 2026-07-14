from __future__ import annotations

import copy
import errno
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Mapping, Sequence

from .db import Database, json_dump, new_id, utc_now


STORE_VERSION = "hapa-content-artifact-store/1.0.0"
REFERENCE_VERSION = "hapa.content-artifact-reference.v1"
PUT_RESULT_VERSION = "hapa.content-artifact-put-result.v1"
REPLAY_VERSION = "hapa.content-artifact-replay.v1"
VERIFICATION_VERSION = "hapa.content-artifact-verification.v1"
EXPORT_VERSION = "hapa.content-artifact-export.v1"
RESTORE_VERSION = "hapa.content-artifact-restore.v1"

ARTIFACT_KINDS = ("manuscript-snapshot", "manuscript-diff")
OWNER_TYPES = (
    "project",
    "manuscript-version",
    "source-document",
    "analysis-run",
    "revision-transaction",
    "proposal",
    "revision-pass-track",
    "revision-pass-evaluation",
)
ATTRIBUTE_FIELDS = {
    "label",
    "sourceName",
    "wordCount",
    "changeSummary",
    "baseArtifactDigest",
    "targetArtifactDigest",
    "formatVersion",
    "annotations",
}

_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_RELATION_RE = re.compile(r"^[a-z][a-z0-9.-]{0,63}$")
_MEDIA_TYPE_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}$")
_ANNOTATION_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
_CHUNK_SIZE = 1024 * 1024
_MAX_MANIFEST_BYTES = 64 * 1024 * 1024
_MAX_REFERENCES = 100_000
_MAX_BLOBS = 100_000


class ArtifactStoreError(ValueError):
    """A content-artifact operation violated its closed storage contract."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class ArtifactStoreIntegrityError(ArtifactStoreError):
    """Stored bytes or sealed metadata no longer replay to their digest."""

    def __init__(self, message: str):
        super().__init__("artifact_store_integrity_failed", message, 409)


class ArtifactStoreOwnershipError(ArtifactStoreError):
    """A caller attempted to cross a project ownership boundary."""

    def __init__(self, message: str = "artifact reference does not belong to the project"):
        super().__init__("artifact_store_ownership_failed", message, 404)


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest_document(value: Mapping[str, Any]) -> str:
    return _digest_bytes(json_dump(dict(value)).encode("utf-8"))


def _require_digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} must be a lowercase SHA-256 digest")
    return value


def _require_identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} is not a safe identifier")
    return value


def _require_text(value: Any, label: str, maximum: int, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} must be text")
    result = value.strip()
    if not result or len(result) > maximum or any(ord(character) < 32 and character not in "\t\n\r" for character in result):
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} must contain 1 to {maximum} safe characters")
    return result


def _require_timestamp(value: Any, label: str) -> str:
    result = _require_text(value, label, 64)
    assert result is not None
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None:
        raise ArtifactStoreError("artifact_store_input_invalid", f"{label} must include a timezone")
    return result


def _require_media_type(value: Any) -> str:
    if not isinstance(value, str):
        raise ArtifactStoreError("artifact_store_input_invalid", "mediaType must be text")
    result = value.strip().lower()
    if not _MEDIA_TYPE_RE.fullmatch(result):
        raise ArtifactStoreError("artifact_store_input_invalid", "mediaType must be a simple IANA-style media type")
    return result


def _safe_source_name(value: Any) -> str | None:
    result = _require_text(value, "attributes.sourceName", 255, nullable=True)
    if result is not None and (result in {".", ".."} or "/" in result or "\\" in result):
        raise ArtifactStoreError("artifact_store_path_invalid", "attributes.sourceName must be a base name, not a path")
    return result


def _annotations(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        value = [{"key": key, "value": item} for key, item in value.items()]
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)) or len(value) > 100:
        raise ArtifactStoreError("artifact_store_input_invalid", "attributes.annotations must contain at most 100 key/value entries")
    result: list[dict[str, str]] = []
    keys: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, Mapping) or set(item) != {"key", "value"}:
            raise ArtifactStoreError(
                "artifact_store_input_invalid",
                f"attributes.annotations[{index}] must contain exactly key and value",
            )
        key = item["key"]
        if not isinstance(key, str) or not _ANNOTATION_KEY_RE.fullmatch(key):
            raise ArtifactStoreError("artifact_store_input_invalid", f"attributes.annotations[{index}].key is invalid")
        annotation = _require_text(item["value"], f"attributes.annotations[{index}].value", 2_000)
        assert annotation is not None
        if key in keys:
            raise ArtifactStoreError("artifact_store_input_invalid", "attributes.annotations keys must be unique")
        keys.add(key)
        result.append({"key": key, "value": annotation})
    return sorted(result, key=lambda item: item["key"])


def _normalize_attributes(value: Mapping[str, Any] | None, artifact_kind: str, *, closed: bool = False) -> dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ArtifactStoreError("artifact_store_input_invalid", "attributes must be an object")
    if closed and set(value) != ATTRIBUTE_FIELDS:
        raise ArtifactStoreError("artifact_store_input_invalid", "attributes must use the closed reference schema")
    unknown = sorted(set(value) - ATTRIBUTE_FIELDS)
    if unknown:
        raise ArtifactStoreError("artifact_store_input_invalid", f"attributes has unsupported fields: {', '.join(unknown)}")
    word_count = value.get("wordCount")
    if word_count is not None and (isinstance(word_count, bool) or not isinstance(word_count, int) or word_count < 0):
        raise ArtifactStoreError("artifact_store_input_invalid", "attributes.wordCount must be a non-negative integer or null")
    base_digest = value.get("baseArtifactDigest")
    target_digest = value.get("targetArtifactDigest")
    if base_digest is not None:
        base_digest = _require_digest(base_digest, "attributes.baseArtifactDigest")
    if target_digest is not None:
        target_digest = _require_digest(target_digest, "attributes.targetArtifactDigest")
    result = {
        "label": _require_text(value.get("label"), "attributes.label", 500, nullable=True),
        "sourceName": _safe_source_name(value.get("sourceName")),
        "wordCount": word_count,
        "changeSummary": _require_text(value.get("changeSummary"), "attributes.changeSummary", 4_000, nullable=True),
        "baseArtifactDigest": base_digest,
        "targetArtifactDigest": target_digest,
        "formatVersion": _require_text(value.get("formatVersion", "1"), "attributes.formatVersion", 100),
        "annotations": _annotations(value.get("annotations")),
    }
    if artifact_kind == "manuscript-snapshot" and (base_digest is not None or target_digest is not None):
        raise ArtifactStoreError(
            "artifact_store_input_invalid",
            "manuscript snapshots cannot claim baseArtifactDigest or targetArtifactDigest",
        )
    if artifact_kind == "manuscript-diff":
        if base_digest is None or target_digest is None:
            raise ArtifactStoreError(
                "artifact_store_input_invalid",
                "manuscript diffs require baseArtifactDigest and targetArtifactDigest",
            )
        if base_digest == target_digest:
            raise ArtifactStoreError("artifact_store_input_invalid", "manuscript diff base and target digests must differ")
    return result


def _blob_relative_path(digest: str) -> str:
    _require_digest(digest, "artifact digest")
    return f"sha256/{digest[:2]}/{digest}"


def _bundle_blob_path(digest: str) -> str:
    return "blobs/" + _blob_relative_path(digest)


def _safe_bundle_member(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ArtifactStoreError("artifact_store_path_invalid", "bundle member path is invalid")
    pure = PurePosixPath(value)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        raise ArtifactStoreError("artifact_store_path_invalid", "bundle member path attempts traversal")
    return value


def _build_reference_document(
    *,
    reference_id: str,
    project_id: str,
    digest: str,
    byte_count: int,
    artifact_kind: str,
    media_type: str,
    encoding: str | None,
    owner_type: str,
    owner_id: str,
    relation: str,
    attributes: Mapping[str, Any],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    document = {
        "schemaVersion": REFERENCE_VERSION,
        "referenceId": reference_id,
        "projectId": project_id,
        "artifact": {
            "algorithm": "sha256",
            "digest": digest,
            "byteCount": byte_count,
        },
        "classification": {
            "artifactKind": artifact_kind,
            "mediaType": media_type,
            "encoding": encoding,
        },
        "owner": {
            "type": owner_type,
            "id": owner_id,
            "relation": relation,
        },
        "attributes": copy.deepcopy(dict(attributes)),
        "attributesDigest": _digest_document(attributes),
        "actorId": actor_id,
        "createdAt": created_at,
    }
    document["recordDigest"] = _digest_document(document)
    return document


def validate_artifact_reference(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact reference must be an object")
    item = copy.deepcopy(dict(value))
    expected = {
        "schemaVersion", "referenceId", "projectId", "artifact", "classification",
        "owner", "attributes", "attributesDigest", "actorId", "createdAt", "recordDigest",
    }
    if set(item) != expected:
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact reference must use the closed v1 schema")
    if item["schemaVersion"] != REFERENCE_VERSION:
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact reference schemaVersion is unsupported")
    reference_id = _require_identifier(item["referenceId"], "referenceId")
    project_id = _require_identifier(item["projectId"], "projectId")
    actor_id = _require_identifier(item["actorId"], "actorId")
    created_at = _require_timestamp(item["createdAt"], "createdAt")

    artifact = item["artifact"]
    if not isinstance(artifact, Mapping) or set(artifact) != {"algorithm", "digest", "byteCount"}:
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact must contain algorithm, digest, and byteCount")
    if artifact["algorithm"] != "sha256":
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact algorithm must be sha256")
    digest = _require_digest(artifact["digest"], "artifact.digest")
    byte_count = artifact["byteCount"]
    if isinstance(byte_count, bool) or not isinstance(byte_count, int) or byte_count <= 0:
        raise ArtifactStoreError("artifact_store_input_invalid", "artifact.byteCount must be a positive integer")

    classification = item["classification"]
    if not isinstance(classification, Mapping) or set(classification) != {"artifactKind", "mediaType", "encoding"}:
        raise ArtifactStoreError("artifact_store_input_invalid", "classification must use its closed schema")
    artifact_kind = classification["artifactKind"]
    if artifact_kind not in ARTIFACT_KINDS:
        raise ArtifactStoreError("artifact_store_input_invalid", "classification.artifactKind is unsupported")
    media_type = _require_media_type(classification["mediaType"])
    encoding = classification["encoding"]
    if encoding not in {None, "utf-8"}:
        raise ArtifactStoreError("artifact_store_input_invalid", "classification.encoding must be utf-8 or null")

    owner = item["owner"]
    if not isinstance(owner, Mapping) or set(owner) != {"type", "id", "relation"}:
        raise ArtifactStoreError("artifact_store_input_invalid", "owner must use its closed schema")
    owner_type = owner["type"]
    if owner_type not in OWNER_TYPES:
        raise ArtifactStoreError("artifact_store_input_invalid", "owner.type is unsupported")
    owner_id = _require_identifier(owner["id"], "owner.id")
    relation = owner["relation"]
    if not isinstance(relation, str) or not _RELATION_RE.fullmatch(relation):
        raise ArtifactStoreError("artifact_store_input_invalid", "owner.relation is invalid")
    attributes = _normalize_attributes(item["attributes"], artifact_kind, closed=True)
    if _require_digest(item["attributesDigest"], "attributesDigest") != _digest_document(attributes):
        raise ArtifactStoreIntegrityError("artifact reference attributes digest does not replay")
    rebuilt = _build_reference_document(
        reference_id=reference_id,
        project_id=project_id,
        digest=digest,
        byte_count=byte_count,
        artifact_kind=artifact_kind,
        media_type=media_type,
        encoding=encoding,
        owner_type=owner_type,
        owner_id=owner_id,
        relation=relation,
        attributes=attributes,
        actor_id=actor_id,
        created_at=created_at,
    )
    if _require_digest(item["recordDigest"], "recordDigest") != rebuilt["recordDigest"] or item != rebuilt:
        raise ArtifactStoreIntegrityError("artifact reference record digest or normalized fields do not replay")
    return item


class ContentArtifactStore:
    """Immutable SHA-256 blob storage with append-only project references.

    Bytes are globally deduplicated, but reads are always authorized through a
    project-owned reference. SQLite stores only bounded metadata and digests;
    manuscript bodies remain in the content-addressed filesystem.
    """

    def __init__(self, db: Database, root: str | Path | None = None):
        self.db = db
        configured = root or os.environ.get("HAPA_WISDOM_STUDIO_ARTIFACT_ROOT") or (db.path.parent / "artifacts")
        candidate = Path(configured).expanduser()
        candidate.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root = candidate.resolve(strict=True)
        if not self.root.is_dir():
            raise ArtifactStoreError("artifact_store_path_invalid", "artifact root is not a directory")
        self.max_artifact_bytes = self._environment_limit(
            "HAPA_WISDOM_STUDIO_MAX_ARTIFACT_BYTES", 2 * 1024 * 1024 * 1024
        )
        self.max_bundle_bytes = self._environment_limit(
            "HAPA_WISDOM_STUDIO_MAX_BUNDLE_BYTES", 8 * 1024 * 1024 * 1024
        )
        self._staging = self.root / ".staging"
        self._staging.mkdir(mode=0o700, exist_ok=True)
        self._assert_inside_root(self._staging)
        self._assert_no_symlink_components(self._staging)
        self._init_schema()

    @staticmethod
    def _environment_limit(name: str, default: int) -> int:
        raw = os.environ.get(name)
        if raw is None:
            return default
        try:
            result = int(raw)
        except ValueError as error:
            raise ArtifactStoreError("artifact_store_configuration_invalid", f"{name} must be an integer") from error
        if result < _CHUNK_SIZE:
            raise ArtifactStoreError("artifact_store_configuration_invalid", f"{name} must be at least {_CHUNK_SIZE}")
        return result

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS content_artifact_blobs (
              digest TEXT PRIMARY KEY CHECK(length(digest) = 64),
              algorithm TEXT NOT NULL CHECK(algorithm = 'sha256'),
              byte_count INTEGER NOT NULL CHECK(byte_count > 0),
              storage_relpath TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content_artifact_references (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              digest TEXT NOT NULL REFERENCES content_artifact_blobs(digest),
              artifact_kind TEXT NOT NULL CHECK(artifact_kind IN ('manuscript-snapshot','manuscript-diff')),
              media_type TEXT NOT NULL,
              encoding TEXT CHECK(encoding IS NULL OR encoding = 'utf-8'),
              owner_type TEXT NOT NULL CHECK(owner_type IN (
                'project','manuscript-version','source-document','analysis-run',
                'revision-transaction','proposal','revision-pass-track','revision-pass-evaluation'
              )),
              owner_id TEXT NOT NULL,
              relation TEXT NOT NULL,
              attributes_json TEXT NOT NULL,
              attributes_digest TEXT NOT NULL CHECK(length(attributes_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64)
            );
            CREATE INDEX IF NOT EXISTS idx_content_artifact_references_project
              ON content_artifact_references(project_id, sequence);
            CREATE INDEX IF NOT EXISTS idx_content_artifact_references_digest
              ON content_artifact_references(project_id, digest, sequence);
            CREATE INDEX IF NOT EXISTS idx_content_artifact_references_owner
              ON content_artifact_references(project_id, owner_type, owner_id, relation, sequence);
            CREATE TRIGGER IF NOT EXISTS content_artifact_blobs_no_update
            BEFORE UPDATE ON content_artifact_blobs
            BEGIN SELECT RAISE(ABORT, 'content artifact blobs are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS content_artifact_blobs_no_delete
            BEFORE DELETE ON content_artifact_blobs
            BEGIN SELECT RAISE(ABORT, 'content artifact blobs are durable'); END;
            CREATE TRIGGER IF NOT EXISTS content_artifact_references_no_update
            BEFORE UPDATE ON content_artifact_references
            BEGIN SELECT RAISE(ABORT, 'content artifact references are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS content_artifact_references_no_delete
            BEFORE DELETE ON content_artifact_references
            BEGIN SELECT RAISE(ABORT, 'content artifact references are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _assert_inside_root(self, path: Path) -> Path:
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(self.root)
        except ValueError as error:
            raise ArtifactStoreError("artifact_store_path_invalid", "artifact path escaped the configured root") from error
        return path

    def _assert_no_symlink_components(self, path: Path) -> None:
        self._assert_inside_root(path)
        try:
            relative = path.relative_to(self.root)
        except ValueError as error:
            raise ArtifactStoreError("artifact_store_path_invalid", "artifact path escaped the configured root") from error
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.exists() or current.is_symlink():
                if current.is_symlink():
                    raise ArtifactStoreError("artifact_store_path_invalid", "artifact path contains a symlink")

    def _blob_path(self, digest: str, stored_relpath: str | None = None) -> Path:
        expected = _blob_relative_path(digest)
        if stored_relpath is not None and stored_relpath != expected:
            raise ArtifactStoreIntegrityError("stored artifact path is not derived from its digest")
        lexical = self.root.joinpath(*PurePosixPath(expected).parts)
        self._assert_inside_root(lexical)
        self._assert_no_symlink_components(lexical.parent)
        return lexical

    def _table_exists(self, name: str) -> bool:
        return self.db.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone() is not None

    def _assert_project(self, project_id: str) -> None:
        _require_identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise ArtifactStoreOwnershipError("project does not exist")

    def _assert_owner(self, project_id: str, owner_type: str, owner_id: str) -> None:
        if owner_type not in OWNER_TYPES:
            raise ArtifactStoreError("artifact_store_input_invalid", "ownerType is unsupported")
        _require_identifier(owner_id, "ownerId")
        query: str | None = None
        params: tuple[Any, ...] = ()
        if owner_type == "project":
            if owner_id != project_id:
                raise ArtifactStoreOwnershipError("project owner identity does not match projectId")
            return
        if owner_type == "manuscript-version":
            query, params = "SELECT 1 FROM manuscript_versions WHERE id=? AND project_id=?", (owner_id, project_id)
        elif owner_type == "source-document":
            query, params = "SELECT 1 FROM source_documents WHERE id=? AND project_id=?", (owner_id, project_id)
        elif owner_type == "analysis-run":
            query, params = "SELECT 1 FROM analysis_runs WHERE id=? AND project_id=?", (owner_id, project_id)
        elif owner_type == "revision-transaction":
            query, params = "SELECT 1 FROM revision_transactions WHERE id=? AND project_id=?", (owner_id, project_id)
        elif owner_type == "proposal":
            query, params = (
                """SELECT 1 FROM proposals p JOIN revision_transactions t ON t.id=p.transaction_id
                   WHERE p.id=? AND t.project_id=?""",
                (owner_id, project_id),
            )
        elif owner_type == "revision-pass-track":
            if not self._table_exists("revision_pass_tracks"):
                raise ArtifactStoreOwnershipError("revision-pass store is not initialized")
            query, params = "SELECT 1 FROM revision_pass_tracks WHERE id=? AND project_id=?", (owner_id, project_id)
        elif owner_type == "revision-pass-evaluation":
            if not self._table_exists("revision_pass_evaluations"):
                raise ArtifactStoreOwnershipError("revision-pass store is not initialized")
            query, params = "SELECT 1 FROM revision_pass_evaluations WHERE id=? AND project_id=?", (owner_id, project_id)
        if query is None or self.db.connection.execute(query, params).fetchone() is None:
            raise ArtifactStoreOwnershipError("artifact owner does not belong to the project")

    def _assert_diff_bindings(
        self,
        project_id: str,
        attributes: Mapping[str, Any],
        bundled_snapshot_digests: set[str] | None = None,
    ) -> None:
        for field in ("baseArtifactDigest", "targetArtifactDigest"):
            digest = attributes[field]
            assert isinstance(digest, str)
            if bundled_snapshot_digests is not None and digest in bundled_snapshot_digests:
                continue
            row = self.db.connection.execute(
                """SELECT 1 FROM content_artifact_references
                   WHERE project_id=? AND digest=? AND artifact_kind='manuscript-snapshot' LIMIT 1""",
                (project_id, digest),
            ).fetchone()
            if row is None:
                raise ArtifactStoreOwnershipError(f"{field} is not a manuscript snapshot referenced by this project")

    def _stage_stream(self, source: BinaryIO, expected_digest: str | None = None) -> tuple[Path, str, int]:
        if expected_digest is not None:
            expected_digest = _require_digest(expected_digest, "expectedDigest")
        file_descriptor, raw_path = tempfile.mkstemp(prefix="artifact-", suffix=".stage", dir=self._staging)
        stage = Path(raw_path)
        digest = hashlib.sha256()
        total = 0
        try:
            with os.fdopen(file_descriptor, "wb") as output:
                while True:
                    chunk = source.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    if not isinstance(chunk, (bytes, bytearray, memoryview)):
                        raise ArtifactStoreError("artifact_store_input_invalid", "artifact stream must yield bytes")
                    data = bytes(chunk)
                    total += len(data)
                    if total > self.max_artifact_bytes:
                        raise ArtifactStoreError(
                            "artifact_store_size_exceeded",
                            f"artifact exceeds configured maximum of {self.max_artifact_bytes} bytes",
                            413,
                        )
                    digest.update(data)
                    output.write(data)
                output.flush()
                os.fsync(output.fileno())
            if total <= 0:
                raise ArtifactStoreError("artifact_store_input_invalid", "artifact content must not be empty")
            calculated = digest.hexdigest()
            if expected_digest is not None and expected_digest != calculated:
                raise ArtifactStoreIntegrityError("artifact content does not match expectedDigest")
            return stage, calculated, total
        except Exception:
            try:
                stage.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    @staticmethod
    def _hash_file(path: Path) -> tuple[str, int]:
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as source:
            while True:
                chunk = source.read(_CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                digest.update(chunk)
        return digest.hexdigest(), total

    def _verify_blob_path(self, path: Path, digest: str, byte_count: int) -> None:
        try:
            info = path.lstat()
        except FileNotFoundError as error:
            raise ArtifactStoreIntegrityError("content-addressed artifact file is missing") from error
        if not stat.S_ISREG(info.st_mode) or path.is_symlink():
            raise ArtifactStoreIntegrityError("content-addressed artifact path is not a regular file")
        calculated, actual_size = self._hash_file(path)
        if actual_size != byte_count or calculated != digest:
            raise ArtifactStoreIntegrityError("content-addressed artifact bytes failed SHA-256 verification")

    def _install_stage(self, stage: Path, digest: str, byte_count: int) -> tuple[Path, bool]:
        target = self._blob_path(digest)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._assert_inside_root(target.parent)
        self._assert_no_symlink_components(target.parent)
        if target.exists() or target.is_symlink():
            self._verify_blob_path(target, digest, byte_count)
            stage.unlink(missing_ok=True)
            return target, False
        installed = False
        try:
            try:
                os.link(stage, target, follow_symlinks=False)
                installed = True
            except FileExistsError:
                self._verify_blob_path(target, digest, byte_count)
            except OSError as error:
                if error.errno not in {errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP}:
                    raise
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                try:
                    descriptor = os.open(target, flags, 0o400)
                except FileExistsError:
                    self._verify_blob_path(target, digest, byte_count)
                else:
                    try:
                        with os.fdopen(descriptor, "wb") as output, stage.open("rb") as source:
                            shutil.copyfileobj(source, output, _CHUNK_SIZE)
                            output.flush()
                            os.fsync(output.fileno())
                        installed = True
                    except Exception:
                        target.unlink(missing_ok=True)
                        raise
            if installed:
                os.chmod(target, 0o400)
                self._verify_blob_path(target, digest, byte_count)
            return target, installed
        finally:
            stage.unlink(missing_ok=True)

    def _remove_unregistered_install(self, path: Path, digest: str) -> None:
        if self.db.one("SELECT digest FROM content_artifact_blobs WHERE digest=?", (digest,)):
            return
        try:
            if path.is_file() and not path.is_symlink():
                os.chmod(path, 0o600)
                path.unlink()
        except OSError:
            # An unreferenced, correctly addressed orphan is inaccessible through
            # this API and may be reclaimed by an explicit maintenance sweep.
            pass

    def _blob_row(self, digest: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM content_artifact_blobs WHERE digest=?", (digest,))
        if not row:
            raise ArtifactStoreIntegrityError("content artifact metadata is missing")
        if (
            row["algorithm"] != "sha256"
            or row["byte_count"] <= 0
            or row["storage_relpath"] != _blob_relative_path(digest)
        ):
            raise ArtifactStoreIntegrityError("content artifact metadata does not replay")
        return row

    def _row_to_reference(self, row: Mapping[str, Any]) -> dict[str, Any]:
        try:
            attributes = json.loads(row["attributes_json"])
        except (TypeError, json.JSONDecodeError) as error:
            raise ArtifactStoreIntegrityError("stored artifact attributes are not valid JSON") from error
        attributes = _normalize_attributes(attributes, row["artifact_kind"], closed=True)
        document = _build_reference_document(
            reference_id=row["id"],
            project_id=row["project_id"],
            digest=row["digest"],
            byte_count=self._blob_row(row["digest"])["byte_count"],
            artifact_kind=row["artifact_kind"],
            media_type=row["media_type"],
            encoding=row["encoding"],
            owner_type=row["owner_type"],
            owner_id=row["owner_id"],
            relation=row["relation"],
            attributes=attributes,
            actor_id=row["actor_id"],
            created_at=row["created_at"],
        )
        if row["attributes_digest"] != document["attributesDigest"] or row["record_digest"] != document["recordDigest"]:
            raise ArtifactStoreIntegrityError("stored artifact reference digest does not replay")
        return validate_artifact_reference(document)

    @staticmethod
    def _reference_identity(document: Mapping[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in document.items() if key not in {"createdAt", "recordDigest"}}

    def put_stream(
        self,
        project_id: str,
        source: BinaryIO,
        *,
        artifact_kind: str,
        media_type: str,
        owner_type: str,
        owner_id: str,
        relation: str,
        encoding: str | None = None,
        attributes: Mapping[str, Any] | None = None,
        actor_id: str = "human:operator",
        reference_id: str | None = None,
        expected_digest: str | None = None,
    ) -> dict[str, Any]:
        self._assert_project(project_id)
        if artifact_kind not in ARTIFACT_KINDS:
            raise ArtifactStoreError("artifact_store_input_invalid", "artifactKind is unsupported")
        media_type = _require_media_type(media_type)
        if encoding not in {None, "utf-8"}:
            raise ArtifactStoreError("artifact_store_input_invalid", "encoding must be utf-8 or null")
        owner_id = _require_identifier(owner_id, "ownerId")
        self._assert_owner(project_id, owner_type, owner_id)
        if not isinstance(relation, str) or not _RELATION_RE.fullmatch(relation):
            raise ArtifactStoreError("artifact_store_input_invalid", "relation is invalid")
        actor_id = _require_identifier(actor_id, "actorId")
        if reference_id is not None:
            reference_id = _require_identifier(reference_id, "referenceId")
        normalized_attributes = _normalize_attributes(attributes, artifact_kind)
        if artifact_kind == "manuscript-diff":
            self._assert_diff_bindings(project_id, normalized_attributes)

        stage, digest, byte_count = self._stage_stream(source, expected_digest)
        installed_path, installed = self._install_stage(stage, digest, byte_count)
        deduplicated = not installed
        reference_id = reference_id or new_id("aref")
        now = utc_now()
        candidate = _build_reference_document(
            reference_id=reference_id,
            project_id=project_id,
            digest=digest,
            byte_count=byte_count,
            artifact_kind=artifact_kind,
            media_type=media_type,
            encoding=encoding,
            owner_type=owner_type,
            owner_id=owner_id,
            relation=relation,
            attributes=normalized_attributes,
            actor_id=actor_id,
            created_at=now,
        )
        try:
            with self.db.transaction() as cx:
                existing = cx.execute("SELECT * FROM content_artifact_references WHERE id=?", (reference_id,)).fetchone()
                if existing:
                    stored = self._row_to_reference(dict(existing))
                    if self._reference_identity(stored) != self._reference_identity(candidate):
                        raise ArtifactStoreError(
                            "artifact_store_reference_conflict",
                            "referenceId already exists with different immutable content",
                            409,
                        )
                    return {
                        "schemaVersion": PUT_RESULT_VERSION,
                        "storeVersion": STORE_VERSION,
                        "reference": stored,
                        "deduplicated": True,
                        "idempotentReplay": True,
                        "eventId": None,
                    }
                cx.execute(
                    """INSERT OR IGNORE INTO content_artifact_blobs(
                       digest,algorithm,byte_count,storage_relpath,created_at) VALUES(?,?,?,?,?)""",
                    (digest, "sha256", byte_count, _blob_relative_path(digest), now),
                )
                blob = cx.execute("SELECT * FROM content_artifact_blobs WHERE digest=?", (digest,)).fetchone()
                if not blob or blob["byte_count"] != byte_count or blob["storage_relpath"] != _blob_relative_path(digest):
                    raise ArtifactStoreIntegrityError("deduplicated artifact metadata conflicts with its digest")
                cx.execute(
                    """INSERT INTO content_artifact_references(
                       id,project_id,digest,artifact_kind,media_type,encoding,owner_type,owner_id,relation,
                       attributes_json,attributes_digest,actor_id,created_at,record_digest)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        reference_id, project_id, digest, artifact_kind, media_type, encoding,
                        owner_type, owner_id, relation, json_dump(normalized_attributes),
                        candidate["attributesDigest"], actor_id, now, candidate["recordDigest"],
                    ),
                )
                event_id = self.db.append_event(
                    "content-artifact.reference-appended",
                    "content-artifact-reference",
                    reference_id,
                    {
                        "projectId": project_id,
                        "digest": digest,
                        "byteCount": byte_count,
                        "artifactKind": artifact_kind,
                        "ownerType": owner_type,
                        "ownerId": owner_id,
                        "relation": relation,
                        "recordDigest": candidate["recordDigest"],
                        "contentInline": False,
                    },
                    actor_id=actor_id,
                    correlation_id=project_id,
                    connection=cx,
                )
        except sqlite3.IntegrityError as error:
            if installed:
                self._remove_unregistered_install(installed_path, digest)
            raise ArtifactStoreError("artifact_store_write_conflict", "artifact reference append conflicted", 409) from error
        except Exception:
            if installed:
                self._remove_unregistered_install(installed_path, digest)
            raise
        return {
            "schemaVersion": PUT_RESULT_VERSION,
            "storeVersion": STORE_VERSION,
            "reference": candidate,
            "deduplicated": deduplicated,
            "idempotentReplay": False,
            "eventId": event_id,
        }

    def put_bytes(self, project_id: str, content: bytes, **options: Any) -> dict[str, Any]:
        if not isinstance(content, bytes):
            raise ArtifactStoreError("artifact_store_input_invalid", "content must be bytes")
        return self.put_stream(project_id, io.BytesIO(content), **options)

    def put_text(self, project_id: str, content: str, **options: Any) -> dict[str, Any]:
        if not isinstance(content, str):
            raise ArtifactStoreError("artifact_store_input_invalid", "content must be text")
        requested_encoding = options.pop("encoding", "utf-8")
        if requested_encoding != "utf-8":
            raise ArtifactStoreError("artifact_store_input_invalid", "text artifacts require utf-8 encoding")
        return self.put_stream(
            project_id,
            io.BytesIO(content.encode("utf-8")),
            encoding="utf-8",
            **options,
        )

    def get_reference(self, project_id: str, reference_id: str) -> dict[str, Any] | None:
        _require_identifier(project_id, "projectId")
        _require_identifier(reference_id, "referenceId")
        row = self.db.one(
            "SELECT * FROM content_artifact_references WHERE id=? AND project_id=?",
            (reference_id, project_id),
        )
        return self._row_to_reference(row) if row else None

    def list_references(
        self,
        project_id: str,
        *,
        artifact_kind: str | None = None,
        owner_type: str | None = None,
        owner_id: str | None = None,
        relation: str | None = None,
        limit: int = 10_000,
    ) -> dict[str, Any]:
        self._assert_project(project_id)
        if artifact_kind is not None and artifact_kind not in ARTIFACT_KINDS:
            raise ArtifactStoreError("artifact_store_input_invalid", "artifactKind is unsupported")
        if owner_type is not None and owner_type not in OWNER_TYPES:
            raise ArtifactStoreError("artifact_store_input_invalid", "ownerType is unsupported")
        if owner_id is not None:
            _require_identifier(owner_id, "ownerId")
        if relation is not None and (not isinstance(relation, str) or not _RELATION_RE.fullmatch(relation)):
            raise ArtifactStoreError("artifact_store_input_invalid", "relation is invalid")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100_000:
            raise ArtifactStoreError("artifact_store_input_invalid", "limit must be between 1 and 100000")
        clauses = ["project_id=?"]
        params: list[Any] = [project_id]
        for field, value in (
            ("artifact_kind", artifact_kind),
            ("owner_type", owner_type),
            ("owner_id", owner_id),
            ("relation", relation),
        ):
            if value is not None:
                clauses.append(f"{field}=?")
                params.append(value)
        rows = self.db.all(
            "SELECT * FROM content_artifact_references WHERE " + " AND ".join(clauses) + " ORDER BY sequence LIMIT ?",
            (*params, limit),
        )
        items = [self._row_to_reference(row) for row in rows]
        return {
            "schemaVersion": "hapa.content-artifact-reference-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
        }

    def _owned_reference(self, project_id: str, reference_id: str) -> tuple[dict[str, Any], dict[str, Any], Path]:
        reference = self.get_reference(project_id, reference_id)
        if reference is None:
            raise ArtifactStoreOwnershipError()
        digest = reference["artifact"]["digest"]
        blob = self._blob_row(digest)
        path = self._blob_path(digest, blob["storage_relpath"])
        self._verify_blob_path(path, digest, blob["byte_count"])
        return reference, blob, path

    def read_bytes(self, project_id: str, reference_id: str) -> bytes:
        _, _, path = self._owned_reference(project_id, reference_id)
        return path.read_bytes()

    def read_text(self, project_id: str, reference_id: str) -> str:
        reference, _, path = self._owned_reference(project_id, reference_id)
        if reference["classification"]["encoding"] != "utf-8":
            raise ArtifactStoreError("artifact_store_encoding_unsupported", "artifact is not declared as utf-8 text", 409)
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise ArtifactStoreIntegrityError("artifact bytes do not satisfy the sealed utf-8 classification") from error

    def replay_reference(self, project_id: str, reference_id: str) -> dict[str, Any]:
        reference, blob, _ = self._owned_reference(project_id, reference_id)
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "referenceId": reference_id,
            "recordDigest": reference["recordDigest"],
            "artifactDigest": reference["artifact"]["digest"],
            "byteCount": blob["byte_count"],
            "valid": True,
            "writePerformed": False,
        }

    def verify_project(self, project_id: str) -> dict[str, Any]:
        self._assert_project(project_id)
        rows = self.db.all(
            "SELECT * FROM content_artifact_references WHERE project_id=? ORDER BY sequence", (project_id,)
        )
        errors: list[dict[str, str]] = []
        verified_digests: set[str] = set()
        verified_bytes = 0
        for row in rows:
            try:
                reference = self._row_to_reference(row)
                digest = reference["artifact"]["digest"]
                if digest not in verified_digests:
                    blob = self._blob_row(digest)
                    path = self._blob_path(digest, blob["storage_relpath"])
                    self._verify_blob_path(path, digest, blob["byte_count"])
                    verified_digests.add(digest)
                    verified_bytes += blob["byte_count"]
            except ArtifactStoreError as error:
                errors.append({"referenceId": row["id"], "code": error.code, "message": str(error)})
            except Exception as error:
                errors.append({
                    "referenceId": str(row.get("id", "unknown")),
                    "code": "artifact_store_integrity_failed",
                    "message": f"stored artifact metadata could not be replayed: {error}",
                })
        return {
            "schemaVersion": VERIFICATION_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "valid": not errors,
            "referenceCount": len(rows),
            "blobCount": len(verified_digests),
            "verifiedByteCount": verified_bytes,
            "errors": errors,
            "writePerformed": False,
        }

    @staticmethod
    def _manifest_digest(manifest: Mapping[str, Any]) -> str:
        return _digest_document({key: value for key, value in manifest.items() if key != "manifestDigest"})

    def _build_export_manifest(self, project_id: str) -> dict[str, Any]:
        reference_count = self.db.one(
            "SELECT COUNT(*) AS count FROM content_artifact_references WHERE project_id=?",
            (project_id,),
        )["count"]
        if reference_count > _MAX_REFERENCES:
            raise ArtifactStoreError(
                "artifact_store_export_too_large",
                f"project has {reference_count} references; the portable v1 limit is {_MAX_REFERENCES}",
                413,
            )
        references = self.list_references(project_id, limit=100_000)["items"]
        if len(references) != reference_count:
            raise ArtifactStoreIntegrityError("artifact reference count changed while export was being planned")
        digest_sizes: dict[str, int] = {}
        for reference in references:
            digest_sizes[reference["artifact"]["digest"]] = reference["artifact"]["byteCount"]
        blobs = [
            {
                "algorithm": "sha256",
                "digest": digest,
                "byteCount": digest_sizes[digest],
                "path": _bundle_blob_path(digest),
            }
            for digest in sorted(digest_sizes)
        ]
        manifest = {
            "schemaVersion": EXPORT_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "createdAt": utc_now(),
            "references": references,
            "blobs": blobs,
            "referenceCount": len(references),
            "blobCount": len(blobs),
            "byteCount": sum(blob["byteCount"] for blob in blobs),
        }
        manifest["manifestDigest"] = self._manifest_digest(manifest)
        return manifest

    def export_bundle(self, project_id: str, destination: str | Path, *, overwrite: bool = False) -> dict[str, Any]:
        verification = self.verify_project(project_id)
        if not verification["valid"]:
            raise ArtifactStoreIntegrityError("project artifacts must verify before export")
        manifest = self._build_export_manifest(project_id)
        destination_path = Path(destination).expanduser()
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        if destination_path.exists() and not overwrite:
            raise ArtifactStoreError("artifact_store_export_exists", "export destination already exists", 409)
        descriptor, raw_temp = tempfile.mkstemp(
            prefix=f".{destination_path.name}.", suffix=".tmp", dir=destination_path.parent
        )
        os.close(descriptor)
        temp = Path(raw_temp)
        try:
            with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as bundle:
                bundle.writestr("manifest.json", json_dump(manifest).encode("utf-8"))
                for blob in manifest["blobs"]:
                    row = self._blob_row(blob["digest"])
                    path = self._blob_path(blob["digest"], row["storage_relpath"])
                    calculated = hashlib.sha256()
                    count = 0
                    with path.open("rb") as source, bundle.open(blob["path"], "w", force_zip64=True) as output:
                        while True:
                            chunk = source.read(_CHUNK_SIZE)
                            if not chunk:
                                break
                            calculated.update(chunk)
                            count += len(chunk)
                            output.write(chunk)
                    if calculated.hexdigest() != blob["digest"] or count != blob["byteCount"]:
                        raise ArtifactStoreIntegrityError("artifact changed while export was being written")
            os.chmod(temp, 0o600)
            if overwrite:
                os.replace(temp, destination_path)
            else:
                try:
                    os.link(temp, destination_path, follow_symlinks=False)
                except FileExistsError as error:
                    raise ArtifactStoreError(
                        "artifact_store_export_exists", "export destination already exists", 409
                    ) from error
                temp.unlink()
        except Exception:
            temp.unlink(missing_ok=True)
            raise
        return {
            "schemaVersion": "hapa.content-artifact-export-result.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "bundlePath": str(destination_path.resolve()),
            "manifestDigest": manifest["manifestDigest"],
            "referenceCount": manifest["referenceCount"],
            "blobCount": manifest["blobCount"],
            "byteCount": manifest["byteCount"],
            "verified": True,
        }

    @classmethod
    def validate_export_manifest(cls, value: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle manifest must be an object")
        manifest = copy.deepcopy(dict(value))
        expected = {
            "schemaVersion", "storeVersion", "projectId", "createdAt", "references", "blobs",
            "referenceCount", "blobCount", "byteCount", "manifestDigest",
        }
        if set(manifest) != expected:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle manifest must use the closed v1 schema")
        if manifest["schemaVersion"] != EXPORT_VERSION or manifest["storeVersion"] != STORE_VERSION:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle manifest version is unsupported")
        project_id = _require_identifier(manifest["projectId"], "manifest.projectId")
        _require_timestamp(manifest["createdAt"], "manifest.createdAt")
        references = manifest["references"]
        blobs = manifest["blobs"]
        if not isinstance(references, list) or len(references) > _MAX_REFERENCES:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle has too many references")
        if not isinstance(blobs, list) or len(blobs) > _MAX_BLOBS:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle has too many blobs")
        checked_references = [validate_artifact_reference(reference) for reference in references]
        reference_ids = [reference["referenceId"] for reference in checked_references]
        if len(reference_ids) != len(set(reference_ids)):
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle reference IDs must be unique")
        if any(reference["projectId"] != project_id for reference in checked_references):
            raise ArtifactStoreOwnershipError("bundle contains a reference from another project")
        checked_blobs: list[dict[str, Any]] = []
        digest_sizes: dict[str, int] = {}
        for index, blob in enumerate(blobs):
            if not isinstance(blob, Mapping) or set(blob) != {"algorithm", "digest", "byteCount", "path"}:
                raise ArtifactStoreError("artifact_store_bundle_invalid", f"manifest.blobs[{index}] must use the closed schema")
            if blob["algorithm"] != "sha256":
                raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle blob algorithm must be sha256")
            digest = _require_digest(blob["digest"], f"manifest.blobs[{index}].digest")
            count = blob["byteCount"]
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle blob byteCount must be positive")
            path = _safe_bundle_member(blob["path"])
            if path != _bundle_blob_path(digest):
                raise ArtifactStoreError("artifact_store_path_invalid", "bundle blob path is not derived from its digest")
            if digest in digest_sizes:
                raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle blob digests must be unique")
            digest_sizes[digest] = count
            checked_blobs.append(dict(blob))
        for reference in checked_references:
            digest = reference["artifact"]["digest"]
            if digest not in digest_sizes or digest_sizes[digest] != reference["artifact"]["byteCount"]:
                raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle reference has no exact blob entry")
        referenced_digests = {reference["artifact"]["digest"] for reference in checked_references}
        if referenced_digests != set(digest_sizes):
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle contains an unreferenced blob")
        counts = (manifest["referenceCount"], manifest["blobCount"], manifest["byteCount"])
        if any(isinstance(item, bool) or not isinstance(item, int) or item < 0 for item in counts):
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle counts must be non-negative integers")
        if counts != (len(checked_references), len(checked_blobs), sum(digest_sizes.values())):
            raise ArtifactStoreIntegrityError("bundle manifest counts do not replay")
        if _require_digest(manifest["manifestDigest"], "manifest.manifestDigest") != cls._manifest_digest(manifest):
            raise ArtifactStoreIntegrityError("bundle manifest digest does not replay")
        manifest["references"] = checked_references
        manifest["blobs"] = checked_blobs
        return manifest

    @staticmethod
    def _reject_unsafe_zip_info(info: zipfile.ZipInfo) -> None:
        _safe_bundle_member(info.filename)
        if info.is_dir() or info.flag_bits & 0x1:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle directories and encrypted members are unsupported")
        unix_mode = (info.external_attr >> 16) & 0xFFFF
        if unix_mode and stat.S_IFMT(unix_mode) == stat.S_IFLNK:
            raise ArtifactStoreError("artifact_store_path_invalid", "bundle symlink entries are forbidden")

    def restore_bundle(
        self,
        bundle_path: str | Path,
        *,
        project_id: str | None = None,
        actor_id: str = "system:artifact-restore",
    ) -> dict[str, Any]:
        actor_id = _require_identifier(actor_id, "actorId")
        path = Path(bundle_path).expanduser()
        if path.is_symlink() or not path.is_file():
            raise ArtifactStoreError("artifact_store_path_invalid", "restore bundle must be a regular non-symlink file")
        stages: dict[str, Path] = {}
        try:
            with zipfile.ZipFile(path, "r", allowZip64=True) as bundle:
                infos = bundle.infolist()
                names = [info.filename for info in infos]
                if len(names) != len(set(names)):
                    raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle contains duplicate member names")
                for info in infos:
                    self._reject_unsafe_zip_info(info)
                if "manifest.json" not in names:
                    raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle is missing manifest.json")
                manifest_info = bundle.getinfo("manifest.json")
                if manifest_info.file_size > _MAX_MANIFEST_BYTES:
                    raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle manifest exceeds the size limit")
                try:
                    raw_manifest = bundle.read(manifest_info)
                    manifest_value = json.loads(raw_manifest.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as error:
                    raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle manifest is not canonical JSON") from error
                manifest = self.validate_export_manifest(manifest_value)
                resolved_project = project_id or manifest["projectId"]
                _require_identifier(resolved_project, "projectId")
                if resolved_project != manifest["projectId"]:
                    raise ArtifactStoreOwnershipError("restore cannot rewrite bundle project ownership")
                self._assert_project(resolved_project)
                if manifest["byteCount"] > self.max_bundle_bytes:
                    raise ArtifactStoreError("artifact_store_size_exceeded", "bundle exceeds the configured restore byte limit", 413)
                expected_names = {"manifest.json", *(blob["path"] for blob in manifest["blobs"])}
                if set(names) != expected_names:
                    raise ArtifactStoreError("artifact_store_bundle_invalid", "bundle contains missing or unexpected members")
                bundled_snapshot_digests = {
                    reference["artifact"]["digest"]
                    for reference in manifest["references"]
                    if reference["classification"]["artifactKind"] == "manuscript-snapshot"
                }
                for reference in manifest["references"]:
                    self._assert_owner(
                        resolved_project,
                        reference["owner"]["type"],
                        reference["owner"]["id"],
                    )
                    if reference["classification"]["artifactKind"] == "manuscript-diff":
                        self._assert_diff_bindings(
                            resolved_project,
                            reference["attributes"],
                            bundled_snapshot_digests,
                        )
                for blob in manifest["blobs"]:
                    info = bundle.getinfo(blob["path"])
                    if info.file_size != blob["byteCount"] or info.file_size > self.max_artifact_bytes:
                        raise ArtifactStoreIntegrityError("bundle blob declared size does not match its archive member")
                    with bundle.open(info, "r") as source:
                        stage, calculated, count = self._stage_stream(source, blob["digest"])
                    if calculated != blob["digest"] or count != blob["byteCount"]:
                        stage.unlink(missing_ok=True)
                        raise ArtifactStoreIntegrityError("bundle blob bytes do not match their manifest")
                    stages[blob["digest"]] = stage
        except (zipfile.BadZipFile, zipfile.LargeZipFile) as error:
            raise ArtifactStoreError("artifact_store_bundle_invalid", "restore bundle is not a valid ZIP64 archive") from error

        installed_paths: dict[str, Path] = {}
        try:
            for blob in manifest["blobs"]:
                installed_path, installed = self._install_stage(
                    stages.pop(blob["digest"]), blob["digest"], blob["byteCount"]
                )
                if installed:
                    installed_paths[blob["digest"]] = installed_path
            inserted_references = 0
            replayed_references = 0
            inserted_blobs = 0
            with self.db.transaction() as cx:
                for blob in manifest["blobs"]:
                    before = cx.execute("SELECT * FROM content_artifact_blobs WHERE digest=?", (blob["digest"],)).fetchone()
                    if before:
                        if before["byte_count"] != blob["byteCount"] or before["storage_relpath"] != _blob_relative_path(blob["digest"]):
                            raise ArtifactStoreIntegrityError("restored blob conflicts with immutable metadata")
                    else:
                        cx.execute(
                            """INSERT INTO content_artifact_blobs(
                               digest,algorithm,byte_count,storage_relpath,created_at) VALUES(?,?,?,?,?)""",
                            (blob["digest"], "sha256", blob["byteCount"], _blob_relative_path(blob["digest"]), utc_now()),
                        )
                        inserted_blobs += 1
                for reference in manifest["references"]:
                    existing = cx.execute(
                        "SELECT * FROM content_artifact_references WHERE id=?", (reference["referenceId"],)
                    ).fetchone()
                    if existing:
                        if self._row_to_reference(dict(existing)) != reference:
                            raise ArtifactStoreError(
                                "artifact_store_reference_conflict",
                                "restore reference identity conflicts with existing immutable metadata",
                                409,
                            )
                        replayed_references += 1
                        continue
                    cx.execute(
                        """INSERT INTO content_artifact_references(
                           id,project_id,digest,artifact_kind,media_type,encoding,owner_type,owner_id,relation,
                           attributes_json,attributes_digest,actor_id,created_at,record_digest)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            reference["referenceId"], reference["projectId"], reference["artifact"]["digest"],
                            reference["classification"]["artifactKind"], reference["classification"]["mediaType"],
                            reference["classification"]["encoding"], reference["owner"]["type"],
                            reference["owner"]["id"], reference["owner"]["relation"],
                            json_dump(reference["attributes"]), reference["attributesDigest"],
                            reference["actorId"], reference["createdAt"], reference["recordDigest"],
                        ),
                    )
                    inserted_references += 1
                event_id = None
                if inserted_references:
                    event_id = self.db.append_event(
                        "content-artifact.bundle-restored",
                        "project",
                        manifest["projectId"],
                        {
                            "manifestDigest": manifest["manifestDigest"],
                            "referenceCount": manifest["referenceCount"],
                            "blobCount": manifest["blobCount"],
                            "insertedReferences": inserted_references,
                            "replayedReferences": replayed_references,
                            "contentInline": False,
                        },
                        actor_id=actor_id,
                        correlation_id=manifest["manifestDigest"],
                        connection=cx,
                    )
        except sqlite3.IntegrityError as error:
            for digest, installed_path in installed_paths.items():
                self._remove_unregistered_install(installed_path, digest)
            raise ArtifactStoreError("artifact_store_restore_conflict", "artifact bundle restore conflicted", 409) from error
        except Exception:
            for digest, installed_path in installed_paths.items():
                self._remove_unregistered_install(installed_path, digest)
            raise
        finally:
            for stage in stages.values():
                stage.unlink(missing_ok=True)
        verification = self.verify_project(manifest["projectId"])
        if not verification["valid"]:
            raise ArtifactStoreIntegrityError("restored project artifacts did not pass verification")
        return {
            "schemaVersion": RESTORE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": manifest["projectId"],
            "manifestDigest": manifest["manifestDigest"],
            "referenceCount": manifest["referenceCount"],
            "blobCount": manifest["blobCount"],
            "insertedReferences": inserted_references,
            "replayedReferences": replayed_references,
            "insertedBlobs": inserted_blobs,
            "idempotentReplay": inserted_references == 0,
            "eventId": event_id,
            "verified": True,
        }
