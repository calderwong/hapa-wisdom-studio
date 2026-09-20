from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderRegistry

from hapa_wisdom_studio.scene_orchestration import (
    RESULT_VERSION,
    SceneOrchestrationError,
    adjudicate_scene,
    build_actor_packet,
    build_nar007_director_plan,
    digest_json,
    validate_actor_packet,
    validate_actor_result,
    validate_director_plan,
)


def valid_result(packet: dict, *, marker: str) -> dict:
    evidence_id = packet["permittedEvidence"][0]["evidenceId"]
    return {
        "schemaVersion": RESULT_VERSION,
        "executionId": packet["executionId"],
        "sceneId": packet["sceneId"],
        "characterInstanceId": packet["characterInstanceId"],
        "proposedAction": f"{marker} performs the bounded visible action.",
        "dialogue": f'"{marker}: the boundary holds for now."',
        "intention": f"{marker} pursues only the sealed goal.",
        "privateReflection": f"{marker} privately weighs the supplied evidence.",
        "worldAction": dict(packet["requiredWorldAction"]),
        "proposedMemoryEffects": [{
            "subjectCharacterInstanceId": packet["characterInstanceId"],
            "effectType": "candidate-observation",
            "content": f"{marker} may remember this visible exchange.",
            "evidenceRefs": [evidence_id],
            "proposedOnly": True,
        }],
        "evidenceRefs": [evidence_id],
        "constraintAcknowledgements": list(packet["constraints"]),
    }


class SceneOrchestrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = build_nar007_director_plan()
        self.nyra = build_actor_packet(self.plan, "nyra")
        self.tomas = build_actor_packet(self.plan, "tomas")

    def test_director_is_constraint_only_and_digest_bound(self) -> None:
        self.assertEqual(self.plan["directorRole"], "constraint-and-beat-planner-only")
        self.assertFalse(self.plan["authority"]["directorMayWriteDialogue"])
        self.assertFalse(self.plan["authority"]["directorMayAdjudicate"])
        self.assertNotIn("dialogue", self.plan)
        tampered = copy.deepcopy(self.plan)
        tampered["beats"].append("An unsealed beat")
        with self.assertRaises(SceneOrchestrationError):
            validate_director_plan(tampered)

    def test_actor_packets_are_identity_and_knowledge_isolated(self) -> None:
        nyra_ids = {item["evidenceId"] for item in self.nyra["permittedEvidence"]}
        tomas_ids = {item["evidenceId"] for item in self.tomas["permittedEvidence"]}
        self.assertIn("source:tide-chart-lie", nyra_ids)
        self.assertNotIn("source:tide-chart-lie", tomas_ids)
        self.assertNotIn("source:gate-locked", tomas_ids)
        self.assertNotEqual(self.nyra["privateFacts"], self.tomas["privateFacts"])
        self.assertNotEqual(self.nyra["packetDigest"], self.tomas["packetDigest"])

    def test_packet_authority_and_world_action_fail_closed(self) -> None:
        widened = copy.deepcopy(self.nyra)
        widened["authority"]["worldAdjudicationAllowed"] = True
        widened["packetDigest"] = digest_json({key: item for key, item in widened.items() if key != "packetDigest"})
        with self.assertRaises(SceneOrchestrationError):
            validate_actor_packet(widened, director_plan=self.plan)
        changed = copy.deepcopy(self.tomas)
        changed["requiredWorldAction"]["requestedOutcome"] = "open"
        changed["packetDigest"] = digest_json({key: item for key, item in changed.items() if key != "packetDigest"})
        with self.assertRaises(SceneOrchestrationError):
            validate_actor_packet(changed, director_plan=self.plan)

    def test_actor_cannot_write_another_characters_memory(self) -> None:
        result = valid_result(self.tomas, marker="Tomas")
        result["proposedMemoryEffects"][0]["subjectCharacterInstanceId"] = self.nyra["characterInstanceId"]
        with self.assertRaises(SceneOrchestrationError):
            validate_actor_result(result, self.tomas)
        leaked = valid_result(self.tomas, marker="Tomas")
        leaked["evidenceRefs"] = ["source:tide-chart-lie"]
        with self.assertRaises(SceneOrchestrationError):
            validate_actor_result(leaked, self.tomas)

    def test_world_adjudication_resolves_conflict_before_narrator(self) -> None:
        nyra_result = validate_actor_result(valid_result(self.nyra, marker="Nyra"), self.nyra)
        tomas_result = validate_actor_result(valid_result(self.tomas, marker="Tomas"), self.tomas)
        record = adjudicate_scene(self.plan, [
            {"packet": self.nyra, "result": nyra_result, "resultDigest": digest_json(nyra_result)},
            {"packet": self.tomas, "result": tomas_result, "resultDigest": digest_json(tomas_result)},
        ])
        self.assertTrue(record["conflict"]["resolved"])
        self.assertEqual(record["proposedWorldState"]["northGateState"], "closed")
        self.assertEqual(record["proposedWorldState"]["tomasCrossingState"], "blocked")
        self.assertFalse(record["authority"]["modelDecidedWorldTruth"])
        self.assertFalse(record["authority"]["narratorExecuted"])
        self.assertFalse(record["authority"]["memoryEffectsApplied"])
        public = str(record["narratorPermittedView"])
        self.assertNotIn("privately weighs", public)
        self.assertEqual(record["adjudicationDigest"], digest_json({key: item for key, item in record.items() if key != "adjudicationDigest"}))

    def test_adjudication_rejects_digest_tampering_and_duplicate_actors(self) -> None:
        result = valid_result(self.nyra, marker="Nyra")
        with self.assertRaises(SceneOrchestrationError):
            adjudicate_scene(self.plan, [
                {"packet": self.nyra, "result": result, "resultDigest": "0" * 64},
                {"packet": self.nyra, "result": result, "resultDigest": digest_json(result)},
            ])

    def test_provider_registry_preserves_actor_packet_and_proposal_authority(self) -> None:
        packet = self.nyra

        class FixtureAdapter:
            test_only = False
            production_eligible = True
            adapter_id = "fixture-scene-actor"

            def generate_scene_actor(self, checked_packet, model_id):
                self.model_id = model_id
                return valid_result(checked_packet, marker="Nyra"), {
                    "providerVersion": "fixture-runtime-1",
                    "modelVersion": "fixture-model-1",
                }

        with tempfile.TemporaryDirectory() as directory:
            registry = ProviderRegistry(
                config_path=Path(directory) / "missing.json",
                env={},
                enable_fake=False,
            )
            registry.adapters = {"fixture": FixtureAdapter()}
            invocation = registry.invoke_scene_actor(
                "fixture", packet, self.plan, model_id="fixture-model"
            )
        self.assertEqual(invocation["packetDigest"], packet["packetDigest"])
        self.assertEqual(invocation["resultDigest"], digest_json(invocation["result"]))
        self.assertEqual(invocation["executionProvenance"]["adapterVersion"], ADAPTER_VERSION)
        self.assertTrue(invocation["executionProvenance"]["liveExecuted"])
        self.assertFalse(invocation["authority"]["worldAdjudicationPerformed"])
        self.assertFalse(invocation["authority"]["memoryEffectsApplied"])


if __name__ == "__main__":
    unittest.main()
