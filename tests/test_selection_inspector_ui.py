from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SelectionInspectorUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_cards_and_story_share_resident_and_sheet_inspectors(self) -> None:
        for identifier in (
            "card-selection-count", "card-dossier", "card-inspector-dialog",
            "card-inspector-dialog-content", "story-selection-count",
            "story-selection-detail", "story-inspector-dialog",
            "story-inspector-dialog-content",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for fragment in (
            ".selection-workspace", ".selection-inspector", ".selection-sheet",
            "@media (max-width:899px)", "overflow:auto", "scrollbar-gutter:stable",
        ):
            self.assertIn(fragment, self.styles)

    def test_selection_is_immediate_and_stale_async_detail_is_ignored(self) -> None:
        for fragment in (
            "beginSelectionRequest('card', id)",
            "selectionRequestIsCurrent('card', request)",
            "beginSelectionRequest('patch-preview', proposalId)",
            "selectionRequestIsCurrent('patch-preview',request)",
            "LOADING EXACT CARD RECEIPT", "DETAIL UNAVAILABLE · SELECTION PRESERVED",
            "node.setAttribute('aria-current','true')", "node.scrollTop = 0",
        ):
            self.assertIn(fragment, self.javascript)

    def test_practical_meaning_truth_and_receipt_contracts_are_present(self) -> None:
        for fragment in (
            "Practical question:", "SELECTED 1 OF 3", "Not measured",
            "confidence is not truth", "data-source-receipt", "Technical receipt",
            "Provider / model", "Not invoked for this source definition",
            "shown ·", "matching ·", "total",
        ):
            self.assertIn(fragment, self.javascript)
        checked = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, checked.returncode, checked.stderr)


if __name__ == "__main__":
    unittest.main()
