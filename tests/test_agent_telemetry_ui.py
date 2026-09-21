from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AgentTelemetryUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "ai-jobs.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "ai-jobs.css").read_text(encoding="utf-8")
        cls.projection = (ROOT / "hapa_wisdom_studio" / "agent_telemetry.py").read_text(
            encoding="utf-8"
        )

    def test_activity_explains_project_scope_unknowns_and_quality_boundary(self) -> None:
        combined = self.html + self.script
        for fragment in (
            "PROJECT-SCOPED · BODY-FREE",
            "Model cost, latency and outcome telemetry",
            "unknowns stay unknown",
            "/agent-telemetry",
            "No token receipt is available",
            "not currency",
            "Technical metrics do not prove literary quality",
        ):
            self.assertIn(fragment, combined)

    def test_slow_offline_degraded_and_narrow_states_are_visible(self) -> None:
        combined = self.script + self.styles + self.projection
        for fragment in ("'slow'", "'degraded'", "offline", ".studio-telemetry-grid", "grid-template-columns: 1fr"):
            self.assertIn(fragment, combined)


if __name__ == "__main__":
    unittest.main()
