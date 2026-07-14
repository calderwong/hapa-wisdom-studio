from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.server import CAPABILITIES


class AvatarCouncilRecoveryUITests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.index = (root / "web" / "index.html").read_text(encoding="utf-8")
        self.script = (root / "web" / "avatar-council-recovery.js").read_text(encoding="utf-8")
        self.styles = (root / "web" / "avatar-council-recovery.css").read_text(encoding="utf-8")
        self.manifest = json.loads((root / "hapa-node.json").read_text(encoding="utf-8"))

    def test_card_lab_has_a_distinct_fail_closed_recovery_workbench(self):
        self.assertIn('href="/avatar-council-recovery.css"', self.index)
        self.assertIn('src="/avatar-council-recovery.js"', self.index)
        self.assertIn('id="avatar-council-recovery-roster"', self.index)
        self.assertIn('id="avatar-council-recovery-refresh"', self.index)
        self.assertIn("already-recorded replacement", self.index)
        self.assertIn("does not launch or cancel Hermes", self.index)
        self.assertIn("avatar-council-recovery-form", self.styles)
        self.assertIn("avatar-council-recovery-evidence", self.styles)

    def test_ui_exposes_all_recovery_choices_and_only_local_successor_mutation(self):
        for value in (
            "preserve-partial-audit-only",
            "wait-for-terminal-seats",
            "request-executor-cancellation-separately",
            "link-existing-replacement-jobs",
            "continue-from-successor",
            "/recovery/retry",
            "/recovery/replay",
            "/recovery/recover",
            "expectedParentProjectionDigest",
            "hapa.avatar-council-retry-request.v1",
        ):
            self.assertIn(value, self.script)
        for truth_flag in (
            "experienceMutationPerformed === false",
            "acceptedHeadMutationPerformed === false",
            "canonMutationPerformed === false",
            "storyStateMutationPerformed === false",
            "externalMutationPerformed === false",
        ):
            self.assertIn(truth_flag, self.script)
        self.assertNotIn("/v1/avatar-executor", self.script)
        self.assertNotIn("/cancel", self.script)
        self.assertNotIn("/approve", self.script)
        self.assertNotIn("/probe", self.script)

    def test_manifest_and_runtime_register_the_contract_without_claiming_live_recovery(self):
        for capability in (
            "append-only-avatar-council-retry-lineage",
            "avatar-council-restart-recovery",
            "avatar-council-recovery-ui-api-cli-parity",
            "avatar-recovery-zero-experience-duplication",
        ):
            self.assertIn(capability, self.manifest["capabilities"])
            self.assertIn(capability, CAPABILITIES["features"])
        self.assertEqual(
            "http://127.0.0.1:8800/v1/avatar-councils/{councilId}/recovery",
            self.manifest["interfaces"]["avatarCouncilRecovery"],
        )
        self.assertIn("already-recorded replacement jobs", self.manifest["avatarCouncilPlane"]["recoveryBoundary"])
        self.assertIn("Real Avatar participation remains unverified", self.manifest["avatarCouncilPlane"]["liveVerification"])


if __name__ == "__main__":
    unittest.main()
