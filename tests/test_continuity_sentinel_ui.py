from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ContinuitySentinelUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        start = cls.javascript.index("const continuitySentinelCommandVersion")
        end = cls.javascript.index("function blindLines", start)
        cls.sentinel_javascript = cls.javascript[start:end]

    def test_accessible_nontechnical_workbench_states_proposal_only_boundary(self) -> None:
        for identifier in (
            "continuity-sentinel-panel", "continuity-sentinel-title",
            "continuity-sentinel-recover", "continuity-sentinel-refresh",
            "continuity-sentinel-variant", "continuity-sentinel-load",
            "continuity-sentinel-status", "continuity-sentinel-workbench",
            "continuity-sentinel-count", "continuity-sentinel-list",
        ):
            self.assertIn(f'id="{identifier}"', self.html, identifier)
        self.assertRegex(
            self.html,
            r'id="continuity-sentinel-panel"[^>]*aria-labelledby="continuity-sentinel-title"[^>]*aria-busy="false"',
        )
        self.assertIn('role="status" aria-live="polite"', self.html)
        self.assertIn('tabindex="-1" aria-live="polite"', self.html)
        for boundary in (
            "A Sentinel pass is not a merge.",
            "never silently updates story state, canon, or the accepted manuscript",
            "Only a later, separately authenticated human decision can accept",
            "Provider and Avatar participation are not claimed here",
        ):
            self.assertIn(boundary, self.html)

    def test_all_domains_require_explicit_nondefault_conclusions_and_reasoning(self) -> None:
        for domain in (
            "character", "relationship", "world", "timeline", "inventory", "injury",
            "ability", "knowledge", "promise-open-loop", "causality", "canon-constraint",
        ):
            self.assertIn(f"['{domain}'", self.sentinel_javascript)
        for fragment in (
            'option value="">Choose after review</option>',
            "if (!conclusion)",
            "if (!rationale)",
            "candidate-change",
            "Important unknown",
            "Continuity conflict",
            "sourceOperationIds",
            "domainAssessments:assessments",
            "Nothing defaults to passing.",
        ):
            self.assertIn(fragment, self.html + self.sentinel_javascript)
        self.assertNotIn("state:'no-change-observed'", self.sentinel_javascript)
        self.assertNotIn("status:'preserved'", self.sentinel_javascript)

    def test_exact_lineage_evidence_propagation_and_host_verdict_remain_visible(self) -> None:
        for fragment in (
            "source.writerVariant.variantId",
            "source.branchDiff.diffId",
            "source.patchPreview.revisionId",
            "source.revisionTransaction.transactionId",
            "source.acceptedBase.manuscriptVersionId",
            "source.cardRuns",
            "source.constitution.recordDigest",
            "for (const [operationIndex, operation] of operations.entries())",
            "evidenceAnchors.push(beforeAnchor, afterAnchor)",
            "textDigest = await sha256Text",
            "sourceKind",
            "propagationEdges",
            "dependentStateKeys",
            "expectedWriterVariantRecordDigest",
            "expectedConstitutionDigest",
            "expectedParentRevisionDigest",
            "eligible-for-separate-human-merge-review",
            "blocked-by-continuity-sentinel",
            "not-invoked",
        ):
            self.assertIn(fragment, self.sentinel_javascript)

    def test_sentinel_ui_has_no_accept_state_canon_provider_avatar_or_external_route(self) -> None:
        for forbidden_route in (
            "/revision-head/decisions",
            "/story-objects/",
            "/ingest",
            "/avatar-executor",
            "/providers",
            "/experience",
            "/revision-branches",
        ):
            self.assertNotIn(forbidden_route, self.sentinel_javascript)
        self.assertNotIn("actorId:", self.sentinel_javascript)
        self.assertIn("/continuity-sentinels`, {method:'POST'", self.sentinel_javascript)
        self.assertIn("/content-artifacts/", self.sentinel_javascript)

    def test_responsive_styles_and_javascript_syntax(self) -> None:
        for selector in (
            ".continuity-sentinel-panel", ".continuity-sentinel-workbench",
            ".continuity-sentinel-bindings", ".continuity-domain-grid",
            ".continuity-domain-card", ".continuity-canon-card",
            ".continuity-sentinel-record", ".continuity-verdict",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 900px\).*?\.continuity-sentinel-bindings", re.DOTALL),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_manifest_docs_and_recursive_schema_objects_are_closed(self) -> None:
        expected_routes = {
            "continuitySentinelTemplate": "/continuity-sentinel-template",
            "continuitySentinels": "/continuity-sentinels",
            "continuitySentinel": "/continuity-sentinels/{sentinelId}",
            "continuitySentinelReplay": "/continuity-sentinels/{sentinelId}/replay",
            "continuitySentinelRecovery": "/continuity-sentinels/recover",
        }
        for key, suffix in expected_routes.items():
            self.assertTrue(self.manifest["interfaces"][key].endswith(suffix), key)
        for capability in (
            "post-generation-continuity-sentinel",
            "explicit-modular-story-state-propagation",
            "writer-variant-continuity-acceptance-guard",
            "append-only-continuity-sentinel-replay-recovery",
            "continuity-sentinel-ui-api-cli-parity",
        ):
            self.assertIn(capability, self.manifest["capabilities"])
        plane = self.manifest["continuitySentinelPlane"]
        self.assertEqual(11, len(plane["domains"]))
        self.assertIn("separate authenticated human", plane["mergeBoundary"])
        self.assertIn("no merge", plane["authority"])

        for name in (
            "continuity-sentinel-common.schema.json",
            "continuity-sentinel-command.schema.json",
            "continuity-sentinel-revision.schema.json",
            "continuity-sentinel-replay.schema.json",
            "continuity-sentinel-recovery.schema.json",
        ):
            document = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", document["$schema"])
            self.assertIn("$id", document)

            def assert_closed(value, path="$") -> None:
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(value.get("additionalProperties"), False, f"{name}:{path}")
                    for key, child in value.items():
                        assert_closed(child, f"{path}/{key}")
                elif isinstance(value, list):
                    for index, child in enumerate(value):
                        assert_closed(child, f"{path}/{index}")

            assert_closed(document)
        documentation = (ROOT / "docs" / "CONTINUITY_SENTINEL.md").read_text(encoding="utf-8")
        self.assertIn("Eleven required domains", documentation)
        self.assertIn("Independent threshold verdict", documentation)
        self.assertIn("Avatar participation", documentation)
        self.assertIn("Post-generation Continuity Sentinel", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
