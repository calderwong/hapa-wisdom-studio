from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class IncrementalDistillationUISurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_accessible_panel_exposes_preview_explicit_run_and_integrity_actions(self) -> None:
        for identifier in (
            "incremental-distillation-panel",
            "incremental-distillation-title",
            "incremental-distillation-scope",
            "incremental-distillation-status",
            "incremental-unit-type",
            "incremental-plan-button",
            "incremental-run-button",
            "incremental-provider-note",
            "incremental-distillation-result",
            "incremental-status-button",
            "incremental-replay-button",
            "incremental-recover-button",
            "incremental-integrity-note",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertRegex(
            self.html,
            r'id="incremental-distillation-panel"[^>]*aria-labelledby="incremental-distillation-title"[^>]*aria-describedby="incremental-distillation-scope incremental-provider-note"',
        )
        self.assertRegex(self.html, r'<label for="incremental-unit-type">')
        self.assertRegex(self.html, r'id="incremental-distillation-result"[^>]*tabindex="-1"[^>]*aria-busy="false"')
        self.assertRegex(self.html, r'id="incremental-run-button"[^>]*type="button"[^>]*disabled')
        for identifier in ("incremental-distillation-status", "incremental-provider-note", "incremental-integrity-note"):
            self.assertRegex(self.html, rf'id="{identifier}"[^>]*role="status"')

    def test_ui_uses_every_settled_incremental_route_with_the_exact_method(self) -> None:
        for fragment in (
            "semantic-distillation-incremental-plan?unitType=${encodeURIComponent(unitType)}`",
            "semantic-distillation-incremental-runs`, {method:'POST'",
            "semantic-distillation-incremental-runs/${encodeURIComponent(state.incrementalDistillationRunId)}`, {method:'GET'",
            "semantic-distillation-incremental-runs/${encodeURIComponent(state.incrementalDistillationRunId)}/replay`, {method:'POST', body:'{}'}",
            "semantic-distillation-incremental-runs/recover`, {method:'POST', body:'{}'}",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertIn("const body = {manuscriptVersionId:plan.targetManuscriptVersionId, unitType:plan.requestedUnitType};", self.javascript)
        self.assertIn("if (plan.baseManuscriptVersionId) body.baseManuscriptVersionId = plan.baseManuscriptVersionId;", self.javascript)

    def test_preview_binds_identity_summary_units_percentages_and_radius_one_reason(self) -> None:
        for field in (
            "planId",
            "planDigest",
            "baseManuscriptVersionId",
            "targetManuscriptVersionId",
            "requestedUnitType",
            "eligibleUnitCount",
            "reusedUnitCount",
            "recomputedUnitCount",
            "providerInvocationUpperBound",
            "recomputedCharacterCount",
            "totalCharacterCount",
            "boundedWorkFraction",
            "targetUnit.unitId",
            "target.unitDigest",
            "target.neighborhoodDigest",
            "reasonCode",
        ):
            self.assertIn(field, self.javascript)
        for phrase in (
            "Provider calls avoided",
            "Provider calls required",
            "Reuse sealed result",
            "Recompute semantics",
            "Radius-1 dependency rule",
            "immediate predecessor, successor, or ancestor context",
        ):
            self.assertIn(phrase, self.javascript)
        self.assertNotIn("cached AI", self.html + self.javascript)

    def test_run_is_only_bound_to_separate_explicit_user_action(self) -> None:
        self.assertEqual(2, self.javascript.count("runIncrementalDistillation"))
        self.assertIn("$('#incremental-run-button').addEventListener('click', runIncrementalDistillation);", self.javascript)
        self.assertIn("if (state.readiness?.operations?.semanticDistillation?.available !== true)", self.javascript)
        self.assertIn("incrementalRequire(run.planId === plan.planId && run.planDigest === plan.planDigest", self.javascript)
        refresh = re.search(
            r"async function refreshAll\(\) \{(?P<body>.*?)\n\}\nfunction renderReadiness",
            self.javascript,
            re.DOTALL,
        )
        self.assertIsNotNone(refresh)
        self.assertNotIn("runIncrementalDistillation(", refresh.group("body"))

    def test_run_and_reuse_details_report_provider_lineage_and_truth_boundaries(self) -> None:
        for field in (
            "providerInvocationCount",
            "candidateCount",
            "quarantinedCandidateCount",
            "providerInvocationPerformed",
            "semanticRecomputePerformed",
            "reuseLineage",
            "sourceBatchId",
            "sourceManuscriptVersionId",
            "sourceHierarchyUnitId",
            "sourceUnitDigest",
            "sourceNeighborhoodDigest",
            "targetManuscriptVersionId",
            "targetHierarchyUnitId",
            "targetUnitDigest",
            "targetNeighborhoodDigest",
            "priorBatchReplayVerified",
            "candidateMappings",
            "quarantinedCandidateKeys",
            "sourceProviderResultDigest",
            "sourceReplayDigest",
        ):
            self.assertIn(field, self.javascript)
        for phrase in (
            "Candidate layer · canon unchanged",
            "Accepted-head mutation No",
            "Avatar participation",
            "Prior human review decisions were not transferred",
            "no raw provider result",
        ):
            self.assertIn(phrase, self.html + self.javascript)
        self.assertIn("authority.avatarParticipation === 'not-invoked'", self.javascript)
        self.assertIn("authority.acceptedHeadMutation === false", self.javascript)

    def test_completion_refreshes_all_named_dependent_views(self) -> None:
        refresh = re.search(
            r"async function refreshIncrementalDistillationDependents\(run\) \{(?P<body>.*?)\n\}",
            self.javascript,
            re.DOTALL,
        )
        self.assertIsNotNone(refresh)
        for function_call in (
            "loadSemanticPlan()",
            "loadSemanticQueue({manuscriptVersionId:run.targetManuscriptVersionId})",
            "loadCardAnswerCoverage({manuscriptVersionId:run.targetManuscriptVersionId})",
            "loadStoryboards()",
            "loadStoryboardGenerationInputs()",
            "loadCausalityGraphs()",
            "loadEvents()",
        ):
            self.assertIn(function_call, refresh.group("body"))
        self.assertIn("target ${run.targetManuscriptVersionId}", refresh.group("body"))
        self.assertIn("New candidate revisions are pending human review", refresh.group("body"))

    def test_panel_is_responsive_and_javascript_is_valid(self) -> None:
        for selector in (
            ".incremental-distillation-panel",
            ".incremental-distillation-controls",
            ".incremental-summary",
            ".incremental-unit",
            ".incremental-lineage",
            ".incremental-authority",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.incremental-distillation-controls\{grid-template-columns:1fr\}", re.DOTALL),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
