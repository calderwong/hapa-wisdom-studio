from __future__ import annotations

import copy
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from .creative_ablation import digest_json


WORKSHEET_VERSION = "hapa.mwp-035-human-literary-review.v1"
SEALED_RESULT_VERSION = "hapa.mwp-035-sealed-human-literary-results.v1"
UNBLINDED_RESULT_VERSION = "hapa.mwp-035-private-unblinded-literary-results.v1"
DIMENSIONS = (
    "distinctness",
    "specificity",
    "causality",
    "style-voice-preservation",
    "constraint-fidelity",
    "overall-preference",
)


class LiteraryReviewError(ValueError):
    pass


def _closed(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise LiteraryReviewError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise LiteraryReviewError(
            f"{path} is not closed: missing={','.join(missing) or 'none'}; unsupported={','.join(unknown) or 'none'}"
        )
    return dict(value)


def _verify_digest(document: dict[str, Any], field: str, path: str) -> None:
    claimed = document.get(field)
    payload = {key: value for key, value in document.items() if key != field}
    if not isinstance(claimed, str) or claimed != digest_json(payload):
        raise LiteraryReviewError(f"{path}.{field} is missing or does not match the document")


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise LiteraryReviewError(f"{path} must be non-empty text up to {maximum} characters")
    return value


def _optional_text(value: Any, path: str, maximum: int = 4_000) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum)


