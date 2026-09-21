from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CoreUsabilityWalkthroughContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.jobs = (ROOT / "web" / "ai-jobs.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        cls.job_styles = (ROOT / "web" / "ai-jobs.css").read_text(encoding="utf-8")

    def test_first_screen_has_context_runtime_activity_and_resume_action(self) -> None:
        for fragment in (
            'id="studio-context"',
            'id="context-project"',
            'id="context-version"',
            'id="studio-activity-button"',
            'aria-label="Activity and recovery · no active or attention-needed jobs"',
            'id="write-next-action"',
        ):
            self.assertIn(fragment, self.html)

    def test_deep_selection_and_mobile_focus_recovery_use_shared_pattern(self) -> None:
        combined = self.html + self.script + self.styles
        for fragment in (
            "selection-workspace",
            "selection-inspector",
            "openSelectionSheet",
            "focusSoon(cardSelectionTrigger)",
            "focusSoon(storySelectionTrigger)",
            "@media(max-width:899px)",
        ):
            self.assertIn(fragment, combined)

    def test_nar_007_round_trip_preserves_exact_source_scope(self) -> None:
        for fragment in (
            "NAR-007 · Causal Chain Integrity",
            "guidedPassageScope",
            "manuscriptVersionId",
            "contentDigest = await sha256Text(scope.content)",
            "Continue in Review",
        ):
            self.assertIn(fragment, self.html + self.script)

    def test_job_recovery_distinguishes_partial_cancel_requested_and_checkpoint_resume(self) -> None:
        for fragment in (
            "Partial ·",
            "saved ·",
            "failed",
            "Stop requested",
            "Waiting for the local worker to acknowledge",
            "Completed checkpoints will be reused",
            "Resume exact work",
            "attemptCount",
            "checkpoints",
        ):
            self.assertIn(fragment, self.jobs)

    def test_review_paths_keep_partial_stale_and_head_authority_explicit(self) -> None:
        combined = self.html + self.script
        for fragment in (
            "Record partial decision",
            "The accepted manuscript advanced",
            "preserve rollback",
            "Only explicit accepted-head authority creates a new version",
            "Accept as new manuscript version",
            "Reject, preserve lineage",
        ):
            self.assertIn(fragment, combined)

    def test_blind_review_supports_tie_and_abstention_before_explicit_unblind(self) -> None:
        for fragment in (
            "Tie · evidence is balanced",
            "Abstain · cannot judge a preference",
            "mapping hidden",
            "Seal & unblind evaluation",
            "Evaluation is not acceptance",
        ):
            self.assertIn(fragment, self.html + self.script)

    def test_provider_and_storage_failures_do_not_share_false_language(self) -> None:
        combined = self.html + self.script + self.jobs
        for fragment in (
            "Draft not saved",
            "Save draft locally",
            "AI unavailable · deterministic writing tools remain available",
            "Storage write failed; source draft retained",
            "Storage/API unavailable",
        ):
            self.assertIn(fragment, combined)

    def test_plain_language_truth_key_defines_four_critical_terms(self) -> None:
        for fragment in (
            "What the Studio's labels mean",
            "A separate candidate or plan. It has not changed your manuscript.",
            "An explicit human decision created a new immutable manuscript head",
            "passed the named technical canary",
            "No qualified human comparison supports a literary-quality claim yet",
        ):
            self.assertIn(fragment, self.html)

    def test_motion_target_and_narrow_layout_contracts_are_present(self) -> None:
        combined = self.styles + self.job_styles
        self.assertIn("@media (prefers-reduced-motion: reduce)", combined)
        self.assertIn("animation:none!important", self.styles)
        self.assertIn("min-height:44px", self.styles)
        self.assertIn(".studio-language-key dl { grid-template-columns: 1fr; }", self.job_styles)


if __name__ == "__main__":
    unittest.main()
