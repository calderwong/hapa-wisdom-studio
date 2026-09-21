from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from . import __version__
from .db import SCHEMA_VERSION
from .public_docs import PUBLIC_DOCUMENTS


BUNDLE_SCHEMA = "hapa.wisdom-studio.desktop-release-bundle.v1"
PACKAGE_ID = "hapa-wisdom-studio"
BUNDLE_MANIFEST = "bundle-manifest.json"
BUNDLE_SUFFIX = ".hwsbundle"
MAX_ARCHIVE_FILES = 4096
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_FILE_BYTES = 24 * 1024 * 1024
ALLOWED_TOP_LEVEL = {"payload", "runtime", "control"}
ROOT_PAYLOAD_FILES = ("README.md", "LICENSE", "hapa-node.json")
RELEASE_EVIDENCE_FILES = (
    "reports/mwp-060-wisdom-specialists/2026-09-20/README.md",
    "reports/mwp-060-wisdom-specialists/2026-09-20/live-projection-summary.json",
    "reports/mwp-061-media-handoffs/2026-09-20/README.md",
    "reports/mwp-061-media-handoffs/2026-09-20/live-and-fixture-summary.json",
)
RUNTIME_FILES = {
    "desktop_assets/service_runner.py": "runtime/service_runner.py",
    "desktop_assets/control_runner.py": "runtime/control_runner.py",
    "desktop_assets/Hapa Wisdom Studio.command": "control/Hapa Wisdom Studio.command",
}
WEB_SUFFIXES = {
    ".css",
    ".gif",
    ".html",
    ".ico",
    ".jpeg",
    ".jpg",
    ".js",
    ".json",
    ".png",
    ".svg",
    ".webp",
    ".woff",
    ".woff2",
}


class DesktopPackageError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _aggregate_digest(items: Iterable[dict[str, Any]]) -> str:
    compact = [
        {"path": item["path"], "sha256": item["sha256"], "byteCount": item["byteCount"]}
        for item in items
    ]
    return _digest_bytes(_json_bytes(compact))


def _safe_archive_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise DesktopPackageError("bundle_path_invalid", "bundle contains an invalid path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise DesktopPackageError("bundle_path_invalid", "bundle contains an unsafe path")
    return path


class _WebReferenceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: list[str] = []
        self.inline_scripts = 0
        self.inline_styles = 0
        self._script_has_source: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): value for key, value in attrs}
        lower = tag.lower()
        if lower == "script":
            source = values.get("src")
            self._script_has_source.append(bool(source))
            if source:
                self.references.append(source)
            else:
                self.inline_scripts += 1
        elif lower == "link" and values.get("href"):
            self.references.append(str(values["href"]))
        elif lower == "style":
            self.inline_styles += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._script_has_source:
            self._script_has_source.pop()


