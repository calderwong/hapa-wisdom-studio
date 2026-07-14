from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WriterGenerationUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        start = cls.javascript.index("const writerGenerationCommandVersion")
        end = cls.javascript.index("function blindLines", start)
        cls.writer_javascript = cls.javascript[start:end]

    def test_accessible_nontechnical_writer_workbench_and_truth_copy(self) -> None:
        for identifier in (
            "writer-generation-panel", "writer-generation-title",
            "writer-generation-recover", "writer-generation-refresh",
            "writer-generation-status", "writer-generation-source-form",
            "writer-generation-plan", "writer-generation-preview",
            "writer-generation-load", "writer-generation-workbench",
            "writer-generation-list",
        ):
            self.assertIn(f'id="{identifier}"', self.html, identifier)
        self.assertRegex(
            self.html,
            r'id="writer-generation-panel"[^>]*aria-labelledby="writer-generation-title"[^>]*aria-busy="false"',
        )
        self.assertIn('role="status" aria-live="polite"', self.html)
        self.assertIn('tabindex="-1" aria-live="polite"', self.html)
        for boundary in (
            "A provider model implements; no Avatar participates.",
            "separate proposal-only branch",
            "Quality, continuity, acceptance, and canon still require independent human review",
        ):
            self.assertIn(boundary, self.html)

    def test_ui_builds_exact_unicode_guards_and_closed_inert_command(self) -> None:
        for fragment in (
            "codeUnitToUnicodeOffset",
            "content.indexOf(quote, first + 1)",
            "writerAnchorOverlapsPermission",
            "textDigest:await sha256Text(quote)",
            "hapa.writer-generation-command.v1",
            "generationOperation:'modular-patch'",
            "invariantBindings,intentionalAmbiguities",
            "writer-generation-template?${query}",
            "/writer-generations`, {method:'POST'",
        ):
            self.assertIn(fragment, self.writer_javascript)
        self.assertNotIn("actorId:", self.writer_javascript)
        self.assertNotIn("/revision-head/decisions", self.writer_javascript)
        self.assertNotIn("/story-objects/", self.writer_javascript)
        self.assertNotIn("/ingest", self.writer_javascript)

    def test_results_keep_provider_avatar_and_evaluation_truth_separate(self) -> None:
        for fragment in (
            "PROVIDER-MODEL IMPLEMENTATION",
            "avatarParticipation",
            "not-invoked",
            "outsideAllowedSpansUnchanged",
            "pending-independent-evaluation",
            "acceptedHeadMutationPerformed !== false",
            "canonMutationPerformed !== false",
            "Inspect exact branch diff",
            "/writer-generations/recover",
            "/replay",
        ):
            self.assertIn(fragment, self.writer_javascript)

    def test_responsive_styles_and_javascript_syntax(self) -> None:
        for selector in (
            ".writer-generation-layout", ".writer-generation-workbench",
            ".writer-generation-eligibility", ".writer-span-card",
            ".writer-variant-grid", ".writer-variant-card",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 1050px\).*?\.writer-generation-layout", re.DOTALL),
        )
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.writer-generation-heading", re.DOTALL),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_manifest_docs_and_every_schema_object_are_closed(self) -> None:
        expected_routes = {
            "writerGenerationTemplate": "/writer-generation-template",
            "writerGenerations": "/writer-generations",
            "writerGeneration": "/writer-generations/{generationId}",
            "writerGenerationReplay": "/writer-generations/{generationId}/replay",
            "writerGenerationRecovery": "/writer-generations/recover",
        }
        for key, suffix in expected_routes.items():
            self.assertTrue(self.manifest["interfaces"][key].endswith(suffix), key)
        for capability in (
            "verified-bounded-prose-generation",
            "exact-span-writer-permissions",
            "trusted-writer-variant-sealing",
            "append-only-writer-variant-lineage",
            "writer-generation-ui-api-cli-parity",
        ):
            self.assertIn(capability, self.manifest["capabilities"])
        self.assertEqual("writerGeneration", self.manifest["writerGenerationPlane"]["readinessOperation"])
        schema_names = (
            "writer-generation-command.schema.json",
            "writer-generation-request.schema.json",
            "writer-generation-provider-result.schema.json",
            "writer-generation-provider-invocation.schema.json",
            "writer-generation-variant.schema.json",
            "writer-generation-replay.schema.json",
            "writer-generation-recovery.schema.json",
        )
        for name in schema_names:
            document = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", document["$schema"])
            self.assertIn("$id", document)

            def assert_closed(value, path="$" ) -> None:
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(value.get("additionalProperties"), False, f"{name}:{path}")
                    for key, child in value.items():
                        assert_closed(child, f"{path}/{key}")
                elif isinstance(value, list):
                    for index, child in enumerate(value):
                        assert_closed(child, f"{path}/{index}")

            assert_closed(document)
        writer_doc = (ROOT / "docs" / "WRITER_GENERATION.md").read_text(encoding="utf-8")
        self.assertIn("Mechanical guard preservation is not semantic certification", writer_doc)
        self.assertIn("provider-model", writer_doc)
        self.assertIn("requester:authenticated-api", writer_doc)


if __name__ == "__main__":
    unittest.main()
