from __future__ import annotations

import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class GuidedChangeUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_script_remains_valid_javascript(self) -> None:
        result = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exact_passage_scope_is_sealed_to_source_version(self) -> None:
        for fragment in (
            "readerSelectionCodeUnitOffset",
            "codeUnitToUnicodeOffset",
            "manuscriptVersionId",
            "manuscriptDigest",
            "startOffset",
            "endOffset",
            "contentDigest = await sha256Text(scope.content)",
            "The source version changed",
        ):
            self.assertIn(fragment, self.script)

    def test_nar_007_and_three_card_capacity_are_explicit(self) -> None:
        combined = self.html + self.script
        for fragment in (
            "NAR-007 · Causal Chain Integrity",
            "Optional companion Card IDs (up to 2",
            "['NAR-007', ...companions]",
            "The authoritative Card capacity is three",
        ):
            self.assertIn(fragment, combined)

    def test_preflight_exposes_runtime_privacy_budget_and_authority_truth(self) -> None:
        for fragment in (
            "Exact payload",
            "Runtime",
            "Change budget",
            "Privacy",
            "Token / time ceilings",
            "Not exposed by the current Card-run contract",
            "Authority",
            "cannot create accepted prose or canon",
            "Available without provider, Hermes, Avatar, or media owners",
        ):
            self.assertIn(fragment, self.script)

    def test_existing_authoritative_routes_are_reused(self) -> None:
        self.assertIn("api('/v1/runs'", self.script)
        self.assertIn("/v1/proposals/${encodeURIComponent(guided.result.proposalId)}/decision", self.script)
        self.assertIn("The browser creates no parallel job, variant, or acceptance store", self.html)
        self.assertNotIn("/v1/guided-change", self.script)

    def test_review_handoff_preserves_decision_and_accepted_head_gates(self) -> None:
        combined = self.html + self.script
        for fragment in (
            "Accept plan · prose unchanged",
            "Defer and preserve",
            "Reject and preserve",
            "Review exact diff; accept subset, reject, defer, or preserve rollback",
            "Only explicit accepted-head authority creates a new version",
            "Continue in Review",
        ):
            self.assertIn(fragment, combined)

    def test_dialog_is_responsive_and_returns_focus(self) -> None:
        self.assertIn("focusSoon(guidedChangeTrigger)", self.script)
        self.assertIn("width:100vw;height:100dvh", self.styles)
        self.assertIn("max-height:94vh", self.styles)
        self.assertIn("aria-live=\"polite\"", self.html)


if __name__ == "__main__":
    unittest.main()
