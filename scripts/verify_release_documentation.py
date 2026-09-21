from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import json_dump, utc_now
from hapa_wisdom_studio.public_docs import PUBLIC_DOCUMENTS


CONTRACT_PATH = ROOT / "docs" / "release-surface-contract.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_relative_path(value: str) -> Path:
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        raise RuntimeError(f"unsafe repository-relative path: {value}")
    path = ROOT.joinpath(*pure.parts)
    resolved = path.resolve()
    if ROOT.resolve() != resolved and ROOT.resolve() not in resolved.parents:
        raise RuntimeError(f"path escapes repository: {value}")
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"required release source is missing or symlinked: {value}")
    return path


def _top_level_cli_commands() -> set[str]:
    parser = cli.parser()
    choices: set[str] = set()
    for action in parser._actions:  # argparse exposes no public subparser iterator.
        if isinstance(action, argparse._SubParsersAction):
            choices.update(action.choices)
    return choices


def _source_revision(explicit: str | None) -> tuple[str, bool | None]:
    if explicit:
        return explicit, None
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, check=True,
            capture_output=True, text=True,
        ).stdout.strip())
        return revision, dirty
    except (OSError, subprocess.CalledProcessError):
        return "unavailable", None


def _probe_health(url: str | None) -> dict[str, Any]:
    if not url:
        return {"executed": False, "url": None, "httpStatus": None, "reportedOk": False}
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            value = json.loads(response.read())
        return {
            "executed": True,
            "url": url,
            "httpStatus": response.status,
            "reportedOk": bool(value.get("ok")),
            "nodeId": value.get("nodeId"),
        }
    except (OSError, ValueError, urllib.error.URLError) as error:
        return {
            "executed": True,
            "url": url,
            "httpStatus": None,
            "reportedOk": False,
            "errorClass": type(error).__name__,
        }


def build_release_receipt(
    *,
    source_revision: str | None = None,
    health_url: str | None = None,
    operational_proxy_reviewed: bool = False,
) -> dict[str, Any]:
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    if contract.get("schemaVersion") != "hapa.release-surface-contract.v1":
        raise RuntimeError("unsupported release-surface contract")

    documents = []
    roles: set[str] = set()
    public_ids: set[str] = set()
    for entry in contract.get("documents", []):
        role = entry.get("role")
        relative = entry.get("path")
        public_id = entry.get("publicDocumentId")
        if not isinstance(role, str) or role in roles:
            raise RuntimeError(f"missing or duplicate documentation role: {role}")
        if not isinstance(relative, str) or not isinstance(public_id, str):
            raise RuntimeError(f"invalid documentation entry: {entry}")
        roles.add(role)
        public_ids.add(public_id)
        path = _safe_relative_path(relative)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise RuntimeError(f"release document is not UTF-8: {relative}") from error
        if "/Users/" in text:
            raise RuntimeError(f"release document contains an absolute user path: {relative}")
        if entry.get("safeFixtureRequired") and not re.search(r"safe\s+fixture", text, re.IGNORECASE):
            raise RuntimeError(f"release document lacks a safe-fixture boundary: {relative}")
        documents.append({
            "role": role,
            "path": relative,
            "publicDocumentId": public_id,
            "byteCount": path.stat().st_size,
            "sha256": _sha256(path),
        })

    expected_roles = {"index", "operator", "author", "agent", "schema", "api", "recovery", "contributor"}
    if roles != expected_roles:
        raise RuntimeError(f"documentation roles do not match release contract: {sorted(roles)}")

    cli_expected = set(contract.get("cliCommands", []))
    cli_actual = _top_level_cli_commands()
    missing_commands = sorted(cli_expected - cli_actual)
    if missing_commands:
        raise RuntimeError(f"documented CLI commands are unavailable: {missing_commands}")

    manifest_path = _safe_relative_path("hapa-node.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    interface_expected = set(contract.get("interfaceKeys", []))
    interface_actual = set(manifest.get("interfaces", {}))
    missing_interfaces = sorted(interface_expected - interface_actual)
    if missing_interfaces:
        raise RuntimeError(f"documented interface keys are unavailable: {missing_interfaces}")

    schemas = []
    for relative in contract.get("schemas", []):
        path = _safe_relative_path(relative)
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("type") != "object":
            raise RuntimeError(f"release schema is not an object contract: {relative}")
        schemas.append({"path": relative, "sha256": _sha256(path)})

    allowed_public_ids = {document.document_id for document in PUBLIC_DOCUMENTS}
    missing_public_ids = sorted(public_ids - allowed_public_ids)
    if missing_public_ids:
        raise RuntimeError(f"release guides are absent from public Guide allowlist: {missing_public_ids}")

    truth_labels = contract.get("requiredTruthLabels", [])
    index_text = _safe_relative_path("docs/RELEASE_DOCUMENTATION_INDEX.md").read_text(encoding="utf-8").lower()
    missing_truth_labels = sorted(label for label in truth_labels if label.lower() not in index_text)
    if missing_truth_labels:
        raise RuntimeError(f"release index omits truth labels: {missing_truth_labels}")
    known_gaps = contract.get("knownGaps", [])
    if not isinstance(known_gaps, list) or len(known_gaps) < 3 or any(not str(value).strip() for value in known_gaps):
        raise RuntimeError("release contract must retain at least three explicit known gaps")

    revision, dirty = _source_revision(source_revision)
    live_health = _probe_health(health_url)
    result = {
        "schemaVersion": "hapa.release-surface-verification.v1",
        "cardId": "wis-126-documentation-release",
        "generatedAt": utc_now(),
        "source": {
            "revision": revision,
            "dirty": dirty,
            "contractPath": "docs/release-surface-contract.json",
            "contractSha256": _sha256(CONTRACT_PATH),
            "manifestSha256": _sha256(manifest_path),
        },
        "runtime": {"python": platform.python_version(), "implementation": platform.python_implementation()},
        "documents": documents,
        "cli": {"required": sorted(cli_expected), "matched": True},
        "interfaces": {"required": sorted(interface_expected), "matched": True},
        "schemas": schemas,
        "publicGuide": {"requiredDocumentIds": sorted(public_ids), "allowlistMatched": True},
        "knownGaps": known_gaps,
        "liveHealth": live_health,
        "evidenceClassification": {
            "implemented": True,
            "fixtureVerified": False,
            "liveExecuted": live_health["reportedOk"],
            "proxyReviewed": operational_proxy_reviewed,
            "genuineHumanReviewed": False,
            "qualityMeasured": False,
        },
        "authority": {
            "readOnlySourceVerification": True,
            "databaseMutationPerformed": False,
            "acceptedStateMutationPerformed": False,
            "canonMutationPerformed": False,
            "externalWritebackPerformed": False,
            "documentBodiesIncluded": False,
        },
        "receiptDigest": "",
    }
    result["receiptDigest"] = hashlib.sha256(
        json_dump({key: value for key, value in result.items() if key != "receiptDigest"}).encode("utf-8")
    ).hexdigest()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the current release documentation surface")
    parser.add_argument("--source-revision")
    parser.add_argument("--health-url")
    parser.add_argument("--operational-proxy-reviewed", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    receipt = build_release_receipt(
        source_revision=args.source_revision,
        health_url=args.health_url,
        operational_proxy_reviewed=args.operational_proxy_reviewed,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "documentCount": len(receipt["documents"]),
        "schemaCount": len(receipt["schemas"]),
        "sourceRevision": receipt["source"]["revision"],
        "liveHealthOk": receipt["liveHealth"]["reportedOk"],
        "receiptDigest": receipt["receiptDigest"],
        "output": str(args.output) if args.output else None,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
