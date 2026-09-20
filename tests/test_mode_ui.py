from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ModeStudioUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "mode-studio.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "mode-studio.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_six_modes_are_visibly_distinct_and_authority_is_plain_language(self):
        self.assertIn('data-view="mode-studio"', self.html)
        self.assertIn('id="view-mode-studio"', self.html)
        for mode in ("evaluate", "recommend", "enhance", "storyboard", "generate", "update"):
            self.assertIn(f'data-mode-contract="{mode}"', self.html)
            self.assertIn(f"{mode}:", self.javascript)
        self.assertIn("Evaluate and Recommend cannot rewrite", self.html)
        self.assertIn("Generate create separate inert variants", self.html)
        self.assertIn("Update requires one exact Patch Preview revision", self.html)
        self.assertIn("GENERATE · NEVER MERGE", self.javascript)
        self.assertIn("EXACT TARGET REQUIRED", self.javascript)

    def test_ui_uses_standard_api_and_exposes_replay_recovery_idempotency(self):
        self.assertIn("/mode-runs`,", self.javascript)
        self.assertIn("/mode-runs/${encodeURIComponent(runId)}/replay", self.javascript)
        self.assertIn("/mode-runs/recover", self.javascript)
        self.assertIn("idempotencyKey", self.javascript)
        self.assertIn("Exact prior receipt returned · no work repeated", self.javascript)
        self.assertIn("loadModeStudioRuns", self.javascript)
        self.assertIn("loadEvents", self.javascript)

    def test_preflight_exposes_exact_binding_canary_budget_provenance_and_warnings(self):
        for identifier in (
            'id="mode-studio-preflight"',
            'id="mode-studio-preflight-grid"',
            'id="mode-studio-warnings"',
        ):
            self.assertIn(identifier, self.html)
        for phrase in (
            "modeStudioPreflightProfiles",
            "CAPABILITY CANARY",
            "TOKEN BUDGET",
            "PROVENANCE",
            "Exact prompt tokens are counted and sealed at dispatch",
            "renderModeStudioPreflight",
        ):
            self.assertIn(phrase, self.javascript)
        self.assertIn("16,000 completion tokens", self.javascript)
        self.assertIn("12,000 completion tokens", self.javascript)
        self.assertIn("1,400 completion tokens", self.javascript)

    def test_ui_is_keyboard_and_mobile_usable(self):
        self.assertIn('role="radiogroup"', self.html)
        self.assertIn('role="radio"', self.html)
        self.assertIn("ArrowRight", self.javascript)
        self.assertIn("ArrowLeft", self.javascript)
        self.assertIn("@media (max-width: 720px)", self.css)
        self.assertIn(":focus", (ROOT / "web" / "styles.css").read_text(encoding="utf-8"))

    def test_ui_assets_are_registered(self):
        self.assertIn('<link rel="stylesheet" href="/mode-studio.css">', self.html)
        self.assertIn('<script src="/mode-studio.js" defer></script>', self.html)
        self.assertTrue((ROOT / "web" / "mode-studio.js").is_file())
        self.assertTrue((ROOT / "web" / "mode-studio.css").is_file())

    def test_manifest_registers_routes_schemas_capabilities_and_plane(self):
        interfaces = self.manifest["interfaces"]
        self.assertTrue(interfaces["modeRuns"].endswith("/v1/projects/{projectId}/mode-runs"))
        self.assertTrue(interfaces["modeRunReplay"].endswith("/{runId}/replay"))
        for key, path in {
            "modeOrchestrationCommandSchema": "schemas/mode-orchestration-command.schema.json",
            "modeOrchestrationResultSchema": "schemas/mode-orchestration-result.schema.json",
            "modeOrchestrationRunSchema": "schemas/mode-orchestration-run.schema.json",
            "modeOrchestrationReplaySchema": "schemas/mode-orchestration-replay.schema.json",
            "modeOrchestrationRecoverySchema": "schemas/mode-orchestration-recovery.schema.json",
        }.items():
            self.assertEqual(path, interfaces[key])
            self.assertTrue((ROOT / path).is_file())
        self.assertIn("distinct-creative-mode-orchestration", self.manifest["capabilities"])
        self.assertIn("mode-orchestration-ui-api-cli-parity", self.manifest["capabilities"])
        self.assertEqual(
            ["evaluate", "recommend", "enhance", "storyboard", "generate", "update"],
            self.manifest["modeOrchestrationPlane"]["modes"],
        )


if __name__ == "__main__":
    unittest.main()
