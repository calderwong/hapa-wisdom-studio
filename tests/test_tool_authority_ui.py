from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ToolAuthorityUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "tool-authority.js").read_text(
            encoding="utf-8"
        )
        cls.app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "tool-authority.css").read_text(encoding="utf-8")
        cls.manifest = json.loads(
            (ROOT / "hapa-node.json").read_text(encoding="utf-8")
        )

    def test_experience_panel_explains_default_deny_and_body_free_truth(self):
        self.assertIn("data-tool-authority-panel", self.html)
        for identifier in (
            "tool-authority-policy-summary",
            "tool-authority-role-filter",
            "tool-authority-action-filter",
            "tool-authority-decision-filter",
            "tool-authority-record-list",
            "tool-authority-detail",
            "tool-authority-recover",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn("Default deny", self.html)
        self.assertIn("Request bodies and manuscript prose are never stored", self.html)
        self.assertIn("does not prove", self.javascript)

    def test_ui_uses_only_authenticated_read_inspection_surfaces(self):
        self.assertIn("/v1/tool-authority/policy", self.javascript)
        self.assertIn("/tool-authority/audit${toolAuthorityFilters()}", self.javascript)
        self.assertIn("/tool-authority/audit/${encodeURIComponent(recordId)}/replay", self.javascript)
        self.assertIn("/tool-authority/audit/recover", self.javascript)
        self.assertNotIn("method: 'POST'", self.javascript)
        self.assertIn("loadToolAuthority", self.app)

    def test_ui_assets_are_registered_and_responsive(self):
        self.assertIn('<link rel="stylesheet" href="/tool-authority.css">', self.html)
        self.assertIn('<script src="/tool-authority.js" defer></script>', self.html)
        self.assertIn("@media (max-width: 640px)", self.css)
        self.assertIn("tabindex=\"-1\"", self.html)

    def test_manifest_registers_routes_schemas_capabilities_and_plane(self):
        interfaces = self.manifest["interfaces"]
        self.assertTrue(interfaces["toolAuthorityPolicy"].endswith("/v1/tool-authority/policy"))
        self.assertTrue(interfaces["toolAuthorityAuditReplay"].endswith("/{recordId}/replay"))
        schema_keys = {
            "toolAuthorityPolicySchema": "schemas/tool-authority-policy.schema.json",
            "toolAuthorityTargetSchema": "schemas/tool-authority-target.schema.json",
            "toolAuthorityResolvedIdentitySchema": "schemas/tool-authority-resolved-identity.schema.json",
            "toolAuthorityHumanAuthorizationSchema": "schemas/tool-authority-human-authorization.schema.json",
            "toolAuthorityAuditRecordSchema": "schemas/tool-authority-audit-record.schema.json",
            "toolAuthorityAuditListSchema": "schemas/tool-authority-audit-list.schema.json",
            "toolAuthorityAuditReplaySchema": "schemas/tool-authority-audit-replay.schema.json",
            "toolAuthorityAuditRecoverySchema": "schemas/tool-authority-audit-recovery.schema.json",
        }
        for key, path in schema_keys.items():
            self.assertEqual(path, interfaces[key])
            self.assertTrue((ROOT / path).is_file())
        self.assertIn("closed-role-action-tool-authority", self.manifest["capabilities"])
        self.assertIn("tool-authority-ui-api-cli-parity", self.manifest["capabilities"])
        plane = self.manifest["toolAuthorityPlane"]
        self.assertEqual("deny", plane["defaultDecision"])
        self.assertTrue(plane["bodyFreeAudit"])
        self.assertTrue(plane["externalMutationRequiresOneTimeHumanAuthorization"])


if __name__ == "__main__":
    unittest.main()
