from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PartialMergeUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        start = cls.javascript.index("const partialMergeCreateVersion")
        end = cls.javascript.index("const writerGenerationCommandVersion", start)
        cls.partial_javascript = cls.javascript[start:end]

    def test_accessible_workspace_states_the_inert_human_authority(self) -> None:
        for identifier in (
            "partial-merge-panel",
            "partial-merge-title",
            "partial-merge-refresh",
            "partial-merge-recover",
            "partial-merge-status",
            "partial-merge-list",
            "partial-merge-detail",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('tabindex="-1"', self.html)
        for statement in (
            "Selection is final only for the bound preview.",
            "Nothing is applied, merged, sent to an Avatar, or accepted as canon here.",
            "A separate derived BranchDiff and separate exact human accepted-head decision are required.",
            "focusSoon($('#partial-merge-detail'))",
        ):
            self.assertIn(statement, self.html + self.partial_javascript)

    def test_new_decision_requires_explicit_accept_and_discard_without_implicit_choice(self) -> None:
        for fragment in (
            'value="accept"',
            'value="discard"',
            "Accept exact change",
            "Discard and retain in follow-up",
            "if (!choice)",
            "requires an explicit accept or discard choice",
            "at least one accepted and one discarded exact prose span",
            "allowedDispositions",
            "Patch Preview excluded",
            "focusSoon(row.querySelector('input[type=\"radio\"]:not(:disabled)'))",
            "rationaleInput.setAttribute('aria-invalid','true')",
            "focusSoon(firstProse?.querySelector('input[type=\"radio\"]:not(:disabled)'))",
        ):
            self.assertIn(fragment, self.partial_javascript)
        self.assertIn(
            "item.previewRevisionId === revision.revisionId",
            self.javascript,
        )
        self.assertIn("existing?.disposition === 'accept'", self.partial_javascript)
        self.assertIn("existing?.disposition === 'discard'", self.partial_javascript)
        self.assertIn("existing.get(item.operationId)", self.partial_javascript)
        self.assertNotIn("disposition: 'accept'", self.partial_javascript)
        self.assertNotIn("disposition: 'discard'", self.partial_javascript)

    def test_comparison_follow_up_projection_and_causal_chain_remain_visible(self) -> None:
        for fragment in (
            "beforeText",
            "afterText",
            "baselineText",
            "projectedTargetText",
            "originalTargetText",
            "projectedUnifiedDiff",
            "Read-only partial selection unified diff",
            "recorded, not dispatched",
            "followUpTickets",
            "offset += 64",
            "causalChain",
            "acceptedOperationCount",
            "discardedOperationCount",
            "Revise explicit selections",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "formatNumber(result.count)",
        ):
            self.assertIn(fragment, self.partial_javascript)
        self.assertNotIn("result.transactionCount", self.partial_javascript)

    def test_partial_workspace_has_no_apply_provider_avatar_or_source_mutation_route(self) -> None:
        for forbidden_route in (
            "/revision-head/decisions",
            "/story-objects/",
            "/ingest",
            "/writer-generations",
            "/avatar-executor",
            "/providers",
            "/content-artifacts/snapshots",
            "/revision-branches",
        ):
            self.assertNotIn(forbidden_route, self.partial_javascript)
        self.assertIn("acceptedHeadMutationPerformed !== false", self.partial_javascript)
        self.assertIn("applyAllowed !== false", self.partial_javascript)
        self.assertIn("providerInference !== 'not-invoked'", self.partial_javascript)
        self.assertIn("avatarParticipation !== 'not-invoked'", self.partial_javascript)
        self.assertIn("inert-not-materialized", self.partial_javascript)

    def test_responsive_keyboard_surface_and_javascript_syntax(self) -> None:
        for selector in (
            ".partial-merge-workspace",
            ".partial-merge-row",
            ".partial-comparison",
            ".partial-before-after",
            ".partial-radio",
            ".partial-projection-grid",
            ".partial-causal-chain",
            ".partial-derived-gate",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width:1050px\).*?\.partial-merge-workspace",
                re.DOTALL,
            ),
        )
        self.assertRegex(
            self.styles,
            re.compile(
                r"@media \(max-width:720px\).*?\.partial-merge-heading",
                re.DOTALL,
            ),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_manifest_closed_schemas_and_docs_publish_one_parity_plane(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        for capability in (
            "explicit-partial-merge-selections",
            "append-only-partial-merge-lineage",
            "bounded-discard-follow-up-records",
            "original-diff-acceptance-guard",
            "partial-merge-ui-api-cli-parity",
        ):
            self.assertIn(capability, manifest["capabilities"])
        expected_interfaces = {
            "partialMergeTemplate": "/patch-previews/{proposalId}/partial-merge-template",
            "partialMerges": "/partial-merges",
            "partialMerge": "/partial-merges/{partialMergeId}",
            "partialMergeRevisions": "/partial-merges/{partialMergeId}/revisions",
            "partialMergeReplay": "/partial-merges/{partialMergeId}/replay",
            "partialMergeRecovery": "/partial-merges/recovery",
        }
        for key, suffix in expected_interfaces.items():
            self.assertTrue(manifest["interfaces"][key].endswith(suffix), key)
        plane = manifest["partialMergePlane"]
        self.assertIn("PartialMergeStore", plane["service"])
        self.assertIn("separate derived BranchDiff", plane["authority"])
        self.assertIn("recorded-not-dispatched", plane["ticketBoundary"])
        schema_names = (
            "partial-merge-selection-request.schema.json",
            "partial-merge-follow-up-ticket-request.schema.json",
            "partial-merge-create-request.schema.json",
            "partial-merge-revision-request.schema.json",
            "partial-merge-template.schema.json",
            "partial-merge-revision.schema.json",
            "partial-merge.schema.json",
            "partial-merge-list.schema.json",
            "partial-merge-replay.schema.json",
            "partial-merge-recovery.schema.json",
            "partial-merge-put-result.schema.json",
            "partial-merge-revision-put-result.schema.json",
        )
        for schema_name in schema_names:
            schema = json.loads(
                (ROOT / "schemas" / schema_name).read_text(encoding="utf-8")
            )
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema",
                schema["$schema"],
            )
            self.assertIn("$id", schema)
            self.assertFalse(schema["additionalProperties"], schema_name)
        for document in (
            "README.md",
            "docs/API_CLI_UI.md",
            "docs/ARCHITECTURE.md",
            "docs/PRODUCT_DESIGN.md",
            "docs/PARTIAL_MERGE.md",
        ):
            text = (ROOT / document).read_text(encoding="utf-8").lower()
            self.assertIn("partial", text, document)
            self.assertIn("discard", text, document)
            self.assertIn("derived", text, document)


if __name__ == "__main__":
    unittest.main()
