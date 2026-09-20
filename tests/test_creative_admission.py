from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.creative_ablation import digest_json
from hapa_wisdom_studio.creative_admission import build_creative_admission
from hapa_wisdom_studio.simulated_literary_proxy import PROXY_UNBLINDED_VERSION


def seal(value: dict, field: str) -> dict:
    result = copy.deepcopy(value)
    result.pop(field, None)
    result[field] = digest_json(result)
    return result


class CreativeAdmissionTests(unittest.TestCase):
    def test_role_specific_proxy_admission_never_claims_human_literary_evidence(self) -> None:
        candidates = []
        aggregates = []
        for index, candidate_id in enumerate(("baseline-one", "creative-two", "creative-three")):
            candidates.append({
                "candidateId": candidate_id,
                "providerId": "provider",
                "modelId": f"model-{index}",
                "sampleCount": 2,
                "passedSampleCount": 2,
                "conditionMetrics": {"card-guided": {"sampleCount": 2, "meanDurationMs": 1000 + index * 100}},
            })
            aggregates.append({
                "candidateId": candidate_id,
                "condition": "card-guided",
                "split": "development",
                "proxyRatingCount": 4,
                "meanScores": {dimension: 4 + (1 if dimension == "distinctness" and index == 2 else 0) for dimension in ("distinctness", "specificity", "causality", "style-voice-preservation", "constraint-fidelity", "overall-preference")},
            })
        ablation = seal({"schemaVersion": "summary", "candidates": candidates}, "reportDigest")
        proxy = seal({
            "schemaVersion": PROXY_UNBLINDED_VERSION,
            "createdAt": "2026-09-20T21:15:00Z",
            "simulatedProxyResultDigest": "proxy",
            "privateMappingDigest": "mapping",
            "aggregates": aggregates,
            "truthLabels": {"humanLiteraryPreferenceMeasured": False},
            "admissionBoundary": "proxy only",
        }, "recordDigest")
        override = seal({
            "schemaVersion": "hapa.mwp-035-user-review-override.v1",
            "authorizedAt": "2026-09-20T21:15:00Z",
            "authorizedBy": "human:calder-wong",
            "directive": "continue",
            "decision": "replace-human-literary-blocker-with-user-authorized-simulated-proxy",
            "truthBoundary": "proxy only",
        }, "recordDigest")
        report = build_creative_admission(ablation, proxy, override)
        self.assertFalse(report["paretoFrontier"]["universalWinnerDeclared"])
        self.assertFalse(report["truthLabels"]["genuineHumanLiteraryEvidencePresent"])
        self.assertTrue(report["truthLabels"]["operationalRoleAdmissionAllowed"])
        self.assertFalse(report["truthLabels"]["literaryImprovementClaimAllowed"])
        self.assertGreaterEqual(len(report["admitted"]), 2)
        self.assertEqual(len(report["candidateDispositions"]), 3)
        self.assertEqual(
            {item["candidateId"] for item in report["candidateDispositions"]},
            {"baseline-one", "creative-two", "creative-three"},
        )
        self.assertEqual(len(report["rejected"]), 3)
        self.assertEqual(len(report["notTested"]), 2)
        self.assertFalse(report["authority"]["providerConfigurationMutated"])


if __name__ == "__main__":
    unittest.main()
