#!/usr/bin/env python3
"""Stable LaunchAgent entry point for an installed Hapa Wisdom Studio release.

The LaunchAgent passes only the path to the private service configuration.  The
bearer token is read into this process from its protected file and is never put
in argv, the LaunchAgent plist, or startup output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


CONFIG_SCHEMA = "hapa.wisdom-studio.desktop-service-config.v1"


def _canonical(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")


def _aggregate(records: list[dict]) -> str:
    compact = [
        {"path": item["path"], "sha256": item["sha256"], "byteCount": item["byteCount"]}
        for item in records
    ]
    return hashlib.sha256(_canonical(compact)).hexdigest()


def _load_config(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("desktop service configuration must be a regular file")
    metadata = path.stat()
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise RuntimeError("desktop service configuration permissions are unsafe")
    document = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "schemaVersion",
        "label",
        "host",
        "port",
        "dataPath",
        "databasePath",
        "backupPath",
        "tokenFile",
        "currentReleasePath",
        "releaseId",
        "pythonExecutable",
        "storyboardTimeoutSeconds",
        "logPath",
        "createdAt",
        "updatedAt",
    }
    if not isinstance(document, dict) or set(document) != required:
        raise RuntimeError("desktop service configuration is malformed")
    if document["schemaVersion"] != CONFIG_SCHEMA:
        raise RuntimeError("desktop service configuration version is unsupported")
    if document["label"] != "ai.hapa.wisdom-studio":
        raise RuntimeError("desktop service configuration label is invalid")
    if document["host"] != "127.0.0.1":
        raise RuntimeError("desktop service configuration must remain loopback-only")
    port = document["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise RuntimeError("desktop service port is invalid")
    storyboard_timeout = document["storyboardTimeoutSeconds"]
    if isinstance(storyboard_timeout, bool) or storyboard_timeout != 300:
        raise RuntimeError("desktop Storyboard timeout is invalid")
    for field in (
        "dataPath",
        "databasePath",
        "backupPath",
        "tokenFile",
        "currentReleasePath",
        "pythonExecutable",
        "logPath",
    ):
        if not isinstance(document[field], str) or not Path(document[field]).is_absolute():
            raise RuntimeError("desktop service configuration path is invalid")
    if not isinstance(document["releaseId"], str) or not document["releaseId"]:
        raise RuntimeError("desktop service release identity is invalid")
    return document


def _verify_release(release: Path, expected_release_id: str) -> None:
    manifest_path = release / ".release-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise RuntimeError("active desktop release manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        manifest.get("schemaVersion") != "hapa.wisdom-studio.desktop-release-bundle.v1"
        or manifest.get("packageId") != "hapa-wisdom-studio"
    ):
        raise RuntimeError("active desktop release identity is invalid")
    if manifest.get("signature") != {
        "state": "unsigned-local",
        "codeSigned": False,
        "notarized": False,
        "installationRequiresExplicitUnsignedApproval": True,
    }:
        raise RuntimeError("active desktop release signature state is invalid")
    records = manifest.get("files")
    if not isinstance(records, list):
        raise RuntimeError("active desktop release manifest is invalid")
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != {"path", "sha256", "byteCount", "mode"}:
            raise RuntimeError("active desktop release file record is invalid")
        archive_path = record.get("path")
        if (
            not isinstance(archive_path, str)
            or archive_path.startswith("/")
            or "\\" in archive_path
            or ".." in archive_path.split("/")
            or not isinstance(record.get("sha256"), str)
            or len(record["sha256"]) != 64
            or any(character not in "0123456789abcdef" for character in record["sha256"])
            or isinstance(record.get("byteCount"), bool)
            or not isinstance(record.get("byteCount"), int)
            or record["byteCount"] < 0
            or record.get("mode") not in {"0600", "0700"}
        ):
            raise RuntimeError("active desktop release file record is invalid")
        if archive_path in seen:
            raise RuntimeError("active desktop release file record is duplicated")
        seen.add(archive_path)
        if not archive_path.startswith("payload/"):
            continue
        relative = Path(*archive_path.split("/")[1:])
        if relative.is_absolute() or ".." in relative.parts:
            raise RuntimeError("active desktop release contains an unsafe path")
        target = release / relative
        if target.is_symlink() or not target.is_file():
            raise RuntimeError("active desktop release is incomplete")
        content = target.read_bytes()
        if (
            len(content) != record.get("byteCount")
            or hashlib.sha256(content).hexdigest() != record.get("sha256")
        ):
            raise RuntimeError("active desktop release integrity check failed")
    if manifest.get("payloadDigest") != _aggregate(records):
        raise RuntimeError("active desktop release aggregate digest is invalid")
    web_records = [item for item in records if item["path"].startswith("payload/app/web/")]
    web = manifest.get("webBundle")
    if not isinstance(web, dict) or web.get("digest") != _aggregate(web_records):
        raise RuntimeError("active desktop web bundle digest is invalid")
    release_material = {
        "packageId": "hapa-wisdom-studio",
        "version": manifest.get("version"),
        "files": records,
        "webBundleDigest": web["digest"],
    }
    derived = f"{manifest.get('version')}-{hashlib.sha256(_canonical(release_material)).hexdigest()[:16]}"
    if (
        derived != manifest.get("releaseId")
        or derived != expected_release_id
        or release.name != expected_release_id
    ):
        raise RuntimeError("active desktop release identity does not match its payload")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    config = _load_config(Path(args.config).expanduser().resolve())

    current_release = Path(config["currentReleasePath"]).expanduser()
    if not current_release.is_symlink():
        raise RuntimeError("active desktop release pointer is not managed")
    release = current_release.resolve()
    _verify_release(release, config["releaseId"])
    app_root = release / "app"
    web_root = app_root / "web"
    if not (app_root / "hapa_wisdom_studio" / "__init__.py").is_file():
        raise RuntimeError("active desktop release is incomplete")
    if not (web_root / "index.html").is_file():
        raise RuntimeError("active desktop web bundle is incomplete")

    sys.path.insert(0, str(app_root))
    os.environ["HAPA_WISDOM_STUDIO_WEB_ROOT"] = str(web_root)
    os.environ["HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS"] = str(
        config["storyboardTimeoutSeconds"]
    )
    os.environ.setdefault("HAPA_WISDOM_STUDIO_QUIET", "1")

    from hapa_wisdom_studio.server import serve

    # The token value exists only in memory.  Do not print config or exceptions
    # containing environment values from this boundary.
    token_path = Path(config["tokenFile"]).expanduser()
    if token_path.is_symlink() or not token_path.is_file():
        raise RuntimeError("desktop authentication file must be a regular file")
    token_metadata = token_path.stat()
    if token_metadata.st_uid != os.getuid() or token_metadata.st_mode & 0o077:
        raise RuntimeError("desktop authentication file permissions are unsafe")
    # A desktop service always uses its owner-private file.  An inherited shell
    # variable must not silently replace the managed credential.
    os.environ.pop("HAPA_WISDOM_STUDIO_TOKEN", None)
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("desktop authentication file is empty")
    serve(
        config["host"],
        config["port"],
        Path(config["databasePath"]).expanduser().resolve(),
        token=token,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
