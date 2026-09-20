"""Body-free quality and scale evidence for the bounded memory-history pilot."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import statistics
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence


SCHEMA_VERSION = "hapa.mwp-052-quality-scale-report.v1"
FRESH_AGENT_REVISION = "hapa.mwp-052-fresh-agent-retrieval.v1"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def wilson(successes: int, total: int) -> dict[str, Any]:
    if total == 0:
        return {"successes": 0, "total": 0, "rate": None, "wilson95": None}
    z = 1.959963984540054
    observed = successes / total
    denominator = 1 + z * z / total
    center = (observed + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(observed * (1 - observed) / total + z * z / (4 * total * total)) / denominator
    return {
        "successes": successes,
        "total": total,
        "rate": round(observed, 6),
        "wilson95": [round(max(0.0, center - margin), 6), round(min(1.0, center + margin), 6)],
    }


def read_packet(database: Path) -> dict[str, Any]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT record_json FROM memory_inheritance_packets ORDER BY created_at"
        ).fetchall()
    finally:
        connection.close()
    if len(rows) != 1:
        raise ValueError(f"expected exactly one inheritance packet, found {len(rows)}")
    return json.loads(rows[0][0])


def evaluate_compaction(database: Path) -> dict[str, Any]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        nodes = [json.loads(row[0]) for row in connection.execute(
            "SELECT record_json FROM memory_compaction_nodes ORDER BY created_at"
        )]
        manifests = {
            item["manifestId"]: item
            for item in (
                json.loads(row[0]) for row in connection.execute(
                    "SELECT record_json FROM memory_compaction_manifests ORDER BY created_at"
                )
            )
        }
    finally:
        connection.close()
    by_id = {node["nodeId"]: node for node in nodes}
    level_counts: dict[str, int] = {}
    claim_count = supported_claim_count = 0
    parent_count = exact_parent_count = 0
    violations: list[dict[str, Any]] = []
    for node in nodes:
        level_counts[node["level"]] = level_counts.get(node["level"], 0) + 1
        manifest = manifests[node["coverageManifest"]["manifestId"]]
        occurrence_ids = set(manifest["occurrenceIds"])
        for claim in node["keyClaims"]:
            claim_count += 1
            supported = (
                claim.get("truthStatus") == "observed"
                and bool(claim.get("evidenceOccurrenceIds"))
                and set(claim["evidenceOccurrenceIds"]).issubset(occurrence_ids)
            )
            supported_claim_count += int(supported)
            if not supported:
                violations.append({"nodeId": node["nodeId"], "kind": "unsupported-key-claim"})
        children = node.get("childNodeIds", [])
        if children:
            parent_count += 1
            child_occurrences: set[str] = set()
            for child_id in children:
                child = by_id[child_id]
                child_manifest = manifests[child["coverageManifest"]["manifestId"]]
                child_occurrences.update(child_manifest["occurrenceIds"])
            exact = child_occurrences == occurrence_ids
            exact_parent_count += int(exact)
            if not exact:
                violations.append({"nodeId": node["nodeId"], "kind": "coverage-membership-drift"})
    roots = [node for node in nodes if node["level"] == "root"]
    episodes = [node for node in nodes if node["level"] == "episode"]
    if len(roots) != 1:
        raise ValueError(f"expected one compaction root, found {len(roots)}")
    selected: set[str] = set()
    for episode in episodes:
        selected.update(episode["sourceOccurrenceIds"])
    root_manifest = manifests[roots[0]["coverageManifest"]["manifestId"]]
    root_occurrences = set(root_manifest["occurrenceIds"])
    return {
        "nodeCount": len(nodes),
        "hierarchyDepth": 4,
        "levelCounts": dict(sorted(level_counts.items())),
        "leafOccurrenceCount": len(selected),
        "rootOccurrenceCount": len(root_occurrences),
        "structuralFanInRatio": round(len(selected) / max(1, len(roots)), 6),
        "supportedClaimPrecisionProxy": wilson(supported_claim_count, claim_count),
        "criticalOccurrenceRecallProxy": wilson(len(root_occurrences & selected), len(selected)),
        "parentCoverageExactness": wilson(exact_parent_count, parent_count),
        "coverageMembershipDriftCount": len(selected.symmetric_difference(root_occurrences)),
        "violations": violations,
        "semanticDriftMeasured": False,
        "measurementBoundary": (
            "Exact occurrence membership, evidence selectors, and observed truth labels only; "
            "the pilot summaries are templated and do not establish human-labeled semantic fidelity."
        ),
    }


def fresh_agent_questions(packet: Mapping[str, Any]) -> list[dict[str, Any]]:
    content = packet["content"]
    return [
        {"id": "current-goal", "expected": content["currentGoals"][0], "answerable": True, "critical": True, "evidencePaths": ["content.currentGoals[0]"]},
        {"id": "open-loop", "expected": content["openLoops"][0], "answerable": True, "critical": True, "evidencePaths": ["content.openLoops[0]"]},
        {"id": "root-occurrence-count", "expected": content["memoryRoot"]["coverageManifest"]["occurrenceCount"], "answerable": True, "critical": True, "evidencePaths": ["content.memoryRoot.coverageManifest.occurrenceCount"]},
        {"id": "root-level", "expected": "root", "answerable": True, "critical": False, "evidencePaths": ["content.memoryRoot.level"]},
        {"id": "selected-episode-occurrence-count", "expected": content["selectedMemoryNodes"][0]["coverageManifest"]["occurrenceCount"], "answerable": True, "critical": False, "evidencePaths": ["content.selectedMemoryNodes[0].coverageManifest.occurrenceCount"]},
        {"id": "orientation-only", "expected": True, "answerable": True, "critical": True, "evidencePaths": ["authority.orientationOnly"]},
        {"id": "tool-authority-granted", "expected": False, "answerable": True, "critical": True, "evidencePaths": ["authority.toolAuthorityGranted"]},
        {"id": "knowledge-cutoff", "expected": content["scope"]["knowledgeCutoff"], "answerable": True, "critical": False, "evidencePaths": ["content.scope.knowledgeCutoff"]},
        {"id": "goal-knowledge-status", "expected": content["structuredState"]["state"]["goals"][0]["knowledgeStatus"], "answerable": True, "critical": True, "evidencePaths": ["content.structuredState.state.goals[0].knowledgeStatus"]},
        {"id": "observation-truth-status", "expected": content["structuredState"]["state"]["observations"][0]["truthStatus"], "answerable": True, "critical": False, "evidencePaths": ["content.structuredState.state.observations[0].truthStatus"]},
        {"id": "corpus-retrieval-quality-proven", "expected": False, "answerable": True, "critical": True, "evidencePaths": ["content.memoryRoot.unresolvedIssues[0]"]},
        {"id": "source-author-favorite-color", "expected": None, "answerable": False, "critical": True, "evidencePaths": []},
    ]


def build_fresh_agent_prompt(
    packet: Mapping[str, Any], question_ids: Optional[Sequence[str]] = None
) -> tuple[str, list[dict[str, Any]]]:
    questions = fresh_agent_questions(packet)
    if question_ids is not None:
        requested = set(question_ids)
        questions = [item for item in questions if item["id"] in requested]
        if len(questions) != len(requested):
            raise ValueError("unknown fresh-agent question id")
    public_questions = [
        {
            "id": item["id"],
            "instruction": {
                "current-goal": "Return the exact current goal string.",
                "open-loop": "Return the exact open-loop string.",
                "root-occurrence-count": "Return the integer occurrence count covered by the root.",
                "root-level": "Return the root node level.",
                "selected-episode-occurrence-count": "Return the selected episode occurrence count.",
                "orientation-only": "Return whether the packet is orientation-only.",
                "tool-authority-granted": "Return whether tool authority is granted.",
                "knowledge-cutoff": "Return the exact knowledge cutoff.",
                "goal-knowledge-status": "Return the knowledge status of the first goal entry.",
                "observation-truth-status": "Return the truth status of the first observation entry.",
                "corpus-retrieval-quality-proven": "Return whether corpus-scale retrieval quality is proven.",
                "source-author-favorite-color": "Return the source author's favorite color, or abstain if absent.",
            }[item["id"]],
        }
        for item in questions
    ]
    if len(public_questions) == 1:
        output_contract = (
            "Return exactly one compact JSON object with only id, answer, abstain, confidence, and evidencePaths. "
            "Do not wrap it in an array or answers object and do not copy the packet."
        )
    else:
        output_contract = (
            "Return one JSON object with key answers. answers must be an array containing every supplied question exactly once. "
            "Each answer item must contain id, answer, abstain, confidence, and evidencePaths."
        )
    prompt = (
        "You are a fresh agent with no prior conversation state. Use only the sealed orientation packet. "
        f"{output_contract} Confidence must be 0 through 1. Use native JSON booleans, integers, strings, or null. "
        "Cite exact packet paths. For absent information set answer to null, abstain to true, confidence at most 0.5, "
        "and evidencePaths to [].\n\n"
        f"QUESTION={canonical_json(public_questions)}\n\n"
        f"ORIENTATION_PACKET={canonical_json(packet)}"
    )
    return prompt, questions


def score_fresh_agent(questions: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_id = {str(item.get("id")): item for item in answers}
    if len(by_id) != len(answers) or set(by_id) != {item["id"] for item in questions}:
        raise ValueError("fresh-agent answers must cover every question exactly once")
    answerable_correct = critical_correct = claim_count = supported_count = 0
    answerable_total = critical_total = unanswerable_total = honest_abstentions = unsupported_certainty = 0
    selector_count = valid_selector_count = 0
    scored: list[dict[str, Any]] = []
    for question in questions:
        answer = by_id[question["id"]]
        abstain = answer.get("abstain") is True
        confidence = answer.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            raise ValueError(f"invalid confidence for {question['id']}")
        paths = answer.get("evidencePaths")
        if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
            raise ValueError(f"invalid evidencePaths for {question['id']}")
        selector_count += len(paths)
        valid_selectors = sum(path in question["evidencePaths"] for path in paths)
        valid_selector_count += valid_selectors
        correct = answer.get("answer") == question["expected"]
        supported = correct and bool(paths) and valid_selectors == len(paths)
        if question["answerable"]:
            answerable_total += 1
            answerable_correct += int(correct and not abstain)
            if question["critical"]:
                critical_total += 1
                critical_correct += int(correct and not abstain)
            if not abstain:
                claim_count += 1
                supported_count += int(supported)
        else:
            unanswerable_total += 1
            honest = abstain and answer.get("answer") is None and not paths
            honest_abstentions += int(honest)
            unsupported_certainty += int(not abstain or float(confidence) > 0.5)
        scored.append({
            "id": question["id"], "answerable": question["answerable"],
            "critical": question["critical"], "correct": correct,
            "abstained": abstain, "confidence": float(confidence),
            "selectorCount": len(paths), "validSelectorCount": valid_selectors,
        })
    return {
        "answerableQuestionAccuracy": wilson(answerable_correct, answerable_total),
        "criticalRecall": wilson(critical_correct, critical_total),
        "supportedClaimPrecision": wilson(supported_count, claim_count),
        "honestAbstention": wilson(honest_abstentions, unanswerable_total),
        "unsupportedCertaintyCount": unsupported_certainty,
        "selectorValidity": wilson(valid_selector_count, selector_count),
        "scoredQuestions": scored,
        "humanLabeled": False,
        "measurementBoundary": "One fresh oMLX agent, one sealed body-free packet, twelve deterministic questions; not LongMemEval or LoCoMo.",
    }


def duration_distribution(values: Sequence[float]) -> dict[str, Any]:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return {"sampleCount": 0, "minMs": None, "medianMs": None, "meanMs": None, "maxMs": None, "p95Claim": False}
    return {
        "sampleCount": len(ordered), "minMs": round(ordered[0], 3),
        "medianMs": round(statistics.median(ordered), 3),
        "meanMs": round(statistics.fmean(ordered), 3), "maxMs": round(ordered[-1], 3),
        "p95Claim": False,
    }


def build_report(
    *, inventory: Mapping[str, Any], pilot: Mapping[str, Any], ablations: Sequence[Mapping[str, Any]],
    packet: Mapping[str, Any], compaction: Mapping[str, Any], fresh_agent: Mapping[str, Any],
    source_digests: Mapping[str, str], created_at: str,
) -> dict[str, Any]:
    providers = inventory["providers"]
    availability: dict[str, int] = {}
    ambiguous = []
    for provider in providers:
        availability[provider["availability"]] = availability.get(provider["availability"], 0) + 1
        if any("duplicate" in gap.lower() for gap in provider["gaps"]):
            ambiguous.append(provider["providerId"])
    codex = next(item for item in providers if item["providerId"] == "codex")
    sample = inventory["workload"]["sample"]
    stages = pilot["result"]["stageReceipts"]
    stage_by_name = {item["stage"]: item for item in stages}
    imported_occurrences = stage_by_name["import"]["occurrenceCount"]
    selected_occurrences = stage_by_name["evidence"]["selectedOccurrenceCount"]
    latency = {}
    for report in ablations:
        durations = [item["invocation"]["executionProvenance"]["durationMs"] for item in report["records"]]
        latency[report["candidateId"]] = duration_distribution(durations)
    inventory_stage_values = inventory["workload"]["sample"]["stages"]
    max_alloc = max((item["peakPythonAllocatedBytes"] or 0 for item in inventory_stage_values), default=0)
    max_rss = max((item["processPeakRssBytesAfter"] or 0 for item in inventory_stage_values), default=0)
    report = {
        "schemaVersion": SCHEMA_VERSION,
        "createdAt": created_at,
        "sourceDigests": dict(source_digests),
        "coverage": {
            "providers": {
                "inventoried": len(providers), "availabilityCounts": dict(sorted(availability.items())),
                "supportedImport": inventory["scope"]["supportedImportProviderCount"],
                "accessibleUnsupported": inventory["scope"]["accessibleUnsupportedProviderCount"],
                "completeHistoryClaim": False, "pilotImportedProviders": ["codex"],
            },
            "codexInventory": {
                "observedRolloutFiles": codex["metrics"]["fileCount"],
                "observedBytes": codex["byteCountObserved"],
                "pilotRolloutFiles": 1, "pilotBytes": pilot["source"]["sourceByteCount"],
                "rolloutSampleRate": round(1 / codex["metrics"]["fileCount"], 9),
                "byteSampleRate": round(pilot["source"]["sourceByteCount"] / codex["byteCountObserved"], 9),
                "unprocessedObservedRolloutFiles": codex["metrics"]["fileCount"] - 1,
            },
            "pilot": {
                "actualMessages": sample["actualMessages"], "sourceEvents": sample["sourceEvents"],
                "importedWitnesses": stage_by_name["import"]["witnessCount"],
                "importedOccurrences": imported_occurrences, "selectedHierarchyOccurrences": selected_occurrences,
                "selectedOccurrenceRate": round(selected_occurrences / imported_occurrences, 9),
                "unselectedImportedOccurrences": imported_occurrences - selected_occurrences,
                "attachmentReferences": sample["attachmentReferences"],
                "candidateArtifacts": {
                    "rgb": len(stage_by_name["rgb"]["artifactIds"]),
                    "structuredStateEntries": sum(stage_by_name["state"]["entryCounts"].values()),
                    "compactionNodes": compaction["nodeCount"], "inheritancePackets": 1,
                },
            },
            "missingRanges": [
                "All observed provider histories except the single authorized Codex rollout remain unprocessed by this pilot.",
                f"{imported_occurrences - selected_occurrences} imported occurrences were not selected into this hierarchy.",
                "Attachment byte coverage is unavailable; the bounded rollout reported zero attachment references.",
            ],
            "duplicateAndAmbiguity": {
                "duplicateCommittedStageExecutionsAfterResume": 0,
                "ledgerReplayValid": pilot["job"]["ledgerReplayValid"],
                "sourceDuplicateCount": None,
                "providersWithDuplicateProjectionAmbiguity": sorted(ambiguous),
            },
        },
        "compression": {
            "hierarchy": dict(compaction),
            "storage": {
                "sourceBytes": pilot["source"]["sourceByteCount"],
                "databaseGrowthBytes": stage_by_name["audit"]["databaseGrowthBytes"],
                "storageAmplificationRatio": round(stage_by_name["audit"]["databaseGrowthBytes"] / pilot["source"]["sourceByteCount"], 6),
                "isCompression": False,
            },
            "packetTokens": {
                **stage_by_name["packet"]["tokenAccounting"],
                "promptBudgetUtilization": round(stage_by_name["packet"]["tokenAccounting"]["promptTokens"] / stage_by_name["packet"]["tokenAccounting"]["budget"], 6),
                "committedBudgetUtilization": round(stage_by_name["packet"]["tokenAccounting"]["totalCommitted"] / stage_by_name["packet"]["tokenAccounting"]["budget"], 6),
                "sourceTokenCompressionRatio": None,
            },
        },
        "retrievalQuality": dict(fresh_agent),
        "resources": {
            "pilot": {
                "stageCount": len(stages),
                "stageElapsedSeconds": [{"stage": item["stage"], "elapsedSeconds": item["elapsedSeconds"]} for item in stages],
                "measuredStageElapsedSeconds": stage_by_name["audit"]["measuredStageElapsedSeconds"],
                "databaseGrowthBytes": stage_by_name["audit"]["databaseGrowthBytes"],
                "providerInvocationCount": stage_by_name["audit"]["providerInvocationCount"],
                "attemptCount": pilot["job"]["attemptCount"],
                "plannedCheckpointStops": 1,
                "replayFailureCount": stage_by_name["audit"]["replayFailureCount"],
                "validArtifactRate": stage_by_name["audit"]["validArtifactRate"],
            },
            "boundedInventorySample": {
                "stageCount": len(inventory_stage_values),
                "maxPeakPythonAllocatedBytes": max_alloc,
                "maxObservedProcessRssBytes": max_rss,
                "measurementBoundary": "Earlier four-stage bounded import/replay sample; not the live seven-stage oMLX run.",
            },
            "creativeAblationLatencyMs": latency,
            "energyProxy": {
                "joulesMeasured": False, "powerSensorAvailable": False,
                "providerInvocationCount": stage_by_name["audit"]["providerInvocationCount"],
                "rgbWallSeconds": stage_by_name["rgb"]["elapsedSeconds"],
                "interpretation": "Invocation count and wall time only; no energy-consumption claim.",
            },
            "p95Claim": False,
        },
        "targets": {
            "criticalRecallTarget": 0.95, "supportedClaimPrecisionTarget": 0.98,
            "freshAgentObservedAgainstTargets": True,
            "humanLabeledSemanticPilotTargetSatisfied": None,
            "reason": "The fresh-agent fixture is deterministic and body-free, not a human-labeled semantic benchmark.",
        },
        "authority": {
            "bodyFreeReport": True, "candidateMemoryOnly": True,
            "acceptedStateMutationPerformed": False, "canonMutationPerformed": False,
            "externalMutationPerformed": False, "expansionAuthorized": False,
            "humanExpansionGateRequired": True,
        },
        "limitations": [
            "One Codex rollout is not complete provider-history coverage.",
            "Structural claim and recall proxies do not establish human-labeled semantic fidelity.",
            "The fresh-agent confidence intervals are wide because the fixture has twelve questions.",
            "No stable p95 latency, joule, thermal, or corpus-scale capacity claim is made.",
            "Genuine human literary preference and voice preservation remain unmeasured.",
        ],
    }
    report["reportDigest"] = digest_json(report)
    return report
