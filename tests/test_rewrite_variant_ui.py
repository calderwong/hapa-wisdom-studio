from __future__ import annotations

import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class _IDs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(values["id"])


class RewriteVariantUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "rewrite-variants.js").read_text(
            encoding="utf-8"
        )
        cls.styles = (ROOT / "web" / "rewrite-variants.css").read_text(
            encoding="utf-8"
        )
        cls.app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    def test_accessible_changes_panel_has_honest_empty_states_and_no_apply_control(self) -> None:
        for identifier in (
            "rewrite-variant-panel",
            "rewrite-variant-status",
            "rewrite-variant-source",
            "rewrite-variant-mode-receipt",
            "rewrite-variant-capture",
            "rewrite-variant-list",
            "rewrite-variant-detail",
        ):
            self.assertIn(f'id="{identifier}"', self.index)
        self.assertIn('aria-live="polite"', self.index)
        self.assertIn('aria-label="Append-only rewrite proposals"', self.index)
        self.assertIn("never replaces accepted prose", self.index)
        self.assertIn("No editable rewrite proposal has been captured", self.index)
        self.assertNotIn('id="rewrite-variant-apply"', self.index)
        self.assertNotIn('id="rewrite-variant-merge"', self.index)
        parser = _IDs()
        parser.feed(self.index)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))

    def test_ui_uses_the_closed_capture_revision_replay_and_recovery_routes(self) -> None:
        for fragment in (
            "/rewrite-variant-template",
            "/rewrite-variants`",
            "/rewrite-variants/${encodeURIComponent(rewriteVariantId)}",
            "/revisions`",
            "/replay`",
            "/rewrite-variants/recover",
        ):
            self.assertIn(fragment, self.script)
        self.assertIn("hapa.rewrite-variant-revision-request.v1", self.script)
        self.assertIn("slotEdits", self.script)
        self.assertIn("rollbackTarget", self.script)
        self.assertIn("expectedParentRecordDigest", self.script)
        self.assertIn("modeReceipt", self.script)
        self.assertIn("source.createRequest", self.script)
        self.assertIn("detailToken", self.script)
        self.assertIn("requestedProject !== state.projectId", self.script)
        self.assertIn("await loadRewriteVariants();", self.app)

    def test_ui_enforces_proposal_authority_and_never_calls_head_canon_or_experience_mutations(self) -> None:
        for assertion in (
            "mergeAllowed !== false",
            "applyAllowed !== false",
            "acceptedHeadMutationPerformed !== false",
            "manuscriptVersionCreated !== false",
            "canonMutationPerformed !== false",
            "storyStateMutationPerformed !== false",
            "cardExperienceMutationPerformed !== false",
            "externalMutationPerformed !== false",
            "avatarParticipation !== 'not-invoked'",
        ):
            self.assertIn(assertion, self.script)
        for forbidden_call in (
            "api(`/v1/projects/${state.projectId}/revision-head",
            "api(`/v1/proposal-decision",
            "api(`/v1/experience/append",
            "api(`/v1/canon",
        ):
            self.assertNotIn(forbidden_call, self.script)
        self.assertIn("POST …/revision-head/decisions", self.script)
        self.assertIn("not a Writer-model result", self.script)
        self.assertIn("Continuity Sentinel", self.script)

    def test_assets_are_loaded_valid_and_responsive(self) -> None:
        self.assertIn('<link rel="stylesheet" href="/rewrite-variants.css">', self.index)
        self.assertIn('<script src="/rewrite-variants.js" defer></script>', self.index)
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width: 720px\).*?\.rewrite-variant-layout",
                re.DOTALL,
            ),
        )
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.styles)
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "rewrite-variants.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
