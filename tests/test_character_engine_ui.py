from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CharacterEngineUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "character-engine.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "character-engine.css").read_text(encoding="utf-8")

    def test_focused_workspace_has_edit_linkage_history_and_recovery_states(self) -> None:
        for identifier in (
            "character-engine", "character-engine-status", "character-engine-refresh",
            "character-engine-search", "character-resident-list", "character-dossier",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for phrase in (
            "Edit interpretation without rewriting evidence",
            "Goals", "Needs", "Fears", "Identity commitments", "Coping strategies",
            "Relationships · cross-linked, read-only", "Knowledge and belief · exact model revision",
            "Open the project Memory Inspector",
            "Source evidence", "Revision history", "Retry exact record", "Retry workspace",
            "expectedRevisionId", "human-attributed revision",
        ):
            self.assertIn(phrase, self.javascript + self.html)

    def test_narrow_layout_keyboard_controls_and_reduced_motion_are_explicit(self) -> None:
        for fragment in (
            "@media(max-width:899px)", "@media(max-width:620px)",
            "grid-template-columns:1fr", "overflow:auto", "scrollbar-gutter:stable",
            "@media(prefers-reduced-motion:reduce)",
        ):
            self.assertIn(fragment, self.styles)
        self.assertIn('type="button" data-character-id', self.javascript)
        self.assertIn("aria-current", self.javascript)
        self.assertIn("aria-live=\"polite\"", self.html)

    def test_character_engine_javascript_is_syntactically_valid(self) -> None:
        checked = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "character-engine.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, checked.returncode, checked.stderr)


if __name__ == "__main__":
    unittest.main()
