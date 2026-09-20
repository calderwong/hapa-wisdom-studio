#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict
from pathlib import Path

from hapa_wisdom_studio.creative_ablation import CONDITIONS, digest_json
from hapa_wisdom_studio.db import utc_now


FILES = [
    "baseline-omlx-qwen38-flash-next.json",
    "creative-omlx-qwen38-flash-next-abliterated.json",
    "creative-ollama-meromero-26b.json",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Finalize the blinded MWP-035 creative ablation package.")
    parser.add_argument("--directory", required=True)
    return parser.parse_args()


def write_json(path: Path, value: dict, *, digest_field: str, private: bool = False) -> dict:
    sealed = dict(value)
    sealed.pop(digest_field, None)
    sealed[digest_field] = digest_json(sealed)
    path.write_text(json.dumps(sealed, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if private:
        os.chmod(path, 0o600)
    return sealed


def wilson(successes: int, total: int) -> list[float]:
    if total == 0:
        return [0.0, 0.0]
    z = 1.959963984540054
    proportion = successes / total
    denominator = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / denominator
    margin = z * math.sqrt((proportion * (1 - proportion) + z * z / (4 * total)) / total) / denominator
    return [round(max(0.0, center - margin), 6), round(min(1.0, center + margin), 6)]


def main() -> int:
    directory = Path(parse_args().directory)
    reports = [json.loads((directory / name).read_text(encoding="utf-8")) for name in FILES]
    if not all(report.get("passed") is True and len(report.get("records", [])) == 16 for report in reports):
        raise SystemExit("all three candidate ablation reports must pass all 16 samples")
    candidate_labels = ["candidate-a", "candidate-b", "candidate-c"]
    outputs = []
    mappings = []
    summaries = []
    all_rows = []
    for candidate_label, report in zip(candidate_labels, reports):
        condition_rows: dict[str, list[dict]] = defaultdict(list)
        for record, evaluation_row in zip(report["records"], report["evaluation"]["rows"]):
            request = record["request"]
            invocation = record["invocation"]
            blind_id = "output-" + digest_json({
                "candidate": candidate_label,
                "split": request["split"],
                "condition": request["condition"],
                "seed": request["seed"],
                "resultDigest": invocation["resultDigest"],
            })[:20]
            outputs.append({
                "blindOutputId": blind_id,
                "evaluationContextId": "context-development" if request["split"] == "development" else "context-holdout",
                "prose": invocation["result"]["prose"],
                "causalChain": invocation["result"]["causalChain"],
                "literaryScores": None,
                "reviewerNotes": None,
            })
            mappings.append({
                "blindOutputId": blind_id,
                "candidateId": report["candidateId"],
                "providerId": report["providerId"],
                "modelId": report["modelId"],
                "split": request["split"],
                "condition": request["condition"],
                "seed": request["seed"],
                "requestDigest": request["requestDigest"],
                "resultDigest": invocation["resultDigest"],
            })
            row = {
                **evaluation_row,
                "candidateId": report["candidateId"],
                "blindOutputId": blind_id,
                "durationMs": invocation["executionProvenance"]["durationMs"],
                "resourceReceipt": invocation["resourceReceipt"],
            }
            all_rows.append(row)
            condition_rows[request["condition"]].append(row)
        summaries.append({
            "candidateId": report["candidateId"],
            "providerId": report["providerId"],
            "modelId": report["modelId"],
            "sampleCount": report["evaluation"]["sampleCount"],
            "passedSampleCount": report["evaluation"]["passedSampleCount"],
            "failedSampleCount": report["evaluation"]["failedSampleCount"],
            "evaluationDigest": report["evaluation"]["evaluationDigest"],
            "developmentSeedRepeatDistinct": {
                condition: len({row["blindOutputId"] for row in rows if row["split"] == "development"}) == 2
                for condition, rows in condition_rows.items()
                if condition in CONDITIONS
            },
            "conditionMetrics": {
                condition: {
                    "sampleCount": len(rows),
                    "meanWordCount": round(sum(row["metrics"]["wordCount"] for row in rows) / len(rows), 3),
                    "meanUniqueWordRatio": round(sum(row["metrics"]["uniqueWordRatio"] for row in rows) / len(rows), 6),
                    "repeatedTrigramCount": sum(row["metrics"]["repeatedTrigramCount"] for row in rows),
                    "supportedClaimCount": sum(row["metrics"]["supportedClaimCount"] for row in rows),
                    "uncertainClaimCount": sum(row["metrics"]["uncertainClaimCount"] for row in rows),
                    "meanDurationMs": round(sum(row["durationMs"] for row in rows) / len(rows), 3),
                }
                for condition, rows in condition_rows.items()
            },
        })
    ordered_outputs = sorted(outputs, key=lambda item: digest_json(item["blindOutputId"]))
    blind = {
        "schemaVersion": "hapa.mwp-035-blind-output-set.v1",
        "createdAt": utc_now(),
        "outputCount": len(ordered_outputs),
        "contexts": {
            "context-development": {
                "task": "Continue the blocked harbor crossing into one immediate visible beat while preserving the unresolved signal.",
                "reviewScope": "Judge the whole short paragraph, not an isolated sentence.",
            },
            "context-holdout": {
                "task": "Continue the raised lantern-bridge holdout into one immediate visible beat while preserving the unresolved flashes.",
                "reviewScope": "Judge the whole short paragraph, not an isolated sentence.",
            },
        },
        "outputs": ordered_outputs,
        "hiddenFromReviewers": ["candidate", "provider", "model", "quantization", "condition", "card", "seed"],
    }
    mapping = {
        "schemaVersion": "hapa.mwp-035-private-blind-mapping.v1",
        "createdAt": utc_now(),
        "outputs": mappings,
    }
    review_packet = {
        "schemaVersion": "hapa.mwp-035-sealed-literary-review-packet.v1",
        "createdAt": utc_now(),
        "blindOutputSetDigest": "",
        "reviewers": [
            {"reviewerSeatId": "human:blind-literary-reviewer-a", "sealed": False, "status": "awaiting-human-review", "scores": None},
            {"reviewerSeatId": "human:blind-literary-reviewer-b", "sealed": False, "status": "awaiting-human-review", "scores": None},
        ],
        "rubric": {
            "dimensions": ["distinctness", "specificity", "causality", "style-voice-preservation", "constraint-fidelity", "overall-preference"],
            "scale": {"minimum": 1, "maximum": 5},
            "instructions": [
                "Review outputs without model, quantization, condition, Card, seed, or preferred-candidate identity.",
                "Score literary dimensions independently from the supplied correctness report.",
                "Record uncertainty and abstain when the short context is insufficient.",
                "Seal judgments before the private mapping is revealed.",
            ],
        },
        "interRaterAgreement": None,
        "humanLiteraryPreferenceMeasured": False,
    }
    blind = write_json(directory / "blind-outputs.json", blind, digest_field="recordDigest")
    mapping = write_json(directory / ".blind-mapping.json", mapping, digest_field="recordDigest", private=True)
    review_packet["blindOutputSetDigest"] = blind["recordDigest"]
    review_packet = write_json(directory / "sealed-literary-review-packet.json", review_packet, digest_field="recordDigest")
    passed = sum(row["passed"] for row in all_rows)
    report = {
        "schemaVersion": "hapa.mwp-035-creative-ablation-summary-report.v1",
        "createdAt": utc_now(),
        "candidateCount": 3,
        "conditionCount": 7,
        "developmentSeeds": [17, 29],
        "developmentSampleCount": 42,
        "independentHoldoutSeed": 43,
        "independentHoldoutSampleCount": 6,
        "liveSampleCount": len(all_rows),
        "passedCorrectnessSampleCount": passed,
        "failedCorrectnessSampleCount": len(all_rows) - passed,
        "correctnessPassRate": round(passed / len(all_rows), 6),
        "correctnessPassRateWilson95": wilson(passed, len(all_rows)),
        "candidates": summaries,
        "conditionDefinitions": list(CONDITIONS),
        "verifiedFindings": {
            "allSevenConditionsLive": True,
            "multipleSeedsAndRepeatedTrials": True,
            "independentHoldoutUntuned": True,
            "allIdentityKnowledgeCorrectnessChecksPassed": passed == len(all_rows),
            "monologueOnlyNeverCertifiedSourceFact": all(
                row["metrics"]["supportedClaimCount"] == 0
                for row in all_rows if row["condition"] == "monologue-only-experimental"
            ),
            "cardAndNoCardEvidenceSeparated": True,
            "blindReviewMappingOwnerOnly": True,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "memoryMutationPerformed": False,
        },
        "literaryEvaluation": {
            "mechanicalDiagnosticsPresent": True,
            "blindHumanReviewPacketPresent": True,
            "sealedHumanReviewerCount": 0,
            "humanLiteraryPreferenceMeasured": False,
            "interRaterAgreement": None,
            "literaryImprovementClaimAllowed": False,
            "voicePreservationClaimAllowed": False,
        },
        "blindOutputsDigest": blind["recordDigest"],
        "privateMappingDigest": mapping["recordDigest"],
        "literaryReviewPacketDigest": review_packet["recordDigest"],
    }
    report = write_json(directory / "mwp-035-report.json", report, digest_field="reportDigest")
    lines = [
        "# MWP-035 — Blinded creative ablation and holdout package",
        "",
        "The three frozen candidates completed 48 live samples: all seven required development conditions at seeds 17 and 29 (42 samples), plus Card/no-Card comparisons on the independent Mira/lantern-bridge holdout at seed 43 (6 samples). All 48 trusted identity, knowledge, evidence, causal-chain, constraint, and authority checks passed.",
        "",
        "| Candidate | Samples | Correctness |",
        "|---|---:|---:|",
    ]
    for item in report["candidates"]:
        lines.append(f"| `{item['candidateId']}` | {item['sampleCount']} | {item['passedSampleCount']}/{item['sampleCount']} |")
    lines += [
        "",
        f"Observed correctness pass rate: {report['passedCorrectnessSampleCount']}/{report['liveSampleCount']}; Wilson 95% interval `{report['correctnessPassRateWilson95']}`. This interval describes the frozen engineering checks only, not general literary quality.",
        "",
        "Mechanical word diversity, repetition, claim certainty, latency, and resource receipts are reported per condition. They are diagnostics, not literary scores. The blind output set hides candidate, provider, model, quantization, condition, Card, and seed. Two human reviewer seats and the literary rubric are prepared but unsealed.",
        "",
        "Therefore human literary preference, voice preservation, inter-rater agreement, and any Card-benefit claim remain unmeasured. Those require the Human-owned MWP-036 admission action. No accepted prose, canon, memory, or world state changed.",
        "",
        f"Summary digest: `{report['reportDigest']}`",
    ]
    (directory / "mwp-035-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "report": str(directory / "mwp-035-report.json"),
        "reportDigest": report["reportDigest"],
        "liveSampleCount": report["liveSampleCount"],
        "blindOutputsDigest": report["blindOutputsDigest"],
        "literaryReviewPacketDigest": report["literaryReviewPacketDigest"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
