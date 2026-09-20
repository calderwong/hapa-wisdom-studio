from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MWP042SurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.mode = (ROOT / "web" / "mode-studio.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_card_lab_shows_exact_revision_capsule_contract_cases_and_authorship(self) -> None:
        self.assertIn('id="card-lab-card-select"', self.html)
        self.assertIn('id="card-lab-dossier"', self.html)
        for phrase in (
            "EXACT REVISION",
            "EXACT EVIDENCE CAPSULE",
            "LITERAL CATALOG ANCHORS",
            "PRESERVE + SUCCESS CONTRACT",
            "CASE HISTORY & COUNTEREXAMPLES",
            "AUTHORSHIP & TRUTH LABELS",
            "EXACT SOURCE-DERIVED",
            "CURATOR-AUTHORED",
        ):
            self.assertIn(phrase, self.html + self.app)
        self.assertIn("card.caseHistory", self.app)
        self.assertIn("localStorage.setItem('hapa-wisdom-card'", self.app)

    def test_changes_and_blind_review_publish_memory_canon_identity_previews(self) -> None:
        self.assertIn('id="blind-impact-grid"', self.html)
        self.assertIn("patchPreviewBoundaryImpactHtml", self.app)
        self.assertIn("renderBlindBoundaryImpact", self.app)
        self.assertGreaterEqual((self.html + self.app).count("Memory · canon · identity impact preview"), 2)
        self.assertIn("Candidate effects remain unknown until separate continuity analysis", self.app)
        self.assertIn("Sealing may reveal the A/B mapping; it cannot accept either version", self.app)
        self.assertIn(".boundary-impact-grid", self.styles)

    def test_existing_change_and_blind_authority_boundaries_remain_explicit(self) -> None:
        for phrase in (
            "Record partial decision",
            "Exact BranchDiff",
            "Append-only revision",
            "Samples A and B remain opaque",
            "Seal & unblind evaluation",
            "Evaluation is not acceptance",
        ):
            self.assertIn(phrase, self.html + self.app)


if __name__ == "__main__":
    unittest.main()
