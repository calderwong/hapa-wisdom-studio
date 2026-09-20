from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MemoryInspectorUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "memory-inspector.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "memory-inspector.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_story_world_contains_memory_comparison_identity_and_knowledge_surfaces(self) -> None:
        for value in (
            "memory-inspector", "memory-inspector-lenses", "memory-inspector-records",
            "memory-inspector-detail", "memory-inspector-compactions",
            "memory-inspector-identities", "memory-character-knowledge",
            "memory-inspector-annotation-form", "memory-inspector-annotations",
        ):
            self.assertIn(f'id="{value}"', self.html)
        for phrase in (
            "ACTUAL · RED · BLUE · GREEN · PERSPECTIVE",
            "Claims, omissions, conflicts, stale ancestors, re-compaction diffs",
            "Point-in-time character knowledge",
            "Append without mutation",
        ):
            self.assertIn(phrase.lower(), self.html.lower())

    def test_projection_and_append_only_entry_paths_are_explicit(self) -> None:
        for fragment in (
            "/v1/memory/inspector-overview", "/v1/memory/inspector-annotations",
            "sourceMutationPerformed!==false", "recompactionDiff", "stale-rebuild-required",
            "canonSnapshotRef", "knowledgeCutoff", "identityBindings", "accessStates",
            "storyOrdinal", "discourseOrdinal", "entryKind", "parentAnnotationId:null",
            "function inspectorId(item){return item?.artifactId",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotIn("/v1/memory/states", self.javascript)
        self.assertNotIn("/v1/memory/compactions", self.javascript)

    def test_responsive_reduced_motion_and_javascript_are_valid(self) -> None:
        self.assertIn("@media(max-width:650px)", self.css)
        self.assertIn("@media(prefers-reduced-motion:reduce)", self.css)
        subprocess.run(
            ["node", "--check", str(ROOT / "web" / "memory-inspector.js")],
            check=True,
            capture_output=True,
            text=True,
        )

    def test_manifest_registers_schemas_routes_and_truth_boundary(self) -> None:
        interfaces = self.manifest["interfaces"]
        self.assertEqual(
            "schemas/memory-inspector-overview.schema.json",
            interfaces["memoryInspectorOverviewSchema"],
        )
        self.assertEqual(
            "schemas/memory-inspector-annotation.schema.json",
            interfaces["memoryInspectorAnnotationSchema"],
        )
        self.assertIn(
            "memory-inspector-story-world-identity-knowledge",
            self.manifest["capabilities"],
        )
        boundary = self.manifest["memoryOperationsPlane"]["inspectorBoundary"]
        self.assertIn("never mutate", boundary)


if __name__ == "__main__":
    unittest.main()
