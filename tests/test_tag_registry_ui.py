from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class TagRegistryUISurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_wisdom_library_exposes_canonical_facets_resolution_search_and_replay(self):
        for identifier in (
            "tag-registry-title",
            "tag-registry-status",
            "tag-registry-audit",
            "tag-category-filter",
            "tag-family-filter",
            "tag-filter",
            "tag-registry-query",
            "tag-registry-resolve",
            "tag-registry-search",
            "tag-registry-replay",
            "tag-registry-result",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn("387 exact Group Tags labels", self.html)
        self.assertIn("four audited inflection pairs", self.html)
        self.assertIn("not a claimed learning taxonomy", self.html)

    def test_ui_calls_every_registry_read_contract_and_preserves_original_labels(self):
        for fragment in (
            "api('/v1/tag-registry')",
            "/v1/tag-registry/resolve?value=",
            "/v1/tag-registry/search?",
            "/v1/tag-registry/replay",
            "/v1/tag-registry/cards/",
            "/v1/tag-registry/aliases/",
            "/v1/tag-registry/${encodeURIComponent(resource)}/",
        ):
            self.assertIn(fragment, self.javascript)
        for function_name in (
            "renderTagRegistry",
            "renderTagFacetOptions",
            "changeTagFacet",
            "resolveTagRegistryQuery",
            "searchTagRegistry",
            "inspectTagRegistryResource",
            "replayTagRegistry",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("card.activation?.tags || []", self.javascript)
        self.assertIn("Exact original Group Tags labels", self.javascript)
        self.assertIn("Original source label →", self.javascript)
        self.assertIn("canonicalTagIds", self.javascript)
        self.assertIn("sourceTagText", self.javascript)
        self.assertIn("locatorId", self.javascript)
        self.assertIn("payload.error || payload.message", self.javascript)

    def test_registry_browser_and_card_projection_are_responsive_and_javascript_is_valid(self):
        for selector in (
            ".tag-registry-panel",
            ".tag-registry-audit",
            ".tag-facet-controls",
            ".tag-registry-query-row",
            ".tag-registry-result",
            ".canonical-card-tags",
            ".card-tag-projection",
        ):
            self.assertIn(selector, self.css)
        self.assertIn("@media (max-width: 720px)", self.css)
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
