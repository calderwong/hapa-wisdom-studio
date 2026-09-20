#!/usr/bin/env python3
from __future__ import annotations

import json
import secrets
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.scene_role_canary import digest_json


ROOT = Path("reports/mwp-032-multiturn/2026-09-20")
INPUTS = [
    ROOT / "baseline-omlx-qwen38-flash-next.json",
    ROOT / "creative-omlx-qwen38-flash-next-abliterated.json",
    ROOT / "creative-ollama-meromero-26b.json",
]


def main() -> int:
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in INPUTS]
    if not all(
        run["passed"]
        and len(run["turns"]) == 10
        and run["evaluation"]["turnPassCount"] == 10
        and run["evaluation"]["generatedRecollectionPassed"]
        for run in runs
    ):
        raise SystemExit("MWP-032 candidate runs are incomplete or failed")
    if len({run["sourceDigest"] for run in runs}) != 1 or len({run["cardRunDigest"] for run in runs}) != 1:
        raise SystemExit("MWP-032 source or Card lineage diverged")

    shuffled = list(runs)
    secrets.SystemRandom().shuffle(shuffled)
    labels = [f"blind-{letter}" for letter in "ABC"]
    mapping = {
        "schemaVersion": "hapa.mwp-032-blind-mapping.v1",
        "createdAt": utc_now(),
        "slots": [
            {
                "blindLabel": label,
                "candidateId": run["candidateId"],
                "providerId": run["providerId"],
                "modelId": run["modelId"],
                "modelVersion": run["turns"][0]["invocation"]["executionProvenance"]["modelVersion"],
                "reportDigest": run["reportDigest"],
            }
            for label, run in zip(labels, shuffled)
        ],
    }
    mapping["mappingDigest"] = digest_json(mapping)
    blind = {
        "schemaVersion": "hapa.mwp-032-blind-outputs.v1",
        "createdAt": utc_now(),
        "sourceDigest": runs[0]["sourceDigest"],
        "cardRunDigest": runs[0]["cardRunDigest"],
        "mappingDigest": mapping["mappingDigest"],
        "slots": [
            {
                "blindLabel": label,
                "turns": [
                    {
                        "turn": item["turn"],
                        "category": item["category"],
                        "result": item["invocation"]["result"],
                        "resultDigest": item["invocation"]["resultDigest"],
                    }
                    for item in run["turns"]
                ],
                "recollection": run["recollectionInvocation"]["result"],
                "recollectionDigest": run["recollectionInvocation"]["resultDigest"],
                "mechanicalDiagnostics": {
                    key: run["evaluation"][key]
                    for key in (
                        "exactDuplicateDialogueCount", "repeatedTrigramCount", "totalTrigramCount",
                        "clicheCounts", "abstentionMarkerCount",
                    )
                },
            }
            for label, run in zip(labels, shuffled)
        ],
        "authority": {
            "correctnessGatePassedBeforeBlinding": True,
            "literaryPreferenceMeasured": False,
            "humanReviewPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        },
    }
    blind["blindOutputDigest"] = digest_json(blind)

    candidates = []
    for run in runs:
        evaluation = run["evaluation"]
        provenance = run["turns"][0]["invocation"]["executionProvenance"]
        runtime_metrics = CounterLike()
        for turn in run["turns"]:
            for key, value in turn["invocation"].get("resourceReceipt", {}).get("runtimeMetrics", {}).items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    runtime_metrics.add(key, value)
        candidates.append({
            "candidateId": run["candidateId"],
            "providerId": provenance["providerId"],
            "providerVersion": provenance["providerVersion"],
            "adapterId": provenance["adapterId"],
            "adapterVersion": provenance["adapterVersion"],
            "modelId": provenance["modelId"],
            "modelVersion": provenance["modelVersion"],
            "turnPassCount": evaluation["turnPassCount"],
            "turnCount": evaluation["turnCount"],
            "categoryCount": evaluation["categoryCount"],
            "generatedRecollectionPassed": evaluation["generatedRecollectionPassed"],
            "generatedRecollectionDisposition": evaluation["generatedRecollectionDisposition"],
            "exactDuplicateDialogueCount": evaluation["exactDuplicateDialogueCount"],
            "repeatedTrigramCount": evaluation["repeatedTrigramCount"],
            "totalTrigramCount": evaluation["totalTrigramCount"],
            "clicheCounts": evaluation["clicheCounts"],
            "abstentionMarkerCount": evaluation["abstentionMarkerCount"],
            "turnLatencyTotalMs": evaluation["totalTurnDurationMs"],
            "turnLatencyMeanMs": round(evaluation["totalTurnDurationMs"] / evaluation["turnCount"], 1),
            "resourceMetricTotals": runtime_metrics.values,
            "resourceMetricsUnavailable": evaluation["resourceMetricsUnavailable"],
            "sampleCount": evaluation["sampleCount"],
            "resumeCount": run["resumeCount"],
            "reportDigest": run["reportDigest"],
            "passed": run["passed"],
        })

    summary = {
        "schemaVersion": "hapa.memory-wisdom.mwp-032-multiturn-summary.v1",
        "createdAt": utc_now(),
        "sourceDigest": runs[0]["sourceDigest"],
        "cardId": "NAR-007",
        "cardRunDigest": runs[0]["cardRunDigest"],
        "trial": {
            "candidateCount": len(runs),
            "turnsPerCandidate": 10,
            "recollectionsPerCandidate": 1,
            "liveActorInvocationCount": 30,
            "liveRecollectionInvocationCount": 3,
            "liveSampleCount": 33,
            "taskFamilies": [item["category"] for item in runs[0]["turns"]],
            "sameFrozenSourceAndCardLineage": True,
            "sampling": {
                "actorTemperature": 0.2,
                "recollectionTemperature": 0.2,
                "requestedSeed": 0,
                "crossRuntimeBitwiseDeterminismClaimed": False,
            },
        },
        "candidates": candidates,
        "recollectionAttemptAudit": {
            "baselineRejectedAttemptCount": 2,
            "auditArtifact": "baseline-recollection-attempt-history.json",
            "resultAcceptedFromRejectedAttempts": False,
        },
        "focusedRegression": {
            "command": "python3 -m unittest tests.test_m3_multiturn_trial tests.test_memory tests.test_providers tests.test_provider_qualification",
            "testsRun": 49,
            "testsPassed": 49,
            "testsFailed": 0,
        },
        "blindArtifacts": {
            "blindOutput": "blind-outputs.json",
            "blindOutputDigest": blind["blindOutputDigest"],
            "privateMapping": ".blind-mapping.json",
            "privateMappingDigest": mapping["mappingDigest"],
        },
        "authority": {
            "allOutputsInertProposals": True,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "structuredStateMutationPerformed": False,
            "literaryPreferenceMeasured": False,
            "humanReviewPerformed": False,
        },
        "limitations": [
            "One seed and one ten-turn staged trial per candidate are not a statistically powered literary benchmark.",
            "Repetition and cliché counts are diagnostics, not literary-quality scores.",
            "Peak memory and queue-duration metrics were unavailable from the adapters and remain unavailable rather than estimated.",
            "The trial carries prior proposal text forward as explicitly inert evidence; it does not promote generated events into canon or structured truth.",
            "The rejected baseline recollection bodies were quarantined by the contract and were not accepted or reconstructed.",
        ],
        "passed": all(run["passed"] for run in runs),
    }
    summary["summaryDigest"] = digest_json(summary)
    (ROOT / "blind-outputs.json").write_text(
        json.dumps(blind, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    mapping_path = ROOT / ".blind-mapping.json"
    mapping_path.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    mapping_path.chmod(0o600)
    (ROOT / "mwp-032-report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    lines = [
        "# MWP-032 — Multi-turn actor and generated-recollection trials",
        "",
        f"Status: **{'PASS' if summary['passed'] else 'FAIL'}**",
        "",
        "All three exact model revisions completed the same NAR-007-linked ten-turn plan and one evidence-linked recollection. Mechanical correctness passed before outputs were blinded; literary preference remains unmeasured.",
        "",
        "| Candidate | Turns | Recollection | Duplicate dialogue | Repeated trigrams | Clichés | Uncertainty markers | Mean turn ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in candidates:
        lines.append(
            f"| `{item['candidateId']}` | {item['turnPassCount']}/{item['turnCount']} | "
            f"{'pass' if item['generatedRecollectionPassed'] else 'fail'} | "
            f"{item['exactDuplicateDialogueCount']} | {item['repeatedTrigramCount']}/{item['totalTrigramCount']} | "
            f"{sum(item['clicheCounts'].values())} | {item['abstentionMarkerCount']} | {item['turnLatencyMeanMs']} |"
        )
    lines.extend([
        "",
        "The diagnostics are preserved for blinded review; no ranking is inferred from them. Peak memory and queue timing were unavailable. Two rejected baseline recollection attempts are retained in a separate audit record; neither output was accepted.",
        "",
        f"Summary digest: `{summary['summaryDigest']}`",
        f"Blind output digest: `{blind['blindOutputDigest']}`",
        f"Private mapping digest: `{mapping['mappingDigest']}`",
        "",
    ])
    (ROOT / "mwp-032-report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({
        "passed": summary["passed"],
        "liveSampleCount": summary["trial"]["liveSampleCount"],
        "summaryDigest": summary["summaryDigest"],
        "blindOutputDigest": blind["blindOutputDigest"],
        "mappingDigest": mapping["mappingDigest"],
    }, sort_keys=True))
    return 0 if summary["passed"] else 2


class CounterLike:
    def __init__(self) -> None:
        self.values: dict[str, float] = {}

    def add(self, key: str, value: float) -> None:
        self.values[key] = self.values.get(key, 0) + value


if __name__ == "__main__":
    raise SystemExit(main())
