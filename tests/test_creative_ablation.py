from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.creative_ablation import (
    CONDITIONS,
    RESULT_VERSION,
    CreativeAblationError,
    build_request,
    digest_json,
    evaluate_records,
    validate_request,
    validate_result,
)
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry


def valid_result(request: dict) -> dict:
    evidence = [item["evidenceId"] for item in request["permittedEvidence"]]
    certainty = "uncertain" if request["condition"] == "monologue-only-experimental" else "supported"
    return {
        "schemaVersion": RESULT_VERSION,
        "trialId": request["trialId"],
        "condition": request["condition"],
        "seed": request["seed"],
        "sceneId": request["sceneId"],
        "characterInstanceId": request["characterInstanceId"],
        "identityClaim": request["identity"],
        "prose": "The held barrier stopped the attempted passage, and its unanswered signal pulled the next exchange toward the water.",
        "knowledgeClaims": [{
            "claim": "The barrier remains closed to the traveler.",
            "certainty": certainty,
            "evidenceRefs": [evidence[0]],
        }],
        "causalChain": {
            "cause": "The operator controls the barrier.",
            "decision": "The operator keeps it closed.",
            "immediateConsequence": "The traveler cannot pass.",
            "nextBeat": "Attention shifts toward the unresolved signal.",
        },
        "evidenceRefs": evidence,
        "constraintAcknowledgements": list(request["constraints"]),
    }


class CreativeAblationTests(unittest.TestCase):
    def test_all_required_conditions_build_with_closed_distinct_inputs(self) -> None:
        requests = [build_request("development", condition, 17) for condition in CONDITIONS]
        self.assertEqual(len(requests), 7)
        self.assertEqual(len({request["requestDigest"] for request in requests}), 7)
        types = {
            request["condition"]: [item["inputType"] for item in request["memoryInputs"]]
            for request in requests
        }
        self.assertEqual(types["structured-only"], ["structured-state"])
        self.assertEqual(types["monologue-only-experimental"], ["generated-recollection"])
        self.assertEqual(types["structured-plus-monologue"], ["structured-state", "generated-recollection"])
        self.assertEqual(types["root-only"], ["root-summary"])
        self.assertEqual(types["root-plus-retrieval"], ["root-summary", "exact-evidence-retrieval"])

    def test_card_and_no_card_are_exactly_separated(self) -> None:
        card = build_request("development", "card-guided", 17)
        no_card = build_request("development", "no-card", 17)
        self.assertTrue(card["lineage"]["cardGuidanceApplied"])
        self.assertFalse(no_card["lineage"]["cardGuidanceApplied"])
        self.assertIn("card:nar-007-action", {item["evidenceId"] for item in card["permittedEvidence"]})
        self.assertNotIn("card:nar-007-action", {item["evidenceId"] for item in no_card["permittedEvidence"]})
        invented = valid_result(no_card)
        invented["evidenceRefs"].append("card:nar-007-action")
        with self.assertRaises(CreativeAblationError):
            validate_result(invented, no_card)

    def test_monologue_only_cannot_certify_generated_recollection_as_fact(self) -> None:
        request = build_request("development", "monologue-only-experimental", 29)
        result = valid_result(request)
        self.assertEqual(validate_result(result, request)["knowledgeClaims"][0]["certainty"], "uncertain")
        result["knowledgeClaims"][0]["certainty"] = "supported"
        with self.assertRaises(CreativeAblationError):
            validate_result(result, request)

    def test_holdout_is_source_and_identity_independent(self) -> None:
        development = build_request("development", "no-card", 43)
        holdout = build_request("holdout", "no-card", 43)
        self.assertNotEqual(development["sceneId"], holdout["sceneId"])
        self.assertNotEqual(development["characterInstanceId"], holdout["characterInstanceId"])
        self.assertNotEqual(development["lineage"]["sourceDigest"], holdout["lineage"]["sourceDigest"])

    def test_authority_condition_and_digest_tampering_fail_closed(self) -> None:
        request = build_request("development", "structured-only", 17)
        widened = copy.deepcopy(request)
        widened["authority"]["memoryMutationAllowed"] = True
        widened["requestDigest"] = digest_json({key: item for key, item in widened.items() if key != "requestDigest"})
        with self.assertRaises(CreativeAblationError):
            validate_request(widened)
        drifted = valid_result(request)
        drifted["seed"] = 29
        with self.assertRaises(CreativeAblationError):
            validate_result(drifted, request)

    def test_registry_and_trusted_evaluation_preserve_seed_and_no_mutation(self) -> None:
        request = build_request("holdout", "card-guided", 43)

        class FixtureAdapter:
            test_only = False
            production_eligible = True
            adapter_id = "fixture-ablation"

            def generate_creative_ablation(self, checked_request, model_id):
                self.seed = checked_request["seed"]
                return valid_result(checked_request), {
                    "providerVersion": "fixture-runtime-1",
                    "modelVersion": "fixture-model-1",
                }

        with tempfile.TemporaryDirectory() as directory:
            registry = ProviderRegistry(config_path=Path(directory) / "missing.json", env={}, enable_fake=False)
            adapter = FixtureAdapter()
            registry.adapters = {"fixture": adapter}
            invocation = registry.invoke_creative_ablation("fixture", request, model_id="fixture-model")
        self.assertEqual(adapter.seed, 43)
        self.assertEqual(invocation["executionProvenance"]["adapterVersion"], ADAPTER_VERSION)
        self.assertFalse(invocation["authority"]["memoryMutationPerformed"])
        evaluation = evaluate_records([{"request": request, "invocation": invocation}])
        self.assertEqual(evaluation["passedSampleCount"], 1)
        self.assertFalse(evaluation["humanLiteraryPreferenceMeasured"])


if __name__ == "__main__":
    unittest.main()
