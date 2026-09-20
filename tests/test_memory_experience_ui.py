from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MemoryExperienceUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "memory-experience.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "memory-experience.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_experience_surface_exposes_semantic_zoom_chronology_and_sideways_views(self) -> None:
        for value in (
            "memory-experience-summary", "memory-zoom-path", "memory-phase-select",
            "memory-episode-select", "memory-event-viewport", "memory-event-rows",
            "memory-source-detail", "memory-sideways-grid",
        ):
            self.assertIn(f'id="{value}"', self.html)
        for phrase in (
            "SOURCE CHRONOLOGY · SEMANTIC ZOOM",
            "Source time ≠ ingestion time",
            "Decisions, cases, and character memory",
            "Browsing root → phase → episode → exact source performs no model call",
        ):
            self.assertIn(phrase.lower(), self.html.lower())

    def test_virtualized_keyboard_table_and_exact_source_detail_use_read_only_routes(self) -> None:
        for fragment in (
            "/v1/memory/experience-overview",
            "/v1/memory/imports/", "/occurrences?offset=",
            "data-memory-witness", "representationRecordDigest",
            "Math.floor(viewport.scrollTop/memoryExperience.rowHeight)",
            "memoryExperience.overscan",
            "ArrowDown", "ArrowUp", "sourceTime", "ingestedAt",
            "authorityScope", "modelInvocationPerformed!==false",
            "legacyFallbackCount", "LEGACY OCCURRENCE-BOUND",
        ):
            self.assertIn(fragment, self.javascript)
        for forbidden in (
            "method:'POST'", "method: 'POST'", "/v1/providers/", "/mode-runs",
            "/ai-jobs", "/decision",
        ):
            self.assertNotIn(forbidden, self.javascript)

    def test_rgb_labels_responsive_layout_reduced_motion_and_javascript_are_valid(self) -> None:
        for value in ('data-memory-lens="red"', 'data-memory-lens="blue"', 'data-memory-lens="green"'):
            self.assertIn(value, self.html)
        self.assertIn("@media(max-width:650px)", self.css)
        self.assertIn("@media(prefers-reduced-motion:reduce)", self.css)
        subprocess.run(
            ["node", "--check", str(ROOT / "web" / "memory-experience.js")],
            check=True,
            capture_output=True,
            text=True,
        )

    def test_manifest_registers_schema_route_capability_and_truth_boundary(self) -> None:
        self.assertEqual(
            "schemas/memory-experience-overview.schema.json",
            self.manifest["interfaces"]["memoryExperienceOverviewSchema"],
        )
        self.assertIn(
            "accessible-memory-chronology-semantic-zoom",
            self.manifest["capabilities"],
        )
        plane = self.manifest["memoryOperationsPlane"]
        self.assertIn("without invoking a model", plane["experienceBoundary"])
        self.assertIn("GET /v1/memory/experience-overview", plane["studioApi"]["experienceOverview"])


if __name__ == "__main__":
    unittest.main()
