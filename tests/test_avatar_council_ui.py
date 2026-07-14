from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.server import CAPABILITIES


class AvatarCouncilUITests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.index = (root / "web" / "index.html").read_text(encoding="utf-8")
        self.script = (root / "web" / "avatar-councils.js").read_text(encoding="utf-8")
        self.styles = (root / "web" / "avatar-councils.css").read_text(encoding="utf-8")
        self.manifest = json.loads((root / "hapa-node.json").read_text(encoding="utf-8"))

    def test_card_lab_has_read_only_observable_roster_failure_dissent_and_seal_truth(self):
        self.assertIn('id="avatar-council-roster"', self.index)
        self.assertIn('id="avatar-council-refresh"', self.index)
        self.assertIn("Failures and dissent stay visible", self.index)
        self.assertIn("partial output never becomes a Council verdict", self.index)
        self.assertIn("/v1/avatar-councils", self.script)
        self.assertIn("avatarParticipation", self.script)
        self.assertIn("Tool Authority", self.script)
        self.assertIn("independent seal", self.script)
        self.assertIn("Partial positions visible · no Council verdict", self.script)
        self.assertIn("accepted-head write No", self.script)
        self.assertIn("avatar-council-failure", self.styles)
        self.assertIn("avatar-council-dissent", self.styles)

    def test_roster_module_has_no_binding_probe_start_approval_or_mutation_control(self):
        self.assertNotIn("method:'POST'", self.script)
        self.assertNotIn('method: "POST"', self.script)
        self.assertNotIn("/v1/avatar-executor/bindings", self.script)
        self.assertNotIn("/v1/avatar-executor/jobs", self.script)
        self.assertNotIn("/approval", self.script)
        self.assertNotIn("/cancel", self.script)

    def test_node_manifest_and_runtime_advertise_the_registered_contract(self):
        for capability in (
            "observable-avatar-council-roster",
            "independently-sealed-avatar-council-results",
            "visible-avatar-council-failure-and-dissent",
            "avatar-council-ui-api-cli-parity",
        ):
            self.assertIn(capability, self.manifest["capabilities"])
            self.assertIn(capability, CAPABILITIES["features"])
        self.assertEqual(
            "http://127.0.0.1:8800/v1/avatar-councils",
            self.manifest["interfaces"]["avatarCouncils"],
        )
        self.assertEqual(
            "hapa.avatar-council.v1",
            self.manifest["avatarCouncilPlane"]["contract"],
        )


if __name__ == "__main__":
    unittest.main()
