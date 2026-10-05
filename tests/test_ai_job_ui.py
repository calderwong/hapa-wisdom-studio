from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DurableAIJobUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "ai-jobs.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "ai-jobs.css").read_text(encoding="utf-8")

    def test_assets_are_loaded_after_the_main_studio_runtime(self) -> None:
        self.assertIn('<link rel="stylesheet" href="/ai-jobs.css">', self.html)
        self.assertRegex(
            self.html,
            re.compile(
                r'<script src="/app\.js(?:\?[^"<>]+)?" defer></script>\s*'
                # Foundry is an additive owner surface between app and jobs.
                r'(?:<script src="/story-foundry\.js(?:\?[^"<>]+)?" defer></script>\s*)?'
                r'<script src="/ai-jobs\.js" defer></script>'
            ),
        )

    def test_queue_shows_exact_progress_actions_and_truth_boundaries(self) -> None:
        for field in (
            "completedUnitCount",
            "failedUnitCount",
            "totalUnitCount",
            "affectedUnitIds",
            "attemptCount",
            "checkpoints",
        ):
            self.assertIn(field, self.javascript)
        self.assertIn('data-ai-job-action="cancel"', self.javascript)
        self.assertIn('data-ai-job-action="resume"', self.javascript)
        self.assertIn("/ai-jobs`,", self.javascript)
        self.assertIn("/ai-jobs/${encodeURIComponent(jobId)}/${action}", self.javascript)
        self.assertIn("does not claim a remote provider was stopped", self.javascript)
        self.assertIn("Avatar not invoked", self.javascript)
        self.assertIn(
            "moves the manuscript head, changes canon, appends Card Experience",
            self.javascript,
        )
        self.assertNotIn("Avatar participated", self.javascript)

    def test_job_panel_is_responsive_and_javascript_is_valid(self) -> None:
        for selector in (
            ".ai-job-panel",
            ".ai-job-list",
            ".ai-job-card",
            ".ai-job-progress-line",
            ".ai-job-lineage",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.ai-job-card-head", re.DOTALL),
        )
        checked = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "ai-jobs.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, checked.returncode, checked.stderr)


if __name__ == "__main__":
    unittest.main()
