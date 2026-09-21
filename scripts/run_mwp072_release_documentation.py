from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.memory_operations import MemoryOperations


DEFAULT_DB = ROOT / "reports" / "memory-wisdom" / "2026-09-19T181302-0700" / "memory-97-message-recollection-v9.sqlite3"
DEFAULT_OUTPUT = ROOT / "reports" / "mwp-072-release-documentation" / "2026-09-20" / "release-documentation.json"
REQUIRED_DOCUMENTS = (
    "AUDIT.md",
    "OWNERSHIP_AND_INTEGRATION.md",
    "PROTOCOL_EXTENSIONS.md",
    "MEMORY_COMPACTION_AND_CONTEXT.md",
    "WISDOM_INTEGRATION.md",
    "IDENTITY_AND_KNOWLEDGE.md",
    "MODEL_ROLE_QUALIFICATION.md",
    "BENCHMARK_RESULTS.md",
    "IMPORT_COVERAGE.md",
    "SECURITY_AND_AUTHORITY_TESTS.md",
    "RUNBOOK.md",
    "ROLLBACK.md",
    "IMPLEMENTATION_STATUS.md",
    "docs/RELEASE_DOCUMENTATION_INDEX.md",
    "docs/AUTHOR_GUIDE.md",
    "docs/AGENT_INTEGRATION_GUIDE.md",
    "docs/SCHEMA_CATALOG.md",
    "docs/API_CLI_UI.md",
    "docs/RECOVERY_GUIDE.md",
    "CONTRIBUTING.md",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _portable_strings(value: Any) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            strings.extend(_portable_strings(key))
            strings.extend(_portable_strings(item))
    elif isinstance(value, list):
        for item in value:
            strings.extend(_portable_strings(item))
    return strings


def _live_health(url: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            value = json.loads(response.read())
        return {
            "status": "live-executed",
            "httpStatus": response.status,
            "reportedOk": bool(value.get("ok")),
        }
    except (OSError, ValueError, urllib.error.URLError) as error:
        return {
            "status": "not-live-at-publication",
            "httpStatus": None,
            "reportedOk": False,
            "reason": type(error).__name__,
        }


def build_release_receipt(db_path: Path, health_url: str) -> dict[str, Any]:
    documents = []
    for relative in REQUIRED_DOCUMENTS:
        path = ROOT / relative
        if not path.is_file():
            raise RuntimeError(f"required release document is missing: {relative}")
        documents.append({"path": relative, "sha256": _sha256(path), "byteCount": path.stat().st_size})

    manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
    declared = manifest.get("releaseDocumentation", {}).get("requiredDocuments", [])
    if declared != list(REQUIRED_DOCUMENTS):
        raise RuntimeError("hapa-node.json does not declare the exact required release-document set")

    with Database(db_path) as db:
        before = db.connection.total_changes
        operations = MemoryOperations(db)
        doctor = operations.doctor()
        audit = operations.audit()
        portable = operations.export_manifest()
        portable_verification = operations.verify_export(portable)
        rebuild = operations.rebuild_verification()
        rollback = operations.rollback_verification()
        rows_changed = db.connection.total_changes - before

    unsafe_values = sorted({
        value for value in _portable_strings(portable)
        if value.startswith("/") or "/Users/" in value or value.startswith("file://")
    })
    custody = portable["custody"]
    portable_safe = (
        not unsafe_values
        and custody == {
            "rawBodiesIncluded": False,
            "normalizedBodiesIncluded": False,
            "absolutePathsIncluded": False,
            "credentialsIncluded": False,
            "opaqueOriginReferencesPreserved": True,
        }
        and portable_verification["valid"]
    )
    if rows_changed != 0 or not portable_safe:
        raise RuntimeError("release verification changed data or violated portable-export custody")

    result = {
        "schemaVersion": "hapa.release-documentation.v1",
        "owner": "hapa-wisdom-studio",
        "cardId": "MWP-072",
        "publishedAt": utc_now(),
        "documents": documents,
        "manifest": {
            "path": "hapa-node.json",
            "sha256": _sha256(ROOT / "hapa-node.json"),
            "requiredDocumentsDeclared": True,
        },
        "memoryVerification": {
            "doctorOk": doctor["sqliteIntegrity"] == "ok" and doctor["memoryReplayOk"] and doctor["appendOnlyTriggersOk"],
            "doctorDigest": doctor["doctorDigest"],
            "recordCounts": doctor["recordCounts"],
            "auditReplayOk": audit["replay"]["ok"],
            "auditDigest": audit["auditDigest"],
            "portableManifestDigest": portable["manifestDigest"],
            "portableManifestValid": portable_verification["valid"],
            "portableCustody": custody,
            "unsafePortableValues": unsafe_values,
            "rebuildInputsAvailable": rebuild["rebuildInputsAvailable"],
            "rebuildVerificationDigest": rebuild["verificationDigest"],
            "rollbackMechanism": rollback["rollbackMechanism"],
            "rollbackInvalidationCount": rollback["invalidationCount"],
            "rollbackReplacementCount": rollback["replacementCount"],
            "rollbackVerificationDigest": rollback["verificationDigest"],
            "databaseRowsChanged": rows_changed,
        },
        "liveEvaluation": {
            "url": health_url,
            **_live_health(health_url),
            "providerReadinessBoundary": "A saved provider configuration is not live readiness; re-probe and reverify after every server start.",
        },
        "operatorProcedures": {
            "launchDoctorResumeCancelAuditExportRestoreCleanup": "RUNBOOK.md",
            "codeDatabaseMemoryWorkflowRollback": "ROLLBACK.md",
        },
        "review": {
            "operationalProxyAuthorized": True,
            "reviewedBy": "codex:operational-review-proxy",
            "genuineHumanLiteraryAcceptanceClaimed": False,
            "humanCanonJudgmentClaimed": False,
            "creativeBenefitClaimed": False,
        },
        "authority": {
            "readOnlyVerification": True,
            "sourceMutationPerformed": False,
            "acceptedStateMutationPerformed": False,
            "canonMutationPerformed": False,
            "externalWritebackPerformed": False,
        },
        "receiptDigest": "",
    }
    result["receiptDigest"] = hashlib.sha256(
        json_dump({key: value for key, value in result.items() if key != "receiptDigest"}).encode("utf-8")
    ).hexdigest()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish the MWP-072 release-documentation receipt")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--health-url", default="http://127.0.0.1:8812/health")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    value = build_release_receipt(args.db, args.health_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    output = args.output.relative_to(ROOT).as_posix() if args.output.is_relative_to(ROOT) else str(args.output)
    print(json.dumps({
        "ok": value["memoryVerification"]["doctorOk"] and value["memoryVerification"]["portableManifestValid"],
        "output": output,
        "documentCount": len(value["documents"]),
        "databaseRowsChanged": value["memoryVerification"]["databaseRowsChanged"],
        "liveEvaluationStatus": value["liveEvaluation"]["status"],
        "receiptDigest": value["receiptDigest"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
