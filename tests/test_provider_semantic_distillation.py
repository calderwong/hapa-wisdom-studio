import copy
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.providers import (
    ADAPTER_VERSION,
    ALL_VERIFIED_CAPABILITIES,
    CARD_VERIFIED_CAPABILITIES,
    DISTILLATION_INVOCATION_VERSION,
    ProviderRegistry,
    ProviderRuntimeError,
    _distillation_verification_digest,
    build_distillation_canary_request,
    semantic_distillation_canary_contract,
    semantic_distillation_prompt_template,
)
from hapa_wisdom_studio.semantic_distiller import (
    build_distillation_request,
    default_semantic_distillation_fixture,
    distillation_model_prompt,
)


class DistillationOllamaHandler(BaseHTTPRequestHandler):
    model = "fixture-model"
    model_digest = "a" * 64
    result = None
    raw_content = None
    requests = []

    def log_message(self, format, *args):
        return

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).requests.append({"method": "GET", "path": self.path})
        if self.path == "/api/version":
            return self._send({"version": "0.24.0"})
        if self.path == "/api/tags":
            return self._send({"models": [{"name": self.model, "digest": self.model_digest}]})
        return self._send({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).requests.append({"method": "POST", "path": self.path, "body": body})
        if self.path != "/api/chat":
            return self._send({"error": "not found"}, 404)
        content = self.raw_content
        if content is None:
            content = json.dumps(self.result)
        return self._send({
            "model": self.model,
            "done": True,
            "message": {"role": "assistant", "content": content},
        })


class SemanticDistillationProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Path(self.temp.name) / "providers.json"
        self.fixture = default_semantic_distillation_fixture()

    def tearDown(self):
        self.temp.cleanup()

    def fake_registry(self):
        registry = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
            timeout=0.1,
        )
        registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        probe = registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.assertTrue(probe["verified"])
        return registry

    def request_for(self, registry, **provenance_overrides):
        provenance = registry.distillation_provenance(
            invocation_id="semantic-distillation-test-1",
            requested_at="2026-07-13T00:00:00Z",
            allow_test=True,
        )
        provenance.update(provenance_overrides)
        return build_distillation_request(
            self.fixture["unit"],
            self.fixture["sourceText"],
            provenance,
        )

    def test_provenance_requires_a_current_production_eligible_verification(self):
        unselected = ProviderRegistry(config_path=self.config, env={}, enable_fake=False)
        with self.assertRaises(ProviderRuntimeError) as absent:
            unselected.distillation_provenance()
        self.assertEqual("provider_selection_required", absent.exception.code)

        registry = self.fake_registry()
        with self.assertRaises(ProviderRuntimeError) as production:
            registry.distillation_provenance()
        self.assertEqual("provider_not_production_eligible", production.exception.code)

    def test_raw_result_and_all_version_bindings_are_preserved_for_the_sealer(self):
        registry = self.fake_registry()
        request = self.request_for(registry)
        expected = {
            "schemaVersion": "hapa.semantic-distillation-provider-result.v1",
            "requestId": request["requestId"],
            "candidates": [],
        }
        invocation = registry.invoke_distillation(request, allow_test=True)

        self.assertEqual(DISTILLATION_INVOCATION_VERSION, invocation["schemaVersion"])
        self.assertEqual(expected, invocation["providerResult"])
        self.assertEqual(digest_text(distillation_model_prompt(request)), invocation["executionProvenance"]["promptDigest"])
        self.assertEqual(semantic_distillation_prompt_template(), invocation["executionProvenance"]["promptTemplate"])
        self.assertEqual(request["execution"]["provider"]["version"], invocation["executionProvenance"]["providerVersion"])
        self.assertEqual(request["execution"]["model"]["version"], invocation["executionProvenance"]["modelVersion"])
        self.assertEqual(request["execution"]["adapter"]["version"], invocation["executionProvenance"]["adapterVersion"])
        self.assertEqual(
            registry.probes["fake-test"]["distillationVerificationDigest"],
            invocation["verification"]["distillationVerificationDigest"],
        )
        self.assertFalse(invocation["authority"]["canonMutationPerformed"])
        self.assertFalse(invocation["productionEligible"])

    def test_offline_malformed_and_schema_invalid_provider_results_fail_closed(self):
        expectations = {
            "offline": "provider_offline",
            "malformed": "provider_malformed_output",
            "schema-invalid": "semantic_distillation_contract_invalid",
        }
        for behavior, expected_code in expectations.items():
            with self.subTest(behavior=behavior):
                registry = self.fake_registry()
                request = self.request_for(registry)
                registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = behavior
                with self.assertRaises(ProviderRuntimeError) as caught:
                    registry.invoke_distillation(request, allow_test=True)
                self.assertEqual(expected_code, caught.exception.code)

    def test_request_and_runtime_metadata_drift_are_rejected(self):
        registry = self.fake_registry()

        wrong_model = self.request_for(registry, modelVersion="fixture-drifted-2.0.0")
        with self.assertRaises(ProviderRuntimeError) as request_drift:
            registry.invoke_distillation(wrong_model, allow_test=True)
        self.assertEqual("provider_verification_mismatch", request_drift.exception.code)

        wrong_prompt = self.request_for(
            registry,
            promptTemplate={
                "id": "wisdom-semantic-distillation",
                "version": "2.0.0",
                "digest": "b" * 64,
            },
        )
        with self.assertRaises(ProviderRuntimeError) as prompt_drift:
            registry.invoke_distillation(wrong_prompt, allow_test=True)
        self.assertEqual("semantic_distillation_prompt_mismatch", prompt_drift.exception.code)

        current = self.request_for(registry)
        registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = "distillation-runtime-mismatch"
        with self.assertRaises(ProviderRuntimeError) as runtime_drift:
            registry.invoke_distillation(current, allow_test=True)
        self.assertEqual("provider_verification_mismatch", runtime_drift.exception.code)

    def start_ollama(self):
        DistillationOllamaHandler.result = None
        DistillationOllamaHandler.raw_content = None
        DistillationOllamaHandler.requests = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), DistillationOllamaHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_address[1]}"

    def verified_ollama_registry(self, endpoint):
        registry = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_OLLAMA_URL": endpoint},
            enable_fake=False,
            timeout=1,
        )
        registry.set_selection("ollama-local", "fixture-model")
        checked_at = datetime.now(timezone.utc)
        canary_request = build_distillation_canary_request(
            "ollama-local",
            provider_version="0.24.0",
            adapter_id="ollama-native",
            model_id="fixture-model",
            model_version="sha256:" + "a" * 64,
        )
        probe = {
            "schemaVersion": "hapa.provider-probe.v1",
            "providerId": "ollama-local",
            "probeId": "provider-probe-semantic-test",
            "depth": "canary",
            "configured": True,
            "reachable": True,
            "compatible": True,
            "verified": True,
            "reasonCode": "verified_card_and_route_structured_inference",
            "checkedAt": checked_at.isoformat().replace("+00:00", "Z"),
            "expiresAt": (checked_at + timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
            "modelId": "fixture-model",
            "modelVersion": "sha256:" + "a" * 64,
            "providerVersion": "0.24.0",
            "canaryResponseDigest": "c" * 64,
            "routeCanaryResponseDigest": "d" * 64,
            "distillationVerified": True,
            "distillationReasonCode": "verified_semantic_distillation_v1",
            "distillationCanaryContract": semantic_distillation_canary_contract(),
            "distillationCanaryRequestDigest": canary_request["requestDigest"],
            "distillationCanaryPromptDigest": digest_text(distillation_model_prompt(canary_request)),
            "distillationCanaryResponseDigest": "e" * 64,
            "distillationCanarySealedBatchDigest": "f" * 64,
            "distillationVerificationDigest": None,
            "verifiedCapabilities": list(ALL_VERIFIED_CAPABILITIES),
            "adapter": {"id": "ollama-native", "version": ADAPTER_VERSION},
            "testOnly": False,
            "productionEligible": True,
            "truthStatus": "runtime-observation",
            "models": [{
                "id": "fixture-model",
                "version": "sha256:" + "a" * 64,
                "eligible": True,
            }],
        }
        probe["distillationVerificationDigest"] = _distillation_verification_digest(probe)
        registry.probes["ollama-local"] = probe
        return registry

    def test_distillation_readiness_rejects_stale_schema_version_and_digest_drift(self):
        registry = self.fake_registry()
        pristine = copy.deepcopy(registry.probes["fake-test"])
        self.assertTrue(registry._probe_is_current(pristine))
        self.assertTrue(registry._distillation_probe_is_current(pristine))

        mutations = {
            "stale": lambda probe: probe.update({"expiresAt": "2000-01-01T00:00:00Z"}),
            "schema": lambda probe: probe["distillationCanaryContract"].update({
                "providerResultSchemaVersion": "hapa.semantic-distillation-provider-result.v2",
            }),
            "version": lambda probe: probe["distillationCanaryContract"]["promptTemplate"].update({
                "version": "2.0.0",
            }),
            "request-digest": lambda probe: probe.update({"distillationCanaryRequestDigest": "0" * 64}),
            "response-digest": lambda probe: probe.update({"distillationCanaryResponseDigest": "1" * 64}),
            "verification-digest": lambda probe: probe.update({"distillationVerificationDigest": "not-a-digest"}),
        }
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                changed = copy.deepcopy(pristine)
                mutate(changed)
                registry.probes["fake-test"] = changed
                self.assertFalse(registry._distillation_probe_is_current(changed))
                if label != "stale":
                    self.assertTrue(registry._probe_is_current(changed))
                with self.assertRaises(ProviderRuntimeError) as caught:
                    registry.verified_distillation_selection(allow_test=True)
                expected = (
                    "provider_verification_required"
                    if label == "stale" else
                    "semantic_distillation_verification_required"
                )
                self.assertEqual(expected, caught.exception.code)
        registry.probes["fake-test"] = pristine

    def test_prompt_identity_requires_exact_quote_preflight_revision(self):
        template = semantic_distillation_prompt_template()
        self.assertEqual("1.0.1", template["version"])
        self.assertRegex(template["digest"], r"^[a-f0-9]{64}$")

    def test_card_verified_probe_alone_cannot_claim_semantic_distillation_ready(self):
        registry = self.verified_ollama_registry("http://127.0.0.1:9")
        probe = registry.probes["ollama-local"]
        probe.update({
            "distillationVerified": False,
            "distillationReasonCode": "semantic_distillation_verification_required",
            "distillationCanaryRequestDigest": None,
            "distillationCanaryPromptDigest": None,
            "distillationCanaryResponseDigest": None,
            "distillationCanarySealedBatchDigest": None,
            "distillationVerificationDigest": None,
            "verifiedCapabilities": list(CARD_VERIFIED_CAPABILITIES),
        })

        readiness = registry.readiness()
        self.assertEqual("provider-ready", readiness["state"])
        self.assertTrue(readiness["operations"]["cardReasoning"]["available"])
        self.assertTrue(readiness["operations"]["semanticCardRouting"]["available"])
        self.assertFalse(readiness["operations"]["semanticDistillation"]["available"])
        self.assertEqual(
            "semantic_distillation_verification_required",
            readiness["operations"]["semanticDistillation"]["reasonCode"],
        )
        with self.assertRaises(ProviderRuntimeError) as caught:
            registry.distillation_provenance()
        self.assertEqual("semantic_distillation_verification_required", caught.exception.code)

    def test_ollama_uses_distillation_prompt_schema_and_preserves_nonempty_raw_result(self):
        server, thread, endpoint = self.start_ollama()
        try:
            registry = self.verified_ollama_registry(endpoint)
            provenance = registry.distillation_provenance(
                invocation_id="semantic-distillation-ollama-1",
                requested_at="2026-07-13T00:00:00Z",
            )
            request = build_distillation_request(
                self.fixture["unit"],
                self.fixture["sourceText"],
                provenance,
            )
            raw = copy.deepcopy(self.fixture["providerResult"])
            raw["requestId"] = request["requestId"]
            DistillationOllamaHandler.result = raw

            invocation = registry.invoke_distillation(request)
            self.assertEqual(raw, invocation["providerResult"])
            self.assertTrue(invocation["productionEligible"])
            posted = next(item for item in DistillationOllamaHandler.requests if item["method"] == "POST")
            schema = posted["body"]["format"]
            self.assertEqual(["schemaVersion", "requestId", "candidates"], schema["required"])
            candidate = schema["properties"]["candidates"]["items"]["properties"]
            self.assertIn("semanticKind", candidate)
            self.assertIn("counterevidenceQuotes", candidate)
            self.assertEqual(distillation_model_prompt(request), posted["body"]["messages"][0]["content"])
            self.assertFalse(posted["body"]["stream"])
            self.assertEqual(0, posted["body"]["options"]["temperature"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_ollama_invalid_json_and_invalid_schema_never_become_candidates(self):
        server, thread, endpoint = self.start_ollama()
        try:
            registry = self.verified_ollama_registry(endpoint)
            provenance = registry.distillation_provenance(
                invocation_id="semantic-distillation-ollama-invalid",
                requested_at="2026-07-13T00:00:00Z",
            )
            request = build_distillation_request(
                self.fixture["unit"],
                self.fixture["sourceText"],
                provenance,
            )

            DistillationOllamaHandler.raw_content = "{not-json"
            with self.assertRaises(ProviderRuntimeError) as malformed:
                registry.invoke_distillation(request)
            self.assertEqual("provider_malformed_output", malformed.exception.code)

            DistillationOllamaHandler.raw_content = json.dumps({
                "schemaVersion": "hapa.semantic-distillation-provider-result.v1",
                "requestId": request["requestId"],
            })
            with self.assertRaises(ProviderRuntimeError) as invalid:
                registry.invoke_distillation(request)
            self.assertEqual("semantic_distillation_contract_invalid", invalid.exception.code)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
