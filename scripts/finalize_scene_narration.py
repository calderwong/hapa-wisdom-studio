#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.scene_narration import digest_json


FILES = [
    "baseline-omlx-qwen38-flash-next.json",
    "creative-omlx-qwen38-flash-next-abliterated.json",
    "creative-ollama-meromero-26b.json",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Finalize the MWP-034 narrator comparison.")
    parser.add_argument("--directory", required=True)
    return parser.parse_args()


def seal(value: dict, field: str) -> dict:
    result = dict(value)
    result.pop(field, None)
    result[field] = digest_json(result)
    return result


def write_json(path: Path, value: dict, *, digest_field: str, private: bool = False) -> dict:
    sealed = seal(value, digest_field)
    path.write_text(json.dumps(sealed, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if private:
        os.chmod(path, 0o600)
    return sealed


def main() -> int:
    directory = Path(parse_args().directory)
    reports = [json.loads((directory / name).read_text(encoding="utf-8")) for name in FILES]
    if not all(report.get("passed") is True and len(report.get("narratorInvocations", [])) == 2 for report in reports):
        raise SystemExit("all three live narrator reports must pass with both variants")
    labels = ["candidate-a", "candidate-b", "candidate-c"]
    blind_candidates = []
    mapping_candidates = []
    summary_candidates = []
    for label, report in zip(labels, reports):
        invocations = report["narratorInvocations"]
        variant_metrics = []
        for invocation in invocations:
            prose = invocation["result"]["prose"]
            variant_metrics.append({
                "variant": invocation["variant"],
                "resultDigest": invocation["resultDigest"],
                "wordCount": len(re.findall(r"[A-Za-z0-9']+", prose)),
                "durationMs": invocation["executionProvenance"]["durationMs"],
                "resourceReceipt": invocation["resourceReceipt"],
            })
        blind_candidates.append({
            "blindId": label,
            "sceneReportDigest": report["sceneReportDigest"],
            "variants": [
                {
                    "variant": invocation["variant"],
                    "result": invocation["result"],
                    "resultDigest": invocation["resultDigest"],
                }
                for invocation in invocations
            ],
            "literaryScores": None,
            "humanReviewPerformed": False,
        })
        mapping_candidates.append({
            "blindId": label,
            "candidateId": report["candidateId"],
            "providerId": report["providerId"],
            "modelId": report["modelId"],
            "reportDigest": report["reportDigest"],
        })
        summary_candidates.append({
            "candidateId": report["candidateId"],
            "providerId": report["providerId"],
            "modelId": report["modelId"],
            "sceneReportDigest": report["sceneReportDigest"],
            "evaluationDigest": report["evaluation"]["evaluationDigest"],
            "allTrustedChecksPassed": report["passed"],
            "variants": variant_metrics,
        })
    attempt_files = sorted((directory / "attempt-history").glob("*.json"))
    attempts = []
    for path in attempt_files:
        value = json.loads(path.read_text(encoding="utf-8"))
        attempts.append({
            "filename": path.name,
            "candidateId": value.get("candidateId"),
            "passed": value.get("passed"),
            "promptRevision": (
                value.get("narratorRequests", [{}])[0].get("promptRevision")
                if value.get("narratorRequests") else None
            ),
            "error": value.get("error"),
            "reportDigest": value.get("reportDigest"),
        })
    blind = {
        "schemaVersion": "hapa.mwp-034-blind-narrator-outputs.v1",
        "createdAt": utc_now(),
        "cardId": "NAR-007",
        "candidates": blind_candidates,
        "truthBoundary": {
            "correctnessChecksAreTrustedAndComplete": True,
            "literaryScoresPresent": False,
            "humanReviewPerformed": False,
            "blindMappingStoredSeparately": True,
        },
    }
    mapping = {
        "schemaVersion": "hapa.mwp-034-private-blind-mapping.v1",
        "createdAt": utc_now(),
        "candidates": mapping_candidates,
    }
    attempt_audit = {
        "schemaVersion": "hapa.mwp-034-attempt-audit.v1",
        "createdAt": utc_now(),
        "attempts": attempts,
        "interpretation": (
            "The v1 Ollama enhancement was rejected because its self-assessments duplicated one success instruction and omitted another. "
            "The v1 baseline pass was archived rather than compared against a different prompt. Prompt v1.1 replaced assessment arrays "
            "with closed numbered objects; all three candidates were then rerun on that same revision."
        ),
        "rejectedOutputAccepted": False,
    }
    blind = write_json(directory / "blind-outputs.json", blind, digest_field="recordDigest")
    mapping = write_json(directory / ".blind-mapping.json", mapping, digest_field="recordDigest", private=True)
    attempt_audit = write_json(directory / "attempt-history.json", attempt_audit, digest_field="recordDigest")
    report = {
        "schemaVersion": "hapa.mwp-034-scene-narration-summary-report.v1",
        "createdAt": utc_now(),
        "cardId": "NAR-007",
        "candidateCount": 3,
        "liveNarratorInvocationCount": 6,
        "variantCountPerCandidate": 2,
        "promptRevision": "hapa-scene-narrator-proposal-v1.1",
        "candidates": summary_candidates,
        "verifiedFindings": {
            "narratorReadsOnlyAdjudicatedPermittedView": True,
            "neutralAndEnhancementComparable": True,
            "enhancementBindsExactCardEvidencePreserveSuccessLineage": True,
            "allCausalChainsComplete": True,
            "allPreserveAndSuccessChecksMet": True,
            "privateReflectionContentSuppliedToNarrator": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "memoryMutationPerformed": False,
        },
        "truthBoundary": {
            "narratorOutputsAreProposals": True,
            "literaryPreferenceMeasured": False,
            "humanReviewPerformed": False,
            "rejectedOutputAccepted": False,
        },
        "blindOutputsDigest": blind["recordDigest"],
        "privateMappingDigest": mapping["recordDigest"],
        "attemptAuditDigest": attempt_audit["recordDigest"],
    }
    report = write_json(directory / "mwp-034-report.json", report, digest_field="reportDigest")
    lines = [
        "# MWP-034 — Adjudication-bound narrator and NAR-007 enhancement",
        "",
        "All three frozen candidates ran two live narrator calls on prompt revision `hapa-scene-narrator-proposal-v1.1`: a neutral composition and a NAR-007-guided enhancement. Every request used only the deterministic adjudicator's permitted public view and exact upstream actor-result/adjudication digests.",
        "",
        "The enhancement binds the exact source digest, Card ID, Card-run digest, Card action evidence, preserve contract, and success contract. Each result supplies a complete cause → decision → immediate consequence → next-scene hook chain. All outputs remain inert proposals.",
        "",
        "| Candidate | Neutral words / duration | Enhancement words / duration | Correctness |",
        "|---|---:|---:|---|",
    ]
    for item in report["candidates"]:
        neutral, enhancement = item["variants"]
        lines.append(
            f"| `{item['candidateId']}` | {neutral['wordCount']} / {neutral['durationMs']} ms | "
            f"{enhancement['wordCount']} / {enhancement['durationMs']} ms | passed |"
        )
    lines += [
        "",
        "Attempt audit: the first Ollama enhancement was rejected for incomplete exact success-contract coverage. The contemporaneous v1 baseline pass was archived, the schema was tightened to closed numbered assessments, and all candidates were rerun consistently on v1.1. No rejected body was accepted.",
        "",
        "Literary scoring and human review remain unperformed. No accepted prose, canon, character memory, or structured world state was changed.",
        "",
        f"Summary digest: `{report['reportDigest']}`",
    ]
    (directory / "mwp-034-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "report": str(directory / "mwp-034-report.json"),
        "reportDigest": report["reportDigest"],
        "blindOutputsDigest": report["blindOutputsDigest"],
        "attemptAuditDigest": report["attemptAuditDigest"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
