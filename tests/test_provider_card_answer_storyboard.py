from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hapa_wisdom_studio.providers as provider_module
from hapa_wisdom_studio.card_answers import (
    TRUSTED_QUARANTINE_ANSWER,
    CardAnswerError,
    validate_card_answer_invocation,
    validate_card_answer_request,
)
from hapa_wisdom_studio.providers import (
    HapaLladaAdapter,
    OllamaAdapter,
    ProviderRegistry,
    ProviderRuntimeError,
    _card_answer_request_material,
    _digest_json,
    _synthetic_card_answer_result,
    _synthetic_storyboard_result,
    build_card_answer_canary_request,
    build_storyboard_canary_request,
    card_answer_canary_contract,
    storyboard_canary_contract,
    storyboard_model_prompt,
    storyboard_model_result_schema,
)


class CardAnswerStoryboardProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.config = Path(self.temp.name) / "providers.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def registry(self, behavior: str = "valid") -> ProviderRegistry:
        registry = ProviderRegistry(
            config_path=self.config,
            env={
                "HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1",
                "HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR": behavior,
            },
            enable_fake=True,
            timeout=0.1,
        )
        registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        return registry

    def verified_registry(self) -> tuple[ProviderRegistry, dict]:
        registry = self.registry()
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(probe["verified"])
        self.assertTrue(probe["cardAnswerVerified"])
        self.assertTrue(probe["storyboardVerified"])
        return registry, probe

    def card_request(self, registry: ProviderRegistry, probe: dict) -> dict:
        request = build_card_answer_canary_request(
            "fake-test",
            provider_version=probe["providerVersion"],
            adapter_id=probe["adapter"]["id"],
            model_id=probe["modelId"],
            model_version=probe["modelVersion"],
            requested_at=probe["checkedAt"],
            expires_at=probe["expiresAt"],
        )
        request["executionExpectation"] = registry.card_answer_provenance(
            invocation_id=request["executionExpectation"]["invocationId"],
            requested_at=probe["checkedAt"],
            allow_test=True,
        )
        material = _card_answer_request_material(request)
        request["requestId"] = f"cardanswerreq-{_digest_json(material)[:24]}"
        request["requestDigest"] = _digest_json(material)
        return validate_card_answer_request(request)

    def storyboard_request(self, probe: dict) -> dict:
        return build_storyboard_canary_request(
            "fake-test",
            provider_version=probe["providerVersion"],
            adapter_id=probe["adapter"]["id"],
            model_id=probe["modelId"],
            model_version=probe["modelVersion"],
            requested_at=probe["checkedAt"],
        )

    def test_distinct_canaries_and_invocation_envelopes_match_both_completed_cores(self) -> None:
        registry, probe = self.verified_registry()
        self.assertNotEqual(card_answer_canary_contract(), storyboard_canary_contract())
        self.assertTrue(registry._card_answer_probe_is_current(probe))
        self.assertTrue(registry._storyboard_probe_is_current(probe))

        card_invocation = registry.invoke_card_answers(self.card_request(registry, probe), allow_test=True)
        self.assertEqual("hapa.card-answer-provider-invocation.v1", card_invocation["schemaVersion"])
        self.assertEqual(
            {"supported", "conflicting", "insufficient-evidence", "not-applicable"},
            {answer["status"] for answer in card_invocation["providerResult"]["answers"]},
        )
        self.assertEqual([], card_invocation["executionProvenance"]["tools"])
        self.assertFalse(card_invocation["authority"]["canonWritePerformed"])

        storyboard_invocation = registry.invoke_storyboard(self.storyboard_request(probe), allow_test=True)
        self.assertEqual("hapa.card-guided-storyboard-invocation.v1", storyboard_invocation["schemaVersion"])
        beats = storyboard_invocation["sealedProviderResult"]["proposals"][0]["scenes"][0]["beats"]
        self.assertEqual(2, len(beats))
        self.assertTrue(beats[0]["causalLinks"])
        self.assertTrue(all(beat["provenance"]["sourceAnchors"] for beat in beats))
        self.assertFalse(storyboard_invocation["authority"]["canonMutationPerformed"])

    def test_runtime_invalid_exact_quote_is_quarantined_without_returning_provider_prose(self) -> None:
        registry, probe = self.verified_registry()
        request = self.card_request(registry, probe)
        raw = _synthetic_card_answer_result(request)
        supported = next(answer for answer in raw["answers"] if answer["status"] == "supported")
        supported["answer"] = "Untrusted provider prose that must not survive quarantine."
        supported["evidenceQuotes"][0]["quote"] = "fabricated provider citation"
        adapter = registry.adapters["fake-test"]
        with patch.object(
            adapter,
            "generate_card_answers",
            return_value=(raw, {
                "providerVersion": probe["providerVersion"],
                "modelVersion": probe["modelVersion"],
            }),
        ):
            invocation = registry.invoke_card_answers(request, allow_test=True)

        audit = invocation["answerAudit"]
        self.assertEqual(1, audit["quarantinedAnswerCount"])
        self.assertEqual(3, audit["acceptedAnswerCount"])
        self.assertEqual({"fabricated_anchor": 1}, audit["rejectionReasonCounts"])
        sealed = next(
            answer for answer in invocation["providerResult"]["answers"]
            if answer["cardId"] == supported["cardId"]
        )
        self.assertEqual("insufficient-evidence", sealed["status"])
        self.assertEqual(TRUSTED_QUARANTINE_ANSWER, sealed["answer"])
        self.assertNotIn("Untrusted provider prose", json.dumps(invocation, sort_keys=True))
        self.assertNotIn("fabricated provider citation", json.dumps(invocation, sort_keys=True))
        self.assertEqual(probe["providerVersion"], invocation["executionProvenance"]["providerVersion"])
        self.assertEqual(probe["modelVersion"], invocation["executionProvenance"]["modelVersion"])
        tampered = copy.deepcopy(invocation)
        tampered["answerAudit"]["rejectionReasonCounts"]["fabricated_anchor"] = 2
        with self.assertRaises(CardAnswerError):
            validate_card_answer_invocation(tampered, request)

    def test_each_canary_fails_without_revoking_the_other_or_legacy_capabilities(self) -> None:
        card_failure = self.registry("card-answer-schema-invalid")
        card_probe = card_failure.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(card_probe["verified"])
        self.assertTrue(card_probe["distillationVerified"])
        self.assertFalse(card_probe["cardAnswerVerified"])
        self.assertEqual("card_answer_contract_invalid", card_probe["cardAnswerReasonCode"])
        self.assertTrue(card_probe["storyboardVerified"])
        self.assertIsNotNone(card_failure.verified_storyboard_selection(allow_test=True))
        with self.assertRaises(ProviderRuntimeError) as card_error:
            card_failure.verified_card_answer_selection(allow_test=True)
        self.assertEqual("card_answer_verification_required", card_error.exception.code)

        story_failure = self.registry("storyboard-schema-invalid")
        story_probe = story_failure.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(story_probe["verified"])
        self.assertTrue(story_probe["distillationVerified"])
        self.assertTrue(story_probe["cardAnswerVerified"])
        self.assertFalse(story_probe["storyboardVerified"])
        self.assertEqual("storyboard_contract_invalid", story_probe["storyboardReasonCode"])
        self.assertIsNotNone(story_failure.verified_card_answer_selection(allow_test=True))
        with self.assertRaises(ProviderRuntimeError) as story_error:
            story_failure.verified_storyboard_selection(allow_test=True)
        self.assertEqual("storyboard_verification_required", story_error.exception.code)

    def test_public_readiness_and_current_checks_fail_independently_on_drift_and_stale_data(self) -> None:
        registry, probe = self.verified_registry()
        adapter = registry.adapters["fake-test"]
        adapter.test_only = False
        adapter.production_eligible = True
        probe["testOnly"] = False
        probe["productionEligible"] = True

        pristine = copy.deepcopy(probe)
        ready = registry.readiness()
        self.assertTrue(ready["operations"]["cardAnswerCoverage"]["available"])
        self.assertTrue(ready["operations"]["storyboardGeneration"]["available"])
        self.assertTrue(ready["modes"]["storyboard"]["available"])

        card_drift = copy.deepcopy(pristine)
        card_drift["cardAnswerCanaryResponseDigest"] = "0" * 64
        registry.probes["fake-test"] = card_drift
        drifted = registry.readiness()
        self.assertFalse(drifted["operations"]["cardAnswerCoverage"]["available"])
        self.assertEqual(
            "card_answer_verification_stale_or_drifted",
            drifted["operations"]["cardAnswerCoverage"]["reasonCode"],
        )
        self.assertTrue(drifted["operations"]["storyboardGeneration"]["available"])
        self.assertFalse(registry._card_answer_probe_is_current(card_drift))
        self.assertTrue(registry._storyboard_probe_is_current(card_drift))

        story_drift = copy.deepcopy(pristine)
        story_drift["storyboardCanaryContract"]["providerResultSchemaVersion"] = "hapa.card-guided-storyboard-provider-result.v2"
        registry.probes["fake-test"] = story_drift
        drifted = registry.readiness()
        self.assertTrue(drifted["operations"]["cardAnswerCoverage"]["available"])
        self.assertFalse(drifted["operations"]["storyboardGeneration"]["available"])
        self.assertEqual(
            "storyboard_verification_stale_or_drifted",
            drifted["operations"]["storyboardGeneration"]["reasonCode"],
        )
        self.assertFalse(drifted["modes"]["storyboard"]["available"])

        stale = copy.deepcopy(pristine)
        stale["expiresAt"] = "2000-01-01T00:00:00Z"
        registry.probes["fake-test"] = stale
        stale_readiness = registry.readiness()
        self.assertFalse(stale_readiness["operations"]["cardAnswerCoverage"]["available"])
        self.assertFalse(stale_readiness["operations"]["storyboardGeneration"]["available"])

    def test_runtime_artifact_drift_is_rejected_after_a_valid_canary(self) -> None:
        registry, probe = self.verified_registry()
        card_request = self.card_request(registry, probe)
        registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = "card-answer-runtime-mismatch"
        with self.assertRaises(ProviderRuntimeError) as card_error:
            registry.invoke_card_answers(card_request, allow_test=True)
        self.assertEqual("provider_verification_mismatch", card_error.exception.code)

        registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = "storyboard-runtime-mismatch"
        with self.assertRaises(ProviderRuntimeError) as story_error:
            registry.invoke_storyboard(self.storyboard_request(probe), allow_test=True)
        self.assertEqual("provider_verification_mismatch", story_error.exception.code)

    def test_hostile_provider_fields_never_enter_storyboard_logs_or_public_failures(self) -> None:
        hostile_key = "RAW_STORYBOARD_SECRET_KEY_SENTINEL_4a83"
        hostile_value = "RAW_STORYBOARD_SECRET_VALUE_SENTINEL_9d21"
        registry, probe = self.verified_registry()
        request = self.storyboard_request(probe)
        adapter = registry.adapters["fake-test"]

        def malicious_storyboard(checked_request, model_id):
            result = _synthetic_storyboard_result(checked_request)
            result[hostile_key] = hostile_value
            return result, {
                "providerVersion": probe["providerVersion"],
                "modelVersion": probe["modelVersion"],
            }

        with patch.object(
            adapter,
            "generate_storyboard",
            side_effect=malicious_storyboard,
        ), self.assertLogs("hapa_wisdom_studio.providers", level="WARNING") as captured:
            with self.assertRaises(ProviderRuntimeError) as caught:
                registry.invoke_storyboard(request, allow_test=True)

        logged = "\n".join(captured.output)
        self.assertEqual("storyboard_contract_invalid", caught.exception.code)
        self.assertEqual(
            "Storyboard invocation failed its closed provenance, evidence, or authority contract.",
            str(caught.exception),
        )
        self.assertIn("code=storyboard_generation_invalid", logged)
        self.assertNotIn(request["requestId"], logged)
        self.assertNotIn(request["execution"]["invocationId"], logged)
        self.assertNotIn(hostile_key, logged)
        self.assertNotIn(hostile_value, logged)

    def test_ollama_and_llada_use_closed_raw_schemas_and_versioned_prompts(self) -> None:
        card_request = build_card_answer_canary_request(
            "ollama-local",
            provider_version="0.24.0",
            adapter_id="ollama-native",
            model_id="fixture-model",
            model_version="sha256:" + "a" * 64,
            requested_at="2026-07-13T00:00:00Z",
            expires_at="2026-07-13T00:15:00Z",
        )
        story_request = build_storyboard_canary_request(
            "ollama-local",
            provider_version="0.24.0",
            adapter_id="ollama-native",
            model_id="fixture-model",
            model_version="sha256:" + "a" * 64,
            requested_at="2026-07-13T00:00:00Z",
        )
        compatibility = {
            "providerVersion": "0.24.0",
            "models": [{"id": "fixture-model", "version": "sha256:" + "a" * 64, "eligible": True}],
        }
        ollama = OllamaAdapter(
            "http://127.0.0.1:9",
            env={},
            timeout=0.1,
            card_answer_timeout=0.15,
            storyboard_timeout=0.2,
        )
        with patch.object(ollama, "compatibility", return_value=compatibility), patch.object(
            provider_module, "_http_json"
        ) as request_json:
            request_json.return_value = {
                "model": "fixture-model", "done": True,
                "message": {"role": "assistant", "content": json.dumps(_synthetic_card_answer_result(card_request))},
            }
            result, runtime = ollama.generate_card_answers(card_request, "fixture-model")
            self.assertEqual(card_request["requestId"], result["requestId"])
            self.assertEqual(compatibility["models"][0]["version"], runtime["modelVersion"])
            payload = request_json.call_args.kwargs["payload"]
            self.assertFalse(payload["stream"])
            self.assertFalse(payload["format"]["additionalProperties"])
            self.assertIn("answers", payload["format"]["properties"])
            self.assertIn("RESULT_SCHEMA", payload["messages"][0]["content"])
            self.assertEqual(0.15, request_json.call_args.kwargs["timeout"])

            request_json.return_value = {
                "model": "fixture-model", "done": True,
                "message": {"role": "assistant", "content": json.dumps(_synthetic_storyboard_result(story_request))},
            }
            result, _runtime = ollama.generate_storyboard(story_request, "fixture-model")
            self.assertEqual(story_request["requestId"], result["requestId"])
            payload = request_json.call_args.kwargs["payload"]
            self.assertFalse(payload["format"]["additionalProperties"])
            self.assertIn("proposals", payload["format"]["properties"])
            self.assertEqual(1, payload["format"]["properties"]["proposals"]["maxItems"])
            proposal_schema = payload["format"]["properties"]["proposals"]["items"]
            self.assertEqual(1, proposal_schema["properties"]["scenes"]["maxItems"])
            scene_schema = proposal_schema["properties"]["scenes"]["items"]
            self.assertEqual(2, scene_schema["properties"]["beats"]["maxItems"])
            self.assertEqual(storyboard_model_result_schema(story_request), payload["format"])
            self.assertEqual(storyboard_model_prompt(story_request), payload["messages"][0]["content"])
            self.assertEqual(0.2, request_json.call_args.kwargs["timeout"])

        # Adapter generation consumes the same closed request envelope; Registry
        # continuity checks bind the provider-specific identity around it.
        llada_card_request = copy.deepcopy(card_request)
        llada_story_request = copy.deepcopy(story_request)
        llada = HapaLladaAdapter(
            "http://127.0.0.1:9",
            env={"HAPA_LLADA_NODE_TOKEN": "fixture-token"},
            timeout=0.1,
            card_answer_timeout=0.15,
            storyboard_timeout=0.2,
        )
        llada_compatibility = {
            "providerVersion": "git:fixture",
            "models": [{"id": "fixture-model", "version": "hf:fixture", "eligible": True}],
        }
        with patch.object(llada, "compatibility", return_value=llada_compatibility), patch.object(
            provider_module, "_http_json"
        ) as request_json:
            request_json.return_value = {
                "api_version": "v1", "model": "fixture-model",
                "choices": [{"index": 0, "text": json.dumps(_synthetic_card_answer_result(llada_card_request))}],
            }
            result, runtime = llada.generate_card_answers(llada_card_request, "fixture-model")
            self.assertEqual(llada_card_request["requestId"], result["requestId"])
            self.assertEqual("hf:fixture", runtime["modelVersion"])
            payload = request_json.call_args.kwargs["payload"]
            self.assertIn("Card-answer JSON", payload["prompt"])
            self.assertEqual(0, payload["temperature"])
            self.assertEqual(0.15, request_json.call_args.kwargs["timeout"])

            request_json.return_value = {
                "api_version": "v1", "model": "fixture-model",
                "choices": [{"index": 0, "text": json.dumps(_synthetic_storyboard_result(llada_story_request))}],
            }
            result, _runtime = llada.generate_storyboard(llada_story_request, "fixture-model")
            self.assertEqual(llada_story_request["requestId"], result["requestId"])
            self.assertIn("Card-guided Storyboard JSON", request_json.call_args.kwargs["payload"]["prompt"])
            self.assertEqual(0.2, request_json.call_args.kwargs["timeout"])


if __name__ == "__main__":
    unittest.main()
