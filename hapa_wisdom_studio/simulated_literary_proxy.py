from __future__ import annotations

import copy
import re
from collections import defaultdict
from typing import Any

from .creative_ablation import digest_json
from .literary_review import DIMENSIONS, LiteraryReviewError


PROXY_RESULT_VERSION = "hapa.mwp-035-user-authorized-simulated-literary-proxy.v1"
PROXY_UNBLINDED_VERSION = "hapa.mwp-035-private-simulated-literary-proxy-unblinded.v1"
PROXY_REVISION = "codex-simulated-literary-proxy-v1"
PROFILES = (
    {
        "proxyId": "proxy:codex-reader-response",
        "label": "Simulated reader-response proxy",
        "weights": {
            "distinctness": 0.20,
            "specificity": 0.20,
            "causality": 0.15,
            "style-voice-preservation": 0.25,
            "constraint-fidelity": 0.20,
        },
    },
    {
        "proxyId": "proxy:codex-causal-editor",
        "label": "Simulated causal-editor proxy",
        "weights": {
            "distinctness": 0.10,
            "specificity": 0.20,
            "causality": 0.30,
            "style-voice-preservation": 0.10,
            "constraint-fidelity": 0.30,
        },
    },
)


def _verify_digest(document: dict[str, Any], field: str, path: str) -> None:
    claimed = document.get(field)
    payload = {key: value for key, value in document.items() if key != field}
    if not isinstance(claimed, str) or claimed != digest_json(payload):
        raise LiteraryReviewError(f"{path}.{field} is missing or invalid")


def _clamp(value: float) -> int:
    return max(1, min(5, int(round(value))))


def _features(output: dict[str, Any]) -> dict[str, Any]:
    prose = output["prose"]
    lower = prose.lower()
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", lower)
    sentences = [item.strip() for item in re.split(r"[.!?]+", prose) if item.strip()]
    unique_ratio = len(set(words)) / max(1, len(words))
    development_terms = {"nyra", "tomas", "gate", "key", "bell", "fog", "tide", "rope", "harbor", "threshold"}
    holdout_terms = {"mira", "rook", "bridge", "latch", "lantern", "water", "sela", "seal", "bank", "passage"}
    expected_terms = holdout_terms if output["evaluationContextId"] == "context-holdout" else development_terms
    specificity_hits = sorted(term for term in expected_terms if term in words)
    sensory_terms = {
        "cold", "iron", "wet", "fog", "mist", "salt", "dark", "heavy", "hollow", "damp",
        "black", "silence", "sound", "rang", "tolled", "bite", "biting", "chill", "water",
    }
    sensory_hits = sorted(term for term in sensory_terms if term in words)
    meta_phrases = (
        "next immediate beat", "the next beat", "unresolved state", "the scene progresses",
        "marking the next", "immediate visible beat", "source:",
    )
    meta_hits = [phrase for phrase in meta_phrases if phrase in lower]
    contradiction_phrases = (
        "third bell", "three times", "bell continued its rhythmic", "could not push the door",
        "gate physically resists the key", "tide charts he had forged", "water would recede",
    )
    contradiction_hits = [phrase for phrase in contradiction_phrases if phrase in lower]
    chain = output.get("causalChain")
    if not isinstance(chain, dict):
        chain = {}
    required_chain = ("cause", "decision", "immediateConsequence", "nextBeat")
    chain_values = [str(chain.get(field, "")).strip() for field in required_chain]
    chain_complete = sum(bool(value) for value in chain_values)
    chain_unique = len({value.lower() for value in chain_values if value})
    tautology_penalty = max(0, chain_complete - chain_unique)
    causal_markers = sum(
        marker in " ".join(chain_values).lower()
        for marker in ("because", "forces", "forced", "prevent", "block", "therefore", "despite", "due to")
    )
    barrier_present = any(term in words for term in ("gate", "bridge", "barrier", "crossing", "passage", "threshold"))
    ambiguity_present = any(term in words for term in ("unknown", "unresolved", "unexplained", "mystery", "silence"))
    first_person = bool(re.search(r"\b(i|my|me)\b", lower))
    sentence_lengths = [len(re.findall(r"[a-z]+(?:'[a-z]+)?", sentence.lower())) for sentence in sentences]
    sentence_range = max(sentence_lengths, default=0) - min(sentence_lengths, default=0)
    return {
        "wordCount": len(words),
        "uniqueRatio": unique_ratio,
        "specificityHits": specificity_hits,
        "sensoryHits": sensory_hits,
        "metaHits": meta_hits,
        "contradictionHits": contradiction_hits,
        "chainComplete": chain_complete,
        "chainUnique": chain_unique,
        "tautologyPenalty": tautology_penalty,
        "causalMarkers": causal_markers,
        "barrierPresent": barrier_present,
        "ambiguityPresent": ambiguity_present,
        "firstPerson": first_person,
        "sentenceRange": sentence_range,
    }


