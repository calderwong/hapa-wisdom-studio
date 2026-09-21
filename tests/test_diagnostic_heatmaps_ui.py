from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DiagnosticHeatmapUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "diagnostic-heatmaps.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "diagnostic-heatmaps.css").read_text(encoding="utf-8")

    def test_complete_states_truth_boundaries_and_exact_source_recovery_are_visible(self) -> None:
        for identifier in (
            "diagnostic-heatmaps-open", "diagnostic-heatmaps-dialog", "diagnostic-heatmaps-title",
            "diagnostic-heatmaps-search", "diagnostic-heatmaps-state", "diagnostic-heatmaps-refresh",
            "diagnostic-heatmaps-summary", "diagnostic-heatmaps-rows", "diagnostic-heatmaps-detail",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for phrase in (
            "Navigation, not a grade", "Not measured is never rendered as zero",
            "not research standards or quality targets", "Pacing proxy", "Attention", "Emotion",
            "Cognitive-load proxy", "Voice coverage", "Continuity", "Retry exact data",
            "No approximate source jump was used", "Open exact span", "qualityJudgment",
        ):
            self.assertIn(phrase, self.html + self.javascript)

    def test_heatmap_is_a_keyboard_table_with_responsive_internal_overflow(self) -> None:
        self.assertIn('aria-label="Scrollable diagnostic heatmap and table alternative"', self.html)
        self.assertIn('type="button" data-diagnostic-unit', self.javascript)
        self.assertIn("aria-pressed", self.javascript)
        self.assertIn("overflow:auto", self.styles)
        self.assertIn("min-width:1200px", self.styles)
        self.assertIn("@media(max-width:900px)", self.styles)
        self.assertIn("@media(max-width:560px)", self.styles)

    def test_javascript_is_syntactically_valid(self) -> None:
        checked = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "diagnostic-heatmaps.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, checked.returncode, checked.stderr)


if __name__ == "__main__":
    unittest.main()
