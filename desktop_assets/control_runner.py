#!/usr/bin/env python3
"""Stable, credential-free launcher for the human desktop control menu."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path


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


def _verified_app_root(release: Path) -> Path | None:
    release = release.resolve()
    manifest_path = release / ".release-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            manifest.get("schemaVersion") != "hapa.wisdom-studio.desktop-release-bundle.v1"
            or manifest.get("packageId") != "hapa-wisdom-studio"
            or manifest.get("signature")
            != {
                "state": "unsigned-local",
                "codeSigned": False,
                "notarized": False,
                "installationRequiresExplicitUnsignedApproval": True,
            }
        ):
            return None
        records = manifest["files"]
        if not isinstance(records, list):
            return None
        seen: set[str] = set()
        for record in records:
            if not isinstance(record, dict) or set(record) != {"path", "sha256", "byteCount", "mode"}:
                return None
            archive_path = record.get("path")
            if (
                not isinstance(archive_path, str)
                or archive_path.startswith("/")
                or "\\" in archive_path
                or ".." in archive_path.split("/")
                or archive_path in seen
                or not isinstance(record.get("sha256"), str)
                or len(record["sha256"]) != 64
                or any(character not in "0123456789abcdef" for character in record["sha256"])
                or isinstance(record.get("byteCount"), bool)
                or not isinstance(record.get("byteCount"), int)
                or record["byteCount"] < 0
                or record.get("mode") not in {"0600", "0700"}
            ):
                return None
            seen.add(archive_path)
            if not archive_path.startswith("payload/"):
                continue
            relative = Path(*archive_path.split("/")[1:])
            if relative.is_absolute() or ".." in relative.parts:
                return None
            target = release / relative
            if target.is_symlink() or not target.is_file():
                return None
            content = target.read_bytes()
            if (
                len(content) != record.get("byteCount")
                or hashlib.sha256(content).hexdigest() != record.get("sha256")
            ):
                return None
        if manifest.get("payloadDigest") != _aggregate(records):
            return None
        web_records = [item for item in records if item["path"].startswith("payload/app/web/")]
        web = manifest.get("webBundle")
        if not isinstance(web, dict) or web.get("digest") != _aggregate(web_records):
            return None
        release_material = {
            "packageId": "hapa-wisdom-studio",
            "version": manifest.get("version"),
            "files": records,
            "webBundleDigest": web["digest"],
        }
        derived = f"{manifest.get('version')}-{hashlib.sha256(_canonical(release_material)).hexdigest()[:16]}"
        if derived != manifest.get("releaseId") or derived != release.name:
            return None
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    app_root = release / "app"
    return app_root if (app_root / "hapa_wisdom_studio" / "desktop_cli.py").is_file() else None


def main() -> int:
    support = Path(
        os.environ.get(
            "HAPA_WISDOM_STUDIO_SUPPORT_ROOT",
            str(Path.home() / "Library" / "Application Support" / "Hapa Wisdom Studio"),
        )
    ).expanduser().resolve()
    candidates = [support / "current"]
    release_root = support / "releases"
    if release_root.is_dir():
        candidates.extend(
            sorted(
                (item for item in release_root.iterdir() if item.is_dir()),
                key=lambda item: item.stat().st_mtime_ns,
                reverse=True,
            )
        )
    for release in candidates:
        app_root = _verified_app_root(release)
        if app_root is not None:
            sys.path.insert(0, str(app_root))
            from hapa_wisdom_studio.desktop_cli import main as desktop_main

            return desktop_main(["menu"])
    sys.stderr.write(
        "Hapa Wisdom Studio needs repair: no usable installed release was found.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
