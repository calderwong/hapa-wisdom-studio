from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PromiseThreadWorkspaceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web/index.html").read_text()
        cls.javascript = (ROOT / "web/promise-threads.js").read_text()
        cls.css = (ROOT / "web/promise-threads.css").read_text()
        cls.app = (ROOT / "web/app.js").read_text()

    def test_table_first_state_order_filters_and_braid_are_explicit(self) -> None:
        for marker in ("promise-thread-ledger", "promise-thread-braid", "promise-thread-type-filter", "promise-thread-state-filter", "Open → progress → payoff history"):
            self.assertIn(marker, self.html + self.javascript)
        for marker in ("unresolved · awaiting an appended progress or payoff record", "No successor record", "parentThreadId", "promiseThreadSharedLinks"):
            self.assertIn(marker, self.javascript)

    def test_alerts_exact_sources_truth_boundary_and_recovery_are_visible(self) -> None:
        for marker in ("Dormancy and payoff tickets", "data-promise-evidence", "openPromiseThreadEvidence", "No approximate source jump was used", "NOT AN AUTOMATIC LITERARY VERDICT", "HUMAN-CONFIRMED INTERPRETATION", "PROVIDER HYPOTHESIS"):
            self.assertIn(marker, self.html + self.javascript)
        self.assertIn("after.projectionDigest===before.projectionDigest", self.javascript)
        self.assertIn("setPromiseThreadWorkspaceMode(state.storyType === 'promise_thread')", self.app)

    def test_keyboard_controls_readable_targets_and_responsive_layout_exist(self) -> None:
        self.assertIn('type="button" data-promise-thread-select', self.javascript)
        self.assertIn('aria-current="true"', self.javascript)
        self.assertIn("min-height:44px", self.css)
        self.assertIn("@media(max-width:720px)", self.css)
        self.assertIn("overflow:auto", self.css)


if __name__ == "__main__": unittest.main()
