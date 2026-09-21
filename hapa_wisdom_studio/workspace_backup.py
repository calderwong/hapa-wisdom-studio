from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping


SCHEMA_VERSION = "hapa.wisdom-studio.workspace-backup.v1"
VERIFY_VERSION = "hapa.wisdom-studio.workspace-backup-verification.v1"
RESTORE_VERSION = "hapa.wisdom-studio.workspace-restore.v1"
REBUILD_VERSION = "hapa.wisdom-studio.projection-rebuild.v1"
DATABASE_MEMBER = "database.sqlite3"
MANIFEST_MEMBER = "manifest.json"
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024 * 1024


class WorkspaceBackupError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _normalized_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    return value


def _open_readonly(path: Path, *, immutable: bool = True) -> sqlite3.Connection:
    uri = "file:" + urllib.parse.quote(str(path.resolve())) + "?mode=ro"
    if immutable:
        uri += "&immutable=1"
    connection = sqlite3.connect(uri, uri=True, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def _database_health(connection: sqlite3.Connection) -> dict[str, Any]:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    foreign_keys = [list(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()]
    return {
        "integrityCheck": integrity,
        "foreignKeyErrorCount": len(foreign_keys),
        "foreignKeyErrors": foreign_keys[:100],
        "healthy": integrity == "ok" and not foreign_keys,
    }


def _table_audit(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    names = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]
    audit: dict[str, dict[str, Any]] = {}
    for name in names:
        if not name.replace("_", "").isalnum():
            raise WorkspaceBackupError("workspace_backup_schema_invalid", f"unsafe SQLite table name: {name}")
        columns = [row[1] for row in connection.execute(f'PRAGMA table_info("{name}")').fetchall()]
        rows = [
            [_normalized_value(row[column]) for column in columns]
            for row in connection.execute(f'SELECT * FROM "{name}"').fetchall()
        ]
        rows.sort(key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        payload = {"columns": columns, "rows": rows}
        audit[name] = {"rowCount": len(rows), "digest": _digest_bytes(_json_bytes(payload))}
    return audit


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _count(connection: sqlite3.Connection, table: str, where: str = "1=1") -> int:
    if not _table_exists(connection, table):
        return 0
    return int(connection.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}').fetchone()[0])


def _custody_summary(connection: sqlite3.Connection) -> dict[str, int]:
    return {
        "projects": _count(connection, "projects"),
        "acceptedHeadPointers": _count(connection, "projects", "current_manuscript_version_id IS NOT NULL"),
        "acceptedManuscriptVersions": _count(connection, "manuscript_versions", "accepted=1"),
        "rejectedHeadDecisions": _count(connection, "revision_head_decisions", "decision='reject'"),
        "rejectedSemanticCandidates": _count(connection, "semantic_distillation_review_decisions", "decision='reject'"),
        "sourceDocuments": _count(connection, "source_documents"),
        "sourcePathPointers": _count(connection, "source_documents", "source_path IS NOT NULL AND source_path<>''"),
        "artifactReferences": _count(connection, "content_artifact_references"),
        "artifactBlobs": _count(connection, "content_artifact_blobs"),
        "cardExperienceEvents": _count(connection, "card_experiences"),
    }


def _validate_member(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise WorkspaceBackupError("workspace_backup_archive_invalid", "archive member path is unsafe")
    return path


def _artifact_rows(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _table_exists(connection, "content_artifact_blobs"):
        return []
    return [
        dict(row)
        for row in connection.execute(
            "SELECT digest,byte_count,storage_relpath FROM content_artifact_blobs ORDER BY digest"
        ).fetchall()
    ]


class WorkspaceBackup:
    """Closed whole-workspace backup, verification, and fresh-restore operations."""

    def __init__(self, database_path: str | Path, artifact_root: str | Path | None = None):
        self.database_path = Path(database_path).expanduser().resolve()
        self.artifact_root = Path(artifact_root or self.database_path.parent / "artifacts").expanduser().resolve()

    def _assert_source(self) -> None:
        if self.database_path.is_symlink() or not self.database_path.is_file():
            raise WorkspaceBackupError("workspace_backup_database_invalid", "source database must be a regular non-symlink file")
        if self.artifact_root.exists() and (self.artifact_root.is_symlink() or not self.artifact_root.is_dir()):
            raise WorkspaceBackupError("workspace_backup_artifact_root_invalid", "artifact root must be a non-symlink directory")

    def create(self, destination: str | Path, *, overwrite: bool = False) -> dict[str, Any]:
        self._assert_source()
        output = Path(destination).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists() and not overwrite:
            raise WorkspaceBackupError("workspace_backup_destination_exists", "backup destination already exists")
        if output.exists() and (output.is_symlink() or not output.is_file()):
            raise WorkspaceBackupError("workspace_backup_destination_invalid", "backup destination must be a regular file")
        temporary_archive = output.with_name(f".{output.name}.{os.getpid()}.tmp")
        try:
            with tempfile.TemporaryDirectory(prefix="hapa-workspace-backup-") as directory:
                snapshot = Path(directory) / DATABASE_MEMBER
                source = _open_readonly(self.database_path, immutable=False)
                target = sqlite3.connect(snapshot, timeout=30)
                try:
                    source.backup(target)
                finally:
                    target.close()
                    source.close()
                copied = _open_readonly(snapshot)
                try:
                    health = _database_health(copied)
                    if not health["healthy"]:
                        raise WorkspaceBackupError("workspace_backup_integrity_failed", "online database snapshot failed integrity checks")
                    audit = _table_audit(copied)
                    custody = _custody_summary(copied)
                    artifact_rows = _artifact_rows(copied)
                finally:
                    copied.close()
                artifacts = []
                for row in artifact_rows:
                    relative = _validate_member(str(row["storage_relpath"]))
                    source_path = self.artifact_root.joinpath(*relative.parts)
                    try:
                        source_path.resolve().relative_to(self.artifact_root)
                    except ValueError as error:
                        raise WorkspaceBackupError(
                            "workspace_backup_artifact_invalid",
                            f"artifact blob escapes the configured root: {row['digest']}",
                        ) from error
                    if source_path.is_symlink() or not source_path.is_file():
                        raise WorkspaceBackupError("workspace_backup_artifact_missing", f"artifact blob is unavailable: {row['digest']}")
                    digest = _digest_file(source_path)
                    size = source_path.stat().st_size
                    if digest != row["digest"] or size != row["byte_count"]:
                        raise WorkspaceBackupError("workspace_backup_artifact_corrupt", f"artifact blob failed digest verification: {row['digest']}")
                    artifacts.append({"digest": digest, "byteCount": size, "storageRelpath": relative.as_posix(), "member": f"artifacts/{relative.as_posix()}"})
                manifest = {
                    "schemaVersion": SCHEMA_VERSION,
                    "createdAt": _utc_now(),
                    "database": {"member": DATABASE_MEMBER, "digest": _digest_file(snapshot), "byteCount": snapshot.stat().st_size},
                    "artifacts": artifacts,
                    "tableAudit": audit,
                    "custody": custody,
                    "health": health,
                    "restorePolicy": {"freshDestinationOnly": True, "automaticLiveRestoreAllowed": False, "projectionRepairScope": "rebuildable-projections-only"},
                }
                manifest["manifestDigest"] = _digest_bytes(_json_bytes(manifest))
                with zipfile.ZipFile(temporary_archive, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                    archive.write(snapshot, DATABASE_MEMBER)
                    for item in artifacts:
                        archive.write(self.artifact_root / item["storageRelpath"], item["member"])
                    archive.writestr(MANIFEST_MEMBER, _json_bytes(manifest))
            os.chmod(temporary_archive, 0o600)
            os.replace(temporary_archive, output)
        finally:
            temporary_archive.unlink(missing_ok=True)
        verification = self.verify(output)
        return {"ok": True, "schemaVersion": SCHEMA_VERSION, "archive": str(output), "archiveDigest": _digest_file(output), "byteCount": output.stat().st_size, "manifestDigest": verification["manifestDigest"], "custody": verification["custody"], "health": verification["health"], "artifactCount": verification["artifactCount"], "verified": True}

    @staticmethod
    def verify(archive_path: str | Path) -> dict[str, Any]:
        path = Path(archive_path).expanduser().resolve()
        if path.is_symlink() or not path.is_file():
            raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup archive must be a regular non-symlink file")
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise WorkspaceBackupError("workspace_backup_archive_too_large", "backup archive exceeds the verification limit")
        try:
            archive = zipfile.ZipFile(path, "r", allowZip64=True)
        except zipfile.BadZipFile as error:
            raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup archive is not valid ZIP64") from error
        with archive:
            infos = archive.infolist()
            names = [item.filename for item in infos]
            if len(names) != len(set(names)) or MANIFEST_MEMBER not in names or DATABASE_MEMBER not in names:
                raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup archive members are incomplete or duplicated")
            if sum(item.file_size for item in infos) > MAX_ARCHIVE_BYTES:
                raise WorkspaceBackupError("workspace_backup_archive_too_large", "expanded backup archive exceeds the verification limit")
            for info in infos:
                _validate_member(info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup archive contains a symlink")
            manifest_info = archive.getinfo(MANIFEST_MEMBER)
            if manifest_info.file_size > MAX_MANIFEST_BYTES:
                raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup manifest exceeds its size limit")
            try:
                manifest = json.loads(archive.read(MANIFEST_MEMBER))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise WorkspaceBackupError("workspace_backup_manifest_invalid", "backup manifest is not valid UTF-8 JSON") from error
            if not isinstance(manifest, dict):
                raise WorkspaceBackupError("workspace_backup_manifest_invalid", "backup manifest must be a JSON object")
            if manifest.get("schemaVersion") != SCHEMA_VERSION:
                raise WorkspaceBackupError("workspace_backup_manifest_invalid", "backup manifest schema is unsupported")
            supplied_manifest_digest = manifest.get("manifestDigest")
            unsigned = {key: value for key, value in manifest.items() if key != "manifestDigest"}
            if supplied_manifest_digest != _digest_bytes(_json_bytes(unsigned)):
                raise WorkspaceBackupError("workspace_backup_manifest_corrupt", "backup manifest digest mismatch")
            artifact_manifest = manifest.get("artifacts")
            database_meta = manifest.get("database")
            if not isinstance(artifact_manifest, list) or not isinstance(database_meta, dict):
                raise WorkspaceBackupError("workspace_backup_manifest_invalid", "backup manifest members are malformed")
            if any(not isinstance(item, dict) for item in artifact_manifest):
                raise WorkspaceBackupError("workspace_backup_manifest_invalid", "backup artifact records must be objects")
            expected_names = {MANIFEST_MEMBER, DATABASE_MEMBER, *(item.get("member") for item in artifact_manifest)}
            if set(names) != expected_names or None in expected_names:
                raise WorkspaceBackupError("workspace_backup_archive_invalid", "backup archive member set differs from the sealed manifest")
            database_bytes = archive.read(DATABASE_MEMBER)
            if len(database_bytes) != database_meta.get("byteCount") or _digest_bytes(database_bytes) != database_meta.get("digest"):
                raise WorkspaceBackupError("workspace_backup_database_corrupt", "restored database bytes failed the sealed digest")
            with tempfile.TemporaryDirectory(prefix="hapa-workspace-verify-") as directory:
                database_path = Path(directory) / DATABASE_MEMBER
                database_path.write_bytes(database_bytes)
                connection = _open_readonly(database_path)
                try:
                    health = _database_health(connection)
                    audit = _table_audit(connection)
                    custody = _custody_summary(connection)
                finally:
                    connection.close()
                if not health["healthy"] or audit != manifest.get("tableAudit") or custody != manifest.get("custody"):
                    raise WorkspaceBackupError("workspace_backup_database_corrupt", "database health or custody audit differs from the sealed manifest")
            for item in artifact_manifest:
                member = _validate_member(str(item.get("member", ""))).as_posix()
                if not member.startswith("artifacts/"):
                    raise WorkspaceBackupError("workspace_backup_manifest_invalid", "artifact member is outside the artifact namespace")
                payload = archive.read(member)
                if len(payload) != item.get("byteCount") or _digest_bytes(payload) != item.get("digest"):
                    raise WorkspaceBackupError("workspace_backup_artifact_corrupt", f"artifact member failed verification: {member}")
        return {"ok": True, "schemaVersion": VERIFY_VERSION, "archive": str(path), "archiveDigest": _digest_file(path), "manifestDigest": supplied_manifest_digest, "databaseDigest": manifest["database"]["digest"], "artifactCount": len(manifest.get("artifacts", [])), "custody": custody, "health": health, "tableAudit": audit, "verified": True, "qualityMeasured": False}

    @staticmethod
    def restore(archive_path: str | Path, target_database: str | Path, target_artifact_root: str | Path | None = None) -> dict[str, Any]:
        verification = WorkspaceBackup.verify(archive_path)
        archive_path = Path(archive_path).expanduser().resolve()
        database = Path(target_database).expanduser().resolve()
        artifacts = Path(target_artifact_root or database.parent / "artifacts").expanduser().resolve()
        database.parent.mkdir(parents=True, exist_ok=True)
        artifacts.parent.mkdir(parents=True, exist_ok=True)
        if database.exists() or artifacts.exists():
            raise WorkspaceBackupError("workspace_restore_destination_not_fresh", "restore requires absent database and artifact destinations")
        database_stage = Path(tempfile.mkdtemp(prefix=".hapa-workspace-restore-db-", dir=database.parent))
        artifact_stage = Path(tempfile.mkdtemp(prefix=".hapa-workspace-restore-artifacts-", dir=artifacts.parent))
        try:
            staged_database = database_stage / DATABASE_MEMBER
            staged_artifacts = artifact_stage / "artifacts"
            staged_artifacts.mkdir(mode=0o700)
            with zipfile.ZipFile(archive_path, "r", allowZip64=True) as archive:
                manifest = json.loads(archive.read(MANIFEST_MEMBER))
                staged_database.write_bytes(archive.read(DATABASE_MEMBER))
                os.chmod(staged_database, 0o600)
                for item in manifest.get("artifacts", []):
                    relative = _validate_member(item["storageRelpath"])
                    destination = staged_artifacts.joinpath(*relative.parts)
                    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    destination.write_bytes(archive.read(item["member"]))
                    os.chmod(destination, 0o600)
            connection = _open_readonly(staged_database)
            try:
                if not _database_health(connection)["healthy"] or _table_audit(connection) != verification["tableAudit"]:
                    raise WorkspaceBackupError("workspace_restore_verification_failed", "staged restore differs from the sealed source")
            finally:
                connection.close()
            os.replace(staged_database, database)
            os.replace(staged_artifacts, artifacts)
        except Exception:
            database.unlink(missing_ok=True)
            if artifacts.exists():
                shutil.rmtree(artifacts)
            raise
        finally:
            shutil.rmtree(database_stage, ignore_errors=True)
            shutil.rmtree(artifact_stage, ignore_errors=True)
        return {"ok": True, "schemaVersion": RESTORE_VERSION, "archive": str(archive_path), "database": str(database), "artifactRoot": str(artifacts), "freshDestination": True, "verified": True, "custody": verification["custody"], "health": verification["health"], "tableAudit": verification["tableAudit"], "qualityMeasured": False}

    @staticmethod
    def rebuild_projections(database_path: str | Path) -> dict[str, Any]:
        from .db import Database
        from .experience_store import ExperienceStore
        from .story import StoryStudio

        reports: list[dict[str, Any]] = []
        with Database(database_path) as database:
            experience = ExperienceStore(database)
            if _table_exists(database.connection, "card_experiences"):
                chains = database.all("SELECT DISTINCT project_id,card_id FROM card_experiences ORDER BY project_id,card_id")
                for chain in chains:
                    reports.append({"kind": "card-experience", **experience.recover(chain["project_id"], chain["card_id"])})
            studio = StoryStudio(database)
            for project in database.all("SELECT id FROM projects ORDER BY id"):
                reports.append({"kind": "storyboard", **studio.rebuild_storyboard_projection(project["id"])})
            connection = _open_readonly(Path(database_path), immutable=False)
            try:
                health = _database_health(connection)
            finally:
                connection.close()
        failed = [item for item in reports if item.get("verified") is False or item.get("ok") is False]
        return {"ok": health["healthy"] and not failed, "schemaVersion": REBUILD_VERSION, "database": str(Path(database_path).expanduser().resolve()), "reportCount": len(reports), "reports": reports, "health": health, "sourceLedgerRowsChanged": 0, "repairEventsAppended": sum(1 for item in reports if item.get("repairedArtifactIds")), "repairBoundary": "rebuildable projections and storyboard head pointers only"}


__all__ = ["WorkspaceBackup", "WorkspaceBackupError", "SCHEMA_VERSION", "VERIFY_VERSION", "RESTORE_VERSION", "REBUILD_VERSION"]
