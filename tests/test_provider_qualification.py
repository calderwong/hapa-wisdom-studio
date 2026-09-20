from __future__ import annotations

import copy
import hashlib
import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.provider_qualification import qualify_local_provider
from hapa_wisdom_studio.scene_role_canary import (
    RESULT_VERSION,
    SceneRoleCanaryError,
    build_actor_request,
    build_narrator_request,
    digest_json,
    validate_request,
    validate_result,
)


MODEL_ID = "hf.co/example/model:Q4_K_M"
MODEL_VERSION = "sha256:" + "a" * 64


def canonical_digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def valid_result(request):
    return {
        "schemaVersion": RESULT_VERSION,
        "role": request["role"],
        "executionId": request["executionId"],
        "sceneId": request["sceneId"],
        "characterInstanceId": request["characterInstanceId"],
        "proposedAction": "Mara turns the obsolete token over without exposing the route.",
        "dialogue": "It opens only questions now.",
        "intention": "Deflect the captain while keeping the route secret.",
        "prose": "The bell sounds as Mara turns the old token between two fingers.",
        "evidenceRefs": ["scene-evidence-bell", "scene-evidence-captain"],
        "actorResultDigests": list(request["actorResultDigests"]),
        "constraintAcknowledgements": list(request["constraints"]),
    }


class FixtureRegistry:
    def probe(self, provider_id, *, depth, model_id):
        self.provider_id = provider_id
        self.model_id = model_id
        return {
            "providerId": provider_id,
            "providerVersion": "fixture-runtime-1",
            "adapter": {"id": "fixture-adapter", "version": "1"},
            "modelId": model_id,
            "modelVersion": MODEL_VERSION,
            "reachable": True,
            "compatible": True,
            "verified": True,
            "reasonCode": "verified_card_and_route_structured_inference",
            "checkedAt": "2026-09-20T00:00:00Z",
            "expiresAt": "2026-09-20T02:00:00Z",
            "durationMs": 321,
            "models": [{"id": model_id, "version": MODEL_VERSION, "eligible": True}],
            "distillationVerified": True,
            "cardAnswerVerified": True,
            "storyboardVerified": True,
            "writerGenerationVerified": True,
            "canaryResponseDigest": "1" * 64,
            "routeCanaryResponseDigest": "2" * 64,
            "distillationVerificationDigest": "3" * 64,
            "cardAnswerVerificationDigest": "4" * 64,
            "storyboardVerificationDigest": "5" * 64,
            "writerGenerationVerificationDigest": "6" * 64,
        }

    def count_exact_chat_tokens(self, provider_id, model_id, messages):
        return {
            "schemaVersion": "hapa.exact-chat-token-count.v1",
            "providerId": provider_id,
            "providerVersion": "fixture-runtime-1",
            "adapterId": "fixture-adapter",
            "adapterVersion": "1",
            "modelId": model_id,
            "modelVersion": MODEL_VERSION,
            "chatTemplateDigest": "7" * 64,
            "promptTokenCount": 42,
            "measurementMode": "fixture",
            "liveExecuted": True,
            "messagesDigest": "8" * 64,
            "truthStatus": "observed-live-runtime",
            "productionEligible": True,
        }

    def invoke_scene_role(self, provider_id, request, *, model_id):
        checked = validate_request(request)
        result = validate_result(valid_result(checked), checked)
        return {
            "schemaVersion": "hapa.scene-role-provider-invocation.v1",
            "role": checked["role"],
            "executionId": checked["executionId"],
            "requestDigest": checked["requestDigest"],
            "promptRevision": checked["promptRevision"],
            "promptDigest": "9" * 64,
            "result": result,
            "resultDigest": digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": "fixture-runtime-1",
                "adapterId": "fixture-adapter",
                "adapterVersion": "1",
                "modelId": model_id,
                "modelVersion": MODEL_VERSION,
                "startedAt": "2026-09-20T00:00:00Z",
                "completedAt": "2026-09-20T00:00:01Z",
                "durationMs": 1_000,
                "liveExecuted": True,
            },
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": True,
                "runtimeMetrics": {"eval_count": 18},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
            "authority": {
                "outputDisposition": "scene-proposal-only",
                "worldAdjudicationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }


class SceneRoleContractTests(unittest.TestCase):
    def test_schemas_are_registered_and_closed_at_the_top_level(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "hapa-node.json").read_text(encoding="utf-8"))
        entries = manifest["interfaces"]
        expected = {
            "sceneRoleCanaryRequestSchema": "scene-role-canary-request.schema.json",
            "sceneRoleCanaryResultSchema": "scene-role-canary-result.schema.json",
            "localProviderCapabilityQualificationSchema": "local-provider-capability-qualification.schema.json",
        }
        for key, filename in expected.items():
            self.assertEqual(entries[key], f"schemas/{filename}")
            schema = json.loads((root / "schemas" / filename).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])

    def test_actor_and_narrator_are_closed_and_digest_bound(self):
        actor_request = validate_request(build_actor_request())
        actor_result = validate_result(valid_result(actor_request), actor_request)
        narrator_request = validate_request(build_narrator_request(digest_json(actor_result)))
        narrator_result = validate_result(valid_result(narrator_request), narrator_request)
        self.assertEqual(narrator_result["actorResultDigests"], [digest_json(actor_result)])

        widened = copy.deepcopy(actor_request)
        widened["authority"]["canonMutationAllowed"] = True
        widened["requestDigest"] = digest_json({key: value for key, value in widened.items() if key != "requestDigest"})
        with self.assertRaises(SceneRoleCanaryError):
            validate_request(widened)

        invented = valid_result(actor_request)
        invented["evidenceRefs"] = ["scene-evidence-invented"]
        with self.assertRaises(SceneRoleCanaryError):
            validate_result(invented, actor_request)

    def test_combined_qualification_keeps_capability_boundaries(self):
        rgb = {
            "schemaVersion": "hapa.memory-rgb-qualification.v1",
            "status": "qualified-for-candidate-memory-role-use",
            "provider": {
                "providerId": "ollama-local",
                "providerVersion": "fixture-runtime-1",
                "modelId": MODEL_ID,
                "modelRevision": MODEL_VERSION,
            },
            "trustedChecks": {
                "allRolesLiveExecuted": True,
                "sameFrozenInputSnapshot": True,
                "independentRedBlueExecutions": True,
                "greenBindsExactPeers": True,
                "allDimensionsPresent": True,
                "exactProviderVersionBound": True,
                "exactModelRevisionBound": True,
                "modelSelfCertificationAccepted": False,
            },
            "receiptIds": {"red": "r", "blue": "b", "green": "g"},
        }
        rgb["recordDigest"] = canonical_digest(rgb)
        report = qualify_local_provider(
            FixtureRegistry(),
            "ollama-local",
            MODEL_ID,
            rgb_qualification=rgb,
        )
        self.assertTrue(report["verified"])
        states = {item["capabilityId"]: item["state"] for item in report["capabilities"]}
        self.assertEqual(states["provider-reachability"], "reachable")
        self.assertEqual(states["provider-compatibility"], "compatible")
        self.assertEqual(states["memory-rgb-roles"], "verified")
        self.assertEqual(states["exact-token-context-compilation"], "verified")
        self.assertEqual(states["wisdom-card-work"], "verified")
        self.assertEqual(states["creative-actor"], "verified")
        self.assertEqual(states["narrator"], "verified")
        self.assertFalse(report["truthBoundary"]["oneCapabilityEnablesAnother"])
        self.assertEqual(len(report["reportDigest"]), 64)


if __name__ == "__main__":
    unittest.main()
