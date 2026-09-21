from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WorkspaceShellUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_five_workspaces_keep_all_twelve_existing_views(self) -> None:
        for label in ("Write", "Story", "Cards", "Review", "Learn"):
            self.assertIn(f"<strong>{label}</strong>", self.html)
        for view in (
            "studio", "manuscript", "story", "storyboard", "distillation",
            "cards", "council", "changes", "blind-review", "mode-studio",
            "lineage", "inheritance-lab",
        ):
            self.assertIn(f'data-view="{view}"', self.html)
            self.assertIn(f'id="view-{view}"', self.html)
        self.assertIn("workspaceViews", self.javascript)
        self.assertIn("activateView(hashView()", self.javascript)
        self.assertIn("window.addEventListener('hashchange'", self.javascript)

    def test_context_and_unsaved_draft_contracts_are_visible(self) -> None:
        for identifier in (
            "context-project", "context-document", "context-scene", "context-branch",
            "context-version", "context-save-state", "draft-guard-dialog",
            "draft-guard-save", "draft-guard-discard", "draft-guard-stay",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for fragment in (
            "renderContextBar", "guardUnsavedDraft", "saveLocalSourceDraft",
            "Draft not saved", "Draft saved locally", "clearSourceDraftFields",
            "guardUnsavedDraft(() => createProjectFromForm", "row.dataset.project === state.projectId",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotIn("settings.setAttribute('aria-pressed'", self.javascript)

    def test_narrow_navigation_keeps_labels_and_javascript_is_valid(self) -> None:
        self.assertIn(".workspace-nav,.workspace-subnav{display:flex", self.styles)
        self.assertIn(".workspace-nav-item strong{font-size:11px}", self.styles)
        self.assertIn(".studio-context{position:relative", self.styles)
        checked = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, checked.returncode, checked.stderr)


if __name__ == "__main__":
    unittest.main()
