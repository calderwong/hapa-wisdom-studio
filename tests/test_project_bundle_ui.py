from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProjectBundleUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web/index.html").read_text()
        cls.javascript = (ROOT / "web/project-bundle.js").read_text()
        cls.css = (ROOT / "web/project-bundle.css").read_text()

    def test_scope_restore_and_truth_boundaries_are_visible(self) -> None:
        for marker in (
            "Private recovery bundle", "Public evidence summary", "Fresh restore and authority boundary",
            "accepted and rejected cases", "literary quality was not measured",
        ):
            self.assertIn(marker, self.html + self.javascript)
        self.assertIn("containsAbsoluteSourcePaths", self.javascript)
        self.assertIn("restoreCapable", self.javascript)

    def test_preview_before_download_and_project_change_guard_exist(self) -> None:
        self.assertIn('id="project-bundle-export" type="button" disabled', self.html)
        self.assertIn("Project changed after preview", self.javascript)
        self.assertIn("temporaryExportDiscarded", (ROOT / "hapa_wisdom_studio/server.py").read_text())

    def test_narrow_layout_and_accessible_status_exist(self) -> None:
        self.assertIn('role="status" aria-live="polite"', self.html)
        self.assertIn("@media(max-width:720px)", self.css)
        self.assertIn("grid-template-columns:1fr", self.css)


if __name__ == "__main__":
    unittest.main()
