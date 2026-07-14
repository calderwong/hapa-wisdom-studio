from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PatchPreviewUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        start = cls.javascript.index("const patchPreviewCreateVersion")
        end = cls.javascript.index("function blindLines", start)
        cls.patch_javascript = cls.javascript[start:end]

    def test_accessible_changes_panel_publishes_exact_truth_boundary(self) -> None:
        for identifier in (
            "patch-preview-panel", "patch-preview-title", "patch-preview-refresh",
            "patch-preview-status", "patch-preview-list", "patch-preview-detail",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('tabindex="-1"', self.html)
        self.assertIn("Candidate continuity is unknown.", self.patch_javascript)
        self.assertIn("no trial created · no apply or accept authority", self.patch_javascript)
        self.assertIn("focusSoon($('#patch-preview-detail'))", self.patch_javascript)

    def test_every_required_impact_group_and_exact_diff_are_rendered(self) -> None:
        for label in (
            "Characters", "Scenes", "Narrative threads", "Timeline state",
            "Knowledge state", "World state", "Continuity state",
        ):
            self.assertIn(label, self.patch_javascript)
        self.assertIn("beforeText", self.patch_javascript)
        self.assertIn("afterText", self.patch_javascript)
        self.assertIn('aria-label="Integrity-verified exact unified diff"', self.patch_javascript)
        self.assertIn("exactDiff.content", self.patch_javascript)
        self.assertIn("declared BranchDiff", self.html)

    def test_human_can_append_edit_reset_and_story_state_without_apply_route(self) -> None:
        for fragment in (
            "Edit by appending revision",
            "Append edited proposal revision",
            "Reset proposal form",
            "data-patch-prose",
            "data-patch-story",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "expectedRevisionId",
            "expectedRevisionDigest",
            "story-state",
        ):
            self.assertIn(fragment, self.patch_javascript)
        self.assertIn("headMutationPerformed !== false", self.patch_javascript)
        self.assertIn("trialCreated !== false", self.patch_javascript)
        self.assertNotIn("/revision-head/decisions", self.patch_javascript)
        self.assertNotIn("/story-objects/", self.patch_javascript)
        self.assertNotIn("/ingest", self.patch_javascript)
        self.assertNotIn("/blind-evaluations", self.patch_javascript)

    def test_responsive_keyboard_operable_surface_and_javascript_syntax(self) -> None:
        for selector in (
            ".patch-preview-workspace", ".patch-preview-row", ".patch-impact-group",
            ".patch-exact-diff pre", ".patch-preview-editor",
        ):
            self.assertIn(selector, self.styles)
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 1050px\).*?\.patch-preview-workspace", re.DOTALL),
        )
        self.assertRegex(
            self.styles,
            re.compile(r"@media \(max-width: 720px\).*?\.patch-preview-heading", re.DOTALL),
        )
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_manifest_schemas_and_docs_publish_the_same_closed_plane(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        for capability in (
            "exact-patch-impact-preview",
            "append-only-human-patch-proposal-edits",
            "forbidden-patch-operation-blocking",
            "patch-preview-ui-api-cli-parity",
        ):
            self.assertIn(capability, manifest["capabilities"])
        expected_interfaces = {
            "patchPreviewTemplate": "/revision-diffs/{diffId}/patch-preview-template",
            "patchPreviews": "/patch-previews",
            "patchPreview": "/patch-previews/{proposalId}",
            "patchPreviewRevisions": "/patch-previews/{proposalId}/revisions",
            "patchPreviewReplay": "/patch-previews/{proposalId}/replay",
        }
        for key, suffix in expected_interfaces.items():
            self.assertTrue(manifest["interfaces"][key].endswith(suffix), key)
        plane = manifest["patchPreviewPlane"]
        self.assertEqual(
            [
                "characters", "scenes", "threads", "timelineStates",
                "knowledgeStates", "worldStates", "continuityStates",
            ],
            plane["impactGroups"],
        )
        self.assertIn("no trial creation", plane["authority"])
        schema_names = (
            "patch-preview-operation.schema.json",
            "patch-preview-create-request.schema.json",
            "patch-preview-revision-request.schema.json",
            "patch-preview-revision.schema.json",
            "patch-preview-impact-graph.schema.json",
            "patch-preview.schema.json",
            "patch-preview-replay.schema.json",
        )
        for schema_name in schema_names:
            schema = json.loads((ROOT / "schemas" / schema_name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
            self.assertIn("$id", schema)
        for schema_name in schema_names[1:]:
            schema = json.loads((ROOT / "schemas" / schema_name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], schema_name)
        operation = json.loads(
            (ROOT / "schemas" / "patch-preview-operation.schema.json").read_text(encoding="utf-8")
        )
        self.assertFalse(operation["$defs"]["proseSpan"]["additionalProperties"])
        self.assertFalse(operation["$defs"]["storyState"]["additionalProperties"])
        for document in ("README.md", "docs/API_CLI_UI.md", "docs/ARCHITECTURE.md", "docs/PATCH_PREVIEW.md"):
            text = (ROOT / document).read_text(encoding="utf-8")
            self.assertIn("patch", text.lower(), document)
            self.assertIn("preview", text.lower(), document)


if __name__ == "__main__":
    unittest.main()
