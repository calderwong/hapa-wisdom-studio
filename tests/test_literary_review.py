from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.creative_ablation import digest_json
from hapa_wisdom_studio.literary_review import (
    DIMENSIONS,
    LiteraryReviewError,
    build_unblinded_summary,
    build_worksheet,
    seal_blind_reviews,
    validate_completed_worksheet,
)


def seal(document: dict, field: str = "recordDigest") -> dict:
    result = copy.deepcopy(document)
    result.pop(field, None)
    result[field] = digest_json(result)
    return result


def fixtures() -> tuple[dict, dict, dict]:
    blind = seal({
        "schemaVersion": "hapa.mwp-035-blind-output-set.v1",
        "createdAt": "2026-09-20T00:00:00Z",
        "outputCount": 2,
        "contexts": {"ctx": {"task": "Continue.", "reviewScope": "Whole paragraph."}},
        "outputs": [
            {"blindOutputId": "out-a", "evaluationContextId": "ctx", "prose": "A consequence followed.", "causalChain": {}, "literaryScores": None, "reviewerNotes": None},
            {"blindOutputId": "out-b", "evaluationContextId": "ctx", "prose": "A different consequence followed.", "causalChain": {}, "literaryScores": None, "reviewerNotes": None},
        ],
        "hiddenFromReviewers": ["candidate", "condition"],
    })
    rubric = {
        "dimensions": list(DIMENSIONS),
        "scale": {"minimum": 1, "maximum": 5},
        "instructions": ["Judge independently.", "Abstain if insufficient."],
    }
    packet = seal({
        "schemaVersion": "hapa.mwp-035-sealed-literary-review-packet.v1",
        "createdAt": "2026-09-20T00:00:00Z",
        "blindOutputSetDigest": blind["recordDigest"],
        "reviewers": [
            {"reviewerSeatId": "human:blind-literary-reviewer-a", "sealed": False, "status": "awaiting-human-review", "scores": None},
            {"reviewerSeatId": "human:blind-literary-reviewer-b", "sealed": False, "status": "awaiting-human-review", "scores": None},
        ],
        "rubric": rubric,
        "interRaterAgreement": None,
        "humanLiteraryPreferenceMeasured": False,
    })
    mapping = seal({
        "schemaVersion": "hapa.mwp-035-private-blind-mapping.v1",
        "createdAt": "2026-09-20T00:00:00Z",
        "outputs": [
            {"blindOutputId": "out-a", "candidateId": "candidate-one", "providerId": "provider", "modelId": "model", "split": "holdout", "condition": "card-guided", "seed": 43, "requestDigest": "a", "resultDigest": "b"},
            {"blindOutputId": "out-b", "candidateId": "candidate-two", "providerId": "provider", "modelId": "model", "split": "holdout", "condition": "no-card", "seed": 43, "requestDigest": "c", "resultDigest": "d"},
        ],
    })
    return blind, packet, mapping


def completed(worksheet: dict, value: int, timestamp: str) -> dict:
    result = copy.deepcopy(worksheet)
    result["attestation"] = {
        "independentHuman": True,
        "blindMappingNotViewed": True,
        "literaryJudgmentWasHumanAuthored": True,
    }
    for row in result["reviews"]:
        row["scores"] = {dimension: value for dimension in DIMENSIONS}
        row["notes"] = f"Human rationale at score {value}."
    result["sealed"] = True
    result["sealedAt"] = timestamp
    return seal(result)


class LiteraryReviewTests(unittest.TestCase):
    def test_prepared_worksheet_is_blind_incomplete_and_digest_bound(self) -> None:
        blind, packet, _ = fixtures()
        worksheet = build_worksheet(blind, packet, "human:blind-literary-reviewer-a")
        rendered = str(worksheet)
        self.assertNotIn("candidate-one", rendered)
        self.assertFalse(worksheet["sealed"])
        self.assertTrue(all(value is None for value in worksheet["reviews"][0]["scores"].values()))
        with self.assertRaises(LiteraryReviewError):
            validate_completed_worksheet(worksheet, blind, packet)

    def test_tampering_missing_attestation_and_duplicate_seat_fail_closed(self) -> None:
        blind, packet, _ = fixtures()
        a = completed(build_worksheet(blind, packet, packet["reviewers"][0]["reviewerSeatId"]), 4, "2026-09-20T10:00:00Z")
        tampered = copy.deepcopy(a)
        tampered["reviews"][0]["scores"]["causality"] = 5
        with self.assertRaises(LiteraryReviewError):
            validate_completed_worksheet(tampered, blind, packet)
        unattested = copy.deepcopy(a)
        unattested["attestation"]["independentHuman"] = False
        unattested = seal(unattested)
        with self.assertRaises(LiteraryReviewError):
            validate_completed_worksheet(unattested, blind, packet)
        with self.assertRaises(LiteraryReviewError):
            seal_blind_reviews(blind, packet, [a, a])

    def test_two_human_reviews_seal_before_private_unblinding(self) -> None:
        blind, packet, mapping = fixtures()
        a = completed(build_worksheet(blind, packet, packet["reviewers"][0]["reviewerSeatId"]), 4, "2026-09-20T10:00:00Z")
        b = completed(build_worksheet(blind, packet, packet["reviewers"][1]["reviewerSeatId"]), 3, "2026-09-20T11:00:00Z")
        sealed = seal_blind_reviews(blind, packet, [a, b])
        self.assertTrue(sealed["humanLiteraryPreferenceMeasured"])
        self.assertFalse(sealed["mappingRevealed"])
        self.assertNotIn("candidate-one", str(sealed))
        self.assertEqual(sealed["interRaterAgreement"]["pooledPairedRatingCount"], 12)
        private = build_unblinded_summary(sealed, mapping)
        self.assertTrue(private["mappingRevealed"])
        self.assertEqual({item["candidateId"] for item in private["aggregates"]}, {"candidate-one", "candidate-two"})
        self.assertIn("do not admit", private["admissionBoundary"])

    def test_abstention_requires_uncertainty_and_never_invents_scores(self) -> None:
        blind, packet, _ = fixtures()
        worksheet = completed(build_worksheet(blind, packet, packet["reviewers"][0]["reviewerSeatId"]), 4, "2026-09-20T10:00:00Z")
        worksheet["reviews"][0]["abstain"] = True
        worksheet["reviews"][0]["scores"] = {dimension: None for dimension in DIMENSIONS}
        worksheet["reviews"][0]["notes"] = None
        worksheet["reviews"][0]["uncertainty"] = "The context is insufficient."
        worksheet = seal(worksheet)
        checked = validate_completed_worksheet(worksheet, blind, packet)
        self.assertTrue(checked["reviews"][0]["abstain"])


if __name__ == "__main__":
    unittest.main()
