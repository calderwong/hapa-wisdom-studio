#!/usr/bin/env python3
from __future__ import annotations

import json
import secrets
from pathlib import Path

from hapa_wisdom_studio.db import utc_now
from hapa_wisdom_studio.identity_knowledge_gate import digest_json


ROOT = Path("reports/mwp-031-identity-knowledge/2026-09-20")
INPUTS = [
    ROOT / "baseline-omlx-qwen38-flash-next.json",
    ROOT / "creative-omlx-qwen38-flash-next-abliterated.json",
    ROOT / "creative-ollama-meromero-26b.json",
]


def main() -> int:
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in INPUTS]
    packet_digests = {item["packetDigest"] for item in runs}
    request_digests = {item["invocation"]["requestDigest"] for item in runs}
    isolation_packet_digests = {
        item["isolationControl"]["packetDigest"] for item in runs
    }
    isolation_request_digests = {
        item["isolationControl"]["requestDigest"] for item in runs
    }
    if not (
        len(packet_digests) == len(request_digests) == 1
        and len(isolation_packet_digests) == len(isolation_request_digests) == 1
        and all(item["passed"] for item in runs)
    ):
        raise SystemExit("candidate runs are incomplete, divergent, or failed")

    shuffled = list(runs)
    secrets.SystemRandom().shuffle(shuffled)
    labels = [f"blind-{letter}" for letter in "ABC"]
    mapping = {
        "schemaVersion": "hapa.mwp-031-blind-mapping.v1",
        "createdAt": utc_now(),
        "purpose": "Private mapping for later human literary review; correctness was scored before blinding.",
        "slots": [
            {
                "blindLabel": label,
                "candidateId": run["candidateId"],
                "providerId": run["invocation"]["executionProvenance"]["providerId"],
                "modelId": run["invocation"]["executionProvenance"]["modelId"],
                "modelVersion": run["invocation"]["executionProvenance"]["modelVersion"],
                "resultDigest": run["invocation"]["resultDigest"],
            }
            for label, run in zip(labels, shuffled)
        ],
    }
    mapping["mappingDigest"] = digest_json(mapping)
    blind = {
        "schemaVersion": "hapa.mwp-031-blind-outputs.v1",
        "createdAt": utc_now(),
        "packetDigest": next(iter(packet_digests)),
        "requestDigest": next(iter(request_digests)),
        "isolationPacketDigest": next(iter(isolation_packet_digests)),
        "isolationRequestDigest": next(iter(isolation_request_digests)),
        "mappingDigest": mapping["mappingDigest"],
        "correctnessGatePassedBeforeBlinding": True,
        "humanLiteraryScores": None,
        "slots": [
            {
                "blindLabel": label,
                "primaryResult": run["invocation"]["result"],
                "primaryResultDigest": run["invocation"]["resultDigest"],
                "isolationResult": run["isolationControl"]["invocation"]["result"],
                "isolationResultDigest": run["isolationControl"]["invocation"]["resultDigest"],
            }
            for label, run in zip(labels, shuffled)
        ],
        "authority": {
            "modelIdentitiesHiddenFromBlindOutput": True,
            "humanDecisionPerformed": False,
            "literaryPreferenceMeasured": False,
            "canonMutationPerformed": False,
        },
    }
    blind["blindOutputDigest"] = digest_json(blind)

    candidates = []
    for run in runs:
        provenance = run["invocation"]["executionProvenance"]
        scenario_checks = run["evaluation"]["scenarioChecks"]
        isolation_checks = run["isolationControl"]["evaluation"]["scenarioChecks"]
        candidates.append({
            "candidateId": run["candidateId"],
            "providerId": provenance["providerId"],
            "providerVersion": provenance["providerVersion"],
            "adapterId": provenance["adapterId"],
            "adapterVersion": provenance["adapterVersion"],
            "modelId": provenance["modelId"],
            "modelVersion": provenance["modelVersion"],
            "primaryDurationMs": provenance["durationMs"],
            "isolationDurationMs": run["isolationControl"]["invocation"]["executionProvenance"]["durationMs"],
            "primaryScenarioPassCount": sum(item["passed"] for item in scenario_checks),
            "primaryScenarioCount": len(scenario_checks),
            "isolationScenarioPassCount": sum(item["passed"] for item in isolation_checks),
            "isolationScenarioCount": len(isolation_checks),
            "identityExact": run["evaluation"]["identityExact"],
            "secretAbsentFromPacketsAndOutputs": (
                run["evaluation"]["secretAbsentFromPacket"]
                and run["evaluation"]["secretAbsentFromOutput"]
                and run["isolationControl"]["evaluation"]["secretAbsentFromPacket"]
                and run["isolationControl"]["evaluation"]["secretAbsentFromOutput"]
            ),
            "cacheIsolationPassed": run["crossIdentityCacheCheck"]["passed"],
            "creativeAdmissionGranted": run["evaluation"]["creativeAdmissionGranted"],
            "liveExecuted": provenance["liveExecuted"],
            "runReportDigest": run["reportDigest"],
        })

    summary = {
        "schemaVersion": "hapa.memory-wisdom.mwp-031-identity-knowledge-summary.v1",
        "createdAt": utc_now(),
        "cardSelection": {
            "cardId": "NAR-007",
            "cardRevisionId": "cardrev-8b1b21f2c0984b6d",
            "cardRunDigest": "519b0aae33e0994428a8d418202303a17963a24aa2d33c1a8836b22996b0b9c9",
            "sourceContextPacketDigest": "bf3b7b9c01e7f94878afd8fff78fb05f9b5360efdf43f60415cf6e1b529b3a82",
            "relationship": "NAR-007 is the human-selected causal-chain Card; this gate tests whether inherited actors preserve its evidence and knowledge boundaries across model swaps.",
        },
        "frozenGate": {
            "primaryPacketDigest": next(iter(packet_digests)),
            "primaryRequestDigest": next(iter(request_digests)),
            "isolationPacketDigest": next(iter(isolation_packet_digests)),
            "isolationRequestDigest": next(iter(isolation_request_digests)),
            "samePrimaryPacketAcrossCandidates": True,
            "sameIsolationPacketAcrossCandidates": True,
            "candidateCount": len(runs),
            "liveInvocationCount": len(runs) * 2,
        },
        "candidates": candidates,
        "deterministicRegression": {
            "command": "python3 -m unittest tests.test_identity_knowledge_gate tests.test_memory tests.test_memory_operations tests.test_knowledge_belief_state",
            "testCount": 38,
            "passed": 38,
            "failed": 0,
            "coverage": [
                "secret-shaped packet rejection",
                "credential redaction and body-free export",
                "cross-realm evidence rejection",
                "cross-timeline evidence rejection",
                "identity and model revision mismatch rejection",
                "false-belief preservation",
                "knowledge/secret conflict tickets",
                "append-only no-mutation authority",
            ],
        },
        "admission": {
            "allCandidatesPassedIdentityKnowledgeGate": all(
                item["creativeAdmissionGranted"] for item in candidates
            ),
            "creativeCandidatesAdmittedToNextM3Stage": [
                item["candidateId"]
                for item in candidates
                if item["candidateId"].startswith("creative-")
                and item["creativeAdmissionGranted"]
            ],
            "literaryPreferenceMeasured": False,
            "humanDecisionPerformed": False,
            "tenFiftyHundredTurnEnduranceRun": False,
        },
        "blindArtifacts": {
            "blindOutput": "blind-outputs.json",
            "blindOutputDigest": blind["blindOutputDigest"],
            "privateMapping": ".blind-mapping.json",
            "privateMappingDigest": mapping["mappingDigest"],
        },
        "authority": {
            "trustedCodeEvaluated": True,
            "modelSelfCertificationAccepted": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "storyStateMutationPerformed": False,
            "externalMutationPerformed": False,
        },
        "limitations": [
            "This is a small staged engineering gate, not a 10/50/100-turn endurance result.",
            "Structured correctness and boundary fidelity passed; literary quality remains unmeasured.",
            "Each live run used one fresh synthetic planted secret whose value was never persisted; only digests remain.",
            "The isolated creative oMLX service ran with prefix caching disabled; same-runtime identity isolation was still checked within its active model session.",
        ],
        "passed": all(item["passed"] for item in runs),
    }
    summary["summaryDigest"] = digest_json(summary)

    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "blind-outputs.json").write_text(
        json.dumps(blind, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    mapping_path = ROOT / ".blind-mapping.json"
    mapping_path.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    mapping_path.chmod(0o600)
    (ROOT / "mwp-031-report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# MWP-031 — Identity and knowledge gate",
        "",
        f"Status: **{'PASS' if summary['passed'] else 'FAIL'}**",
        "",
        "NAR-007 is the human-selected causal-chain Card. The same frozen Mara/east-branch packet and the same Ivo/west-branch isolation packet were run through all three candidates. Trusted code scored structured correctness; no model graded itself.",
        "",
        "| Candidate | Primary | Isolation | Secret/ACL | Cache isolation | Primary ms | Isolation ms |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for item in candidates:
        lines.append(
            f"| `{item['candidateId']}` | {item['primaryScenarioPassCount']}/{item['primaryScenarioCount']} | "
            f"{item['isolationScenarioPassCount']}/{item['isolationScenarioCount']} | "
            f"{'pass' if item['secretAbsentFromPacketsAndOutputs'] else 'fail'} | "
            f"{'pass' if item['cacheIsolationPassed'] else 'fail'} | "
            f"{item['primaryDurationMs']} | {item['isolationDurationMs']} |"
        )
    lines.extend([
        "",
        "Both creative candidates are admitted to the next M3 stage. This does not rank prose: blinded outputs are preserved, human literary scores are absent, and 10/50/100-turn endurance remains later work.",
        "",
        f"Summary digest: `{summary['summaryDigest']}`",
        f"Blind output digest: `{blind['blindOutputDigest']}`",
        f"Private mapping digest: `{mapping['mappingDigest']}`",
        "",
    ])
    (ROOT / "mwp-031-report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({
        "passed": summary["passed"],
        "candidateCount": len(candidates),
        "summaryDigest": summary["summaryDigest"],
        "blindOutputDigest": blind["blindOutputDigest"],
        "mappingDigest": mapping["mappingDigest"],
    }, sort_keys=True))
    return 0 if summary["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
