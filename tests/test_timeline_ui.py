from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TimelineWorkspaceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web/index.html").read_text()
        cls.javascript = (ROOT / "web/timeline-workspace.js").read_text()
        cls.css = (ROOT / "web/timeline-workspace.css").read_text()
        cls.app = (ROOT / "web/app.js").read_text()

    def test_table_first_dual_axis_filters_and_bounded_rendering_are_present(self) -> None:
        for marker in ("timeline-table-view", "timeline-dual-view", "timeline-position-filter", "timeline-presentation-filter", "timeline-overlay-filter", "timeline-show-more"):
            self.assertIn(marker, self.html)
        self.assertIn("slice(0,timelineWorkspace.limit)", self.javascript)
        self.assertIn("timelineWorkspace.limit+=50", self.javascript)
        self.assertIn("Story chronology", self.html)
        self.assertIn("Manuscript / discourse", self.html)

    def test_exact_overlays_conflicts_sources_recovery_and_authority_are_explicit(self) -> None:
        for marker in ("timelineObjectKind", "Explicitly unbound", "timeline-ticket-list", "openTimelineSource", "Verify replay", "AUTO-RESOLUTION FORBIDDEN", "No inferred timeline fallback"):
            self.assertIn(marker, self.javascript + self.html)
        self.assertIn("source.hierarchyProjectionDigest === hierarchy?.projectionDigest", self.javascript)
        self.assertIn("replay.ledgerRowsChanged===0", self.javascript)
        self.assertIn("setTimelineWorkspaceMode(state.storyType === 'timeline_event')", self.app)

    def test_keyboard_operable_controls_and_responsive_layout_exist(self) -> None:
        self.assertIn('type="button" data-timeline-event', self.javascript)
        self.assertIn('aria-current="true"', self.javascript)
        self.assertIn("@media(max-width:720px)", self.css)
        self.assertIn("overflow:auto", self.css)


if __name__ == "__main__":
    unittest.main()
