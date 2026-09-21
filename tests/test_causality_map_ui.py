from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CausalityMapUISurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.map_js = (ROOT / "web" / "causality-map.js").read_text(encoding="utf-8")
        cls.map_css = (ROOT / "web" / "causality-map.css").read_text(encoding="utf-8")

    def test_assets_parse_and_are_registered(self) -> None:
        self.assertIn('href="/causality-map.css"', self.html)
        self.assertIn('src="/causality-map.js"', self.html)
        for path in (ROOT / "web" / "app.js", ROOT / "web" / "causality-map.js"):
            completed = subprocess.run(
                ["node", "--check", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, completed.returncode, completed.stderr)

    def test_four_views_share_one_sealed_projection(self) -> None:
        for view, label in (
            ("plot", "Plot chain"),
            ("arc", "Character arcs"),
            ("braid", "Subplot braid"),
            ("records", "Records"),
        ):
            self.assertIn(f'data-causal-view="{view}"', self.html)
            self.assertIn(label, self.html)
        for function_name in (
            "causalFilteredProjection",
            "causalTopologicalOrder",
            "causalPlotMarkup",
            "causalCharacterLanes",
            "causalBraidLanes",
            "renderCausalVisuals",
            "renderCausalVisualState",
        ):
            self.assertIn(f"function {function_name}", self.map_js)
        self.assertIn("state.causalityGraph", self.map_js)
        self.assertNotIn("fetch(", self.map_js)

    def test_causal_sequence_and_uncertainty_are_not_color_only(self) -> None:
        for relation_copy in (
            "BECAUSE",
            "CHOICE",
            "CONSEQUENCE",
            "SEQUENCE ONLY",
        ):
            self.assertIn(relation_copy, self.map_js)
        self.assertIn("Solid lines are causal", self.map_js)
        self.assertIn("dashed violet links are sequence-only", self.map_js)
        self.assertIn("border-top:2px dashed", self.map_css)
        self.assertIn("border-top-style:double", self.map_css)
        for selector in (
            ".causal-map-edge{",
            ".causal-map-edge.is-qualified",
            ".causal-map-edge.is-weak",
            ".causal-map-edge.is-adjacency",
        ):
            self.assertIn(selector, self.map_css)

    def test_selection_exposes_exact_sources_story_cards_and_truth_boundary(self) -> None:
        for function_name in (
            "causalityLinkedStoryCards",
            "bindCausalityDetailActions",
            "openCausalitySource",
            "renderCausalitySelectionDetail",
        ):
            self.assertIn(f"function {function_name}", self.app)
        for copy in (
            "Exact source jumps",
            "Linked Story Cards",
            "exact causal source",
            "NOT CANON · READ ONLY",
            "canon mutation NO",
        ):
            self.assertIn(copy, self.app)
        self.assertIn("unit.contentDigest", self.app)
        self.assertIn("graph.hierarchyProjectionDigest", self.app)
        self.assertIn("activateView('storyboard')", self.app)

    def test_large_graph_controls_are_bounded_and_selection_safe(self) -> None:
        self.assertIn("limit: 32", self.map_js)
        self.assertIn("causalVisualState.limit += 32", self.map_js)
        self.assertIn("selectedId", self.map_js)
        self.assertIn("Show more stable objects", self.html)
        self.assertIn("shown ·", self.map_js)
        self.assertIn("matching ·", self.map_js)
        self.assertIn("total", self.map_js)
        self.assertIn("const seeds = new Set(neighborhood)", self.map_js)
        self.assertIn("Attention / sequence-only", self.html)

    def test_empty_and_narrow_states_refuse_inference(self) -> None:
        for boundary in (
            "does not infer character ownership",
            "No subplot identity is inferred",
            "no prose-derived fallback will be synthesized",
        ):
            self.assertIn(boundary, self.map_js)
        self.assertRegex(
            self.map_css,
            re.compile(r"@media\(max-width:720px\).*?\.causal-map-toolbar", re.DOTALL),
        )
        self.assertIn("min-width:0", self.map_css)
        self.assertIn("overflow:auto", self.map_css)


if __name__ == "__main__":
    unittest.main()
