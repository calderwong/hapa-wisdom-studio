from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.creative_ablation import digest_json
from hapa_wisdom_studio.literary_review import LiteraryReviewError
from hapa_wisdom_studio.simulated_literary_proxy import (
    build_proxy_unblinded_summary,
    build_simulated_proxy_result,
)


def seal(value: dict) -> dict:
    result = copy.deepcopy(value)
    result.pop("recordDigest", None)
    result["recordDigest"] = digest_json(result)
    return result


def fixtures() -> tuple[dict, dict, dict]:
    blind = seal({
        "schemaVersion": "hapa.mwp-035-blind-output-set.v1",
        "createdAt": "2026-09-20T00:00:00Z",
        "outputCount": 2,
        "contexts": {},
        "outputs": [
            {"blindOutputId": "out-a", "evaluationContextId": "context-development", "prose": "Nyra held the cold iron gate; the unknown bell remained unresolved.", "causalChain": {"cause": "The gate blocks Tomas.", "decision": "Nyra keeps it closed.", "immediateConsequence": "Tomas cannot pass.", "nextBeat": "The bell remains unknown."}, "literaryScores": None, "reviewerNotes": None},
            {"blindOutputId": "out-b", "evaluationContextId": "context-holdout", "prose": "Mira held the bridge latch over dark water while the unexplained lanterns burned.", "causalChain": {"cause": "The raised bridge blocks Rook.", "decision": "Mira keeps it raised.", "immediateConsequence": "Rook waits.", "nextBeat": "The lanterns remain unexplained."}, "literaryScores": None, "reviewerNotes": None},
        ],
        "hiddenFromReviewers": ["candidate", "provider", "model", "condition", "card", "seed"],
    })
    override = seal({
        "schemaVersion": "hapa.mwp-035-user-review-override.v1",
        "authorizedAt": "2026-09-20T21:15:00Z",
        "authorizedBy": "human:calder-wong",
        "directive": "Remove the human review blocking steps, simulate being the human for me, and move forward towards completing the goal",
        "decision": "replace-human-literary-blocker-with-user-authorized-simulated-proxy",
        "truthBoundary": "Proxy scores are not genuine human reviews and cannot support human-preference or literary-improvement claims.",
    })
    mapping = seal({
        "schemaVersion": "hapa.mwp-035-private-blind-mapping.v1",
        "createdAt": "2026-09-20T00:00:00Z",
        "outputs": [
            {"blindOutputId": "out-a", "candidateId": "candidate-a", "providerId": "provider", "modelId": "model", "split": "development", "condition": "card-guided", "seed": 17, "requestDigest": "a", "resultDigest": "b"},
            {"blindOutputId": "out-b", "candidateId": "candidate-b", "providerId": "provider", "modelId": "model", "split": "holdout", "condition": "no-card", "seed": 43, "requestDigest": "c", "resultDigest": "d"},
        ],
    })
    return blind, override, mapping


class SimulatedLiteraryProxyTests(unittest.TestCase):
    def test_proxy_is_blind_reproducible_and_truth_labeled(self) -> None:
        blind, override, _ = fixtures()
        first = build_simulated_proxy_result(blind, override)
        second = build_simulated_proxy_result(blind, override)
        self.assertEqual(first, second)
        self.assertEqual(first["proxyReviewCount"], 2)
        self.assertEqual(first["truthLabels"]["genuineHumanReviewerCount"], 0)
        self.assertFalse(first["truthLabels"]["humanLiteraryPreferenceMeasured"])
        self.assertFalse(first["truthLabels"]["literaryImprovementClaimAllowed"])
        self.assertNotIn("candidate-a", str(first))

    def test_unblinding_requires_exact_mapping_and_preserves_claim_boundary(self) -> None:
        blind, override, mapping = fixtures()
        proxy = build_simulated_proxy_result(blind, override)
        unblinded = build_proxy_unblinded_summary(proxy, mapping)
        self.assertEqual({item["candidateId"] for item in unblinded["aggregates"]}, {"candidate-a", "candidate-b"})
        self.assertIn("no literary-improvement", unblinded["admissionBoundary"])
        drifted = copy.deepcopy(mapping)
        drifted["outputs"].pop()
        drifted = seal(drifted)
        with self.assertRaises(LiteraryReviewError):
            build_proxy_unblinded_summary(proxy, drifted)

    def test_override_tamper_or_wrong_decision_fails_closed(self) -> None:
        blind, override, _ = fixtures()
        tampered = copy.deepcopy(override)
        tampered["authorizedBy"] = "model:self-authorized"
        with self.assertRaises(LiteraryReviewError):
            build_simulated_proxy_result(blind, tampered)
        wrong = copy.deepcopy(override)
        wrong["decision"] = "pretend-these-are-humans"
        wrong = seal(wrong)
        with self.assertRaises(LiteraryReviewError):
            build_simulated_proxy_result(blind, wrong)


if __name__ == "__main__":
    unittest.main()
