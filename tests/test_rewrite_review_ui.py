from __future__ import annotations

import json
import re
import subprocess
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _audit(record_id: str, resource_id: str) -> dict:
    return {
        "recordId": record_id,
        "recordDigest": "a" * 64,
        "decision": "allow",
        "policyVersion": "1.0.0",
        "scope": "rewrite-variant",
        "action": "propose",
        "exactTarget": {
            "resourceType": "rewrite-variant",
            "resourceId": resource_id,
            "operation": "capture",
        },
    }


def _review_fixture() -> dict:
    source_participant = {
        "participantType": "provider-model",
        "assignedRole": "implement",
        "providerId": "provider-fixture",
        "modelId": "model-fixture",
    }
    impact_item = {
        "itemId": "story-alpha",
        "itemType": "character",
        "label": "Alpha",
        "truthStatus": "candidate-impact",
        "reasons": [{"code": "declared-story-object"}],
    }
    empty_impacts = {
        "characters": [impact_item],
        "scenes": [],
        "threads": [],
        "storyObjects": [impact_item],
        "timelineStates": [],
        "knowledgeStates": [],
        "worldStates": [],
        "continuityStates": [],
    }
    coverage = {
        key: {"status": "not-initialized", "impactedCount": 0}
        for key in (
            "characters",
            "scenes",
            "threads",
            "timelineStates",
            "knowledgeStates",
            "worldStates",
            "continuityStates",
        )
    }
    counts = {
        "criticalConflicts": 0,
        "criticalUnknowns": 0,
        "criticalCanonExceptions": 0,
        "highConflicts": 0,
        "highUnknowns": 0,
        "unresolvedCanon": 0,
        "orphanPropagation": 0,
    }
    return {
        "schemaVersion": "hapa.rewrite-review-aggregate.v1",
        "projectId": "project-fixture",
        "rewriteVariantId": "rewrite-fixture",
        "projectionDigest": "f" * 64,
        "truthBoundary": "Only the separate authenticated accepted-head path can act.",
        "mutationPerformed": False,
        "rewrite": {
            "selectedRevision": {
                "title": "Fixture rewrite",
                "summary": "The selected immutable candidate.",
            }
        },
        "eligibility": {
            "state": "blocked",
            "eligible": False,
            "reasonCode": "fixture-server-block",
            "detail": "Blocked by the server-owned current gate.",
            "expectedHead": {
                "manuscriptVersionId": "manuscript-one",
                "manuscriptDigest": "1" * 64,
            },
            "currentHead": {
                "manuscriptVersionId": "manuscript-one",
                "manuscriptDigest": "1" * 64,
            },
            "selectedCandidateAlreadyDecided": False,
            "humanDecisionRequired": True,
        },
        "continuitySentinel": {
            "state": "assessed",
            "appliesToSelectedCandidate": False,
            "mergeEligibility": "eligible-for-separate-human-merge-review",
            "sourceStale": False,
            "replayValid": True,
            "sentinelId": "sentinel-fixture",
            "recordDigest": "2" * 64,
            "result": {
                "verdict": {"counts": counts, "blockers": []},
            },
        },
        "proseDiff": {
            "branchDiff": {
                "diffId": "diff-fixture",
                "changedSpans": [{"spanId": "span-one"}],
            },
            "content": "@@ <trusted-diff>\n-old\n+new",
        },
        "semanticImpact": {
            "impact": {
                "impacts": empty_impacts,
                "coverage": coverage,
                "impactDigest": "3" * 64,
                "declaredEffects": {
                    "evidenceClass": "declared-only",
                    "semanticSummary": {
                        "summary": "Declared fixture effect.",
                        "intent": "Exercise trusted rendering.",
                        "narrativeEffects": ["Tone changes."],
                        "continuityRisks": ["Not independently certified."],
                    },
                },
            },
            "unknowns": ["candidate-semantic-certification-not-performed"],
            "semanticCertification": "not-performed",
            "candidateContinuityValidation": "not-performed",
            "sourcePatchPreview": {
                "appliesToSelectedCandidate": False,
                "staleHead": False,
            },
        },
        "affectedStoryObjects": {
            "projectedItems": [impact_item],
            "declaredIds": ["story-alpha"],
            "dependencyOnlyIds": [],
            "count": 1,
            "truthStatus": "current-read-only-impact-projection",
        },
        "supersession": {
            "selectedRevisionId": "revision-one",
            "currentRevisionId": "revision-one",
            "history": [
                {
                    "revisionId": "revision-one",
                    "revisionNumber": 1,
                    "action": "import-provider-variant",
                    "effectiveCandidateOriginRevisionId": "revision-one",
                    "rollbackTargetRevisionId": None,
                    "supersededByRevisionId": None,
                    "candidateDiffId": "diff-fixture",
                    "candidateTargetDigest": "4" * 64,
                    "current": True,
                }
            ],
        },
        "provenance": {
            "writer": {
                "generationId": "generation-fixture",
                "generationState": "complete",
                "generationRecordDigest": "5" * 64,
                "variant": {
                    "variantId": "writer-variant-fixture",
                    "title": "Writer fixture",
                    "implementationParticipant": source_participant,
                },
            },
            "cards": {
                "selected": [
                    {
                        "cardId": "card-fixture",
                        "cardRevisionId": "card-revision-fixture",
                        "role": "guide",
                    }
                ],
                "protocolRuns": [
                    {
                        "protocolRunId": "protocol-fixture",
                        "cardId": "card-fixture",
                        "cardRevisionId": "card-revision-fixture",
                        "truthStatus": "sealed",
                        "participantType": "deterministic",
                        "recordDigest": "6" * 64,
                    }
                ],
                "sourceStateVerified": True,
            },
            "mode": {
                "state": "not-routed-through-mode-orchestrator",
                "receipt": None,
            },
            "provider": {
                "attributionState": "sealed-provider-output",
                "sourceWriterImplementation": source_participant,
                "selectedRevisionEditor": {
                    "participantType": "provider-model",
                    "providerId": "provider-fixture",
                    "modelId": "model-fixture",
                },
                "effectiveCandidateParticipant": source_participant,
            },
            "semantic": {
                "sourceKind": "accepted-card-protocols",
                "guidanceDigest": "7" * 64,
                "semanticCertification": "not-performed",
            },
        },
        "toolAuthority": {
            "modeRun": None,
            "branchProposal": _audit("audit-branch", "diff-fixture"),
            "rewriteProposal": _audit("audit-rewrite", "rewrite-fixture"),
            "acceptedHeadDecision": {
                "state": "not-requested",
                "decision": None,
                "decisionId": None,
                "decisionRecordDigest": None,
                "auditRecord": None,
                "attempts": [],
            },
        },
        "authority": {
            "readOnly": True,
            "proposalOnly": True,
            "humanDecisionRequired": True,
            "mergeAllowed": False,
            "applyAllowed": False,
            "acceptedHeadMutationPerformed": False,
            "manuscriptVersionCreated": False,
            "storyStateMutationPerformed": False,
            "canonMutationPerformed": False,
            "cardExperienceMutationPerformed": False,
            "externalMutationPerformed": False,
            "providerInvocationPerformed": False,
            "avatarParticipation": "not-invoked",
        },
    }


class RewriteReviewUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.script = (ROOT / "web" / "rewrite-variants.js").read_text(
            encoding="utf-8"
        )
        cls.styles = (ROOT / "web" / "rewrite-variants.css").read_text(
            encoding="utf-8"
        )
        start = cls.script.index("function rewriteReviewStateLabel")
        end = cls.script.index("async function selectRewriteVariant", start)
        cls.review_script = cls.script[start:end]
        markup_start = cls.script.index("function rewriteReviewMarkup", start)
        markup_end = cls.script.index("function rewriteReviewActionGuideMarkup", markup_start)
        cls.read_only_markup_script = cls.script[markup_start:markup_end]

    def test_accessible_changes_pane_hosts_a_distinct_read_only_review(self) -> None:
        for identifier in (
            "rewrite-review-title",
            "rewrite-review-status",
            "rewrite-variant-review",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('aria-busy="false"', self.html)
        self.assertIn("JOINED EVIDENCE · ONE SAFE NEXT ACTION", self.html)
        self.assertIn("No eligibility is inferred in the browser", self.html)

    def test_review_fetch_is_selection_project_and_token_scoped(self) -> None:
        self.assertIn(
            "/rewrite-variants/${encodeURIComponent(rewriteVariantId)}/review`",
            self.script,
        )
        self.assertIn("reviewToken: 0", self.script)
        self.assertIn("const reviewToken = ++rewriteVariantState.reviewToken", self.script)
        self.assertIn("reviewToken !== rewriteVariantState.reviewToken", self.script)
        self.assertIn("requestedProject !== state.projectId", self.review_script)
        self.assertIn(
            "rewriteVariantId !== rewriteVariantState.selectedId", self.review_script
        )
        self.assertIn("rewriteVariantState.reviewToken += 1", self.script)
        self.assertIn(
            "const projectChanged = rewriteVariantState.projectId !== requestedProject",
            self.script,
        )
        self.assertIn("No review fallback is shown", self.review_script)

    def test_review_contract_and_rendering_cover_every_trusted_join(self) -> None:
        for fragment in (
            "hapa.rewrite-review-aggregate.v1",
            "document?.projectId !== projectId",
            "document?.rewriteVariantId !== rewriteVariantId",
            "document?.mutationPerformed !== false",
            "authority.readOnly !== true",
            "authority.humanDecisionRequired !== true",
            "CURRENT SERVER ACCEPTANCE GATE",
            "Readable prose changes",
            "Semantic impact and explicit unknowns",
            "CONTINUITY SENTINEL",
            "Affected Story Objects",
            "Supersession and rollback lineage",
            "Writer, Card, Mode, and provider provenance",
            "Tool Authority custody",
            "acceptedHeadDecision",
            "sourcePatchPreview.appliesToSelectedCandidate",
            "effectiveCandidateOriginRevisionId",
            "data-server-eligible",
        ):
            self.assertIn(fragment, self.script)
        self.assertNotIn("method:'POST'", self.review_script)
        self.assertNotIn("<button", self.read_only_markup_script)
        self.assertNotIn("<form", self.read_only_markup_script)
        self.assertNotIn("/revision-head", self.read_only_markup_script)
        self.assertNotIn("/accepted-head", self.read_only_markup_script)
        self.assertNotIn("/proposal-decisions", self.read_only_markup_script)

    def test_safe_action_guide_reuses_existing_authoritative_workflows(self) -> None:
        for fragment in (
            "function rewriteReviewActionGuideMarkup",
            "SAFE NEXT ACTION · EXISTING AUTHORITATIVE PATHS",
            "Edit inert proposal",
            "Undo proposal edit",
            "Choose exact spans",
            "Open whole-change decision",
            "Continue partial acceptance",
            "Refresh current gate",
            "startPartialMergeDraft(review.semanticImpact.sourcePatchPreview.proposalId)",
            "loadPartialAcceptanceWorkbench({focus:true})",
            "rewrite-variant revise",
            "partial-merge template/create",
            "partial-merge accept",
            "revision-control decide",
        ):
            self.assertIn(fragment, self.script)
        self.assertIn("preview.staleHead === false", self.script)
        self.assertIn("preview.storyStateStale === false", self.script)
        self.assertIn("eligibility.eligible === true", self.script)
        self.assertIn("(diff.changedSpans || []).length >= 2", self.script)
        self.assertIn("Requires at least two exact prose spans", self.script)

    def test_verified_raw_diff_is_rendered_as_readable_numbered_hunks(self) -> None:
        harness = textwrap.dedent(
            """
            const fs = require('fs');
            const vm = require('vm');
            const source = fs.readFileSync(process.argv[1], 'utf8');
            const context = {
              document: {addEventListener() {}},
              crypto: {randomUUID() { return 'uuid'; }},
              esc(value) {
                return String(value ?? '')
                  .replaceAll('&', '&amp;')
                  .replaceAll('<', '&lt;')
                  .replaceAll('>', '&gt;')
                  .replaceAll('"', '&quot;');
              },
              formatNumber(value) { return String(Number(value || 0)); },
            };
            vm.createContext(context);
            vm.runInContext(source, context);
            const diff = '--- a/story.md\\n+++ b/story.md\\n@@ -10,2 +10,2 @@ Harbor gate\\n-The gate was closed.\\n+The gate remembered her.\\n Context stays.';
            process.stdout.write(vm.runInContext('rewriteReviewDiffMarkup(' + JSON.stringify(diff) + ')', context));
            """
        )
        completed = subprocess.run(
            ["node", "-e", harness, str(ROOT / "web" / "rewrite-variants.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        rendered = completed.stdout
        self.assertIn("CHANGE 1 OF 1", rendered)
        self.assertIn("Harbor gate", rendered)
        self.assertIn('class="is-deletion"', rendered)
        self.assertIn('class="is-addition"', rendered)
        self.assertIn('aria-label="Old line">10', rendered)
        self.assertIn('aria-label="New line">10', rendered)
        self.assertIn("Inspect the exact raw unified diff", rendered)

    def test_markup_behavior_displays_server_gate_without_sentinel_inference(self) -> None:
        harness = textwrap.dedent(
            """
            const fs = require('fs');
            const vm = require('vm');
            const source = fs.readFileSync(process.argv[1], 'utf8');
            const review = JSON.parse(fs.readFileSync(0, 'utf8'));
            const context = {
              document: {addEventListener() {}},
              crypto: {randomUUID() { return 'uuid'; }},
              review,
              esc(value) {
                return String(value ?? '')
                  .replaceAll('&', '&amp;')
                  .replaceAll('<', '&lt;')
                  .replaceAll('>', '&gt;')
                  .replaceAll('"', '&quot;');
              },
              formatNumber(value) { return String(Number(value || 0)); },
            };
            vm.createContext(context);
            vm.runInContext(source, context);
            process.stdout.write(vm.runInContext('rewriteReviewMarkup(review)', context));
            """
        )
        completed = subprocess.run(
            ["node", "-e", harness, str(ROOT / "web" / "rewrite-variants.js")],
            input=json.dumps(_review_fixture()),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        rendered = completed.stdout
        self.assertRegex(
            rendered,
            r'data-server-eligible="false"[^>]*>BLOCKED</span>',
        )
        self.assertIn("ELIGIBLE FOR SEPARATE HUMAN MERGE REVIEW", rendered)
        self.assertIn("fixture-server-block", rendered)
        self.assertIn("Applies to selected candidate</dt><dd>NO", rendered)
        self.assertIn("@@ &lt;trusted-diff&gt;", rendered)
        self.assertIn("candidate-semantic-certification-not-performed", rendered)
        self.assertIn("story-alpha", rendered)
        self.assertIn("provider-fixture / model-fixture", rendered)
        self.assertIn("audit-branch", rendered)
        self.assertIn("NOT REQUESTED", rendered)
        self.assertNotIn("<button", rendered)
        self.assertNotIn("<form", rendered)
        self.assertNotIn("type=\"submit\"", rendered)

    def test_review_layout_is_responsive_and_javascript_is_valid(self) -> None:
        for selector in (
            ".rewrite-review-shell",
            ".rewrite-review-overview",
            ".rewrite-review-diff pre",
            ".rewrite-review-impact-grid",
            ".rewrite-review-story-list",
            ".rewrite-review-supersession",
            ".rewrite-review-provenance-grid",
            ".rewrite-review-audit-grid",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width: 720px\).*?\.rewrite-review-overview",
                re.DOTALL,
            ),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "rewrite-variants.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)


if __name__ == "__main__":
    unittest.main()
