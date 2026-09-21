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
                r'<script src="/app\.js" defer></script>\s*'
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

    def test_global_activity_surface_distinguishes_capability_and_recovery_states(self) -> None:
        for marker in (
            'id="studio-activity-button"',
            'id="studio-activity-dialog"',
            'id="studio-runtime-summary"',
            'aria-label="Close activity and recovery"',
        ):
            self.assertIn(marker, self.html)
        for copy in (
            "Local AI ready for verified capabilities",
            "Avatar execution",
            "Stop requested",
            "Waiting for the local worker to acknowledge",
            "Partial ·",
            "Successful checkpoints are preserved",
            "Stopped · saved work preserved",
            "Proposal ready",
            "Generation completed. No prose",
            "lastHeartbeat",
            "updated ${seconds}s ago",
            "Literary quality · not measured by readiness",
            "Source changed · ${title(job.state)}",
            "current acceptance is blocked",
            "Restarted · Running",
            "Run ID",
            "Scope / version",
            "elapsedTime",
        ):
            self.assertIn(copy, self.javascript)
        self.assertNotIn("Cancellation requested</h4>", self.javascript)

    def test_global_activity_includes_fail_closed_avatar_council_recovery(self) -> None:
        for copy in (
            "/v1/avatar-councils?limit=25",
            ")}/recovery`",
            "councilNeedsAttention",
            "Partial Council · recovery available",
            "Cancellation requested · not stopped",
            "does not prove Hermes or another remote provider stopped",
            "partial results accepted No",
            "remote cancellation confirmed No",
            "Open Council recovery",
            "activateView('council')",
            "focusRecovery",
            "successor-created",
            "Incomplete Councils are not inferred complete",
        ):
            self.assertIn(copy, self.javascript)
        self.assertIn("PERSISTED RUNS + AVATAR COUNCILS", self.html)
        self.assertIn("incomplete Councils cannot become verdicts", self.html)

    def test_job_panel_is_responsive_and_javascript_is_valid(self) -> None:
        for selector in (
            ".ai-job-panel",
            ".ai-job-list",
            ".ai-job-card",
            ".ai-job-progress-line",
            ".ai-job-lineage",
            ".studio-activity-dialog",
            ".studio-runtime-stages",
            ".ai-job-scope",
            ".avatar-council-activity-card",
            ".avatar-council-activity-failure",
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
