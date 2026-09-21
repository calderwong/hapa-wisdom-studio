from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping


SCHEMA_VERSION = "hapa.wisdom-studio.project-bundle.v1"
VERIFY_VERSION = "hapa.wisdom-studio.project-bundle-verification.v1"
RESTORE_VERSION = "hapa.wisdom-studio.project-bundle-restore.v1"
MANIFEST_MEMBER = "manifest.json"
DATABASE_MEMBER = "project.sqlite3"
SUMMARY_MEMBER = "project-summary.json"
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 32 * 1024 * 1024


class ProjectBundleError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_member(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ProjectBundleError("project_bundle_archive_invalid", "archive member path is unsafe")
    return path


def _normalized(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    return value


def _table_names(connection: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


def _table_audit(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for table in _table_names(connection):
        columns = [row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')]
        rows = [
            [_normalized(row[column]) for column in columns]
            for row in connection.execute(f'SELECT * FROM "{table}"')
        ]
        rows.sort(key=lambda row: json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        payload = {"columns": columns, "rows": rows}
        result[table] = {"rowCount": len(rows), "digest": _digest_bytes(_json_bytes(payload))}
    return result


def _database_health(connection: sqlite3.Connection) -> dict[str, Any]:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    foreign_keys = [list(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()]
    return {
        "integrityCheck": integrity,
        "foreignKeyErrorCount": len(foreign_keys),
        "foreignKeyErrors": foreign_keys[:100],
        "healthy": integrity == "ok" and not foreign_keys,
    }


def _count(connection: sqlite3.Connection, table: str, where: str = "1=1", params: tuple[Any, ...] = ()) -> int:
    if table not in _table_names(connection):
        return 0
    return int(connection.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}', params).fetchone()[0])


def _component_counts(connection: sqlite3.Connection) -> dict[str, int]:
    tables = set(_table_names(connection))

    def total(names: set[str]) -> int:
        return sum(_count(connection, name) for name in names if name in tables)

    return {
        "projects": _count(connection, "projects"),
        "cards": _count(connection, "cards"),
        "cardRevisions": _count(connection, "card_revisions"),
        "cardExperienceEvents": _count(connection, "card_experiences"),
        "sources": _count(connection, "source_documents"),
        "manuscriptVersions": _count(connection, "manuscript_versions"),
        "storyStateRecords": total({
            "story_objects", "story_object_revisions", "story_edges", "story_artifacts",
            "story_artifact_revisions", "temporal_model_revisions", "knowledge_state_revisions",
            "narrative_thread_records", "causality_graph_revisions",
        }),
        "caseRecords": total({
            "revision_head_decisions", "semantic_distillation_review_decisions",
            "wisdom_candidate_decisions", "partial_merge_revisions", "blind_evaluation_results",
        }),
        "lineageEvents": _count(connection, "events"),
        "artifactReferences": _count(connection, "content_artifact_references"),
        "artifactBlobs": _count(connection, "content_artifact_blobs"),
    }


def _custody(connection: sqlite3.Connection, project_id: str) -> dict[str, Any]:
    sources = []
    if "source_documents" in _table_names(connection):
        sources = [
            {"sourceId": row[0], "contentDigest": row[1]}
            for row in connection.execute(
                "SELECT id,content_digest FROM source_documents WHERE project_id=? ORDER BY id", (project_id,)
            )
        ]
    heads = []
    if "projects" in _table_names(connection):
        heads = [row[0] for row in connection.execute(
            "SELECT current_manuscript_version_id FROM projects WHERE id=? AND current_manuscript_version_id IS NOT NULL",
            (project_id,),
        )]
    return {
        "projectId": project_id,
        "sourceIdentifiers": sources,
        "acceptedHeadVersionIds": heads,
        "acceptedHeadDecisionCount": _count(connection, "revision_head_decisions", "decision='accept'"),
        "rejectedHeadDecisionCount": _count(connection, "revision_head_decisions", "decision='reject'"),
        "acceptedSemanticCaseCount": _count(connection, "semantic_distillation_review_decisions", "decision='accept'"),
        "rejectedSemanticCaseCount": _count(connection, "semantic_distillation_review_decisions", "decision='reject'"),
        "componentCounts": _component_counts(connection),
    }


class ProjectBundle:
    """Project-scoped portable export with explicit public/private custody."""

    def __init__(self, database_path: str | Path, artifact_root: str | Path | None = None):
        self.database_path = Path(database_path).expanduser().resolve()
        configured_artifacts = artifact_root or os.environ.get("HAPA_WISDOM_STUDIO_ARTIFACT_ROOT") or self.database_path.parent / "artifacts"
        self.artifact_root = Path(configured_artifacts).expanduser().resolve()

    def _snapshot(self, destination: Path) -> None:
        if self.database_path.is_symlink() or not self.database_path.is_file():
            raise ProjectBundleError("project_bundle_database_invalid", "source database must be a regular non-symlink file")
        uri = "file:" + str(self.database_path) + "?mode=ro"
        source = sqlite3.connect(uri, uri=True, timeout=30)
        target = sqlite3.connect(destination, timeout=30)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()

    @staticmethod
    def _scoped_database(snapshot: Path, destination: Path, project_id: str) -> None:
        source = sqlite3.connect(snapshot)
        source.row_factory = sqlite3.Row
        tables = _table_names(source)
        if "projects" not in tables or not source.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            source.close()
            raise ProjectBundleError("project_bundle_project_unknown", "project does not exist", 404)

        columns: dict[str, list[str]] = {}
        rows: dict[str, list[dict[str, Any]]] = {}
        foreign_keys: dict[str, list[dict[str, str]]] = {}
        for table in tables:
            columns[table] = [row[1] for row in source.execute(f'PRAGMA table_info("{table}")')]
            rows[table] = [dict(row) for row in source.execute(f'SELECT rowid AS "__hapa_rowid__", * FROM "{table}"')]
            foreign_keys[table] = [
                {"parent": row[2], "from": row[3], "to": row[4]}
                for row in source.execute(f'PRAGMA foreign_key_list("{table}")')
            ]

        # Some project-owned tables (for example card_run_records and
        # proposals) carry ownership only through a foreign-key chain. Other
        # tables (Cards and content-addressed blobs) are intentionally shared.
        # Downward traversal from a shared parent must never pull every
        # projectless child that happens to reference the same Card/blob.
        project_owned_tables = {
            table for table in tables if table == "projects" or "project_id" in columns[table]
        }
        changed_ownership = True
        while changed_ownership:
            changed_ownership = False
            for child, specs in foreign_keys.items():
                if child in project_owned_tables:
                    continue
                if any(spec["parent"] in project_owned_tables for spec in specs):
                    project_owned_tables.add(child)
                    changed_ownership = True

        included: dict[str, set[int]] = {table: set() for table in tables}
        for table in tables:
            for row in rows[table]:
                if (table == "projects" and row.get("id") == project_id) or row.get("project_id") == project_id:
                    included[table].add(row["__hapa_rowid__"])
                elif table == "metadata":
                    included[table].add(row["__hapa_rowid__"])

        def add_relations() -> bool:
            changed = False
            for child, specs in foreign_keys.items():
                for spec in specs:
                    parent = spec["parent"]
                    if parent not in rows:
                        continue
                    parent_index: dict[Any, list[dict[str, Any]]] = {}
                    for item in rows[parent]:
                        parent_index.setdefault(item.get(spec["to"]), []).append(item)
                    for item in rows[child]:
                        if item["__hapa_rowid__"] not in included[child]:
                            continue
                        value = item.get(spec["from"])
                        if value is None:
                            continue
                        for target in parent_index.get(value, []):
                            if target.get("project_id") not in {None, project_id}:
                                raise ProjectBundleError("project_bundle_scope_conflict", "project row references another project's custody")
                            if target["__hapa_rowid__"] not in included[parent]:
                                included[parent].add(target["__hapa_rowid__"])
                                changed = True
                    selected_parent_values = {
                        item.get(spec["to"])
                        for item in rows[parent]
                        if item["__hapa_rowid__"] in included[parent]
                    }
                    for item in rows[child]:
                        if item.get(spec["from"]) not in selected_parent_values:
                            continue
                        if "project_id" in columns[child] and item.get("project_id") != project_id:
                            continue
                        if "project_id" not in columns[child] and parent not in project_owned_tables:
                            # A global parent may be included because this
                            # project references it, but that does not confer
                            # project custody on all of its projectless children.
                            continue
                        if item["__hapa_rowid__"] not in included[child]:
                            included[child].add(item["__hapa_rowid__"])
                            changed = True
            return changed

        while add_relations():
            pass

        stable_ids = {
            str(value)
            for table in tables
            for row in rows[table]
            if row["__hapa_rowid__"] in included[table]
            for key, value in row.items()
            if key != "__hapa_rowid__" and key in {"id", "revision_id", "record_id", "event_id", "job_id"} and value
        }
        if "events" in tables:
            for row in rows["events"]:
                if row.get("aggregate_id") in stable_ids:
                    included["events"].add(row["__hapa_rowid__"])
            while add_relations():
                pass

        schema = source.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 WHEN 'trigger' THEN 2 ELSE 3 END,name"
        ).fetchall()
        destination.unlink(missing_ok=True)
        target = sqlite3.connect(destination)
        try:
            target.execute("PRAGMA foreign_keys=OFF")
            for kind, _, sql in schema:
                if kind == "table":
                    target.execute(sql)
            for table in tables:
                selected = [row for row in rows[table] if row["__hapa_rowid__"] in included[table]]
                if not selected:
                    continue
                names = columns[table]
                placeholders = ",".join("?" for _ in names)
                quoted = ",".join(f'"{name}"' for name in names)
                target.executemany(
                    f'INSERT INTO "{table}"({quoted}) VALUES({placeholders})',
                    [[row.get(name) for name in names] for row in selected],
                )
            for kind, _, sql in schema:
                if kind != "table":
                    target.execute(sql)
            target.execute(f"PRAGMA user_version={int(source.execute('PRAGMA user_version').fetchone()[0])}")
            target.commit()
            target.execute("PRAGMA foreign_keys=ON")
            health = _database_health(target)
            if not health["healthy"]:
                raise ProjectBundleError("project_bundle_projection_invalid", "scoped project projection failed database integrity")
        finally:
            target.close()
            source.close()

    def create(
        self,
        project_id: str,
        destination: str | Path,
        *,
        scope: str = "private",
        overwrite: bool = False,
    ) -> dict[str, Any]:
        if scope not in {"private", "public"}:
            raise ProjectBundleError("project_bundle_scope_invalid", "scope must be private or public")
        output = Path(destination).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.exists() and not overwrite:
            raise ProjectBundleError("project_bundle_destination_exists", "bundle destination already exists", 409)
        temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
        try:
            with tempfile.TemporaryDirectory(prefix="hapa-project-bundle-") as directory:
                root = Path(directory)
                snapshot = root / "workspace.sqlite3"
                scoped = root / DATABASE_MEMBER
                self._snapshot(snapshot)
                self._scoped_database(snapshot, scoped, project_id)
                connection = sqlite3.connect(scoped)
                connection.row_factory = sqlite3.Row
                try:
                    health = _database_health(connection)
                    audit = _table_audit(connection)
                    custody = _custody(connection, project_id)
                    project = connection.execute("SELECT id,name,kind FROM projects WHERE id=?", (project_id,)).fetchone()
                    artifact_rows = []
                    if "content_artifact_blobs" in _table_names(connection):
                        artifact_rows = [dict(row) for row in connection.execute(
                            "SELECT digest,byte_count,storage_relpath FROM content_artifact_blobs ORDER BY digest"
                        )]
                finally:
                    connection.close()

                members: list[dict[str, Any]] = []
                archive_payloads: list[tuple[Path | None, str, bytes | None]] = []
                if scope == "private":
                    members.append({"path": DATABASE_MEMBER, "kind": "project-database", "sha256": _digest_file(scoped), "byteCount": scoped.stat().st_size})
                    archive_payloads.append((scoped, DATABASE_MEMBER, None))
                    for row in artifact_rows:
                        relative = _validate_member(str(row["storage_relpath"]))
                        source = self.artifact_root.joinpath(*relative.parts)
                        if source.is_symlink() or not source.is_file():
                            raise ProjectBundleError("project_bundle_artifact_missing", f"artifact is unavailable: {row['digest']}", 409)
                        digest = _digest_file(source)
                        if digest != row["digest"] or source.stat().st_size != row["byte_count"]:
                            raise ProjectBundleError("project_bundle_artifact_corrupt", f"artifact failed verification: {row['digest']}", 409)
                        member = f"artifacts/{relative.as_posix()}"
                        members.append({"path": member, "kind": "content-artifact", "sha256": digest, "byteCount": source.stat().st_size})
                        archive_payloads.append((source, member, None))
                else:
                    summary = {
                        "schemaVersion": "hapa.wisdom-studio.public-project-summary.v1",
                        "project": {"id": project["id"], "kind": project["kind"]},
                        "custody": custody,
                        "tableAudit": audit,
                        "redactions": ["manuscript-bodies", "source-paths", "artifact-bytes", "credentials", "provider-config", "private-titles"],
                        "restoreCapable": False,
                    }
                    payload = _json_bytes(summary)
                    members.append({"path": SUMMARY_MEMBER, "kind": "public-metadata", "sha256": _digest_bytes(payload), "byteCount": len(payload)})
                    archive_payloads.append((None, SUMMARY_MEMBER, payload))

                manifest = {
                    "schemaVersion": SCHEMA_VERSION,
                    "createdAt": _utc_now(),
                    "project": {"id": project["id"], "name": project["name"] if scope == "private" else None, "kind": project["kind"]},
                    "scope": {
                        "classification": scope,
                        "restoreCapable": scope == "private",
                        "containsBodies": scope == "private",
                        "containsAbsoluteSourcePaths": scope == "private",
                        "containsCredentials": False,
                    },
                    "members": members,
                    "tableAudit": audit if scope == "private" else None,
                    "custody": custody,
                    "health": health,
                    "authority": {
                        "acceptedHeadMutation": False,
                        "canonMutation": False,
                        "liveRestoreAllowed": False,
                        "freshDestinationOnly": True,
                    },
                }
                manifest["manifestDigest"] = _digest_bytes(_json_bytes(manifest))
                with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                    for source, member, payload in archive_payloads:
                        if source is not None:
                            archive.write(source, member)
                        else:
                            archive.writestr(member, payload or b"")
                    archive.writestr(MANIFEST_MEMBER, _json_bytes(manifest))
            os.chmod(temporary, 0o600)
            os.replace(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
        verified = self.verify(output)
        return {
            "ok": True,
            "schemaVersion": SCHEMA_VERSION,
            "archive": str(output),
            "archiveDigest": _digest_file(output),
            "byteCount": output.stat().st_size,
            "manifest": verified["manifest"],
            "verified": True,
            "qualityMeasured": False,
        }

    @staticmethod
    def verify(archive_path: str | Path) -> dict[str, Any]:
        path = Path(archive_path).expanduser().resolve()
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ProjectBundleError("project_bundle_archive_invalid", "bundle must be a regular archive within the size limit")
        try:
            archive = zipfile.ZipFile(path, "r", allowZip64=True)
        except zipfile.BadZipFile as error:
            raise ProjectBundleError("project_bundle_archive_invalid", "bundle is not a valid ZIP64 archive") from error
        with archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or MANIFEST_MEMBER not in names:
                raise ProjectBundleError("project_bundle_archive_invalid", "bundle members are duplicated or missing the manifest")
            for info in infos:
                _validate_member(info.filename)
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ProjectBundleError("project_bundle_archive_invalid", "bundle contains a symlink")
            info = archive.getinfo(MANIFEST_MEMBER)
            if info.file_size > MAX_MANIFEST_BYTES:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle manifest exceeds its size limit")
            try:
                manifest = json.loads(archive.read(MANIFEST_MEMBER))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle manifest is not valid UTF-8 JSON") from error
            if not isinstance(manifest, dict) or manifest.get("schemaVersion") != SCHEMA_VERSION:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle manifest schema is unsupported")
            expected_manifest_fields = {
                "schemaVersion", "createdAt", "project", "scope", "members", "tableAudit",
                "custody", "health", "authority", "manifestDigest",
            }
            if set(manifest) != expected_manifest_fields:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle manifest must use the closed v1 contract")
            project = manifest.get("project")
            scope = manifest.get("scope")
            authority = manifest.get("authority")
            if not isinstance(project, dict) or set(project) != {"id", "name", "kind"}:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle project identity is malformed")
            if not isinstance(scope, dict) or set(scope) != {
                "classification", "restoreCapable", "containsBodies",
                "containsAbsoluteSourcePaths", "containsCredentials",
            }:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle scope is malformed")
            classification = scope.get("classification")
            expected_scope = {
                "private": (True, True, True),
                "public": (False, False, False),
            }
            if classification not in expected_scope or (
                scope.get("restoreCapable"), scope.get("containsBodies"), scope.get("containsAbsoluteSourcePaths")
            ) != expected_scope[classification] or scope.get("containsCredentials") is not False:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle scope flags contradict its classification")
            if not isinstance(authority, dict) or authority != {
                "acceptedHeadMutation": False,
                "canonMutation": False,
                "freshDestinationOnly": True,
                "liveRestoreAllowed": False,
            }:
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle authority boundary is malformed")
            supplied = manifest.get("manifestDigest")
            unsigned = {key: value for key, value in manifest.items() if key != "manifestDigest"}
            if supplied != _digest_bytes(_json_bytes(unsigned)):
                raise ProjectBundleError("project_bundle_manifest_corrupt", "bundle manifest digest mismatch", 409)
            members = manifest.get("members")
            if not isinstance(members, list) or any(not isinstance(item, Mapping) for item in members):
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle members must use the closed manifest contract")
            expected_member_fields = {"path", "kind", "sha256", "byteCount"}
            if any(set(item) != expected_member_fields for item in members):
                raise ProjectBundleError("project_bundle_manifest_invalid", "bundle member must use the closed v1 contract")
            if sum(info.file_size for info in infos) > MAX_ARCHIVE_BYTES:
                raise ProjectBundleError("project_bundle_archive_invalid", "expanded bundle exceeds the size limit")
            kinds = [item.get("kind") for item in members]
            if classification == "private":
                if kinds.count("project-database") != 1 or "public-metadata" in kinds or manifest.get("tableAudit") is None:
                    raise ProjectBundleError("project_bundle_manifest_invalid", "private bundle payload contract is malformed")
                for item in members:
                    valid_path = (
                        item["path"] == DATABASE_MEMBER
                        if item["kind"] == "project-database"
                        else item["kind"] == "content-artifact" and str(item["path"]).startswith("artifacts/")
                    )
                    if not valid_path:
                        raise ProjectBundleError("project_bundle_manifest_invalid", "private bundle member namespace is malformed")
            elif kinds != ["public-metadata"] or manifest.get("tableAudit") is not None:
                raise ProjectBundleError("project_bundle_manifest_invalid", "public bundle payload contract is malformed")
            elif members[0]["path"] != SUMMARY_MEMBER:
                raise ProjectBundleError("project_bundle_manifest_invalid", "public bundle member namespace is malformed")
            expected = {MANIFEST_MEMBER, *(item.get("path") for item in members)}
            if None in expected or set(names) != expected:
                raise ProjectBundleError("project_bundle_archive_invalid", "archive members differ from the sealed manifest")
            for item in members:
                payload = archive.read(_validate_member(str(item["path"])).as_posix())
                if len(payload) != item.get("byteCount") or _digest_bytes(payload) != item.get("sha256"):
                    raise ProjectBundleError("project_bundle_member_corrupt", f"sealed member failed verification: {item['path']}", 409)
            if classification == "private":
                database_bytes = archive.read(DATABASE_MEMBER)
                with tempfile.TemporaryDirectory(prefix="hapa-project-bundle-verify-") as directory:
                    database = Path(directory) / DATABASE_MEMBER
                    database.write_bytes(database_bytes)
                    connection = sqlite3.connect(database)
                    connection.row_factory = sqlite3.Row
                    try:
                        health = _database_health(connection)
                        audit = _table_audit(connection)
                        custody = _custody(connection, manifest["project"]["id"])
                    finally:
                        connection.close()
                if not health["healthy"] or audit != manifest.get("tableAudit") or custody != manifest.get("custody"):
                    raise ProjectBundleError("project_bundle_projection_corrupt", "project database differs from its sealed projection", 409)
        return {
            "ok": True,
            "schemaVersion": VERIFY_VERSION,
            "archive": str(path),
            "archiveDigest": _digest_file(path),
            "manifestDigest": supplied,
            "manifest": manifest,
            "verified": True,
            "qualityMeasured": False,
        }

    @staticmethod
    def restore(
        archive_path: str | Path,
        target_database: str | Path,
        target_artifact_root: str | Path | None = None,
    ) -> dict[str, Any]:
        verified = ProjectBundle.verify(archive_path)
        manifest = verified["manifest"]
        if manifest["scope"]["classification"] != "private" or not manifest["scope"]["restoreCapable"]:
            raise ProjectBundleError("project_bundle_restore_forbidden", "public metadata bundles cannot be restored", 409)
        database = Path(target_database).expanduser().resolve()
        artifacts = Path(target_artifact_root or database.parent / "artifacts").expanduser().resolve()
        if database.exists() or artifacts.exists():
            raise ProjectBundleError("project_bundle_restore_destination_not_fresh", "restore requires absent database and artifact destinations", 409)
        database.parent.mkdir(parents=True, exist_ok=True)
        artifacts.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".hapa-project-restore-", dir=database.parent))
        try:
            staged_database = stage / DATABASE_MEMBER
            staged_artifacts = stage / "artifacts"
            staged_artifacts.mkdir(mode=0o700)
            with zipfile.ZipFile(archive_path, "r", allowZip64=True) as archive:
                staged_database.write_bytes(archive.read(DATABASE_MEMBER))
                os.chmod(staged_database, 0o600)
                for member in manifest["members"]:
                    if member["kind"] != "content-artifact":
                        continue
                    relative = _validate_member(member["path"]).relative_to("artifacts")
                    target = staged_artifacts.joinpath(*relative.parts)
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    target.write_bytes(archive.read(member["path"]))
                    os.chmod(target, 0o600)
            os.replace(staged_database, database)
            os.replace(staged_artifacts, artifacts)
        except Exception:
            database.unlink(missing_ok=True)
            if artifacts.exists():
                shutil.rmtree(artifacts)
            raise
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        return {
            "ok": True,
            "schemaVersion": RESTORE_VERSION,
            "projectId": manifest["project"]["id"],
            "database": str(database),
            "artifactRoot": str(artifacts),
            "freshDestination": True,
            "verified": True,
            "custody": manifest["custody"],
            "authority": manifest["authority"],
            "qualityMeasured": False,
        }


__all__ = ["ProjectBundle", "ProjectBundleError", "SCHEMA_VERSION", "VERIFY_VERSION", "RESTORE_VERSION"]
