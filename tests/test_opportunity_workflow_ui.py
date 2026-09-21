from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class OpportunityWorkflowUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_complete_state_model_and_plain_language_next_action_are_visible(self) -> None:
        for fragment in (
            "Observed",
            "Eligible",
            "Queued",
            "Active",
            "Trial",
            "Validated",
            "Blocked",
            "Deferred",
            "Rejected",
            "ONE SAFE NEXT ACTION · APPEND-ONLY HISTORY",
            "Move evidence into one bounded trial",
            "What evidence justifies this workflow decision?",
            "Persistent workflow history",
        ):
            self.assertIn(fragment, self.html + self.script)

    def test_ui_uses_authoritative_projection_transition_and_recovery_routes(self) -> None:
        self.assertIn("/opportunities`,{cache:'no-store'}", self.script)
        self.assertIn("/opportunities/${encodeURIComponent(item.ticketId)}/transitions", self.script)
        self.assertIn("/opportunities/recover", self.script)
        self.assertIn("expectedTailEventDigest:item.tailEventDigest", self.script)
        self.assertNotIn("UPDATE opportunity_tickets", self.script)

    def test_selection_inspector_responsive_contract_is_reused(self) -> None:
        for fragment in (
            "opportunity-workspace selection-workspace",
            "opportunity-detail selection-inspector",
            "opportunity-inspector-dialog",
            "openSelectionSheet('#opportunity-inspector-dialog'",
            "@media(max-width:899px)",
        ):
            self.assertIn(fragment, self.html + self.script + self.styles)

    def test_authority_boundary_is_explicit(self) -> None:
        for fragment in (
            "do not edit prose",
            "move the accepted manuscript head",
            "mutate canon",
            "certify quality",
            "genuine human judgment",
        ):
            self.assertIn(fragment, self.html)


if __name__ == "__main__":
    unittest.main()