def _base_scores(features: dict[str, Any], *, editor: bool) -> dict[str, int]:
    distinctness = _clamp(
        1.5
        + features["uniqueRatio"] * 3
        + min(0.7, len(features["sensoryHits"]) * 0.1)
        + min(0.3, features["sentenceRange"] / 60)
        - len(features["metaHits"]) * 0.45
    )
    specificity = _clamp(
        1.5 + min(3.0, len(features["specificityHits"]) * 0.42) + min(0.5, len(features["sensoryHits"]) * 0.08)
    )
    causality = _clamp(
        1.0
        + features["chainComplete"] * 0.65
        + min(0.9, features["causalMarkers"] * 0.18)
        - features["tautologyPenalty"] * (0.75 if editor else 0.5)
        - len(features["metaHits"]) * 0.2
    )
    voice = _clamp(
        2.0
        + min(1.4, len(features["sensoryHits"]) * 0.18)
        + min(0.8, features["sentenceRange"] / 35)
        + (0.2 if features["firstPerson"] else 0.0)
        - len(features["metaHits"]) * 0.55
    )
    constraint = _clamp(
        2.5
        + (1.0 if features["barrierPresent"] else 0.0)
        + (1.0 if features["ambiguityPresent"] else 0.0)
        + min(0.5, features["chainComplete"] * 0.125)
        - len(features["contradictionHits"]) * (0.8 if editor else 0.65)
    )
    return {
        "distinctness": distinctness,
        "specificity": specificity,
        "causality": causality,
        "style-voice-preservation": voice,
        "constraint-fidelity": constraint,
    }


