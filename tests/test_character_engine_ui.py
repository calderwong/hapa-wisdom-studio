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

    def test_table_first_relationship_network_preserves_truth_and_keyboard_navigation(self) -> None:
        for identifier in (
            "character-network-open", "relationship-network-dialog",
            "relationship-network-search", "relationship-network-facet",
            "relationship-network-history", "relationship-network-perspective",
            "relationship-network-rows", "relationship-perspective-entries",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for phrase in (
            "TABLE-FIRST NETWORK", "Missing time means not recorded, never timeless",
            "Navigation facets come only from the stored relationship label",
            "Perspective-specific beliefs", "does not infer that a belief describes an edge",
            "currentRelationships", "supersedesRelationshipId", "sourceRevisionId",
            "timeReferences", "showModal", "data-character-crosslink",
        ):
            self.assertIn(phrase, self.javascript + self.html)
        self.assertIn("relationship-network-table-wrap", self.styles)
        self.assertIn("overflow:auto", self.styles)
        self.assertIn("@media(max-width:760px)", self.styles)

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
