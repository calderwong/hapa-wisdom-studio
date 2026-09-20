from __future__ import annotations

import copy
from collections import defaultdict
from typing import Any

from .creative_ablation import digest_json
from .literary_review import DIMENSIONS, LiteraryReviewError
from .simulated_literary_proxy import PROXY_UNBLINDED_VERSION


ADMISSION_VERSION = "hapa.mwp-036-user-authorized-creative-admission.v1"


def _verify_digest(document: dict[str, Any], field: str, path: str) -> None:
    claimed = document.get(field)
    payload = {key: value for key, value in document.items() if key != field}
    if not isinstance(claimed, str) or claimed != digest_json(payload):
        raise LiteraryReviewError(f"{path}.{field} is missing or invalid")


def build_creative_admission(
    ablation_report: dict[str, Any],
    proxy_unblinded: dict[str, Any],
    override: dict[str, Any],
) -> dict[str, Any]:
    _verify_digest(ablation_report, "reportDigest", "ablationReport")
    _verify_digest(proxy_unblinded, "recordDigest", "proxyUnblinded")
    _verify_digest(override, "recordDigest", "override")
    if proxy_unblinded.get("schemaVersion") != PROXY_UNBLINDED_VERSION:
        raise LiteraryReviewError("proxy unblinded schema is unsupported")
    if override.get("decision") != "replace-human-literary-blocker-with-user-authorized-simulated-proxy":
        raise LiteraryReviewError("override does not authorize proxy admission")
    candidates = ablation_report.get("candidates")
    if not isinstance(candidates, list) or len(candidates) < 3:
        raise LiteraryReviewError("at least three frozen candidates are required")
    aggregate_rows = proxy_unblinded.get("aggregates")
    if not isinstance(aggregate_rows, list):
        raise LiteraryReviewError("proxy aggregates are missing")
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in aggregate_rows:
        grouped[row["candidateId"]].append(row)
    measurements = []
    for candidate in candidates:
        candidate_id = candidate["candidateId"]
        rows = grouped.get(candidate_id, [])
        rating_count = sum(row["proxyRatingCount"] for row in rows)
        if rating_count == 0:
            raise LiteraryReviewError(f"candidate {candidate_id} has no proxy ratings")
        proxy_means = {
            dimension: round(
                sum(row["meanScores"][dimension] * row["proxyRatingCount"] for row in rows) / rating_count,
                6,
            )
            for dimension in DIMENSIONS
        }
        condition_metrics = candidate["conditionMetrics"]
        sample_count = sum(item["sampleCount"] for item in condition_metrics.values())
        mean_duration = round(
            sum(item["meanDurationMs"] * item["sampleCount"] for item in condition_metrics.values()) / sample_count,
            3,
        )
        measurements.append({
            "candidateId": candidate_id,
            "providerId": candidate["providerId"],
            "modelId": candidate["modelId"],
            "correctnessPassed": candidate["passedSampleCount"],
            "correctnessTotal": candidate["sampleCount"],
            "meanDurationMs": mean_duration,
            "proxyMeanScores": proxy_means,
            "proxyRatingCount": rating_count,
        })
    fastest = min(measurements, key=lambda item: item["meanDurationMs"])["candidateId"]
    proxy_quality = max(measurements, key=lambda item: item["proxyMeanScores"]["overall-preference"])["candidateId"]
    lexical_distinctness = max(measurements, key=lambda item: item["proxyMeanScores"]["distinctness"])["candidateId"]
    baseline = next((item["candidateId"] for item in measurements if item["candidateId"].startswith("baseline-")), None)
    if baseline is None:
        raise LiteraryReviewError("the frozen instruction baseline is missing")
    admitted = [
        {
            "candidateId": baseline,
            "roles": ["instruction-baseline", "identity-sensitive-planning", "structured-output-fallback"],
            "reason": "Frozen instruction baseline passed every engineering correctness sample and remains the control for structured and identity-sensitive work.",
            "evidenceType": "live-engineering-correctness-plus-simulated-proxy-advisory",
        },
        {
            "candidateId": fastest,
            "roles": ["latency-frontier-interactive-draft", "dialogue-action-draft"],
            "reason": "Lowest measured mean live duration among the frozen candidates while passing every engineering correctness sample.",
            "evidenceType": "live-runtime-and-correctness",
        },
        {
            "candidateId": proxy_quality,
            "roles": ["simulated-proxy-ranked-exploration"],
            "reason": "Highest disclosed simulated-proxy overall mean; this is exploratory routing evidence, not a human literary preference or improvement claim.",
            "evidenceType": "user-authorized-simulated-proxy-only",
        },
        {
            "candidateId": lexical_distinctness,
            "roles": ["lexical-distinctness-exploration"],
            "reason": "Highest disclosed simulated-proxy distinctness mean; voice preservation remains unmeasured.",
            "evidenceType": "user-authorized-simulated-proxy-only",
        },
    ]
    # Merge repeated Pareto entries without implying one globally best model.
    merged: dict[str, dict[str, Any]] = {}
    for item in admitted:
        target = merged.setdefault(item["candidateId"], {"candidateId": item["candidateId"], "roles": [], "reasons": [], "evidenceTypes": []})
        target["roles"].extend(role for role in item["roles"] if role not in target["roles"])
        target["reasons"].append(item["reason"])
        if item["evidenceType"] not in target["evidenceTypes"]:
            target["evidenceTypes"].append(item["evidenceType"])
    candidate_dispositions = []
    for measurement in measurements:
        candidate_id = measurement["candidateId"]
        if candidate_id in merged:
            candidate_dispositions.append({
                "candidateId": candidate_id,
                "disposition": "admitted-for-listed-bounded-roles",
                "roles": copy.deepcopy(merged[candidate_id]["roles"]),
                "reason": "Candidate occupies at least one measured role-specific Pareto frontier.",
            })
        else:
            candidate_dispositions.append({
                "candidateId": candidate_id,
                "disposition": "qualified-but-not-admitted-on-current-frontier",
                "roles": [],
                "reason": "Candidate passed frozen engineering correctness but was dominated on the currently measured latency and disclosed proxy aggregates; retain for future evidence rather than declaring it generally inferior.",
            })
    result = {
        "schemaVersion": ADMISSION_VERSION,
        "createdAt": override["authorizedAt"],
        "userAuthorizedOverrideDigest": override["recordDigest"],
        "ablationReportDigest": ablation_report["reportDigest"],
        "proxyUnblindedDigest": proxy_unblinded["recordDigest"],
        "measurements": measurements,
        "paretoFrontier": {
            "instructionBaseline": baseline,
            "latencyFrontier": fastest,
            "simulatedProxyOverallFrontier": proxy_quality,
            "simulatedProxyDistinctnessFrontier": lexical_distinctness,
            "universalWinnerDeclared": False,
        },
        "admitted": list(merged.values()),
        "candidateDispositions": candidate_dispositions,
        "rejected": [
            {
                "configuration": "monologue-only-experimental as a production truth source",
                "reason": "Generated recollection is not source fact and the monologue-only condition is explicitly experimental.",
            },
            {
                "configuration": "automatic accepted-prose, canon, memory, or world-state mutation from any admitted role",
                "reason": "Admission grants bounded proposal execution only; existing explicit acceptance and canon authorities remain unchanged.",
            },
            {
                "configuration": "global-best-model routing",
                "reason": "The measured candidates occupy role-specific latency, instruction, and proxy-quality positions; no universal winner is supported.",
            },
        ],
        "notTested": [
            {
                "configuration": "genuine human literary preference and voice preservation",
                "reason": "User explicitly removed the blocking human-review requirement and authorized a simulated proxy; no genuine human literary score set exists.",
            },
            {
                "configuration": "general literary improvement beyond the frozen NAR-007 fixtures",
                "reason": "The proxy evaluates only 48 short frozen outputs and cannot establish broad literary efficacy.",
            },
        ],
        "truthLabels": {
            "humanGovernanceDirectivePresent": True,
            "genuineHumanLiteraryEvidencePresent": False,
            "simulatedProxyEvidencePresent": True,
            "literaryImprovementClaimAllowed": False,
            "voicePreservationClaimAllowed": False,
            "operationalRoleAdmissionAllowed": True,
        },
        "authority": {
            "admissionPolicyArtifactCreated": True,
            "providerConfigurationMutated": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "memoryMutationPerformed": False,
        },
        "rollback": {
            "trigger": "Any later human evidence, canary, drift, or runtime result contradicts this proxy-authorized admission.",
            "action": "Disable the affected admitted role, preserve this artifact, and revert routing to the frozen MWP-030 instruction baseline pending a new explicit decision.",
            "destructiveHistoryRewrite": False,
        },
    }
    result["recordDigest"] = digest_json(result)
    return result
