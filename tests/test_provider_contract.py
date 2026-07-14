import copy
import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.provider_contract import (
    CONTRACT_VERSION,
    ProviderContractError,
    build_provider_request,
    provider_contract_document,
    validate_provider_response,
)


ROOT = Path(__file__).resolve().parent.parent


class ProviderContractTests(unittest.TestCase):
    def setUp(self):
        self.writing = "Mara made a promise. Then the gate opened without cause."
        self.quote = "Mara made a promise."
        self.prompt = {"id": "prompt:card-evaluator", "version": "1.0.0", "digest": digest_text("prompt-v1")}
        self.tool_policy = {"id": "policy:source-read-only", "version": "1.0.0", "digest": digest_text("policy-v1")}
        self.registry_binding = {
            "nodeId": "hapa-agent-registry-node",
            "eventSequence": 42,
            "recordDigest": digest_text("registry-record-v42"),
            "capability": {"id": "wisdom.card.reason", "version": "1.0.0"},
        }
        self.request = build_provider_request(
            mode="evaluate",
            context_packet={
                "schemaVersion": "hapa.writing-context-packet.v1",
                "projectId": "project-test",
                "manuscriptVersionId": "version-test",
                "evaluationUnitId": "unit-test",
                "unitType": "scene",
                "developmentStage": "draft",
                "writing": self.writing,
                "intentStatement": "Make the turn causal while preserving ambiguity.",
                "protectedInvariants": ["spare voice"],
                "changeBudget": "local",
                "truthLabels": {
                    "sourceText": ["writing"],
                    "authorIntent": ["intentStatement", "protectedInvariants"],
                    "readerObservation": [],
                    "agentInference": [],
                    "canonFact": [],
                    "hypothesis": [],
                },
            },
            card={
                "cardId": "NAR-009",
                "cardRevisionId": "revision-test",
                "role": "primary",
                "claim": "Scene turns should have source-supported causal bridges.",
                "activationWhen": "A scene turn feels uncaused.",
                "evaluationProtocol": "Trace setup, turn, and consequence through source spans.",
                "evidenceToExtract": ["causal setup", "consequence"],
                "scoreAnchors": {
                    "0": "No causal bridge is present.",
                    "2": "One bridge exists but remains weak or local.",
                    "4": "Multiple integrated bridges create clear consequence.",
                },
                "compareAgainst": "Adjacent turns in the same scene.",
                "boundedAdvice": "Clarify one causal bridge.",
                "successTest": "Readers identify why the gate opens.",
                "guardrails": ["Preserve ambiguity"],
            },
            registry_agent_id="agent-registry:red-reaper",
            role="card-advocate",
            executor_profile_id="hermes-profile:red-reaper-readonly",
            registry_binding=self.registry_binding,
            accepted_head_digest=digest_text(self.writing),
            prompt_template=self.prompt,
            tool_policy=self.tool_policy,
            requester_actor_id="human:test",
            allowed_tools=[{"id": "source-read", "version": "1.0.0", "sideEffects": "none"}],
            invocation_id="invocation-test",
        )
        self.response = {
            "schemaVersion": "hapa.avatar-provider-response.v1",
            "invocationId": "invocation-test",
            "status": "completed",
            "identity": {
                "registryAgentId": "agent-registry:red-reaper",
                "registryBinding": copy.deepcopy(self.registry_binding),
                "role": "card-advocate",
                "executorProfileId": "hermes-profile:red-reaper-readonly",
                "executorSessionId": "session-test",
            },
            "baseState": copy.deepcopy(self.request["baseState"]),
            "executionProvenance": {
                "providerId": "fake-test-provider",
                "providerVersion": "1.0.0",
                "adapterId": "fake-adapter-v1",
                "adapterVersion": "1.0.0",
                "modelId": "fixture-model",
                "modelVersion": "2026-07-12",
                "promptTemplate": copy.deepcopy(self.prompt),
                "toolPolicy": copy.deepcopy(self.tool_policy),
                "tools": [{"id": "source-read", "version": "1.0.0", "invocations": 1, "sideEffects": "none"}],
                "startedAt": "2026-07-13T04:00:00Z",
                "completedAt": "2026-07-13T04:00:01Z",
            },
            "result": {
                "applicable": True,
                "applicabilityRationale": "The passage contains a visible setup and turn.",
                "evidence": [{
                    "quote": self.quote,
                    "quoteDigest": digest_text(self.quote),
                    "startOffset": 0,
                    "endOffset": len(self.quote),
                    "sourceDigest": digest_text(self.writing),
                    "truthStatus": "source-text",
                }],
                "counterevidence": [],
                "score": {
                    "value": 2,
                    "anchorText": "One bridge exists but remains weak or local.",
                    "rationale": "One local causal turn is visible, while adjacent context remains unknown.",
                    "comparison": "The visible turn is weaker than the stated adjacent-turn baseline.",
                },
                "confidence": 0.72,
                "diagnosis": "The visible turn lacks a source-supported causal bridge.",
                "alternativeExplanations": ["The bridge may appear in adjacent context."],
                "action": {"kind": "revision-proposal", "summary": "Add one bounded causal bridge.", "target": "unit-test", "bounded": True},
                "preserve": ["spare voice"],
                "preserveNote": "Keep the spare voice and the unexplained wider mystery.",
                "successTest": {"method": "blind comparison", "criterion": "Readers identify why the gate opens without added exposition."},
                "guardrailChecks": [{"guardrail": "Preserve ambiguity", "status": "pass", "rationale": "The proposal clarifies only the local bridge."}],
            },
            "authority": {
                "outputDisposition": "proposal-only",
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def test_contract_and_schemas_are_machine_readable(self):
        document = provider_contract_document()
        self.assertEqual(CONTRACT_VERSION, document["schemaVersion"])
        self.assertFalse(document["authority"]["providerMayMutateAcceptedHead"])
        for name in ("avatar-provider-request.schema.json", "avatar-provider-response.schema.json"):
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])

    def test_completed_response_requires_grounded_result_and_full_provenance(self):
        checked = validate_provider_response(self.response, self.request)
        self.assertEqual("fixture-model", checked["executionProvenance"]["modelId"])
        self.assertEqual(self.quote, checked["result"]["evidence"][0]["quote"])
        self.assertIn("counterevidence", checked["result"])
        self.assertIn("successTest", checked["result"])

    def test_each_required_reasoning_field_fails_closed_when_missing(self):
        for field in ("applicabilityRationale", "evidence", "counterevidence", "score", "confidence", "action", "preserve", "preserveNote", "successTest", "guardrailChecks"):
            with self.subTest(field=field):
                response = copy.deepcopy(self.response)
                del response["result"][field]
                with self.assertRaisesRegex(ProviderContractError, "missing required fields"):
                    validate_provider_response(response, self.request)

    def test_role_template_cannot_pose_as_resolved_avatar(self):
        request = copy.deepcopy(self.request)
        request["identity"]["registryAgentId"] = "role-template:red-reaper"
        with self.assertRaisesRegex(ProviderContractError, "resolved Agent Registry identity"):
            validate_provider_response(self.response, request)

    def test_provider_cannot_claim_or_smuggle_accepted_head_mutation(self):
        changed = copy.deepcopy(self.response)
        changed["authority"]["acceptedHeadWritePerformed"] = True
        with self.assertRaisesRegex(ProviderContractError, "proposal-only"):
            validate_provider_response(changed, self.request)
        smuggled = copy.deepcopy(self.response)
        smuggled["result"]["action"]["replacementText"] = "Silently applied prose"
        with self.assertRaisesRegex(ProviderContractError, "unsupported fields"):
            validate_provider_response(smuggled, self.request)

    def test_head_drift_fabricated_anchor_and_unallowlisted_tool_fail_closed(self):
        drift = copy.deepcopy(self.response)
        drift["baseState"]["acceptedHeadDigest"] = digest_text("different head")
        with self.assertRaisesRegex(ProviderContractError, "does not match request"):
            validate_provider_response(drift, self.request)
        fabricated = copy.deepcopy(self.response)
        fabricated["result"]["evidence"][0]["startOffset"] = 1
        fabricated["result"]["evidence"][0]["endOffset"] = len(self.quote) + 1
        with self.assertRaisesRegex(ProviderContractError, "source offsets"):
            validate_provider_response(fabricated, self.request)
        tool = copy.deepcopy(self.response)
        tool["executionProvenance"]["tools"].append({"id": "terminal", "version": "1", "invocations": 1, "sideEffects": "none"})
        with self.assertRaisesRegex(ProviderContractError, "outside the request allowlist"):
            validate_provider_response(tool, self.request)

    def test_execution_timestamps_must_be_timezone_aware_and_ordered(self):
        invalid = copy.deepcopy(self.response)
        invalid["executionProvenance"]["startedAt"] = "not-a-date"
        with self.assertRaisesRegex(ProviderContractError, "date-time"):
            validate_provider_response(invalid, self.request)
        reversed_time = copy.deepcopy(self.response)
        reversed_time["executionProvenance"]["startedAt"] = "2026-07-13T04:00:02Z"
        with self.assertRaisesRegex(ProviderContractError, "must not precede"):
            validate_provider_response(reversed_time, self.request)

    def test_prompt_and_tool_policy_versions_must_match_request(self):
        response = copy.deepcopy(self.response)
        response["executionProvenance"]["promptTemplate"]["version"] = "2.0.0"
        with self.assertRaisesRegex(ProviderContractError, "promptTemplate does not match"):
            validate_provider_response(response, self.request)

    def test_card_anchor_target_and_guardrails_are_exact(self):
        wrong_anchor = copy.deepcopy(self.response)
        wrong_anchor["result"]["score"]["anchorText"] = self.request["card"]["scoreAnchors"]["4"]
        with self.assertRaisesRegex(ProviderContractError, "selected Card anchor"):
            validate_provider_response(wrong_anchor, self.request)

        outside_target = copy.deepcopy(self.response)
        outside_target["result"]["action"]["target"] = "different-unit"
        with self.assertRaisesRegex(ProviderContractError, "evaluationUnitId"):
            validate_provider_response(outside_target, self.request)

        missing_guardrail = copy.deepcopy(self.response)
        missing_guardrail["result"]["guardrailChecks"] = []
        with self.assertRaisesRegex(ProviderContractError, "each Card guardrail"):
            validate_provider_response(missing_guardrail, self.request)

        invented_guardrail = copy.deepcopy(self.response)
        invented_guardrail["result"]["guardrailChecks"][0]["guardrail"] = "Different guardrail"
        with self.assertRaisesRegex(ProviderContractError, "each Card guardrail"):
            validate_provider_response(invented_guardrail, self.request)


if __name__ == "__main__":
    unittest.main()
