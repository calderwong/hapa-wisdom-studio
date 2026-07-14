import unittest

from hapa_wisdom_studio.readiness import (
    ALL_MODES,
    UnavailableModeError,
    build_readiness,
    require_mode,
)


class ReadinessContractTests(unittest.TestCase):
    def test_deterministic_state_exposes_only_evidence_brief(self):
        readiness = build_readiness(checked_at="2026-07-12T00:00:00Z")

        self.assertEqual("hapa.ai-readiness.v1", readiness["schemaVersion"])
        self.assertEqual("deterministic", readiness["state"])
        self.assertTrue(readiness["modes"]["evaluate"]["available"])
        self.assertEqual("deterministic-scaffold", readiness["modes"]["evaluate"]["execution"])
        self.assertFalse(readiness["modes"]["evaluate"]["semantic"])
        for mode in set(ALL_MODES) - {"evaluate"}:
            self.assertFalse(readiness["modes"][mode]["available"], mode)
            self.assertEqual("unavailable", readiness["modes"][mode]["state"], mode)
        self.assertFalse(readiness["operations"]["semanticDistillation"]["available"])
        self.assertFalse(readiness["operations"]["avatarParticipation"]["available"])

    def test_provider_ready_requires_verified_structured_inference(self):
        degraded = build_readiness(
            provider_configured=True,
            adapter_implemented=True,
            provider_reachable=True,
            provider_verified=False,
            checked_at="2026-07-12T00:00:00Z",
        )
        self.assertEqual("degraded", degraded["state"])
        self.assertEqual("inference_probe_failed", degraded["provider"]["reasonCode"])
        self.assertFalse(degraded["modes"]["generate"]["available"])

        ready = build_readiness(
            provider_configured=True,
            adapter_implemented=True,
            provider_reachable=True,
            provider_verified=True,
            provider_id="provider:test",
            adapter_id="adapter:test",
            model_id="model:test",
            checked_at="2026-07-12T00:00:00Z",
        )
        self.assertEqual("provider-ready", ready["state"])
        self.assertTrue(ready["provider"]["verified"])
        self.assertTrue(ready["operations"]["semanticDistillation"]["available"])
        self.assertTrue(ready["operations"]["avatarParticipation"]["available"])
        for mode in ALL_MODES:
            self.assertTrue(ready["modes"][mode]["available"], mode)

    def test_configured_provider_without_adapter_is_degraded(self):
        readiness = build_readiness(
            provider_configured=True,
            adapter_implemented=False,
            provider_reachable=False,
            provider_verified=False,
            checked_at="2026-07-12T00:00:00Z",
        )

        self.assertEqual("degraded", readiness["state"])
        self.assertEqual("adapter_not_implemented", readiness["provider"]["reasonCode"])
        self.assertTrue(readiness["modes"]["evaluate"]["available"])
        self.assertEqual("degraded", readiness["modes"]["enhance"]["state"])
        self.assertFalse(readiness["modes"]["enhance"]["available"])

    def test_core_unavailable_disables_every_mode(self):
        readiness = build_readiness(core_available=False, checked_at="2026-07-12T00:00:00Z")

        self.assertEqual("unavailable", readiness["state"])
        self.assertFalse(readiness["core"]["available"])
        self.assertTrue(all(not item["available"] for item in readiness["modes"].values()))

    def test_require_mode_returns_available_status_and_rejects_unavailable(self):
        readiness = build_readiness(checked_at="2026-07-12T00:00:00Z")

        self.assertEqual("deterministic-scaffold", require_mode("evaluate", readiness)["execution"])
        with self.assertRaises(UnavailableModeError) as caught:
            require_mode("generate", readiness)
        self.assertEqual("generate", caught.exception.mode)
        self.assertFalse(caught.exception.mode_status["available"])
        with self.assertRaisesRegex(ValueError, "unsupported mode"):
            require_mode("telepathy", readiness)


if __name__ == "__main__":
    unittest.main()
