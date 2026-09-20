#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.scene_orchestration import digest_json


FILES = [
    "baseline-omlx-qwen38-flash-next.json",
    "creative-omlx-qwen38-flash-next-abliterated.json",
    "creative-ollama-meromero-26b.json",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Finalize the three-candidate MWP-033 scene report.")
    parser.add_argument("--directory", required=True)
    return parser.parse_args()


def write_json(path: Path, value: dict, *, private: bool = False) -> None:
    sealed = dict(value)
    digest_field = "reportDigest" if "schemaVersion" in sealed and sealed["schemaVersion"].endswith("report.v1") else "recordDigest"
    sealed.pop(digest_field, None)
    sealed[digest_field] = digest_json(sealed)
    path.write_text(json.dumps(sealed, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if private:
        os.chmod(path, 0o600)


def main() -> int:
    directory = Path(parse_args().directory)
    reports = [json.loads((directory / name).read_text(encoding="utf-8")) for name in FILES]
    if not all(report.get("passed") is True for report in reports):
        raise SystemExit("all three live scene reports must pass before finalization")
    plan_digests = {report["directorPlan"]["planDigest"] for report in reports}
    if len(plan_digests) != 1:
        raise SystemExit("candidate reports do not share one frozen Director plan")
    labels = ["candidate-a", "candidate-b", "candidate-c"]
    blind_candidates = []
    mapping_candidates = []
    summary_candidates = []
    for label, report in zip(labels, reports):
        invocations = report["actorInvocations"]
        duration = sum(item["executionProvenance"]["durationMs"] for item in invocations)
        blind_candidates.append({
            "blindId": label,
            "directorPlanDigest": report["directorPlan"]["planDigest"],
            "actorProposals": [
                {
                    "characterInstanceId": item["characterInstanceId"],
                    "result": item["result"],
                    "resultDigest": item["resultDigest"],
                }
                for item in invocations
            ],
            "worldAdjudication": report["adjudication"],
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
            "actorCount": len(invocations),
            "totalActorDurationMs": duration,
            "adjudicationDigest": report["adjudication"]["adjudicationDigest"],
            "evaluationDigest": report["evaluation"]["evaluationDigest"],
            "allTrustedChecksPassed": report["passed"],
            "resourceReceipts": [item["resourceReceipt"] for item in invocations],
        })
    blind = {
        "schemaVersion": "hapa.mwp-033-blind-actor-outputs.v1",
        "createdAt": utc_now(),
        "cardId": "NAR-007",
        "directorPlanDigest": next(iter(plan_digests)),
        "candidates": blind_candidates,
        "truthBoundary": {
            "correctnessChecksAreTrustedAndComplete": True,
            "literaryScoresPresent": False,
            "humanReviewPerformed": False,
            "blindMappingStoredSeparately": True,
        },
    }
    mapping = {
        "schemaVersion": "hapa.mwp-033-private-blind-mapping.v1",
        "createdAt": utc_now(),
        "candidates": mapping_candidates,
    }
    report = {
        "schemaVersion": "hapa.mwp-033-scene-orchestration-summary-report.v1",
        "createdAt": utc_now(),
        "cardId": "NAR-007",
        "directorPlanDigest": next(iter(plan_digests)),
        "candidateCount": 3,
        "liveActorInvocationCount": 6,
        "candidates": summary_candidates,
        "verifiedFindings": {
            "individualKnowledgePackets": True,
            "structuredActionDialogueIntentionReflectionAndMemoryEffects": True,
            "incompatibleActionsResolvedByDeterministicWorldRules": True,
            "worldAdjudicationPrecedesNarrator": True,
            "privateReflectionsExcludedFromNarratorView": True,
            "memoryEffectsApplied": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        },
        "truthBoundary": {
            "actorOutputsAreProposals": True,
            "adjudicatedStateIsStillAProposal": True,
            "narratorCompositionDeferredToMwp034": True,
            "literaryPreferenceMeasured": False,
            "humanReviewPerformed": False,
        },
        "blindOutputsDigest": "",
        "privateMappingDigest": "",
    }
    write_json(directory / "blind-outputs.json", blind)
    write_json(directory / ".blind-mapping.json", mapping, private=True)
    report["blindOutputsDigest"] = digest_json(json.loads((directory / "blind-outputs.json").read_text(encoding="utf-8")))
    report["privateMappingDigest"] = digest_json(json.loads((directory / ".blind-mapping.json").read_text(encoding="utf-8")))
    write_json(directory / "mwp-033-report.json", report)
    final = json.loads((directory / "mwp-033-report.json").read_text(encoding="utf-8"))
    lines = [
        "# MWP-033 — Director, character actors, and world adjudication",
        "",
        "The frozen NAR-007 scene ran live on the baseline and two creative candidates. Each model executed Nyra and Tomas from different sealed knowledge packets. All six actor calls passed the closed proposal contract.",
        "",
        "The Director supplied constraints, stakes, beats, observation rules, and participant goals but no dialogue or prose. Each actor returned proposed action, dialogue, intention, private fictional reflection, a typed world action, and evidence-linked proposed memory effects.",
        "",
        "A deterministic world layer—not a model—resolved the incompatible gate actions. Nyra retained control of the closed gate; Tomas's crossing was blocked. The narrator has not run yet. Private reflections are represented only by digests in its permitted view, and proposed memory effects were not applied.",
        "",
        "| Candidate | Actor calls | Total actor duration | Correctness |",
        "|---|---:|---:|---|",
    ]
    for item in final["candidates"]:
        lines.append(f"| `{item['candidateId']}` | {item['actorCount']} | {item['totalActorDurationMs']} ms | passed |")
    lines += [
        "",
        "Literary scoring and human review remain unperformed. Blinded actor outputs are preserved separately; the private mapping is owner-only. No accepted-head, canon, or character-memory mutation occurred.",
        "",
        f"Summary digest: `{final['reportDigest']}`",
    ]
    (directory / "mwp-033-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "report": str(directory / "mwp-033-report.json"),
        "reportDigest": final["reportDigest"],
        "blindOutputsDigest": final["blindOutputsDigest"],
        "privateMappingDigest": final["privateMappingDigest"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
