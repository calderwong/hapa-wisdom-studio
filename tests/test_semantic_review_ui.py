from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SemanticReviewWorkbenchUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_workbench_exposes_queue_filters_operations_and_authority_copy(self) -> None:
        for identifier in (
            "semantic-review-workbench",
            "semantic-review-workbench-status",
            "semantic-review-class-filter",
            "semantic-review-type-filter",
            "semantic-review-status-filter",
            "semantic-review-current-only",
            "semantic-review-workbench-summary",
            "semantic-review-workbench-queue",
            "semantic-review-operation",
            "semantic-review-output-label",
            "semantic-review-output-statements",
            "semantic-review-rationale",
            "semantic-review-append",
            "semantic-review-workbench-integrity",
        ):
            self.assertIn(f'id="{identifier}"', self.html, identifier)
        self.assertIn('role="listbox"', self.html)
        self.assertIn('aria-multiselectable="true"', self.html)
        for operation in ("accept", "reject", "correct", "merge", "split", "supersede"):
            self.assertIn(f'value="{operation}"', self.html)
        for boundary in (
            "candidate history preserved",
            "no action here changes Story Objects",
            "canon, or the accepted manuscript head",
        ):
            self.assertIn(boundary, self.html)

    def test_generated_queue_is_keyboard_operable_and_restores_focus(self) -> None:
        for fragment in (
            'role="option" tabindex="0" aria-selected="${selected}" aria-keyshortcuts="Enter Space"',
            "event.key === 'Enter' || event.key === ' '",
            "event.key === 'ArrowDown' || event.key === 'ArrowRight'",
            "event.key === 'ArrowUp' || event.key === 'ArrowLeft'",
            "event.key === 'Home'",
            "event.key === 'End'",
            "focusSoon($$('.semantic-review-workbench-candidate').find(card => card.dataset.semanticReviewRevision === activeRevision))",
        ):
            self.assertIn(fragment, self.javascript)
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_ui_uses_closed_api_and_verifies_projection_and_read_only_results(self) -> None:
        for fragment in (
            "/semantic-review${query ? `?${query}` : ''}",
            "/semantic-review/${encodeURIComponent(reviewId)}/replay",
            "/semantic-review/recover",
            "hapa.semantic-review-projection.v1",
            "hapa.semantic-review-command.v1",
            "hapa.semantic-review-recovery.v1",
            "candidateHistoryPreserved",
            "storyObjectMutationPerformed",
            "semanticSourceMutationPerformed",
            "cardAnswerMutationPerformed",
            "canonMutationPerformed",
            "acceptedHeadMutationPerformed",
            "externalMutationPerformed",
            "String(record.actorId || '').startsWith('human:')",
        ):
            self.assertIn(fragment, self.javascript)

    def test_selected_focus_mobile_and_reduced_motion_styles_are_explicit(self) -> None:
        for fragment in (
            '.semantic-review-workbench-candidate[aria-selected="true"]',
            ".semantic-review-workbench-candidate:focus-visible",
            "@media (max-width: 1100px)",
            "@media (max-width: 720px)",
            ".semantic-review-workbench-layout { grid-template-columns:1fr; }",
            "@media (prefers-reduced-motion: reduce)",
        ):
            self.assertIn(fragment, self.styles)

    def test_hapa_manifest_registers_routes_schemas_and_truth_boundaries(self) -> None:
        interfaces = self.manifest["interfaces"]
        expected_routes = {
            "semanticReview": "/v1/projects/{projectId}/semantic-review",
            "semanticReviewReplay": "/v1/projects/{projectId}/semantic-review/{reviewId}/replay",
            "semanticReviewRecovery": "/v1/projects/{projectId}/semantic-review/recover",
        }
        for key, suffix in expected_routes.items():
            self.assertTrue(interfaces[key].endswith(suffix), key)
        expected_schemas = {
            "semanticReviewCommandSchema": "schemas/semantic-review-command.schema.json",
            "semanticReviewRecordSchema": "schemas/semantic-review-record.schema.json",
            "semanticReviewProjectionSchema": "schemas/semantic-review-projection.schema.json",
            "semanticReviewRecoverySchema": "schemas/semantic-review-recovery.schema.json",
        }
        for key, path in expected_schemas.items():
            self.assertEqual(path, interfaces[key])
            self.assertTrue((ROOT / path).is_file(), key)
        plane = self.manifest["semanticPlane"]
        self.assertEqual(
            ["accept", "reject", "correct", "merge", "split", "supersede"],
            plane["semanticReviewOperations"],
        )
        self.assertIn("authenticated-human-decision-only", plane["semanticReviewAuthority"])
        self.assertIn("accepted manuscript head", plane["semanticReviewMutationBoundary"])


if __name__ == "__main__":
    unittest.main()
