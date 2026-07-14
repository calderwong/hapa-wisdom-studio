from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ReverseOutlineUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        start = cls.javascript.index("const reverseOutlineProjectionVersion")
        end = cls.javascript.index("function renderStoryboardGenerationChoices", start)
        cls.reverse_javascript = cls.javascript[start:end]

    def test_board_publishes_five_fields_truth_boundary_and_source_lineage(self) -> None:
        for identifier in (
            "reverse-outline-panel",
            "reverse-outline-board",
            "reverse-outline-detail",
            "reverse-outline-scale",
            "reverse-outline-group",
            "reverse-outline-plan-history-title",
            "reverse-outline-planning-only",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for label in (
            "Goal",
            "Conflict / pressure",
            "Decision / change",
            "Residue",
            "Reader yield",
        ):
            self.assertIn(label, self.reverse_javascript)
        self.assertIn("Order changes are inert branch plans.", self.html)
        self.assertIn("exact hierarchy/version/offset lineage", self.html)
        self.assertIn("sourceBinding?.manuscriptVersionId", self.reverse_javascript)
        self.assertIn("sourceBinding?.hierarchyProjectionDigest", self.reverse_javascript)
        self.assertIn("source.contentDigest", self.reverse_javascript)
        self.assertIn("Artifact lineage", self.reverse_javascript)

    def test_drag_keyboard_buttons_undo_and_cancel_only_stage_reversible_plans(self) -> None:
        self.assertRegex(self.reverse_javascript, r'draggable="true" tabindex="0"')
        self.assertIn('aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"', self.reverse_javascript)
        self.assertIn("cardNode.addEventListener('dragstart'", self.reverse_javascript)
        self.assertIn("cardNode.addEventListener('drop'", self.reverse_javascript)
        self.assertIn("event.altKey", self.reverse_javascript)
        self.assertIn("['ArrowUp','ArrowDown']", self.reverse_javascript)
        self.assertIn('data-outline-move="up"', self.reverse_javascript)
        self.assertIn('data-outline-move="down"', self.reverse_javascript)
        self.assertIn('id="reverse-outline-local-undo"', self.html)
        self.assertIn('id="reverse-outline-local-cancel"', self.html)
        self.assertIn("function undoReverseOutlineMove", self.reverse_javascript)
        self.assertIn("function cancelReverseOutlineDraft", self.reverse_javascript)
        self.assertIn("Create reversible branch plan", self.html)
        self.assertIn("originalUnitIds", self.reverse_javascript)
        self.assertIn("proposedUnitIds", self.reverse_javascript)
        self.assertIn("expectedCurrentEventId", self.reverse_javascript)
        self.assertIn("expectedCurrentEventDigest", self.reverse_javascript)
        self.assertIn("action === 'undo'", self.reverse_javascript)
        self.assertIn('data-outline-action="cancel"', self.reverse_javascript)
        self.assertIn("manuscript unchanged", self.reverse_javascript.lower())

    def test_ui_uses_only_reverse_outline_projection_plan_event_and_replay_routes(self) -> None:
        for fragment in (
            "/reverse-outline`",
            "/reverse-outline/plans`",
            "/reverse-outline/plans/${encodeURIComponent(plan.planId)}/events",
            "/reverse-outline/plans/${encodeURIComponent(planId)}/replay",
        ):
            self.assertIn(fragment, self.reverse_javascript)
        self.assertNotIn("/ingest", self.reverse_javascript)
        self.assertNotIn("/revision-head/decisions", self.reverse_javascript)
        self.assertNotIn("manuscript_versions", self.reverse_javascript)
        self.assertIn("manuscriptMutationPerformed !== false", self.reverse_javascript)
        self.assertIn("acceptedHeadMutationPerformed !== false", self.reverse_javascript)

    def test_exact_plain_manuscript_sync_uses_unicode_offsets_and_stable_unit_identity(self) -> None:
        self.assertIn("function unicodeOffsetToCodeUnit", self.javascript)
        self.assertIn("for (const character of String(value || ''))", self.javascript)
        self.assertIn("codeUnits += character.length; codePoints += 1", self.javascript)
        self.assertIn("function sliceUnicodeOffsets", self.javascript)
        self.assertIn("sliceUnicodeOffsets(state.manuscriptVersion.content", self.reverse_javascript)
        self.assertIn("state.manuscriptVersion?.id !== source.manuscriptVersionId", self.reverse_javascript)
        self.assertIn("state.hierarchy?.projectionDigest !== source.hierarchyProjectionDigest", self.reverse_javascript)
        self.assertIn("item.unitId === source.unitId", self.reverse_javascript)
        self.assertIn("unit.startOffset !== source.startOffset", self.reverse_javascript)
        self.assertIn("unit.contentDigest !== source.contentDigest", self.reverse_javascript)
        self.assertIn("await sha256Text(content) !== source.contentDigest", self.reverse_javascript)
        self.assertIn("Open exact span in plain manuscript", self.reverse_javascript)

    def test_atomic_card_states_responsive_layout_and_javascript_syntax(self) -> None:
        for selector in (
            '.reverse-outline-card[data-state="selected"]',
            '.reverse-outline-card[data-state="staged"]',
            '.reverse-outline-card[data-state="dragging"]',
            ".reverse-outline-card-fields",
            ".reverse-outline-detail",
        ):
            self.assertIn(selector, self.styles)
        self.assertIn("grid-template-columns:repeat(5", self.styles)
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width: 900px\).*?\.reverse-outline-layout",
                re.DOTALL,
            ),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
