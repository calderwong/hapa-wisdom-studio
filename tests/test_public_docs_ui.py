from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PublicDocsUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "public-docs.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "public-docs.css").read_text(encoding="utf-8")

    def test_reader_exposes_truth_boundary_and_complete_states(self) -> None:
        combined = self.html + self.script
        for fragment in (
            "PACKAGED · ALLOWLISTED · READ-ONLY",
            "never filesystem paths",
            "Loading the documentation allowlist",
            "No public documents are packaged",
            "Guide unavailable",
            "Retry",
            "provenance.sourceId",
        ):
            self.assertIn(fragment, combined)

    def test_markdown_is_rendered_as_plain_text_and_focus_returns(self) -> None:
        self.assertIn("bodyNode.textContent = body", self.script)
        self.assertNotIn("bodyNode.innerHTML", self.script)
        self.assertIn("dialog.addEventListener('close', () => trigger.focus())", self.script)
        self.assertIn("encodeURIComponent(documentId)", self.script)

    def test_narrow_keyboard_and_reduced_motion_contracts_are_explicit(self) -> None:
        combined = self.html + self.styles
        for fragment in (
            'tabindex="0"',
            "@media (max-width: 720px)",
            "grid-template-columns: 1fr",
            "min-height: 44px",
            "overflow-x: auto",
            "@media (prefers-reduced-motion: reduce)",
        ):
            self.assertIn(fragment, combined)


if __name__ == "__main__":
    unittest.main()