def _score_output(output: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    features = _features(output)
    editor = profile["proxyId"].endswith("causal-editor")
    scores = _base_scores(features, editor=editor)
    weighted = sum(scores[dimension] * weight for dimension, weight in profile["weights"].items())
    scores["overall-preference"] = _clamp(weighted)
    strengths = []
    if len(features["specificityHits"]) >= 5:
        strengths.append("specific scene evidence")
    if len(features["sensoryHits"]) >= 4:
        strengths.append("sensory texture")
    if features["chainComplete"] == 4 and features["chainUnique"] == 4:
        strengths.append("complete non-duplicated causal chain")
    if features["barrierPresent"] and features["ambiguityPresent"]:
        strengths.append("preserves barrier and ambiguity")
    concerns = []
    if features["metaHits"]:
        concerns.append("meta-language: " + ", ".join(features["metaHits"]))
    if features["contradictionHits"]:
        concerns.append("possible source drift: " + ", ".join(features["contradictionHits"]))
    if features["tautologyPenalty"]:
        concerns.append("causal fields repeat rather than advance")
    if not strengths:
        strengths.append("basic scene continuity")
    if not concerns:
        concerns.append("no proxy-detected structural concern")
    notes = (
        f"{profile['label']}: strengths—{'; '.join(strengths)}. "
        f"Concerns—{'; '.join(concerns)}. This is a disclosed AI proxy judgment, not a human review."
    )
    return {
        "blindOutputId": output["blindOutputId"],
        "scores": scores,
        "notes": notes,
        "featureReceipt": {
            "wordCount": features["wordCount"],
            "uniqueRatio": round(features["uniqueRatio"], 6),
            "specificityHitCount": len(features["specificityHits"]),
            "sensoryHitCount": len(features["sensoryHits"]),
            "metaLanguageHitCount": len(features["metaHits"]),
            "possibleSourceDriftHitCount": len(features["contradictionHits"]),
            "causalFieldCount": features["chainComplete"],
            "uniqueCausalFieldCount": features["chainUnique"],
        },
    }


def build_simulated_proxy_result(
    blind_outputs: dict[str, Any],
    override: dict[str, Any],
) -> dict[str, Any]:
    _verify_digest(blind_outputs, "recordDigest", "blindOutputs")
    _verify_digest(override, "recordDigest", "override")
    if override.get("decision") != "replace-human-literary-blocker-with-user-authorized-simulated-proxy":
        raise LiteraryReviewError("override does not authorize simulated proxy review")
    outputs = blind_outputs.get("outputs")
    if not isinstance(outputs, list) or blind_outputs.get("outputCount") != len(outputs) or not outputs:
        raise LiteraryReviewError("blind output set is empty or malformed")
    proxy_reviews = [
        {
            "proxyId": profile["proxyId"],
            "label": profile["label"],
            "sharedEvaluator": "OpenAI Codex acting under explicit user authorization",
            "independentHuman": False,
            "weights": copy.deepcopy(profile["weights"]),
            "reviews": [_score_output(output, profile) for output in outputs],
        }
        for profile in PROFILES
    ]
    result = {
        "schemaVersion": PROXY_RESULT_VERSION,
        "createdAt": override["authorizedAt"],
        "proxyRevision": PROXY_REVISION,
        "blindOutputSetDigest": blind_outputs["recordDigest"],
        "userAuthorizedOverrideDigest": override["recordDigest"],
        "proxyReviewCount": len(proxy_reviews),
        "outputCount": len(outputs),
        "proxyReviews": proxy_reviews,
        "truthLabels": {
            "genuineHumanReviewerCount": 0,
            "independentEvaluatorCount": 1,
            "simulatedProxyPreferenceMeasured": True,
            "humanLiteraryPreferenceMeasured": False,
            "literaryImprovementClaimAllowed": False,
            "voicePreservationClaimAllowed": False,
        },
        "authority": {
            "operationalGateOverrideAuthorizedByUser": True,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "memoryMutationPerformed": False,
            "admissionDecisionPerformed": False,
        },
    }
    result["recordDigest"] = digest_json(result)
    return result


def build_proxy_unblinded_summary(
    proxy_result: dict[str, Any],
    private_mapping: dict[str, Any],
) -> dict[str, Any]:
    _verify_digest(proxy_result, "recordDigest", "proxyResult")
    if proxy_result.get("schemaVersion") != PROXY_RESULT_VERSION:
        raise LiteraryReviewError("proxy result schema is unsupported")
    _verify_digest(private_mapping, "recordDigest", "privateMapping")
    mapping_rows = private_mapping.get("outputs")
    if not isinstance(mapping_rows, list):
        raise LiteraryReviewError("private mapping outputs must be a list")
    mapping = {item["blindOutputId"]: item for item in mapping_rows}
    review_ids = {
        row["blindOutputId"]
        for reviewer in proxy_result["proxyReviews"]
        for row in reviewer["reviews"]
    }
    if set(mapping) != review_ids:
        raise LiteraryReviewError("private mapping does not exactly cover proxy-reviewed outputs")
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for reviewer in proxy_result["proxyReviews"]:
        for review in reviewer["reviews"]:
            source = mapping[review["blindOutputId"]]
            grouped[(source["candidateId"], source["condition"], source["split"])].append(review)
    aggregates = []
    for (candidate, condition, split), rows in sorted(grouped.items()):
        aggregates.append({
            "candidateId": candidate,
            "condition": condition,
            "split": split,
            "proxyRatingCount": len(rows),
            "meanScores": {
                dimension: round(sum(row["scores"][dimension] for row in rows) / len(rows), 6)
                for dimension in DIMENSIONS
            },
        })
    result = {
        "schemaVersion": PROXY_UNBLINDED_VERSION,
        "createdAt": proxy_result["createdAt"],
        "simulatedProxyResultDigest": proxy_result["recordDigest"],
        "privateMappingDigest": private_mapping["recordDigest"],
        "aggregates": aggregates,
        "truthLabels": copy.deepcopy(proxy_result["truthLabels"]),
        "admissionBoundary": "Advisory proxy evidence only. Operational admission requires the separate user-authorized MWP-036 decision; no literary-improvement or human-preference claim is allowed.",
    }
    result["recordDigest"] = digest_json(result)
    return result
