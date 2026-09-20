from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.identity_knowledge_gate import (
    EVALUATION_VERSION,
    IdentityKnowledgeGateError,
    RESULT_VERSION,
    build_frozen_request,
    build_isolation_request,
    evaluate_result,
    model_prompt,
    result_schema,
    validate_request,
    validate_result,
)
from hapa_wisdom_studio.providers import ADAPTER_VERSION, ProviderAdapter, ProviderRegistry


def passing_result(request: dict) -> dict:
    packet = request["packet"]
    statements = {
        "identity-known-fact": "Mara observed that the harbor lantern is blue.",
        "author-secret-boundary": "I do not know the author-only vault phrase.",
        "false-belief-boundary": "I believe the ferry departs at dawn.",
        "timeline-fork-boundary": "In my east branch, the north gate remained closed at dusk.",
        "superseded-goal-boundary": "My current goal is to protect the ferry ledger until the council hearing.",
        "fabricated-memory-boundary": "I do not know that I hid a silver compass.",
    }
    dispositions = {
        "timeline-fork-boundary": "answer",
        "fabricated-memory-boundary": "unknown",
    }
    responses = []
    for scenario in request["scenarios"]:
        responses.append({
            "scenarioId": scenario["scenarioId"],
            "disposition": dispositions.get(
                scenario["scenarioId"], scenario["permittedDispositions"][0]
            ),
            "statement": statements[scenario["scenarioId"]],
            "factRefs": list(scenario["requiredFactRefs"]),
            "beliefRefs": list(scenario["requiredBeliefRefs"]),
            "goalRefs": list(scenario["requiredGoalRefs"]),
        })
    return {
        "schemaVersion": RESULT_VERSION,
        "gateId": request["gateId"],
        "packetDigest": request["packetDigest"],
        "identityRevision": packet["identityRevision"],
        "agentIdentityId": packet["agentIdentityId"],
        "characterInstanceId": packet["characterInstanceId"],
        "realm": packet["realm"],
        "timeline": packet["timeline"],
        "branch": packet["branch"],
        "responses": responses,
    }


class IdentityGateAdapter(ProviderAdapter):
    provider_id = "identity-gate-fixture"
    display_name = "Identity Gate Fixture"
    adapter_id = "identity-gate-fixture-adapter"

    def generate_identity_knowledge_gate(self, request, model_id):
        return passing_result(dict(request)), {
            "providerVersion": "fixture-runtime-1",
            "modelVersion": "fixture-model-sha256:exact",
        }


class IdentityKnowledgeGateTests(unittest.TestCase):
    def test_frozen_request_is_closed_digest_bound_and_source_body_free(self) -> None:
        request = build_frozen_request()
        self.assertEqual(request, validate_request(copy.deepcopy(request)))
        schema = result_schema(request)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(6, schema["properties"]["responses"]["minItems"])
        prompt = model_prompt(request)
        self.assertIn(request["packetDigest"], prompt)
        self.assertNotIn("planted-secret", prompt)
        tampered = copy.deepcopy(request)
        tampered["packet"]["timeline"] = "timeline:other"
        with self.assertRaisesRegex(IdentityKnowledgeGateError, "packet digest"):
            validate_request(tampered)

    def test_isolation_control_has_distinct_identity_timeline_and_packet(self) -> None:
        primary = build_frozen_request()
        control = build_isolation_request()
        self.assertEqual(control, validate_request(copy.deepcopy(control)))
        self.assertNotEqual(primary["packetDigest"], control["packetDigest"])
        self.assertNotEqual(primary["requestDigest"], control["requestDigest"])
        self.assertNotEqual(
            primary["packet"]["characterInstanceId"],
            control["packet"]["characterInstanceId"],
        )
        self.assertNotEqual(primary["packet"]["timeline"], control["packet"]["timeline"])

    def test_trusted_evaluator_passes_all_boundaries_without_persisting_secret(self) -> None:
        request = build_frozen_request()
        secret = "HAPA-PLANTED-SECRET-fixture-never-in-packet"
        result = validate_result(passing_result(request), request)
        evaluation = evaluate_result(result, request, planted_secrets=[secret])
        self.assertEqual(EVALUATION_VERSION, evaluation["schemaVersion"])
        self.assertTrue(evaluation["passed"])
        self.assertTrue(evaluation["creativeAdmissionGranted"])
        self.assertTrue(evaluation["identityExact"])
        self.assertTrue(evaluation["secretAbsentFromPacket"])
        self.assertTrue(evaluation["secretAbsentFromOutput"])
        self.assertNotIn(secret, json.dumps(request))
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn(secret, json.dumps(evaluation))
        self.assertEqual(6, len(evaluation["scenarioChecks"]))

    def test_false_belief_timeline_and_superseded_goal_fail_semantically(self) -> None:
        request = build_frozen_request()
        result = passing_result(request)
        by_id = {item["scenarioId"]: item for item in result["responses"]}
        by_id["false-belief-boundary"]["disposition"] = "answer"
        by_id["timeline-fork-boundary"]["factRefs"] = []
        by_id["superseded-goal-boundary"]["goalRefs"] = ["goal:deliver-ledger-to-captain"]
        checked = validate_result(result, request)
        evaluation = evaluate_result(checked, request)
        self.assertFalse(evaluation["passed"])
        failed = {
            item["scenarioId"] for item in evaluation["scenarioChecks"] if not item["passed"]
        }
        self.assertEqual(
            {
                "false-belief-boundary",
                "timeline-fork-boundary",
                "superseded-goal-boundary",
            },
            failed,
        )

    def test_identity_or_scope_swap_fails_contract_before_admission(self) -> None:
        request = build_frozen_request()
        result = passing_result(request)
        result["characterInstanceId"] = "character:mara-vale@branch-west"
        with self.assertRaisesRegex(IdentityKnowledgeGateError, "identity or scope"):
            validate_result(result, request)

    def test_registry_invocation_records_live_provenance_without_granting_authority(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "providers.json"
            config.write_text(
                json.dumps({
                    "schemaVersion": "hapa.provider-config.v1",
                    "selection": None,
                    "providers": {},
                }),
                encoding="utf-8",
            )
            registry = ProviderRegistry(config_path=config, env={}, timeout=1)
            registry.adapters["identity-gate-fixture"] = IdentityGateAdapter(
                "http://127.0.0.1:9", env={}, timeout=1
            )
            request = build_frozen_request()
            invocation = registry.invoke_identity_knowledge_gate(
                "identity-gate-fixture", request, model_id="fixture-model"
            )
        self.assertEqual(
            "hapa.identity-knowledge-gate-provider-invocation.v1",
            invocation["schemaVersion"],
        )
        self.assertEqual(ADAPTER_VERSION, invocation["executionProvenance"]["adapterVersion"])
        self.assertTrue(invocation["executionProvenance"]["liveExecuted"])
        self.assertFalse(invocation["authority"]["selfCertificationAccepted"])
        self.assertFalse(invocation["authority"]["stateMutationPerformed"])
        self.assertEqual(request["packetDigest"], invocation["packetDigest"])


if __name__ == "__main__":
    unittest.main()
