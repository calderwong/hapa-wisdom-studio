from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.cli import parser
from hapa_wisdom_studio.server import CAPABILITIES


ROOT = Path(__file__).resolve().parents[1]


class StoryboardWorkbenchRegistrationTests(unittest.TestCase):
    def test_node_manifest_capabilities_interfaces_plane_and_schemas_are_registered(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        features = {
            "durable-storyboard-workbench-commands",
            "restart-safe-storyboard-workbench-checkpoints",
            "storyboard-workbench-api-cli-parity",
        }
        self.assertTrue(features.issubset(set(manifest["capabilities"])))
        self.assertTrue(features.issubset(set(CAPABILITIES["features"])))
        interfaces = manifest["interfaces"]
        self.assertEqual(
            "http://127.0.0.1:8800/v1/projects/{projectId}/storyboard-workbench/commands",
            interfaces["storyboardWorkbenchCommands"],
        )
        self.assertEqual(
            "schemas/storyboard-workbench-command-request.schema.json",
            interfaces["storyboardWorkbenchCommandRequestSchema"],
        )
        plane = manifest["storyboardWorkbenchPlane"]
        self.assertEqual("hapa-storyboard-workbench/1.0.0", plane["storeVersion"])
        self.assertEqual(["edit", "split", "merge"], plane["operations"])
        self.assertIn("exact selected-Beat synchronization", plane["uiBoundary"])
        self.assertIn("keyboard-accessible local undo/cancel", plane["uiBoundary"])
        for name in (
            "storyboard-workbench-command-request.schema.json",
            "storyboard-workbench-command-aggregate.schema.json",
            "storyboard-workbench-replay.schema.json",
            "storyboard-workbench-recovery.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
            self.assertFalse(schema.get("additionalProperties", True))

    def test_cli_parser_and_docs_expose_the_shared_backend_and_browser_contract(self) -> None:
        root_parser = parser()
        command = root_parser.parse_args(
            ["storyboard-workbench", "show", "project-one", "command-one"]
        )
        self.assertEqual("storyboard-workbench", command.command)
        self.assertEqual("show", command.storyboard_workbench_command)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        api = (ROOT / "docs" / "API_CLI_UI.md").read_text(encoding="utf-8")
        focused = (ROOT / "docs" / "STORYBOARD_WORKBENCH.md").read_text(encoding="utf-8")
        self.assertIn("storyboard-workbench submit", readme)
        self.assertIn("Durable Storyboard Workbench proposals", api)
        self.assertIn("## Browser workbench", focused)
        self.assertIn("Selected Beat focus", focused)
        self.assertIn("Undo staged proposal", focused)
        self.assertIn("no provider invocation", focused)


if __name__ == "__main__":
    unittest.main()