def validate_web_bundle(web_root: Path, *, require_node: bool = True) -> dict[str, Any]:
    root = web_root.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise DesktopPackageError("web_bundle_incomplete", "web/index.html is missing")
    files = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in WEB_SUFFIXES
    )
    if not files:
        raise DesktopPackageError("web_bundle_incomplete", "web bundle is empty")
    if any(path.is_symlink() for path in files):
        raise DesktopPackageError("web_bundle_symlink", "web bundle may not contain symlinks")

    parser = _WebReferenceParser()
    parser.feed(index.read_text(encoding="utf-8"))
    references: list[str] = []
    for raw in parser.references:
        clean = raw.split("#", 1)[0].split("?", 1)[0]
        if not clean or clean.startswith(("data:", "http://", "https://", "//", "#")):
            continue
        relative = _safe_archive_path(clean.lstrip("/"))
        target = (root / Path(*relative.parts)).resolve()
        if root not in target.parents or not target.is_file():
            raise DesktopPackageError(
                "web_bundle_reference_missing",
                f"web bundle reference is missing: {clean}",
            )
        references.append(relative.as_posix())

    javascript = [path for path in files if path.suffix.lower() == ".js"]
    node = shutil.which("node")
    if require_node and not node:
        raise DesktopPackageError(
            "web_bundle_node_unavailable",
            "Node.js is required to syntax-check the release web bundle",
        )
    if node:
        for script in javascript:
            completed = subprocess.run(
                [node, "--check", str(script)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if completed.returncode != 0:
                raise DesktopPackageError(
                    "web_bundle_javascript_invalid",
                    f"JavaScript syntax check failed for {script.name}",
                )

    return {
        "entrypoint": "payload/app/web/index.html",
        "sourceFileCount": len(files),
        "localReferences": sorted(set(references)),
        "allLocalReferencesPresent": True,
        "inlineScriptCount": parser.inline_scripts,
        "inlineStyleCount": parser.inline_styles,
        "javascriptSyntax": "node-check-passed" if node else "not-run",
    }


def _source_entries(root: Path) -> tuple[dict[str, bytes], dict[str, Any]]:
    entries: dict[str, bytes] = {}

    package_root = root / "hapa_wisdom_studio"
    for path in sorted(package_root.rglob("*.py")):
        if "__pycache__" in path.parts or path.is_symlink():
            continue
        relative = path.relative_to(package_root).as_posix()
        entries[f"payload/app/hapa_wisdom_studio/{relative}"] = path.read_bytes()

    web_verification = validate_web_bundle(root / "web")
    for path in sorted((root / "web").rglob("*")):
        if not path.is_file() or path.suffix.lower() not in WEB_SUFFIXES:
            continue
        relative = path.relative_to(root / "web").as_posix()
        entries[f"payload/app/web/{relative}"] = path.read_bytes()

    for path in sorted((root / "schemas").glob("*.json")):
        if path.is_symlink():
            raise DesktopPackageError("bundle_source_symlink", "schemas may not be symlinks")
        # Parse before packaging so a malformed portable contract cannot ship.
        json.loads(path.read_text(encoding="utf-8"))
        entries[f"payload/schemas/{path.name}"] = path.read_bytes()

    for name in ROOT_PAYLOAD_FILES:
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise DesktopPackageError("bundle_source_missing", f"required release file is missing: {name}")
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
        entries[f"payload/{name}"] = path.read_bytes()

    # Package the exact same public-doc allowlist consumed by the API and UI.
    # README is already placed at payload/; allowlisted docs remain below app/
    # so the runtime resolver can read them without gaining directory access.
    for document in PUBLIC_DOCUMENTS:
        if document.source_path == "README.md":
            continue
        path = root / document.source_path
        if not path.is_file() or path.is_symlink():
            raise DesktopPackageError(
                "bundle_source_missing",
                f"allowlisted public document is missing: {document.source_path}",
            )
        entries[f"payload/app/{document.source_path}"] = path.read_bytes()

    # The public M6 status projection verifies these exact, body-free evidence
    # artifacts at runtime. Keep the allowlist explicit so a packaged release
    # preserves its provenance without sweeping unrelated reports or source
    # material into the artifact.
    for relative_path in RELEASE_EVIDENCE_FILES:
        path = root / relative_path
        if not path.is_file() or path.is_symlink():
            raise DesktopPackageError(
                "bundle_source_missing",
                f"required release evidence is missing: {relative_path}",
            )
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
        entries[f"payload/app/{relative_path}"] = path.read_bytes()

    for source, destination in RUNTIME_FILES.items():
        path = root / source
        if not path.is_file() or path.is_symlink():
            raise DesktopPackageError(
                "bundle_source_missing",
                f"required desktop runtime file is missing: {source}",
            )
        entries[destination] = path.read_bytes()

    if not entries:
        raise DesktopPackageError("bundle_source_empty", "release bundle has no payload")
    return entries, web_verification


def _file_record(path: str, content: bytes) -> dict[str, Any]:
    executable = path.startswith("runtime/") or path.startswith("control/")
    return {
        "path": path,
        "sha256": _digest_bytes(content),
        "byteCount": len(content),
        "mode": "0700" if executable else "0600",
    }


def _release_identity(version: str, files: list[dict[str, Any]], web_digest: str) -> str:
    digest = _digest_bytes(
        _json_bytes(
            {
                "packageId": PACKAGE_ID,
                "version": version,
                "files": files,
                "webBundleDigest": web_digest,
            }
        )
    )
    return f"{version}-{digest[:16]}"


def build_release_bundle(
    output_directory: str | Path,
    *,
    source_root: str | Path | None = None,
    version: str = __version__,
    created_at: str | None = None,
) -> dict[str, Any]:
    root = Path(source_root or Path(__file__).resolve().parent.parent).resolve()
    output = Path(output_directory).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    entries, web_verification = _source_entries(root)
    records = [_file_record(path, entries[path]) for path in sorted(entries)]
    web_records = [item for item in records if item["path"].startswith("payload/app/web/")]
    web_digest = _aggregate_digest(web_records)
    release_id = _release_identity(version, records, web_digest)
    manifest = {
        "schemaVersion": BUNDLE_SCHEMA,
        "packageId": PACKAGE_ID,
        "version": version,
        "releaseId": release_id,
        "createdAt": created_at or _utc_now(),
        "platform": {
            "operatingSystem": "macOS",
            "architecture": "source-portable",
            "serviceManager": "launchd-user-agent",
            "minimumPython": "3.9",
        },
        "signature": {
            "state": "unsigned-local",
            "codeSigned": False,
            "notarized": False,
            "installationRequiresExplicitUnsignedApproval": True,
        },
        "files": records,
        "payloadDigest": _aggregate_digest(records),
        "webBundle": {
            **web_verification,
            "fileCount": len(web_records),
            "digest": web_digest,
            "files": [item["path"] for item in web_records],
        },
        "storageBoundary": {
            "databaseSchema": SCHEMA_VERSION,
            "databaseIncluded": False,
            "tokenIncluded": False,
            "manuscriptsIncluded": False,
            "automaticDatabaseRestoreOnRollback": False,
        },
    }
    destination = output / f"{PACKAGE_ID}-{release_id}{BUNDLE_SUFFIX}"
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    manifest_bytes = _json_bytes(manifest)
    try:
        with zipfile.ZipFile(
            temporary,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for path, content in [(BUNDLE_MANIFEST, manifest_bytes), *sorted(entries.items())]:
                record = next((item for item in records if item["path"] == path), None)
                mode = int(record["mode"], 8) if record else 0o600
                info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | mode) << 16
                archive.writestr(info, content)
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "schemaVersion": "hapa.wisdom-studio.desktop-package-build.v1",
        "artifact": str(destination),
        "artifactDigest": _digest_bytes(destination.read_bytes()),
        "manifest": manifest,
    }


def _closed_manifest(document: Any) -> dict[str, Any]:
    required = {
        "schemaVersion",
        "packageId",
        "version",
        "releaseId",
        "createdAt",
        "platform",
        "signature",
        "files",
        "payloadDigest",
        "webBundle",
        "storageBoundary",
    }
    if not isinstance(document, dict) or set(document) != required:
        raise DesktopPackageError("bundle_manifest_invalid", "bundle manifest is not closed")
    if document["schemaVersion"] != BUNDLE_SCHEMA or document["packageId"] != PACKAGE_ID:
        raise DesktopPackageError("bundle_manifest_invalid", "bundle identity is unsupported")
    if (
        not isinstance(document["version"], str)
        or not 1 <= len(document["version"]) <= 100
        or not isinstance(document["releaseId"], str)
        or not re.fullmatch(r"[A-Za-z0-9._+-]+-[a-f0-9]{16}", document["releaseId"])
        or not isinstance(document["createdAt"], str)
    ):
        raise DesktopPackageError("bundle_manifest_invalid", "bundle release metadata is invalid")
    platform = document["platform"]
    if not isinstance(platform, dict) or platform != {
        "operatingSystem": "macOS",
        "architecture": "source-portable",
        "serviceManager": "launchd-user-agent",
        "minimumPython": "3.9",
    }:
        raise DesktopPackageError("bundle_manifest_invalid", "bundle platform declaration is invalid")
    signature = document["signature"]
    if not isinstance(signature, dict) or signature != {
        "state": "unsigned-local",
        "codeSigned": False,
        "notarized": False,
        "installationRequiresExplicitUnsignedApproval": True,
    }:
        raise DesktopPackageError("bundle_signature_invalid", "release signature declaration is invalid")
    storage = document["storageBoundary"]
    if (
        not isinstance(storage, dict)
        or set(storage) != {
            "databaseSchema",
            "databaseIncluded",
            "tokenIncluded",
            "manuscriptsIncluded",
            "automaticDatabaseRestoreOnRollback",
        }
        or not isinstance(storage["databaseSchema"], str)
        or not storage["databaseSchema"]
        or any(
            storage[field] is not False
            for field in (
                "databaseIncluded",
                "tokenIncluded",
                "manuscriptsIncluded",
                "automaticDatabaseRestoreOnRollback",
            )
        )
    ):
        raise DesktopPackageError("bundle_manifest_invalid", "bundle storage boundary is invalid")
    digest = document["payloadDigest"]
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise DesktopPackageError("bundle_manifest_invalid", "bundle payload digest is invalid")
    return document


@dataclass(frozen=True)
class VerifiedDesktopBundle:
    path: Path
    manifest: dict[str, Any]

    @property
    def release_id(self) -> str:
        return str(self.manifest["releaseId"])

    def read(self, archive_path: str) -> bytes:
        _safe_archive_path(archive_path)
        with zipfile.ZipFile(self.path, "r") as archive:
            return archive.read(archive_path)

    def extract_release(self, destination: str | Path) -> Path:
        target = Path(destination).expanduser().resolve()
        if target.exists():
            raise DesktopPackageError(
                "bundle_release_exists",
                "release destination already exists",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
        records = {item["path"]: item for item in self.manifest["files"]}
        try:
            with zipfile.ZipFile(self.path, "r") as archive:
                for archive_path, record in records.items():
                    if not archive_path.startswith("payload/"):
                        continue
                    relative = PurePosixPath(archive_path).relative_to("payload")
                    output = staging.joinpath(*relative.parts)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(archive.read(archive_path))
                    os.chmod(output, int(record["mode"], 8))
            (staging / ".release-manifest.json").write_bytes(_json_bytes(self.manifest))
            os.chmod(staging / ".release-manifest.json", 0o600)
            os.replace(staging, target)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return target


def verify_release_bundle(
    artifact: str | Path,
    *,
    allow_unsigned_local: bool = False,
) -> VerifiedDesktopBundle:
    path = Path(artifact).expanduser().resolve()
    if not path.is_file() or path.is_symlink():
        raise DesktopPackageError("bundle_not_found", "release bundle does not exist")
    try:
        archive = zipfile.ZipFile(path, "r")
    except (OSError, zipfile.BadZipFile) as error:
        raise DesktopPackageError("bundle_invalid", "release bundle is not a valid archive") from error
    with archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(names) != len(set(names)):
            raise DesktopPackageError("bundle_duplicate_path", "release bundle contains duplicate paths")
        if len(infos) > MAX_ARCHIVE_FILES:
            raise DesktopPackageError("bundle_too_large", "release bundle contains too many files")
        total = 0
        for info in infos:
            archive_path = _safe_archive_path(info.filename)
            archive_mode = info.external_attr >> 16
            if (
                info.create_system != 3
                or info.is_dir()
                or not stat.S_ISREG(archive_mode)
            ):
                raise DesktopPackageError("bundle_entry_invalid", "release bundle contains a non-file entry")
            if info.file_size > MAX_FILE_BYTES:
                raise DesktopPackageError("bundle_too_large", "release bundle contains an oversized file")
            total += info.file_size
            if total > MAX_ARCHIVE_BYTES:
                raise DesktopPackageError("bundle_too_large", "release bundle is oversized")
            if info.filename != BUNDLE_MANIFEST and archive_path.parts[0] not in ALLOWED_TOP_LEVEL:
                raise DesktopPackageError("bundle_entry_invalid", "release bundle contains an unexpected root")
        if BUNDLE_MANIFEST not in names:
            raise DesktopPackageError("bundle_manifest_missing", "release bundle manifest is missing")
        try:
            manifest = _closed_manifest(json.loads(archive.read(BUNDLE_MANIFEST)))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DesktopPackageError("bundle_manifest_invalid", "release bundle manifest is invalid JSON") from error

        if not allow_unsigned_local:
            raise DesktopPackageError(
                "bundle_signature_untrusted",
                "this local bundle is unsigned; explicit unsigned-local approval is required",
            )

        files = manifest["files"]
        if not isinstance(files, list) or not files:
            raise DesktopPackageError("bundle_manifest_invalid", "release file manifest is empty")
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in files:
            if not isinstance(item, dict) or set(item) != {"path", "sha256", "byteCount", "mode"}:
                raise DesktopPackageError("bundle_manifest_invalid", "release file record is invalid")
            archive_path = _safe_archive_path(item["path"]).as_posix()
            if archive_path in seen or archive_path == BUNDLE_MANIFEST:
                raise DesktopPackageError("bundle_manifest_invalid", "release file record is duplicated")
            seen.add(archive_path)
            if item["mode"] not in {"0600", "0700"}:
                raise DesktopPackageError("bundle_manifest_invalid", "release file mode is invalid")
            if archive_path not in names:
                raise DesktopPackageError("bundle_file_missing", "release bundle file is missing")
            content = archive.read(archive_path)
            if item["byteCount"] != len(content) or item["sha256"] != _digest_bytes(content):
                raise DesktopPackageError("bundle_digest_mismatch", "release bundle integrity check failed")
            records.append(item)
        if set(names) != {BUNDLE_MANIFEST, *seen}:
            raise DesktopPackageError("bundle_unmanifested_file", "release bundle contains an unmanifested file")
        if manifest["payloadDigest"] != _aggregate_digest(records):
            raise DesktopPackageError("bundle_digest_mismatch", "release payload digest does not match")
        web_records = [item for item in records if item["path"].startswith("payload/app/web/")]
        web = manifest["webBundle"]
        if (
            not isinstance(web, dict)
            or set(web) != {
                "entrypoint",
                "sourceFileCount",
                "localReferences",
                "allLocalReferencesPresent",
                "inlineScriptCount",
                "inlineStyleCount",
                "javascriptSyntax",
                "fileCount",
                "digest",
                "files",
            }
            or web.get("entrypoint") != "payload/app/web/index.html"
            or not isinstance(web.get("sourceFileCount"), int)
            or web.get("sourceFileCount", 0) < 1
            or not isinstance(web.get("localReferences"), list)
            or any(not isinstance(item, str) for item in web.get("localReferences", []))
            or not isinstance(web.get("inlineScriptCount"), int)
            or web.get("inlineScriptCount", -1) < 0
            or not isinstance(web.get("inlineStyleCount"), int)
            or web.get("inlineStyleCount", -1) < 0
            or web.get("fileCount") != len(web_records)
            or web.get("digest") != _aggregate_digest(web_records)
            or web.get("files") != [item["path"] for item in web_records]
            or web.get("allLocalReferencesPresent") is not True
            or web.get("javascriptSyntax") != "node-check-passed"
        ):
            raise DesktopPackageError("bundle_web_invalid", "release web bundle verification is invalid")
        release_id = _release_identity(str(manifest["version"]), records, str(web["digest"]))
        if release_id != manifest["releaseId"]:
            raise DesktopPackageError("bundle_release_id_mismatch", "release identity does not match payload")
    return VerifiedDesktopBundle(path=path, manifest=manifest)


def verify_installed_release(release_path: str | Path) -> dict[str, Any]:
    root = Path(release_path).expanduser().resolve()
    manifest_path = root / ".release-manifest.json"
    if not manifest_path.is_file():
        raise DesktopPackageError("installed_release_manifest_missing", "installed release manifest is missing")
    manifest = _closed_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    records = [item for item in manifest["files"] if item["path"].startswith("payload/")]
    for item in records:
        relative = PurePosixPath(item["path"]).relative_to("payload")
        target = root.joinpath(*relative.parts)
        if not target.is_file() or target.is_symlink():
            raise DesktopPackageError("installed_release_drift", "installed release file is missing")
        content = target.read_bytes()
        if len(content) != item["byteCount"] or _digest_bytes(content) != item["sha256"]:
            raise DesktopPackageError("installed_release_drift", "installed release integrity check failed")
    return manifest
