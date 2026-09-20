from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hapa_wisdom_studio.providers as provider_module
from hapa_wisdom_studio.providers import (
    HapaLladaAdapter,
    OllamaAdapter,
    ProviderRegistry,
    ProviderRuntimeError,
    build_writer_generation_canary_request,
    writer_generation_canary_contract,
)
from hapa_wisdom_studio.writer_generation import WriterGenerationError


class WriterGenerationProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Path(self.temp.name) / "providers.json"

    def tearDown(self):
        self.temp.cleanup()

    def registry(self, behavior="valid"):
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

    @staticmethod
    def reseal_request(request):
        request["requestDigest"] = hashlib.sha256(json.dumps(
            {key: value for key, value in request.items() if key != "requestDigest"},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        return request

    def verified(self):
        registry = self.registry()
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(probe["verified"])
        self.assertTrue(probe["writerGenerationVerified"])
        return registry, probe

    def request(self, registry, probe):
        request = build_writer_generation_canary_request(
            "fake-test",
            provider_version=probe["providerVersion"],
            adapter_id=probe["adapter"]["id"],
            model_id=probe["modelId"],
            model_version=probe["modelVersion"],
            requested_at=probe["checkedAt"],
        )
        request["execution"] = registry.writer_generation_provenance(
            invocation_id=request["execution"]["invocationId"],
            requested_at=probe["checkedAt"],
            allow_test=True,
        )
        return self.reseal_request(request)

    def test_distinct_canary_and_runtime_invocation_are_exact_and_proposal_only(self):
        registry, probe = self.verified()
        self.assertTrue(registry._writer_generation_probe_is_current(probe))
        self.assertEqual(
            "wisdom.writer.generate-bounded-variants",
            writer_generation_canary_contract()["capability"]["id"],
        )
        invocation = registry.invoke_writer_generation(
            self.request(registry, probe), allow_test=True
        )
        self.assertEqual("hapa.writer-generation-provider-invocation.v1", invocation["schemaVersion"])
        self.assertEqual(2, len(invocation["providerResult"]["variants"]))
        self.assertEqual([], invocation["executionProvenance"]["tools"])
        self.assertFalse(invocation["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual("not-invoked", invocation["authority"]["avatarParticipation"])

    def test_writer_canary_failure_is_independent_and_drift_fails_current_check(self):
        registry = self.registry("writer-schema-invalid")
        with self.assertLogs("hapa_wisdom_studio.providers", level="WARNING") as captured:
            probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(probe["verified"])
        self.assertTrue(probe["storyboardVerified"])
        self.assertFalse(probe["writerGenerationVerified"])
        self.assertEqual("writer_generation_contract_invalid", probe["writerGenerationReasonCode"])
        self.assertTrue(any("code=writer_generation_contract_invalid" in line for line in captured.output))
        self.assertFalse(any("missing variants" in line for line in captured.output))
        with self.assertRaises(ProviderRuntimeError) as caught:
            registry.verified_writer_generation_selection(allow_test=True)
        self.assertEqual("writer_generation_verification_required", caught.exception.code)

        registry, pristine = self.verified()
        drifted = copy.deepcopy(pristine)
        drifted["writerGenerationCanarySealedDigest"] = "0" * 64
        registry.probes["fake-test"] = drifted
        self.assertFalse(registry._writer_generation_probe_is_current(drifted))
        readiness = registry.readiness()
        self.assertFalse(readiness["operations"]["writerGeneration"]["available"])
        self.assertTrue(registry._storyboard_probe_is_current(drifted))

    def test_runtime_artifact_drift_after_valid_canary_is_rejected(self):
        registry, probe = self.verified()
        request = self.request(registry, probe)
        registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = "writer-runtime-mismatch"
        with self.assertRaises(ProviderRuntimeError) as caught:
            registry.invoke_writer_generation(request, allow_test=True)
        self.assertEqual("provider_verification_mismatch", caught.exception.code)

    def test_ollama_and_llada_use_closed_writer_contract_and_versioned_prompt(self):
        request = build_writer_generation_canary_request(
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
        ollama = OllamaAdapter("http://127.0.0.1:11434", env={}, timeout=0.1)
        with patch.object(ollama, "compatibility", return_value=compatibility), patch.object(
            provider_module,
            "_http_json",
            return_value={
                "done": True,
                "model": "fixture-model",
                "message": {"role": "assistant", "content": json.dumps(provider_module._synthetic_writer_generation_result(request))},
            },
        ) as http:
            ollama.generate_writer_generation(request, "fixture-model")
        payload = http.call_args.kwargs["payload"]
        self.assertFalse(payload["format"]["additionalProperties"])
        self.assertEqual(
            request["requestId"],
            payload["format"]["properties"]["requestId"]["const"],
        )
        self.assertEqual(2, payload["format"]["properties"]["variants"]["minItems"])
        self.assertEqual(2, payload["format"]["properties"]["variants"]["maxItems"])
        self.assertIn(request["requestDigest"], payload["messages"][0]["content"])
        self.assertIn("RESULT_SCHEMA:", payload["messages"][0]["content"])

        llada_request = build_writer_generation_canary_request(
            "hapa-llada-local",
            provider_version="1.0.0",
            adapter_id="hapa-llada-completions",
            model_id="fixture-model",
            model_version="sha256:" + "a" * 64,
            requested_at="2026-07-13T00:00:00Z",
        )
        llada = HapaLladaAdapter(
            "http://127.0.0.1:8010",
            env={"HAPA_LLADA_NODE_TOKEN": "fixture-secret-token"},
            timeout=0.1,
        )
        with patch.object(llada, "compatibility", return_value={**compatibility, "providerVersion": "1.0.0"}), patch.object(
            provider_module,
            "_http_json",
            return_value={
                "api_version": "v1",
                "model": "fixture-model",
                "choices": [{"index": 0, "text": json.dumps(provider_module._synthetic_writer_generation_result(llada_request))}],
            },
        ) as http:
            llada.generate_writer_generation(llada_request, "fixture-model")
        self.assertIn(writer_generation_canary_contract()["promptTemplate"]["digest"], http.call_args.kwargs["payload"]["prompt"])

    def test_writer_canary_accepts_real_opaque_provider_model_ids_without_paths(self):
        model_id = "hf.co/mradermacher/G4-MeroMero-26B-A4B-it-uncensored-heretic-i1-GGUF:Q4_K_M"
        request = build_writer_generation_canary_request(
            "ollama-local",
            provider_version="0.34.2",
            adapter_id="ollama-native",
            model_id=model_id,
            model_version="sha256:" + "a" * 64,
            requested_at="2026-09-20T04:35:00Z",
        )
        self.assertEqual(model_id, request["execution"]["modelId"])
        for invalid in ("/absolute/model", "hf.co//model", "hf.co/../model", "hf.co/model/"):
            with self.subTest(invalid=invalid), self.assertRaises(WriterGenerationError):
                build_writer_generation_canary_request(
                    "ollama-local",
                    provider_version="0.34.2",
                    adapter_id="ollama-native",
                    model_id=invalid,
                    model_version="sha256:" + "a" * 64,
                    requested_at="2026-09-20T04:35:00Z",
                )

    def test_writer_model_contract_is_request_bound_and_compact_shorthand_still_fails_closed(self):
        request = build_writer_generation_canary_request(
            "ollama-local",
            provider_version="0.24.0",
            adapter_id="ollama-native",
            model_id="fixture-model",
            model_version="sha256:" + "a" * 64,
            requested_at="2026-07-13T00:00:00Z",
        )
        schema = provider_module.writer_generation_model_result_schema(request)
        variants = schema["properties"]["variants"]
        variant = variants["items"]
        self.assertEqual("1.0.1", writer_generation_canary_contract()["promptTemplate"]["version"])
        portable_request_schema = json.loads(
            (Path(__file__).parents[1] / "schemas" / "writer-generation-request.schema.json").read_text()
        )
        self.assertEqual(
            "1.0.1",
            portable_request_schema["$defs"]["prompt"]["properties"]["version"]["const"],
        )
        self.assertEqual(request["requestId"], schema["properties"]["requestId"]["const"])
        self.assertEqual(request["constraints"]["variantCount"], variants["minItems"])
        self.assertEqual(request["constraints"]["variantCount"], variants["maxItems"])
        self.assertEqual(
            {
                "variantKey", "title", "summary", "spanEdits",
                "invariantAssessments", "ambiguityAssessments",
            },
            set(variant["required"]),
        )
        self.assertEqual(len(request["allowedSpans"]), variant["properties"]["spanEdits"]["minItems"])
        self.assertEqual(len(request["allowedSpans"]), variant["properties"]["spanEdits"]["maxItems"])
        self.assertEqual(
            len(request["constraints"]["invariants"]),
            variant["properties"]["invariantAssessments"]["minItems"],
        )
        self.assertEqual(
            len(request["constraints"]["intentionalAmbiguities"]),
            variant["properties"]["ambiguityAssessments"]["minItems"],
        )
        prompt = provider_module.writer_generation_model_prompt(request)
        self.assertIn("RESULT_SCHEMA:", prompt)
        self.assertIn('"requestId":{"const":"' + request["requestId"] + '"}', prompt)
        self.assertIn("do not abbreviate a span edit as slot or replacement", prompt)

        compact_shorthand = {
            "variants": [
                {"slot": 1, "replacement": "first bounded cue"},
                {"slot": 1, "replacement": "second bounded cue"},
            ],
        }
        with self.assertRaises(WriterGenerationError) as caught:
            provider_module.validate_writer_generation_provider_result(compact_shorthand, request)
        self.assertEqual("writer_generation_contract_invalid", caught.exception.code)
        self.assertIn("missing requestId, schemaVersion", str(caught.exception))

    def test_hostile_provider_fields_never_enter_writer_logs_or_public_failures(self):
        hostile_key = "RAW_PROVIDER_SECRET_KEY_SENTINEL_73ea"
        hostile_value = "RAW_PROVIDER_SECRET_VALUE_SENTINEL_91bf"

        registry = self.registry()
        adapter = registry.adapters["fake-test"]

        def malicious_canary(request, model_id):
            result = provider_module._synthetic_writer_generation_result(request)
            result[hostile_key] = hostile_value
            return result, {
                "providerVersion": "test-fixture-1.0.0",
                "modelVersion": "fixture-1.0.0",
            }

        with patch.object(adapter, "generate_writer_generation", side_effect=malicious_canary), self.assertLogs(
            "hapa_wisdom_studio.providers", level="WARNING"
        ) as captured:
            probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        logged = "\n".join(captured.output)
        self.assertFalse(probe["writerGenerationVerified"])
        self.assertEqual("writer_generation_contract_invalid", probe["writerGenerationReasonCode"])
        self.assertIn("code=writer_generation_contract_invalid", logged)
        self.assertNotIn(hostile_key, logged)
        self.assertNotIn(hostile_value, logged)

        registry, verified_probe = self.verified()
        request = self.request(registry, verified_probe)
        adapter = registry.adapters["fake-test"]
        with patch.object(adapter, "generate_writer_generation", side_effect=malicious_canary), self.assertLogs(
            "hapa_wisdom_studio.providers", level="WARNING"
        ) as captured:
            with self.assertRaises(ProviderRuntimeError) as caught:
                registry.invoke_writer_generation(request, allow_test=True)
        logged = "\n".join(captured.output)
        self.assertEqual("writer_generation_contract_invalid", caught.exception.code)
        self.assertEqual("Provider output failed the closed Writer result contract.", str(caught.exception))
        self.assertIn("code=writer_generation_contract_invalid", logged)
        self.assertNotIn(hostile_key, logged)
        self.assertNotIn(hostile_value, logged)


if __name__ == "__main__":
    unittest.main()