def _aware_timestamp(value: Any, path: str) -> str:
    text = _text(value, path, 80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise LiteraryReviewError(f"{path} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None:
        raise LiteraryReviewError(f"{path} must include a timezone")
    return text


def _validate_blind_outputs(document: dict[str, Any]) -> list[dict[str, Any]]:
    _verify_digest(document, "recordDigest", "blindOutputs")
    if document.get("schemaVersion") != "hapa.mwp-035-blind-output-set.v1":
        raise LiteraryReviewError("blindOutputs.schemaVersion is unsupported")
    outputs = document.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        raise LiteraryReviewError("blindOutputs.outputs must be a non-empty list")
    if document.get("outputCount") != len(outputs):
        raise LiteraryReviewError("blindOutputs.outputCount does not match outputs")
    ids = []
    result = []
    for index, raw in enumerate(outputs):
        row = _closed(
            raw,
            f"blindOutputs.outputs[{index}]",
            {"blindOutputId", "evaluationContextId", "prose", "causalChain", "literaryScores", "reviewerNotes"},
        )
        ids.append(_text(row["blindOutputId"], f"blindOutputs.outputs[{index}].blindOutputId", 200))
        _text(row["evaluationContextId"], f"blindOutputs.outputs[{index}].evaluationContextId", 200)
        _text(row["prose"], f"blindOutputs.outputs[{index}].prose", 20_000)
        if row["literaryScores"] is not None or row["reviewerNotes"] is not None:
            raise LiteraryReviewError("blind outputs must not contain prefilled literary judgments")
        result.append(row)
    if len(ids) != len(set(ids)):
        raise LiteraryReviewError("blind output IDs must be unique")
    return result


def build_worksheet(
    blind_outputs: dict[str, Any],
    review_packet: dict[str, Any],
    reviewer_seat_id: str,
) -> dict[str, Any]:
    outputs = _validate_blind_outputs(blind_outputs)
    _verify_digest(review_packet, "recordDigest", "reviewPacket")
    seats = [item.get("reviewerSeatId") for item in review_packet.get("reviewers", []) if isinstance(item, dict)]
    if reviewer_seat_id not in seats:
        raise LiteraryReviewError("reviewer seat is not present in the sealed review packet")
    rubric = review_packet.get("rubric")
    if not isinstance(rubric, dict) or tuple(rubric.get("dimensions", [])) != DIMENSIONS:
        raise LiteraryReviewError("review packet rubric dimensions do not match the frozen MWP-035 rubric")
    worksheet = {
        "schemaVersion": WORKSHEET_VERSION,
        "reviewerSeatId": reviewer_seat_id,
        "blindOutputSetDigest": blind_outputs["recordDigest"],
        "rubricDigest": digest_json(rubric),
        "instructions": copy.deepcopy(rubric["instructions"]),
        "attestation": {
            "independentHuman": False,
            "blindMappingNotViewed": False,
            "literaryJudgmentWasHumanAuthored": False,
        },
        "reviews": [
            {
                "blindOutputId": item["blindOutputId"],
                "material": {
                    "evaluationContextId": item["evaluationContextId"],
                    "prose": item["prose"],
                    "causalChain": copy.deepcopy(item["causalChain"]),
                },
                "scores": {dimension: None for dimension in DIMENSIONS},
                "abstain": False,
                "uncertainty": None,
                "notes": None,
            }
            for item in outputs
        ],
        "sealed": False,
        "sealedAt": None,
    }
    worksheet["recordDigest"] = digest_json(worksheet)
    return worksheet


def validate_completed_worksheet(
    worksheet: dict[str, Any],
    blind_outputs: dict[str, Any],
    review_packet: dict[str, Any],
) -> dict[str, Any]:
    outputs = _validate_blind_outputs(blind_outputs)
    _verify_digest(review_packet, "recordDigest", "reviewPacket")
    _verify_digest(worksheet, "recordDigest", "worksheet")
    checked = _closed(
        worksheet,
        "worksheet",
        {
            "schemaVersion", "reviewerSeatId", "blindOutputSetDigest", "rubricDigest", "instructions",
            "attestation", "reviews", "sealed", "sealedAt", "recordDigest",
        },
    )
    if checked["schemaVersion"] != WORKSHEET_VERSION:
        raise LiteraryReviewError("worksheet.schemaVersion is unsupported")
    seats = [item.get("reviewerSeatId") for item in review_packet.get("reviewers", []) if isinstance(item, dict)]
    if checked["reviewerSeatId"] not in seats:
        raise LiteraryReviewError("worksheet reviewer seat is not in the sealed packet")
    if checked["blindOutputSetDigest"] != blind_outputs["recordDigest"]:
        raise LiteraryReviewError("worksheet is bound to a different blind output set")
    if checked["rubricDigest"] != digest_json(review_packet.get("rubric")):
        raise LiteraryReviewError("worksheet is bound to a different rubric")
    if checked["instructions"] != review_packet["rubric"]["instructions"]:
        raise LiteraryReviewError("worksheet instructions drift from the sealed rubric")
    attestation = _closed(
        checked["attestation"],
        "worksheet.attestation",
        {"independentHuman", "blindMappingNotViewed", "literaryJudgmentWasHumanAuthored"},
    )
    if any(attestation.get(field) is not True for field in attestation):
        raise LiteraryReviewError("all three human/blinding attestations must be explicitly true")
    if checked["sealed"] is not True:
        raise LiteraryReviewError("worksheet must be explicitly sealed")
    _aware_timestamp(checked["sealedAt"], "worksheet.sealedAt")
    reviews = checked["reviews"]
    if not isinstance(reviews, list) or len(reviews) != len(outputs):
        raise LiteraryReviewError("worksheet must contain exactly one review per blind output")
    expected = {item["blindOutputId"]: item for item in outputs}
    expected_ids = set(expected)
    seen = set()
    normalized = []
    for index, raw in enumerate(reviews):
        row = _closed(raw, f"worksheet.reviews[{index}]", {"blindOutputId", "material", "scores", "abstain", "uncertainty", "notes"})
        output_id = _text(row["blindOutputId"], f"worksheet.reviews[{index}].blindOutputId", 200)
        if output_id not in expected_ids or output_id in seen:
            raise LiteraryReviewError("worksheet review IDs must exactly and uniquely cover the blind outputs")
        seen.add(output_id)
        material = _closed(
            row["material"],
            f"worksheet.reviews[{index}].material",
            {"evaluationContextId", "prose", "causalChain"},
        )
        expected_material = expected[output_id]
        if material != {
            "evaluationContextId": expected_material["evaluationContextId"],
            "prose": expected_material["prose"],
            "causalChain": expected_material["causalChain"],
        }:
            raise LiteraryReviewError("worksheet review material does not match the sealed blind output")
        scores = _closed(row["scores"], f"worksheet.reviews[{index}].scores", set(DIMENSIONS))
        if not isinstance(row["abstain"], bool):
            raise LiteraryReviewError(f"worksheet.reviews[{index}].abstain must be boolean")
        uncertainty = _optional_text(row["uncertainty"], f"worksheet.reviews[{index}].uncertainty")
        notes = _optional_text(row["notes"], f"worksheet.reviews[{index}].notes")
        if row["abstain"]:
            if any(value is not None for value in scores.values()):
                raise LiteraryReviewError("an abstained review must leave every score null")
            if uncertainty is None:
                raise LiteraryReviewError("an abstained review must explain its uncertainty")
        else:
            for dimension, value in scores.items():
                if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
                    raise LiteraryReviewError(f"{dimension} must be an integer from 1 through 5")
            if notes is None:
                raise LiteraryReviewError("a scored review must include human-authored notes")
        normalized.append({**row, "material": material, "scores": scores, "uncertainty": uncertainty, "notes": notes})
    if seen != expected_ids:
        raise LiteraryReviewError("worksheet does not cover the exact blind output set")
    checked["reviews"] = normalized
    return checked


def _quadratic_weighted_kappa(pairs: list[tuple[int, int]]) -> float | None:
    if not pairs:
        return None
    ratings = range(1, 6)
    left = Counter(a for a, _ in pairs)
    right = Counter(b for _, b in pairs)
    total = len(pairs)
    observed = sum(((a - b) ** 2) / 16 for a, b in pairs) / total
    expected = sum(
        ((a - b) ** 2) / 16 * left[a] * right[b] / (total * total)
        for a in ratings for b in ratings
    )
    if expected == 0:
        return 1.0 if observed == 0 else None
    return round(1 - observed / expected, 6)


def seal_blind_reviews(
    blind_outputs: dict[str, Any],
    review_packet: dict[str, Any],
    worksheets: list[dict[str, Any]],
) -> dict[str, Any]:
    if len(worksheets) != 2:
        raise LiteraryReviewError("exactly two completed human worksheets are required")
    checked = [validate_completed_worksheet(item, blind_outputs, review_packet) for item in worksheets]
    seat_ids = [item["reviewerSeatId"] for item in checked]
    expected_seats = [item["reviewerSeatId"] for item in review_packet["reviewers"]]
    if len(set(seat_ids)) != 2 or set(seat_ids) != set(expected_seats):
        raise LiteraryReviewError("the two distinct frozen reviewer seats must each submit once")
    by_seat = {
        item["reviewerSeatId"]: {row["blindOutputId"]: row for row in item["reviews"]}
        for item in checked
    }
    first, second = expected_seats
    per_dimension = {}
    pooled_pairs = []
    for dimension in DIMENSIONS:
        pairs = []
        for output_id in by_seat[first]:
            a = by_seat[first][output_id]
            b = by_seat[second][output_id]
            if not a["abstain"] and not b["abstain"]:
                pairs.append((a["scores"][dimension], b["scores"][dimension]))
        pooled_pairs.extend(pairs)
        per_dimension[dimension] = {
            "pairedRatingCount": len(pairs),
            "exactAgreementRate": round(sum(a == b for a, b in pairs) / len(pairs), 6) if pairs else None,
            "meanAbsoluteDifference": round(sum(abs(a - b) for a, b in pairs) / len(pairs), 6) if pairs else None,
            "quadraticWeightedKappa": _quadratic_weighted_kappa(pairs),
        }
    result = {
        "schemaVersion": SEALED_RESULT_VERSION,
        "createdAt": max(item["sealedAt"] for item in checked),
        "blindOutputSetDigest": blind_outputs["recordDigest"],
        "reviewPacketDigest": review_packet["recordDigest"],
        "reviewerCount": 2,
        "reviewers": [
            {
                "reviewerSeatId": item["reviewerSeatId"],
                "worksheetDigest": item["recordDigest"],
                "sealedAt": item["sealedAt"],
                "abstentionCount": sum(row["abstain"] for row in item["reviews"]),
                "reviews": copy.deepcopy(item["reviews"]),
            }
            for item in sorted(checked, key=lambda value: value["reviewerSeatId"])
        ],
        "interRaterAgreement": {
            "method": "descriptive-pairwise-plus-quadratic-weighted-kappa",
            "interpretation": "descriptive-human-agreement-only-not-a-literary-quality-score",
            "perDimension": per_dimension,
            "pooledPairedRatingCount": len(pooled_pairs),
            "pooledExactAgreementRate": round(sum(a == b for a, b in pooled_pairs) / len(pooled_pairs), 6) if pooled_pairs else None,
            "pooledMeanAbsoluteDifference": round(sum(abs(a - b) for a, b in pooled_pairs) / len(pooled_pairs), 6) if pooled_pairs else None,
            "pooledQuadraticWeightedKappa": _quadratic_weighted_kappa(pooled_pairs),
        },
        "humanLiteraryPreferenceMeasured": True,
        "mappingRevealed": False,
        "authority": {
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "memoryMutationPerformed": False,
            "admissionDecisionPerformed": False,
        },
    }
    result["recordDigest"] = digest_json(result)
    return result


def build_unblinded_summary(
    sealed_result: dict[str, Any],
    private_mapping: dict[str, Any],
) -> dict[str, Any]:
    _verify_digest(sealed_result, "recordDigest", "sealedResult")
    if sealed_result.get("schemaVersion") != SEALED_RESULT_VERSION or sealed_result.get("mappingRevealed") is not False:
        raise LiteraryReviewError("sealed result is not a valid still-blinded human review result")
    _verify_digest(private_mapping, "recordDigest", "privateMapping")
    if private_mapping.get("schemaVersion") != "hapa.mwp-035-private-blind-mapping.v1":
        raise LiteraryReviewError("private mapping schema is unsupported")
    mapping_rows = private_mapping.get("outputs")
    if not isinstance(mapping_rows, list):
        raise LiteraryReviewError("private mapping outputs must be a list")
    mapping = {item.get("blindOutputId"): item for item in mapping_rows if isinstance(item, dict)}
    review_ids = {
        row["blindOutputId"]
        for reviewer in sealed_result["reviewers"]
        for row in reviewer["reviews"]
    }
    if set(mapping) != review_ids:
        raise LiteraryReviewError("private mapping does not exactly cover the sealed review outputs")
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for reviewer in sealed_result["reviewers"]:
        for review in reviewer["reviews"]:
            source = mapping[review["blindOutputId"]]
            grouped[(source["candidateId"], source["condition"], source["split"])].append(review)
    aggregates = []
    for (candidate, condition, split), rows in sorted(grouped.items()):
        scored = [row for row in rows if not row["abstain"]]
        aggregates.append({
            "candidateId": candidate,
            "condition": condition,
            "split": split,
            "reviewCount": len(rows),
            "scoredReviewCount": len(scored),
            "abstentionCount": len(rows) - len(scored),
            "meanScores": {
                dimension: round(sum(row["scores"][dimension] for row in scored) / len(scored), 6) if scored else None
                for dimension in DIMENSIONS
            },
        })
    result = {
        "schemaVersion": UNBLINDED_RESULT_VERSION,
        "createdAt": sealed_result["createdAt"],
        "sealedHumanReviewResultDigest": sealed_result["recordDigest"],
        "privateMappingDigest": private_mapping["recordDigest"],
        "mappingRevealed": True,
        "aggregates": aggregates,
        "admissionBoundary": "These human scores inform MWP-036; they do not admit a model, accept prose, mutate canon, or mutate memory.",
    }
    result["recordDigest"] = digest_json(result)
    return result
