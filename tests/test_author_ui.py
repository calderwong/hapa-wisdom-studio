from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AuthorFacingUISurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text()
        cls.javascript = (ROOT / "web" / "app.js").read_text()
        cls.styles = (ROOT / "web" / "styles.css").read_text()

    def test_storyboard_surface_supports_create_hierarchy_revision_and_recovery(self) -> None:
        for identifier in (
            "storyboard-form",
            "storyboard-artifact-type",
            "storyboard-parent-artifact",
            "storyboard-source-unit",
            "storyboard-list",
            "storyboard-detail",
            "storyboard-recover",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for artifact_type in ("storyboard", "scene-card", "beat"):
            self.assertRegex(self.html, rf'<option value="{re.escape(artifact_type)}"')
        for function_name in (
            "createStoryArtifact",
            "loadStoryboards",
            "showStoryArtifact",
            "reviseStoryArtifactContent",
            "recoverStoryboards",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("expectedParentRevisionId", self.javascript)
        self.assertIn("manuscript unchanged", self.javascript)

    def test_semantic_surface_requires_verified_execution_and_keeps_review_separate(self) -> None:
        for identifier in (
            "semantic-unit-type",
            "semantic-unit-select",
            "semantic-run-button",
            "semantic-kind-filter",
            "semantic-summary",
            "semantic-queue",
            "semantic-recover-button",
            "semantic-integrity-note",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in (
            "loadSemanticPlan",
            "runSemanticDistillation",
            "reviewSemanticCandidate",
            "replaySemanticBatch",
            "recoverSemanticDistillation",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("operations?.semanticDistillation", self.javascript)
        self.assertIn("candidate only, not canon", self.javascript)
        self.assertIn("No write was performed", self.javascript)

    def test_semantic_quality_panel_is_fail_closed_body_free_and_replayable(self) -> None:
        for identifier in (
            "semantic-quality-panel",
            "semantic-quality-title",
            "semantic-quality-status",
            "semantic-quality-refresh",
            "semantic-quality-replay",
            "semantic-quality-result",
            "semantic-quality-replay-status",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn("reviewed synthetic/public golden cases", self.html)
        self.assertIn("does not certify the current manuscript", self.html)
        self.assertIn("currently selected provider or model", self.html)
        for function_name in (
            "validateSemanticQualityReportForDisplay",
            "semanticQualityMetricGrid",
            "semanticQualityIssueCodes",
            "renderSemanticQualityReport",
            "renderSemanticQualityLoading",
            "renderSemanticQualityUnavailable",
            "loadSemanticQualityReference",
            "validateSemanticQualityReplay",
            "replaySemanticQualityReference",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("api('/v1/quality/semantic-extraction/reference', {method:'GET'", self.javascript)
        self.assertIn("api('/v1/quality/semantic-extraction/replay', {method:'POST'", self.javascript)
        self.assertIn("JSON.stringify({report:state.semanticQualityReport})", self.javascript)
        for field in (
            "metrics.objects.precision",
            "metrics.objects.recall",
            "metrics.objects.f1",
            "metrics.relationships.precision",
            "metrics.relationships.recall",
            "metrics.relationships.f1",
            "metrics.aliases.f1",
            "metrics.anchors.validity",
            "metrics.claims.recall",
            "metrics.claims.unsupportedRate",
            "metrics.confidence.brierScore",
            "metrics.confidence.expectedCalibrationError",
            "metrics.incremental.stability",
        ):
            self.assertIn(field, self.javascript)
        self.assertIn("HEURISTIC_NON_SEMANTIC_BASELINE", self.javascript)
        self.assertIn("SEPARATE COMPARATOR · NOT SEMANTIC REASONING", self.javascript)
        self.assertIn("OVERALL QUALITY GATE", self.javascript)
        self.assertIn("'PASS' : 'FAIL'", self.javascript)
        self.assertIn("No fallback or cached substitute", self.javascript)
        self.assertIn('role="alert"', self.javascript)
        self.assertIn("data-semantic-quality-retry", self.javascript)
        renderer = re.search(
            r"function renderSemanticQualityReport\(\) \{(?P<body>.*?)\n\}\nfunction renderSemanticQualityLoading",
            self.javascript,
            re.DOTALL,
        )
        self.assertIsNotNone(renderer)
        for forbidden_body_field in ("sourceText", ".quote", ".statement", ".subject", ".object"):
            self.assertNotIn(forbidden_body_field, renderer.group("body"))
        for selector in (
            ".semantic-quality-panel",
            ".semantic-quality-overall",
            ".semantic-quality-metrics",
            ".semantic-quality-baseline",
            ".semantic-quality-loading",
            ".semantic-quality-error",
            ".semantic-quality-status.is-pass",
            ".semantic-quality-status.is-fail",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.semantic-quality-findings", re.DOTALL),
        )

    def test_causality_graph_is_body_free_read_only_diagnostic_and_selection_synchronized(self) -> None:
        for identifier in (
            "causality-panel",
            "causality-title",
            "causality-status",
            "causality-graph-select",
            "causality-refresh",
            "causality-replay",
            "causality-scope",
            "causality-result",
            "causality-summary",
            "causality-node-list",
            "causality-causal-edges",
            "causality-weak-edges",
            "causality-adjacency-edges",
            "causality-detail",
            "causality-diagnostics",
            "causality-replay-status",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn("Candidate analysis, not canon", self.html)
        self.assertIn("Strong / qualified causal edges", self.html)
        self.assertIn("Adjacency only · not causal", self.html)
        self.assertIn("never raw manuscript prose", self.html)
        for function_name in (
            "validateCausalityGraphForDisplay",
            "renderCausalitySelectionDetail",
            "renderCausalityDiagnostics",
            "renderCausalityGraph",
            "renderCausalityLoading",
            "renderCausalityUnavailable",
            "loadCausalityGraphs",
            "loadCausalityGraph",
            "selectCausalityTarget",
            "syncCausalitySelectionFromReference",
            "applyCausalitySynchronizedSelection",
            "validateCausalityReplayForDisplay",
            "replayCausalityGraph",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("`/v1/projects/${state.projectId}/causality-graphs`", self.javascript)
        self.assertIn("`/v1/projects/${state.projectId}/causality-graphs/${encodeURIComponent(graphId)}`", self.javascript)
        self.assertIn("`/v1/projects/${state.projectId}/causality-graphs/${encodeURIComponent(graph.graphId)}/replay`", self.javascript)
        self.assertGreaterEqual(self.javascript.count("{method:'GET', cache:'no-store'}"), 3)
        for field in (
            "selectionIndex.items",
            "selectionSync",
            "hierarchyUnitIds",
            "storyObjectIds",
            "firstWeakOrUnsupportedLink",
            "cycleCount",
            "contradictionCount",
            "propagationPathCount",
            "sourceBindingIds",
            "evidenceAnchors",
            "truthStatus",
            "authority.layer",
        ):
            self.assertIn(field, self.javascript)
        self.assertIn("edge.relationType !== 'and-then'", self.javascript)
        self.assertIn("edge.relationType === 'and-then'", self.javascript)
        self.assertIn("NOT CANON · READ ONLY", self.javascript)
        self.assertIn("canon mutation NO", self.javascript)
        self.assertIn("rawProseStored === false", self.javascript)
        renderer = re.search(
            r"function renderCausalitySelectionDetail\(\) \{(?P<body>.*?)\n\}\nfunction causalityDiagnosticList",
            self.javascript,
            re.DOTALL,
        )
        self.assertIsNotNone(renderer)
        for forbidden_body_field in (
            ".quote",
            ".excerpt",
            ".content",
            ".sourceText",
            ".rawProse",
            ".statement",
            ".summary",
            ".description",
        ):
            self.assertNotIn(forbidden_body_field, renderer.group("body"))
        for selector in (
            ".causality-panel",
            ".causality-workspace",
            ".causality-edge-lanes",
            ".causality-target.is-causal",
            ".causality-target.is-weak",
            ".causality-target.is-adjacency",
            ".causality-diagnostics",
            ".causality-authority",
            ".causality-loading",
            ".causality-error",
            ".causality-sync-marker",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.causality-edge-lanes", re.DOTALL),
        )

    def test_registry_surface_distinguishes_identity_from_participation(self) -> None:
        self.assertIn('id="avatar-registry-note"', self.html)
        self.assertIn("function resolveDiscoveredAgents", self.javascript)
        self.assertIn("Eligible · not invoked", self.javascript)
        self.assertIn("Discovery grants no writing or mutation authority", self.javascript)
        self.assertIn("Role template · unbound", self.javascript)

    def test_avatar_executor_surface_exposes_binding_probe_and_truth_boundary(self) -> None:
        for identifier in (
            "avatar-executor-title",
            "avatar-executor-verify",
            "avatar-executor-status",
            "avatar-executor-bindings",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in ("renderAvatarExecutor", "verifyAvatarExecutor"):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("/v1/avatar-executor?probe=true", self.javascript)
        self.assertIn("No fallback was used", self.javascript)
        self.assertIn("No Avatar is participating until a sealed job completes", self.javascript)
        self.assertIn(".avatar-executor-binding", self.styles)

    def test_all_card_answer_dashboard_has_distinct_readiness_and_exact_evidence_view(self) -> None:
        for identifier in (
            "card-answer-title",
            "card-answer-status",
            "card-answer-unit",
            "card-answer-filter",
            "card-answer-run",
            "card-answer-metrics",
            "card-answer-list",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in (
            "loadCardAnswerCoverage",
            "renderCardAnswerCoverage",
            "runCardAnswerCoverage",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("operations?.cardAnswerCoverage", self.javascript)
        self.assertIn("exact counterevidence", self.javascript)
        self.assertIn("no canon or manuscript change", self.javascript)

    def test_card_guided_storyboard_generator_selects_real_inputs_and_stays_proposal_only(self) -> None:
        for identifier in (
            "storyboard-generator-title",
            "storyboard-generation-status",
            "storyboard-generation-source",
            "storyboard-generation-candidates",
            "storyboard-generation-card-runs",
            "storyboard-generate-button",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in (
            "loadStoryboardGenerationInputs",
            "renderStoryboardGenerationChoices",
            "generateCardGuidedStoryboard",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("operations?.storyboardGeneration", self.javascript)
        self.assertIn("at most three sealed Card findings", self.javascript)
        self.assertIn("append-only artifacts · manuscript unchanged", self.javascript)
        self.assertNotIn("Identify the consequential state change", self.javascript)

    def test_revision_pass_workbench_exposes_scale_gate_experiments_and_append_only_history(self) -> None:
        for identifier in (
            "revision-pass-title",
            "revision-pass-status",
            "revision-pass-steps",
            "revision-pass-target-pass",
            "revision-pass-target",
            "revision-pass-operation",
            "revision-pass-experiment",
            "revision-pass-decisions",
            "revision-pass-previous",
            "revision-pass-next",
            "revision-pass-rebase",
            "revision-pass-recover",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in (
            "loadRevisionPass",
            "loadRevisionPassTargets",
            "evaluateRevisionPass",
            "moveRevisionPass",
            "recoverRevisionPass",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("hapa.revision-pass-exception.v1", self.javascript)
        self.assertIn("Finer work is preserved for its later pass", self.html)
        self.assertIn("Nothing here applies prose", self.html)

    def test_revision_control_exposes_verified_diffs_and_explicit_human_head_decisions(self) -> None:
        for identifier in (
            "revision-control-title",
            "revision-control-recover",
            "revision-head-summary",
            "revision-branch-list",
            "revision-branch-detail",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        for function_name in (
            "loadRevisionControl",
            "renderRevisionControl",
            "loadRevisionDiffContent",
            "decideRevisionHead",
            "recoverRevisionControl",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("/revision-head/decisions", self.javascript)
        self.assertIn("expectedDecisionDigest", self.javascript)
        self.assertIn("Accept as new manuscript version", self.javascript)
        self.assertIn("Creating a branch or diff never changes", self.html)
        self.assertIn(".revision-control-workspace", self.styles)
        self.assertIn(".revision-exact-patch pre", self.styles)

    def test_learning_paths_are_curated_progressive_and_keep_source_facets_separate(self) -> None:
        for identifier in (
            "learning-paths-title",
            "learning-paths-status",
            "learning-path-audit",
            "learning-track-filter",
            "learning-family-filter",
            "learning-facet-filter",
            "learning-path-reset",
            "learning-path-detail",
            "learning-path-truth",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertRegex(
            self.html,
            r'id="learning-family-filter" disabled><option value="">Choose a Track first',
        )
        for function_name in (
            "learningTaxonomyReady",
            "renderLearningPathOptions",
            "renderLearningPathDetail",
            "renderLearningPaths",
            "learningPathSelectionChanged",
            "resetLearningPaths",
            "learningPathForCard",
            "cardMatchesLearningPaths",
            "learningPathDossierHtml",
        ):
            self.assertIn(f"function {function_name}", self.javascript)
        self.assertIn("api('/v1/subdeck-taxonomy')", self.javascript)
        self.assertIn("/v1/subdeck-taxonomy/cards/${encodeURIComponent(id)}", self.javascript)
        self.assertIn("taxonomy.cardMappings", self.javascript)
        self.assertIn("item.cardIds", self.javascript)
        self.assertIn("CURATED NAVIGATION · NOT A SOURCE CLAIM", self.javascript)
        self.assertIn("No Track, Family, Facet, or Card mapping was guessed", self.javascript)
        self.assertIn("No path was inferred from the Card name, Deck, Subdeck, or tags", self.javascript)
        self.assertIn("EXACT SOURCE CLASSIFICATION", self.javascript)
        self.assertIn("Exact Subdeck", self.javascript)
        self.assertIn('id="tag-registry-title">Wisdom Tag Registry', self.html)
        self.assertIn("they are not a claimed learning taxonomy", self.html)
        for selector in (
            ".learning-paths-panel",
            ".learning-path-controls",
            ".learning-track-overview",
            ".learning-family-list",
            ".learning-path-truth",
            ".learning-path-error",
            ".learning-path-dossier",
            ".learning-path-breadcrumb",
            ".learning-path-facets",
        ):
            self.assertIn(selector, self.styles)

    def test_new_workbenches_have_responsive_layout_rules_and_valid_javascript(self) -> None:
        for selector in (
            ".storyboard-layout",
            ".storyboard-workspace",
            ".storyboard-revision-form",
            ".semantic-summary",
            ".semantic-candidate",
            ".registry-agent",
            ".card-answer-row",
            ".generation-choice",
            ".revision-pass-workbench",
            ".revision-pass-decision",
            ".revision-control-workspace",
            ".revision-diff-card",
        ):
            self.assertIn(selector, self.styles)
        result = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_browser_security_contract_refreshes_only_auth_or_csrf_session_failures(self) -> None:
        self.assertIn("browserCsrfToken", self.javascript)
        self.assertIn("headers['X-Hapa-CSRF'] = csrf", self.javascript)
        self.assertIn("response.status === 401", self.javascript)
        self.assertIn("response.status === 403 && payload.code === 'csrf_validation_failed'", self.javascript)
        self.assertIn("fetch('/session', {credentials:'same-origin', cache:'no-store'})", self.javascript)
        self.assertNotRegex(self.javascript, r"response\.status === 403\s*&&\s*allowSessionRefresh")
        self.assertNotIn('style="', self.javascript)
        for selector in (
            ".chapter-button.chapter-depth-5",
            ".story-artifact-row.artifact-depth-4",
            ".wisdom-card.deck-narrative",
            ".wisdom-card.deck-revision",
        ):
            self.assertIn(selector, self.styles)


if __name__ == "__main__":
    unittest.main()
