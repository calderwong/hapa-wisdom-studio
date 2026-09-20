import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.providers import (
    ALL_VERIFIED_CAPABILITIES,
    CARD_VERIFIED_CAPABILITIES,
    DISTILLATION_PROVIDER_RESULT_VERSION,
    ProviderRegistry,
    ProviderRuntimeError,
    _first_model_result,
    _normalize_model_result,
    _parse_model_json,
    build_canary_request,
    build_route_canary_request,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.readiness import current_readiness
from hapa_wisdom_studio.recollection_contract import RESULT_VERSION as RECOLLECTION_RESULT_VERSION
from hapa_wisdom_studio.server import WisdomHTTPServer


class FixtureProviderHandler(BaseHTTPRequestHandler):
    mode = "ollama"
    model = "fixture-model"
    model_version = "a" * 64
    secret = ""
    reasoning_only = False
    finish_reason = "stop"
    requests = []

    def log_message(self, format, *args):
        return

    def _send(self, payload, status=200, content_type="application/json"):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).requests.append({"method": "GET", "path": self.path, "authorization": self.headers.get("Authorization")})
        if self.path == "/api/version":
            return self._send({"version": "0.24.0"})
        if self.path == "/api/tags":
            return self._send({"models": [{"name": self.model, "digest": self.model_version}]})
        if self.path == "/health":
            if self.mode == "openai":
                return self._send({"status": "healthy", "default_model": self.model})
            return self._send({"status": "ok", "service": "hapa-llada-node", "api_version": "v1", "model": self.model, "model_loaded": True})
        if self.path == "/capabilities":
            return self._send({"service": "hapa-llada-node", "api_version": "v1", "modalities": {"text": {"engines": ["llada_mlx"], "models": [self.model], "features": ["completions"]}}})
        if self.path == "/v1/models":
            return self._send({"api_version": "v1", "object": "list", "data": [{"id": self.model, "object": "model", "loaded": True, "load_error": None}]})
        return self._send({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).requests.append({"method": "POST", "path": self.path, "authorization": self.headers.get("Authorization"), "body": body})
        if self.path == "/api/show":
            return self._send({"template": "<bos><turn>{{ messages }}<end>", "details": {"family": "fixture"}})
        if self.path == "/v1/messages/count_tokens":
            return self._send({"input_tokens": 137})
        schema = body.get("format")
        structured = body.get("structured_outputs")
        if not isinstance(schema, dict) and isinstance(structured, dict):
            schema = structured.get("json")
        prompt = str(body.get("prompt", ""))
        if not prompt and isinstance(body.get("messages"), list) and body["messages"]:
            prompt = str(body["messages"][-1].get("content", ""))
        is_route = (
            isinstance(schema, dict)
            and "selected" in schema.get("properties", {})
        ) or "COMPLETE_CARD_ACTIVATION_INDEX" in prompt
        is_distillation = (
            isinstance(schema, dict)
            and "candidates" in schema.get("properties", {})
        ) or "Distill semantic candidates" in prompt
        is_recollection = (
            isinstance(schema, dict)
            and "sourcePacketId" in schema.get("properties", {})
            and "claims" in schema.get("properties", {})
        )
        if is_recollection:
            packet_id = schema["properties"]["sourcePacketId"]["const"]
            capsule_id = schema["properties"]["claims"]["items"]["properties"]["evidenceCapsuleIds"]["items"]["enum"][0]
            result = {
                "schemaVersion": RECOLLECTION_RESULT_VERSION,
                "sourcePacketId": packet_id,
                "disposition": "generated",
                "firstPersonText": "I remember the exact fixture evidence.",
                "claims": [{
                    "content": "The fixture evidence is remembered.",
                    "epistemicStatus": "remembered",
                    "truthStatus": "supported",
                    "evidenceCapsuleIds": [capsule_id],
                    "constraintRefs": [],
                    "beliefRef": None,
                }],
                "constraintAcknowledgements": [],
                "unavailableMediaRefs": [],
                "omissions": [],
            }
        elif is_distillation:
            schema = schema or {}
            request_id = schema.get("properties", {}).get("requestId", {}).get("const")
            if not request_id:
                prompt = str(body.get("prompt", ""))
                marker = "REQUEST_ID:\n"
                request_id = prompt.split(marker, 1)[1].split("\n", 1)[0] if marker in prompt else "missing"
            quote = "Because Mara turned the brass key, the beacon ignited."
            result = {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request_id,
                "candidates": [{
                    "candidateKey": "causal:brass-key-ignites-beacon",
                    "semanticKind": "causal",
                    "statement": "Mara turning the brass key caused the beacon to ignite.",
                    "status": "supported",
                    "confidence": 1.0,
                    "subject": {"kind": "event", "label": "Mara turns the brass key"},
                    "predicate": "causes",
                    "object": {"kind": "event", "label": "the beacon ignites"},
                    "scopeQuote": quote,
                    "evidenceQuotes": [quote],
                    "counterevidenceQuotes": [],
                    "evidenceGap": None,
                    "alternatives": [],
                }],
            }
        else:
            result = (
                {
                    "selected": [{
                        "cardId": "NAR-009",
                        "role": "primary",
                        "rationale": "The source explicitly links Mara's crossing to the gate deadline.",
                        "quote": "Mara crossed the harbor before dawn because the city gates would close at sunrise.",
                        "confidence": 0.9,
                    }],
                    "noCardReason": "",
                }
                if is_route else
                _first_model_result(build_canary_request("fixture"))
            )
        if self.secret:
            result["diagnosis"] = self.secret
        if self.path == "/api/chat":
            return self._send({"model": self.model, "done": True, "prompt_eval_count": 137, "message": {"role": "assistant", "content": json.dumps(result)}})
        if self.path == "/v1/chat/completions":
            message = {"role": "assistant", "content": json.dumps(result)}
            if self.reasoning_only:
                message = {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": json.dumps(result),
                }
            return self._send({
                "id": "chatcmpl-fixture",
                "object": "chat.completion",
                "model": self.model,
                "choices": [{"index": 0, "message": message, "finish_reason": self.finish_reason}],
                "usage": {"prompt_tokens": 137, "completion_tokens": 31, "total_tokens": 168, "total_time": 0.5},
            })
        if self.path == "/v1/completions":
            return self._send({"api_version": "v1", "time": "2026-07-12T00:00:00Z", "id": "cmpl-fixture", "model": self.model, "choices": [{"index": 0, "text": json.dumps(result)}]})
        return self._send({"error": "not found"}, 404)


class ProviderRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Path(self.temp.name) / "providers.json"

    def tearDown(self):
        self.temp.cleanup()

    def registry(self, **env):
        values = {"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1", **env}
        return ProviderRegistry(config_path=self.config, env=values, enable_fake=True, timeout=0.1)

    def test_fake_canary_is_valid_but_never_production_ready(self):
        registry = self.registry()
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(probe["verified"])
        self.assertEqual(
            ALL_VERIFIED_CAPABILITIES,
            probe["verifiedCapabilities"],
        )
        self.assertRegex(probe["routeCanaryResponseDigest"], r"^[a-f0-9]{64}$")
        self.assertTrue(probe["distillationVerified"])
        self.assertRegex(probe["distillationVerificationDigest"], r"^[a-f0-9]{64}$")
        self.assertTrue(probe["testOnly"])
        self.assertFalse(probe["productionEligible"])
        with self.assertRaises(ProviderRuntimeError) as caught:
            registry.set_selection("fake-test", "fake-structured-v1")
        self.assertEqual("test_provider_not_selectable", caught.exception.code)
        readiness = current_readiness({})
        self.assertEqual("deterministic", readiness["state"])
        self.assertEqual(["evaluate"], [mode for mode, status in readiness["modes"].items() if status["available"]])

    def test_verified_selection_is_current_exact_and_production_gated(self):
        registry = self.registry()
        registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        checked = registry.verified_selection(allow_test=True)
        self.assertEqual(probe["probeId"], checked["probeId"])
        with self.assertRaises(ProviderRuntimeError) as production:
            registry.verified_selection()
        self.assertEqual("provider_not_production_eligible", production.exception.code)

        registry.probes["fake-test"]["modelId"] = "different-model"
        with self.assertRaises(ProviderRuntimeError) as mismatch:
            registry.verified_selection(allow_test=True)
        self.assertEqual("provider_verification_mismatch", mismatch.exception.code)

        registry.probes["fake-test"]["modelId"] = "fake-structured-v1"
        registry.probes["fake-test"]["expiresAt"] = "2000-01-01T00:00:00Z"
        with self.assertRaises(ProviderRuntimeError) as expired:
            registry.verified_selection(allow_test=True)
        self.assertEqual("provider_verification_required", expired.exception.code)

    def test_invocation_artifact_must_exactly_match_current_canary(self):
        registry = self.registry()
        registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        verification = registry.verified_selection(allow_test=True)
        execution = {
            "providerId": verification["providerId"],
            "providerVersion": verification["providerVersion"],
            "modelId": verification["modelId"],
            "modelVersion": verification["modelVersion"],
            "adapterId": verification["adapter"]["id"],
            "adapterVersion": verification["adapter"]["version"],
        }
        self.assertEqual(
            verification,
            registry.assert_invocation_matches_verification(verification, execution, allow_test=True),
        )
        mutations = {
            "providerId": "other-provider",
            "providerVersion": "provider-drift-v2",
            "modelId": "other-model",
            "modelVersion": "model-drift-v2",
            "adapterId": "other-adapter",
            "adapterVersion": "adapter-drift-v2",
        }
        for field, value in mutations.items():
            with self.subTest(field=field):
                changed = {**execution, field: value}
                with self.assertRaises(ProviderRuntimeError) as caught:
                    registry.assert_invocation_matches_verification(verification, changed, allow_test=True)
                self.assertEqual("provider_verification_mismatch", caught.exception.code)

    def test_fake_offline_timeout_malformed_and_schema_invalid_fail_closed(self):
        expected = {
            "offline": "provider_offline",
            "timeout": "provider_timeout",
            "malformed": "provider_malformed_output",
            "schema-invalid": "provider_contract_invalid",
        }
        for behavior, reason in expected.items():
            with self.subTest(behavior=behavior):
                registry = self.registry(HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR=behavior)
                probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
                self.assertFalse(probe["verified"])
                self.assertEqual(reason, probe["reasonCode"])

    def test_secret_echo_is_rejected_and_never_appears_in_public_documents(self):
        secret = "SENTINEL-DO-NOT-ECHO-938475"
        registry = self.registry(
            HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR="secret-echo",
            PROVIDER_SECRET_SENTINEL=secret,
        )
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertEqual("provider_secret_echo", probe["reasonCode"])
        self.assertNotIn(secret, json.dumps(probe))
        self.assertNotIn(secret, json.dumps(registry.document()))

    def test_endpoint_rejects_credentials_query_fragment_and_remote_by_default(self):
        rejected = [
            "http://user:secret@127.0.0.1:11434",
            "http://127.0.0.1:11434?token=secret",
            "http://127.0.0.1:11434/#secret",
            "https://models.example.com",
        ]
        for endpoint in rejected:
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ProviderRuntimeError):
                    ProviderRegistry(config_path=self.config, env={"HAPA_WISDOM_STUDIO_OLLAMA_URL": endpoint})

    def test_default_timeout_is_inference_sized_and_environment_override_is_bounded(self):
        registry = ProviderRegistry(config_path=self.config, env={}, enable_fake=False)
        self.assertEqual(120.0, registry.timeout)
        self.assertEqual(300.0, registry.card_answer_timeout)
        self.assertEqual(240.0, registry.storyboard_timeout)
        overridden = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_PROVIDER_TIMEOUT_SECONDS": "45"},
            enable_fake=False,
        )
        self.assertEqual(45.0, overridden.timeout)
        self.assertEqual(300.0, overridden.card_answer_timeout)
        self.assertEqual(240.0, overridden.storyboard_timeout)
        storyboard_overridden = ProviderRegistry(
            config_path=self.config,
            env={
                "HAPA_WISDOM_STUDIO_PROVIDER_TIMEOUT_SECONDS": "45",
                "HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS": "180",
            },
            enable_fake=False,
        )
        self.assertEqual(45.0, storyboard_overridden.timeout)
        self.assertEqual(300.0, storyboard_overridden.card_answer_timeout)
        self.assertEqual(180.0, storyboard_overridden.storyboard_timeout)
        long_storyboard = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS": "420"},
            enable_fake=False,
        )
        self.assertEqual(420.0, long_storyboard.storyboard_timeout)
        card_answer_overridden = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_CARD_ANSWER_TIMEOUT_SECONDS": "210"},
            enable_fake=False,
        )
        self.assertEqual(210.0, card_answer_overridden.card_answer_timeout)
        with self.assertRaises(ProviderRuntimeError) as invalid:
            ProviderRegistry(
                config_path=self.config,
                env={"HAPA_WISDOM_STUDIO_PROVIDER_TIMEOUT_SECONDS": "301"},
                enable_fake=False,
            )
        self.assertEqual("provider_timeout_config_invalid", invalid.exception.code)
        with self.assertRaises(ProviderRuntimeError) as invalid_storyboard:
            ProviderRegistry(
                config_path=self.config,
                env={"HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS": "421"},
                enable_fake=False,
            )
        self.assertEqual("provider_storyboard_timeout_config_invalid", invalid_storyboard.exception.code)
        with self.assertRaises(ProviderRuntimeError) as invalid_card_answer:
            ProviderRegistry(
                config_path=self.config,
                env={"HAPA_WISDOM_STUDIO_CARD_ANSWER_TIMEOUT_SECONDS": "301"},
                enable_fake=False,
            )
        self.assertEqual("provider_card_answer_timeout_config_invalid", invalid_card_answer.exception.code)

    def _fixture_server(self, *, mode="ollama"):
        FixtureProviderHandler.mode = mode
        FixtureProviderHandler.model = "fixture-model"
        FixtureProviderHandler.model_version = "a" * 64
        FixtureProviderHandler.secret = ""
        FixtureProviderHandler.reasoning_only = False
        FixtureProviderHandler.finish_reason = "stop"
        FixtureProviderHandler.requests = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureProviderHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_address[1]}"

    def test_openai_adapter_rejects_truncated_or_missing_eos(self):
        for finish_reason in ("length", None):
            with self.subTest(finish_reason=finish_reason):
                server, thread, endpoint = self._fixture_server(mode="openai")
                try:
                    FixtureProviderHandler.finish_reason = finish_reason
                    self.config.write_text(json.dumps({
                        "schemaVersion": "hapa.provider-config.v1",
                        "selection": None,
                        "providers": {"omlx-local": {
                            "endpoint": endpoint, "providerVersion": "0.7.0.dev2",
                            "models": {"fixture-model": {
                                "version": "revision:" + "c" * 40,
                                "chatTemplateDigest": "d" * 64,
                                "contextLimit": 262144, "quantization": "oQ4e-mtp",
                                "repository": "fixture/qwen",
                            }},
                        }},
                    }), encoding="utf-8")
                    registry = self.registry()
                    with self.assertRaises(ProviderRuntimeError) as caught:
                        registry.adapters["omlx-local"].generate_result(
                            build_canary_request("fixture"), "fixture-model"
                        )
                    self.assertEqual("provider_incomplete_output", caught.exception.code)
                finally:
                    server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_ollama_adapter_maps_structured_result_and_concrete_provenance(self):
        server, thread, endpoint = self._fixture_server()
        try:
            registry = self.registry(HAPA_WISDOM_STUDIO_OLLAMA_URL=endpoint)
            registry.set_selection("ollama-local", "fixture-model")
            probe = registry.probe("ollama-local", depth="canary", model_id="fixture-model")
            self.assertTrue(probe["verified"])
            self.assertEqual("0.24.0", probe["providerVersion"])
            self.assertEqual("sha256:" + "a" * 64, probe["modelVersion"])
            posted = next(item for item in FixtureProviderHandler.requests if item["path"] == "/api/chat")
            self.assertFalse(posted["body"]["stream"])
            self.assertIsInstance(posted["body"]["format"], dict)
            self.assertEqual(0, posted["body"]["options"]["temperature"])
            route_posted = next(
                item for item in FixtureProviderHandler.requests
                if item["path"] == "/api/chat"
                and "selected" in item["body"].get("format", {}).get("properties", {})
            )
            route_schema = route_posted["body"]["format"]
            self.assertEqual(["selected", "noCardReason"], route_schema["required"])
            selection_properties = route_schema["properties"]["selected"]["items"]["properties"]
            self.assertIn("quote", selection_properties)
            self.assertNotIn("evidence", selection_properties)
            self.assertNotIn("rejectedCandidates", route_schema["properties"])
            readiness = registry.readiness()
            self.assertEqual("provider-ready", readiness["state"])
            self.assertTrue(readiness["operations"]["cardReasoning"]["available"])
            self.assertTrue(readiness["operations"]["semanticDistillation"]["available"])
            self.assertTrue(readiness["modes"]["evaluate"]["available"])
            self.assertTrue(all(not item["available"] for mode, item in readiness["modes"].items() if mode != "evaluate"))
            self.assertFalse(readiness["operations"]["avatarParticipation"]["available"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_ollama_exact_chat_token_count_binds_runtime_model_and_template(self):
        server, thread, endpoint = self._fixture_server()
        try:
            registry = self.registry(HAPA_WISDOM_STUDIO_OLLAMA_URL=endpoint)
            result = registry.count_exact_chat_tokens(
                "ollama-local",
                "fixture-model",
                [
                    {"role": "system", "content": "System fixture."},
                    {"role": "user", "content": "User fixture."},
                ],
            )
            self.assertEqual(137, result["promptTokenCount"])
            self.assertEqual("sha256:" + "a" * 64, result["modelVersion"])
            self.assertEqual("live-ollama-chat-prompt-eval", result["measurementMode"])
            self.assertEqual("observed-live-runtime", result["truthStatus"])
            self.assertTrue(result["productionEligible"])
            self.assertRegex(result["chatTemplateDigest"], r"^[0-9a-f]{64}$")
            paths = [item["path"] for item in FixtureProviderHandler.requests]
            self.assertIn("/api/show", paths)
            counted = [item for item in FixtureProviderHandler.requests if item["path"] == "/api/chat"][-1]
            self.assertEqual(1, counted["body"]["options"]["num_predict"])
            self.assertFalse(counted["body"]["think"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_omlx_adapter_requires_pinned_profile_and_uses_native_grammar(self):
        server, thread, endpoint = self._fixture_server(mode="openai")
        try:
            self.config.write_text(json.dumps({
                "schemaVersion": "hapa.provider-config.v1",
                "selection": None,
                "providers": {
                    "omlx-local": {
                        "endpoint": endpoint,
                        "providerVersion": "0.7.0.dev2",
                        "models": {
                            "fixture-model": {
                                "version": "revision:" + "c" * 40,
                                "chatTemplateDigest": "d" * 64,
                                "contextLimit": 262144,
                                "quantization": "oQ4e-mtp",
                                "repository": "fixture/qwen",
                            }
                        },
                    }
                },
            }), encoding="utf-8")
            registry = self.registry()
            probe = registry.probe(
                "omlx-local", depth="compatibility", model_id="fixture-model"
            )
            self.assertTrue(probe["reachable"])
            self.assertTrue(probe["compatible"])
            self.assertEqual("0.7.0.dev2", probe["providerVersion"])
            self.assertEqual("revision:" + "c" * 40, probe["models"][0]["version"])
            result, metadata = registry.adapters["omlx-local"].generate_result(
                build_canary_request("fixture"), "fixture-model"
            )
            self.assertTrue(result["applicable"])
            self.assertTrue(result["evidence"])
            self.assertEqual("revision:" + "c" * 40, metadata["modelVersion"])
            posted = next(
                item for item in FixtureProviderHandler.requests
                if item["path"] == "/v1/chat/completions"
            )
            self.assertFalse(posted["body"]["enable_thinking"])
            self.assertIn("json", posted["body"]["structured_outputs"])
            counted = registry.count_exact_chat_tokens(
                "omlx-local", "fixture-model",
                [{"role": "user", "content": "Count this fixture."}],
            )
            self.assertEqual(137, counted["promptTokenCount"])
            self.assertEqual("d" * 64, counted["chatTemplateDigest"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_lmstudio_adapter_accepts_schema_json_in_reasoning_content(self):
        server, thread, endpoint = self._fixture_server(mode="openai")
        try:
            FixtureProviderHandler.reasoning_only = True
            self.config.write_text(json.dumps({
                "schemaVersion": "hapa.provider-config.v1",
                "selection": None,
                "providers": {
                    "lmstudio-local": {
                        "endpoint": endpoint,
                        "providerVersion": "0.4.13+1",
                        "models": {
                            "fixture-model": {
                                "version": "artifact-manifest-sha256:" + "e" * 64,
                                "chatTemplateDigest": "f" * 64,
                                "contextLimit": 262144,
                                "quantization": "MLX 4-bit",
                                "repository": "fixture/qwen",
                            }
                        },
                    }
                },
            }), encoding="utf-8")
            registry = self.registry()
            result, metadata = registry.adapters["lmstudio-local"].generate_result(
                build_canary_request("fixture"), "fixture-model"
            )
            self.assertTrue(result["applicable"])
            self.assertEqual(
                "artifact-manifest-sha256:" + "e" * 64,
                metadata["modelVersion"],
            )
            posted = next(
                item for item in FixtureProviderHandler.requests
                if item["path"] == "/v1/chat/completions"
            )
            self.assertEqual(
                "json_schema", posted["body"]["response_format"]["type"]
            )
            projected = registry.adapters["lmstudio-local"]._lmstudio_grammar_schema({
                "type": "array",
                "uniqueItems": True,
                "items": {"type": "object", "properties": {"x": {"type": "string"}}},
            })
            self.assertNotIn("uniqueItems", projected)
            self.assertEqual("array", projected["type"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_ollama_generated_recollection_is_closed_live_and_candidate_only(self):
        server, thread, endpoint = self._fixture_server()
        try:
            registry = self.registry(HAPA_WISDOM_STUDIO_OLLAMA_URL=endpoint)
            request = {
                "schemaVersion": "hapa.generated-recollection-request.v1",
                "inheritancePacketId": "inheritance-packet-fixture",
                "executionId": "recollection-execution-fixture",
                "promptRevision": "hapa-generated-recollection-v1.1",
                "purpose": "Provider adapter fixture.",
                "identity": {"agentIdentityId": "agent:fixture", "characterInstanceId": "character:fixture"},
                "scope": {"realm": "simulation", "timeline": None},
                "inheritancePacket": {"recordDigest": "1" * 64, "content": {}, "omissions": []},
                "evidenceCapsuleIds": ["capsule-fixture"],
                "evidenceCapsules": [],
                "conflictRefs": [],
                "uncertaintyRefs": [],
                "perspectiveBeliefs": [],
                "unavailableMediaRefs": [],
                "authority": {"candidateOnly": True},
            }
            invocation = registry.invoke_generated_recollection(
                "ollama-local", request, model_id="fixture-model",
            )
            self.assertEqual("hapa.generated-recollection-provider-invocation.v1", invocation["schemaVersion"])
            self.assertEqual("sha256:" + "a" * 64, invocation["executionProvenance"]["modelVersion"])
            self.assertTrue(invocation["executionProvenance"]["liveExecuted"])
            self.assertEqual("candidate-literary-recollection-only", invocation["authority"]["outputDisposition"])
            self.assertFalse(invocation["authority"]["autobiographicalFact"])
            posted = [
                item for item in FixtureProviderHandler.requests
                if item["path"] == "/api/chat"
                and "sourcePacketId" in item["body"].get("format", {}).get("properties", {})
            ][0]
            self.assertFalse(posted["body"]["think"])
            self.assertEqual(0.2, posted["body"]["options"]["temperature"])
            self.assertFalse(posted["body"]["format"]["additionalProperties"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_trusted_adapter_stamps_mechanical_fields_and_protected_invariants(self):
        request = build_canary_request("fixture")
        raw = _first_model_result(request)
        raw["preserve"] = ["Keep Mara's name"]
        normalized = _normalize_model_result(raw, request)
        anchor = normalized["evidence"][0]
        self.assertEqual(0, anchor["startOffset"])
        self.assertEqual(len(request["contextPacket"]["writing"]), anchor["endOffset"])
        self.assertEqual(request["baseState"]["evaluationUnitDigest"], anchor["sourceDigest"])
        self.assertEqual(request["contextPacket"]["evaluationUnitId"], normalized["action"]["target"])
        self.assertTrue(normalized["action"]["bounded"])
        self.assertEqual(request["card"]["scoreAnchors"]["2"], normalized["score"]["anchorText"])
        self.assertEqual(request["card"]["guardrails"], [item["guardrail"] for item in normalized["guardrailChecks"]])
        self.assertEqual("Do not invent source text", normalized["preserve"][0])
        self.assertIn("Keep Mara's name", normalized["preserve"])

    def test_trusted_adapter_rejects_ambiguous_quotes_and_model_mechanical_fields(self):
        request = build_canary_request("fixture")
        request["contextPacket"]["writing"] = "Mara waited. Mara waited."
        request["baseState"]["evaluationUnitDigest"] = digest_text(request["contextPacket"]["writing"])
        raw = _first_model_result(request)
        raw["evidence"] = [{"quote": "Mara waited."}]
        with self.assertRaises(ProviderRuntimeError) as ambiguous:
            _normalize_model_result(raw, request)
        self.assertEqual("provider_anchor_ambiguous", ambiguous.exception.code)

        raw["evidence"] = [{"quote": request["contextPacket"]["writing"], "quoteDigest": "0" * 64}]
        with self.assertRaises(ProviderRuntimeError) as extra:
            _normalize_model_result(raw, request)
        self.assertEqual("provider_contract_invalid", extra.exception.code)

    def test_route_canary_is_complete_minimal_and_source_grounded(self):
        request = build_route_canary_request("fixture")
        self.assertEqual(160, request["catalog"]["cardCount"])
        self.assertEqual(160, len(request["catalog"]["cards"]))
        self.assertEqual("NAR-009", request["catalog"]["cards"][0]["cardId"])
        self.assertEqual(0, request["constraints"]["modelRejectionDetailLimit"])

    def test_model_json_parser_allows_only_raw_object_or_empty_json_fence(self):
        expected = {"selected": [], "noCardReason": "No supported Card."}
        self.assertEqual(expected, _parse_model_json(json.dumps(expected), label="route"))
        fenced = "```json\n" + json.dumps(expected) + "\n```"
        self.assertEqual(expected, _parse_model_json(fenced, label="route"))
        invalid = (
            "Here is the result:\n" + fenced,
            fenced + "\nAdditional prose",
            "```json\n{bad}\n```",
            "[]",
        )
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ProviderRuntimeError) as caught:
                    _parse_model_json(value, label="route")
                self.assertEqual("provider_malformed_output", caught.exception.code)

    def test_route_specific_canary_failure_does_not_claim_verified(self):
        registry = self.registry(HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR="route-anchor-invalid")
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertFalse(probe["verified"])
        self.assertEqual("semantic_router_contract_invalid", probe["reasonCode"])
        self.assertFalse(registry._probe_is_current(probe))

    def test_distillation_canary_failure_does_not_revoke_card_or_route_verification(self):
        expected = {
            "distillation-schema-invalid": "semantic_distillation_contract_invalid",
            "distillation-anchor-invalid": "semantic_distillation_evidence_invalid",
            "distillation-empty": "semantic_distillation_canary_empty",
            "distillation-runtime-mismatch": "provider_verification_mismatch",
        }
        for behavior, reason in expected.items():
            with self.subTest(behavior=behavior):
                registry = self.registry(HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR=behavior)
                registry.config["selection"] = {
                    "providerId": "fake-test",
                    "modelId": "fake-structured-v1",
                }
                probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
                self.assertTrue(probe["verified"])
                self.assertTrue(registry._probe_is_current(probe))
                self.assertFalse(probe["distillationVerified"])
                self.assertEqual(reason, probe["distillationReasonCode"])
                self.assertEqual(CARD_VERIFIED_CAPABILITIES, probe["verifiedCapabilities"])
                self.assertEqual(probe["probeId"], registry.verified_selection(allow_test=True)["probeId"])
                with self.assertRaises(ProviderRuntimeError) as caught:
                    registry.verified_distillation_selection(allow_test=True)
                self.assertEqual("semantic_distillation_verification_required", caught.exception.code)

    def test_hapa_llada_adapter_uses_bearer_and_attested_versions(self):
        server, thread, endpoint = self._fixture_server(mode="llada")
        try:
            registry = self.registry(
                HAPA_WISDOM_STUDIO_LLADA_URL=endpoint,
                HAPA_LLADA_NODE_TOKEN="llada-secret-token",
                HAPA_WISDOM_STUDIO_LLADA_PROVIDER_VERSION="git:bf827ed",
                HAPA_WISDOM_STUDIO_LLADA_MODEL_VERSION="hf:5aa66bab",
            )
            probe = registry.probe("hapa-llada-local", depth="canary", model_id="fixture-model")
            self.assertTrue(probe["verified"])
            self.assertEqual("git:bf827ed", probe["providerVersion"])
            self.assertEqual("hf:5aa66bab", probe["modelVersion"])
            protected = [item for item in FixtureProviderHandler.requests if item["path"] in {"/capabilities", "/v1/models", "/v1/completions"}]
            self.assertTrue(protected)
            self.assertTrue(all(item["authorization"] == "Bearer llada-secret-token" for item in protected))
            self.assertNotIn("llada-secret-token", json.dumps(registry.document()))
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_hapa_llada_without_version_attestation_is_reachable_not_compatible(self):
        server, thread, endpoint = self._fixture_server(mode="llada")
        try:
            registry = self.registry(HAPA_WISDOM_STUDIO_LLADA_URL=endpoint, HAPA_LLADA_NODE_TOKEN="llada-secret-token")
            reached = registry.probe("hapa-llada-local", depth="reachability")
            self.assertTrue(reached["reachable"])
            compatible = registry.probe("hapa-llada-local", depth="compatibility")
            self.assertTrue(compatible["reachable"])
            self.assertFalse(compatible["compatible"])
            self.assertEqual("version_attestation_missing", compatible["reasonCode"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_selection_is_sanitized_persistent_and_invalidates_probe(self):
        registry = self.registry()
        registry.probes["ollama-local"] = {"schemaVersion": "hapa.provider-probe.v1", "verified": True}
        document = registry.set_selection("ollama-local", "qwen3.5:2b")
        self.assertEqual({"providerId": "ollama-local", "modelId": "qwen3.5:2b"}, document["selection"])
        self.assertIsNone(registry.get("ollama-local")["probe"])
        stored = self.config.read_text(encoding="utf-8")
        self.assertNotIn("token", stored.lower())
        restored = self.registry()
        self.assertEqual(document["selection"], restored.selection())


class ProviderSurfaceParityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Path(self.temp.name) / "providers.json"
        self.env = {
            "HAPA_WISDOM_STUDIO_PROVIDER_CONFIG": str(self.config),
            "HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1",
        }
        self.registry = ProviderRegistry(config_path=self.config, env=self.env, enable_fake=True)
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=Path(self.temp.name) / "api.sqlite3", token="test-token", provider_registry=self.registry)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, path, method="GET", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.loads(response.read())

    def test_api_list_probe_and_cli_use_the_same_documents(self):
        listed = self.request("/v1/providers")
        self.assertEqual("hapa.provider-registry.v1", listed["schemaVersion"])
        probed = self.request("/v1/providers/fake-test/probe", "POST", {"depth": "canary", "modelId": "fake-structured-v1"})
        self.assertEqual("hapa.provider-probe.v1", probed["schemaVersion"])
        self.assertEqual(probed, self.request("/v1/providers/fake-test")["probe"])

        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=False), redirect_stdout(output):
            code = cli.main(["providers", "probe", "fake-test", "--depth", "canary", "--model", "fake-structured-v1"])
        self.assertEqual(0, code)
        cli_probe = json.loads(output.getvalue())
        for key in ("schemaVersion", "providerId", "depth", "configured", "reachable", "compatible", "verified", "reasonCode", "testOnly", "productionEligible"):
            self.assertEqual(probed[key], cli_probe[key])


if __name__ == "__main__":
    unittest.main()
