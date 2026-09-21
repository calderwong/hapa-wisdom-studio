from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class POVKnowledgeWorkspaceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web/index.html").read_text()
        cls.javascript = (ROOT / "web/pov-knowledge.js").read_text()
        cls.css = (ROOT / "web/pov-knowledge.css").read_text()
        cls.app = (ROOT / "web/app.js").read_text()

    def test_table_first_four_lane_matrix_and_bounded_rendering_are_present(self) -> None:
        for marker in ("Claim-by-perspective matrix", "Narrator", "Focalizer", "Character", "Reader", "pov-knowledge-show-more"):
            self.assertIn(marker, self.html)
        self.assertIn("slice(0,povKnowledgeWorkspace.limit)", self.javascript)
        self.assertIn("povKnowledgeWorkspace.limit+=50", self.javascript)
        self.assertIn("No recorded state", self.javascript)

    def test_candidates_withholding_sources_recovery_and_truth_boundary_are_explicit(self) -> None:
        for marker in ("POV ACCESS GAP CANDIDATE", "PROTECTED WITHHOLDING", "openPOVKnowledgeSource", "No approximate source jump was used", "literaryEffectAsserted===false", "ledgerRowsChanged===0", "AUTO-RESOLVED"):
            self.assertIn(marker, self.javascript + self.html)
        self.assertIn('id="pov-knowledge-attention"', self.html)
        self.assertIn("source.hierarchyProjectionDigest===hierarchy?.projectionDigest", self.javascript)
        self.assertIn("setPOVKnowledgeWorkspaceMode(state.storyType === 'knowledge_state')", self.app)

    def test_keyboard_controls_readable_targets_and_responsive_layout_exist(self) -> None:
        self.assertIn('type="button" data-pov-claim', self.javascript)
        self.assertIn('aria-current="true"', self.javascript)
        self.assertIn("min-height:44px", self.css)
        self.assertIn("@media(max-width:720px)", self.css)
        self.assertIn("overflow:auto", self.css)


if __name__ == "__main__":
    unittest.main()
