from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry
from hapa_wisdom_studio.scene_narration import (
    RESULT_VERSION,
    SceneNarrationError,
    build_narrator_request,
    digest_json,
    validate_narrator_request,
    validate_result,
)
from hapa_wisdom_studio.scene_orchestration import (
    RESULT_VERSION as ACTOR_RESULT_VERSION,
    adjudicate_scene,
    build_actor_packet,
    build_nar007_director_plan,
)


def actor_result(packet: dict, marker: str) -> dict:
    evidence_id = packet["permittedEvidence"][0]["evidenceId"]
    return {
        "schemaVersion": ACTOR_RESULT_VERSION,
        "executionId": packet["executionId"],
        "sceneId": packet["sceneId"],
        "characterInstanceId": packet["characterInstanceId"],
        "proposedAction": f"{marker} makes the visible move.",
        "dialogue": f'"{marker} speaks in public."',
        "intention": f"{marker} follows the sealed goal.",
        "privateReflection": f"SECRET PRIVATE REFLECTION FOR {marker}",
        "worldAction": dict(packet["requiredWorldAction"]),
        "proposedMemoryEffects": [{
            "subjectCharacterInstanceId": packet["characterInstanceId"],
            "effectType": "candidate-observation",
            "content": f"{marker} may remember the exchange.",
            "evidenceRefs": [evidence_id],
            "proposedOnly": True,
        }],
        "evidenceRefs": [evidence_id],
        "constraintAcknowledgements": list(packet["constraints"]),
    }


def narrator_result(request: dict) -> dict:
    evidence_refs = [item["evidenceId"] for item in request["permittedEvidence"]]
    return {
        "schemaVersion": RESULT_VERSION,
        "executionId": request["executionId"],
        "sceneId": request["sceneId"],
        "variant": request["variant"],
        "prose": "Nyra held the north gate shut, and Tomas stopped at its iron edge while the bell's unanswered note faded into the fog.",
        "causalChain": {
            "cause": "Nyra controls the key and the gate remains closed.",
            "decision": "Nyra holds the gate closed.",
            "immediateConsequence": "Tomas cannot cross.",
            "nextSceneHook": "The unresolved bell draws their attention toward the next exchange.",
        },
        "evidenceRefs": evidence_refs,
        "actorResultDigests": list(request["inputActorResultDigests"]),
        "adjudicationDigest": request["adjudicationDigest"],
        "constraintAcknowledgements": list(request["constraints"]),
        "preserveAssessments": {
            f"preserve-{index:02d}": {"instruction": instruction, "met": True, "explanation": "The proposed paragraph preserves this boundary."}
            for index, instruction in enumerate(request["preserveContract"], start=1)
        },
        "successAssessments": {
            f"success-{index:02d}": {"instruction": instruction, "met": True, "explanation": "The proposed causal chain satisfies this check."}
            for index, instruction in enumerate(request["successContract"], start=1)
        },
    }


class SceneNarrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = build_nar007_director_plan()
        self.nyra = build_actor_packet(self.plan, "nyra")
        self.tomas = build_actor_packet(self.plan, "tomas")
        nyra_result = actor_result(self.nyra, "Nyra")
        tomas_result = actor_result(self.tomas, "Tomas")
        self.adjudication = adjudicate_scene(self.plan, [
            {"packet": self.nyra, "result": nyra_result, "resultDigest": digest_json(nyra_result)},
            {"packet": self.tomas, "result": tomas_result, "resultDigest": digest_json(tomas_result)},
        ])

    def test_narrator_receives_only_adjudicated_public_view(self) -> None:
        request = build_narrator_request(self.plan, self.adjudication, "neutral-composition")
        serialized = str(request)
        self.assertNotIn("SECRET PRIVATE REFLECTION", serialized)
        self.assertNotIn("privateFacts", serialized)
        self.assertFalse(request["lineage"]["cardGuidanceApplied"])
        self.assertNotIn("card:nar-007-action", {item["evidenceId"] for item in request["permittedEvidence"]})

    def test_enhancement_binds_exact_card_preserve_and_success_lineage(self) -> None:
        request = build_narrator_request(self.plan, self.adjudication, "nar-007-enhancement")
        self.assertTrue(request["lineage"]["cardGuidanceApplied"])
        self.assertEqual(request["lineage"]["cardId"], "NAR-007")
        self.assertEqual(len(request["lineage"]["cardRunDigest"]), 64)
        self.assertIn("card:nar-007-action", {item["evidenceId"] for item in request["permittedEvidence"]})
        result = validate_result(narrator_result(request), request)
        self.assertEqual(result["causalChain"]["immediateConsequence"], "Tomas cannot cross.")

    def test_narrator_request_rejects_private_view_or_authority_widening(self) -> None:
        request = build_narrator_request(self.plan, self.adjudication, "neutral-composition")
        leaked = copy.deepcopy(request)
        leaked["permittedActorOutputs"][0]["privateReflection"] = "leak"
        leaked["requestDigest"] = digest_json({key: item for key, item in leaked.items() if key != "requestDigest"})
        with self.assertRaises(SceneNarrationError):
            validate_narrator_request(leaked, director_plan=self.plan, adjudication=self.adjudication)
        widened = copy.deepcopy(request)
        widened["authority"]["canonMutationAllowed"] = True
        widened["requestDigest"] = digest_json({key: item for key, item in widened.items() if key != "requestDigest"})
        with self.assertRaises(SceneNarrationError):
            validate_narrator_request(widened, director_plan=self.plan, adjudication=self.adjudication)

    def test_enhancement_requires_card_evidence_and_exact_upstream_digests(self) -> None:
        request = build_narrator_request(self.plan, self.adjudication, "nar-007-enhancement")
        missing = narrator_result(request)
        missing["evidenceRefs"].remove("card:nar-007-action")
        with self.assertRaises(SceneNarrationError):
            validate_result(missing, request)
        drifted = narrator_result(request)
        drifted["actorResultDigests"][0] = "0" * 64
        with self.assertRaises(SceneNarrationError):
            validate_result(drifted, request)

    def test_provider_registry_keeps_narrator_proposal_only(self) -> None:
        request = build_narrator_request(self.plan, self.adjudication, "nar-007-enhancement")

        class FixtureAdapter:
            test_only = False
            production_eligible = True
            adapter_id = "fixture-narrator"

            def generate_scene_narrator(self, checked_request, model_id):
                return narrator_result(checked_request), {
                    "providerVersion": "fixture-runtime-1",
                    "modelVersion": "fixture-model-1",
                }

        with tempfile.TemporaryDirectory() as directory:
            registry = ProviderRegistry(config_path=Path(directory) / "missing.json", env={}, enable_fake=False)
            registry.adapters = {"fixture": FixtureAdapter()}
            invocation = registry.invoke_scene_narrator(
                "fixture", request, self.plan, self.adjudication, model_id="fixture-model"
            )
        self.assertEqual(invocation["resultDigest"], digest_json(invocation["result"]))
        self.assertEqual(invocation["executionProvenance"]["adapterVersion"], ADAPTER_VERSION)
        self.assertFalse(invocation["authority"]["worldAdjudicationPerformed"])
        self.assertFalse(invocation["authority"]["memoryMutationPerformed"])
        self.assertFalse(invocation["authority"]["acceptedHeadMutationPerformed"])


if __name__ == "__main__":
    unittest.main()
