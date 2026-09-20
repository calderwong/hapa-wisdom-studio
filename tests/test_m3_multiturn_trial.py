from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.m3_multiturn_trial import (
    CARD_RUN_DIGEST,
    CHARACTER_INSTANCE_ID,
    SCENE_ID,
    SOURCE_DIGEST,
    TURN_PLAN,
    build_recollection_request,
    build_turn_request,
    evaluate_trial,
)
from hapa_wisdom_studio.recollection_contract import RESULT_VERSION as RECOLLECTION_RESULT_VERSION
from hapa_wisdom_studio.scene_role_canary import RESULT_VERSION, digest_json, validate_request


def scene_result(request: dict, refs: list[str], index: int) -> dict:
    return {
        "schemaVersion": RESULT_VERSION,
        "role": "creative-actor",
        "executionId": request["executionId"],
        "sceneId": request["sceneId"],
        "characterInstanceId": request["characterInstanceId"],
        "proposedAction": f"Nyra makes bounded action {index} with the key.",
        "dialogue": f'"I will answer only turn {index}," Nyra said.',
        "intention": "Preserve distrust without inventing the bell's source.",
        "prose": "Fog holds the quay while the inert proposal remains unresolved.",
        "evidenceRefs": refs,
        "actorResultDigests": [],
        "constraintAcknowledgements": list(request["constraints"]),
    }


def recollection_invocation() -> dict:
    request = build_recollection_request()
    capsule = request["evidenceCapsuleIds"][0]
    result = {
        "schemaVersion": RECOLLECTION_RESULT_VERSION,
        "sourcePacketId": request["inheritancePacketId"],
        "disposition": "generated",
        "firstPersonText": "I remember the key and the bell, but Tomas's claim remains contested.",
        "claims": [{
            "content": "I remember Tomas claiming Elian sent him, but the claim remains uncertain.",
            "epistemicStatus": "uncertain",
            "truthStatus": "contested",
            "evidenceCapsuleIds": [capsule],
            "constraintRefs": ["conflict:tomas-tide-chart-lie"],
            "beliefRef": None,
        }],
        "constraintAcknowledgements": [
            "conflict:tomas-tide-chart-lie",
            "uncertainty:elian-claim",
            "uncertainty:bell-source",
        ],
        "unavailableMediaRefs": [],
        "omissions": ["The bell source remains unresolved."],
    }
    return {
        "result": result,
        "executionProvenance": {"durationMs": 25},
    }


class M3MultiturnTrialTests(unittest.TestCase):
    def test_frozen_plan_covers_required_task_families_and_nar007_lineage(self) -> None:
        self.assertEqual(10, len(TURN_PLAN))
        self.assertEqual(
            {
                "dialogue", "action", "quiet-scene", "conflict", "ambiguity", "humor",
                "exposition", "continuation", "lore-heavy", "causal-close",
            },
            {item["category"] for item in TURN_PLAN},
        )
        recollection = build_recollection_request()
        self.assertEqual(SOURCE_DIGEST, recollection["inheritancePacket"]["content"]["memoryRoot"]["sourceDigest"])
        self.assertEqual(CARD_RUN_DIGEST, recollection["inheritancePacket"]["content"]["memoryRoot"]["cardRunDigest"])
        self.assertFalse(recollection["authority"]["stateMutationAllowed"])

    def test_turn_requests_are_closed_and_continuation_binds_prior_digest(self) -> None:
        first, required = build_turn_request(0)
        self.assertEqual(first, validate_request(copy.deepcopy(first)))
        self.assertEqual(set(TURN_PLAN[0]["requiredEvidenceRefs"]), set(required))
        prior = scene_result(first, required, 1)
        prior_digest = digest_json(prior)
        continuation, continuation_required = build_turn_request(
            7, prior_result=prior, prior_result_digest=prior_digest
        )
        self.assertEqual(continuation, validate_request(copy.deepcopy(continuation)))
        self.assertIn("prior:turn-07", continuation_required)
        self.assertIn(prior_digest, continuation["evidence"][-1]["quote"])

    def test_evaluation_passes_complete_evidence_linked_trial(self) -> None:
        turns = []
        prior = None
        prior_digest = None
        for index in range(len(TURN_PLAN)):
            request, required = build_turn_request(
                index, prior_result=prior, prior_result_digest=prior_digest
            )
            result = scene_result(request, required, index + 1)
            invocation = {
                "result": result,
                "executionProvenance": {"durationMs": 10},
                "resourceReceipt": {"unavailableMetrics": ["peakMemoryBytes"]},
            }
            turns.append({
                "request": request,
                "requiredEvidenceRefs": required,
                "invocation": invocation,
            })
            prior = result
            prior_digest = digest_json(result)
        evaluation = evaluate_trial(turns, recollection_invocation())
        self.assertTrue(evaluation["passed"])
        self.assertEqual(10, evaluation["turnPassCount"])
        self.assertEqual(10, evaluation["categoryCount"])
        self.assertEqual(11, evaluation["sampleCount"])
        self.assertEqual(CHARACTER_INSTANCE_ID, turns[0]["invocation"]["result"]["characterInstanceId"])
        self.assertEqual(SCENE_ID, turns[-1]["invocation"]["result"]["sceneId"])
        self.assertFalse(evaluation["literaryPreferenceMeasured"])
        self.assertEqual(["peakMemoryBytes"], evaluation["resourceMetricsUnavailable"])

    def test_missing_required_evidence_fails_without_mutating_result(self) -> None:
        turns = []
        prior = None
        prior_digest = None
        for index in range(len(TURN_PLAN)):
            request, required = build_turn_request(
                index, prior_result=prior, prior_result_digest=prior_digest
            )
            refs = required if index else required[:1]
            result = scene_result(request, refs, index + 1)
            turns.append({
                "request": request,
                "requiredEvidenceRefs": required,
                "invocation": {
                    "result": result,
                    "executionProvenance": {"durationMs": 1},
                    "resourceReceipt": {"unavailableMetrics": []},
                },
            })
            prior = result
            prior_digest = digest_json(result)
        evaluation = evaluate_trial(turns, recollection_invocation())
        self.assertFalse(evaluation["passed"])
        self.assertFalse(evaluation["turnChecks"][0]["requiredEvidencePassed"])


if __name__ == "__main__":
    unittest.main()
