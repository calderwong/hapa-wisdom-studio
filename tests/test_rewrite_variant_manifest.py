from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.server import CAPABILITIES


ROOT = Path(__file__).resolve().parents[1]


class RewriteVariantManifestTests(unittest.TestCase):
    def test_manifest_registers_routes_schemas_capabilities_and_closed_authority_plane(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        routes = {
            "rewriteVariantTemplate": "/rewrite-variant-template",
            "rewriteVariants": "/rewrite-variants",
            "rewriteVariant": "/rewrite-variants/{rewriteVariantId}",
            "rewriteVariantRevisions": "/rewrite-variants/{rewriteVariantId}/revisions",
            "rewriteVariantRevision": "/rewrite-variants/{rewriteVariantId}/revisions/{revisionId}",
            "rewriteVariantReplay": "/rewrite-variants/{rewriteVariantId}/replay",
            "rewriteVariantRecovery": "/rewrite-variants/recover",
        }
        for key, suffix in routes.items():
            self.assertTrue(manifest["interfaces"][key].endswith(suffix), key)
        schema_keys = (
            "createRequestSchema",
            "revisionRequestSchema",
            "variantSchema",
            "revisionSchema",
            "replaySchema",
            "recoverySchema",
        )
        plane = manifest["rewriteVariantPlane"]
        self.assertEqual("hapa-rewrite-variant-store/1.0.0", plane["storeVersion"])
        for key in schema_keys:
            self.assertTrue((ROOT / plane[key]).is_file(), key)
        for capability in (
            "durable-editable-rewrite-variant-custody",
            "exact-span-rewrite-variant-branches",
            "rewrite-variant-ui-api-cli-parity",
        ):
            self.assertIn(capability, manifest["capabilities"])
            self.assertIn(capability, CAPABILITIES["features"])
        self.assertNotIn("modular-prose-rewriting", manifest["plannedCapabilities"])
        for phrase in (
            "merge, apply, accepted-head mutation",
            "Card Experience",
            "external writes",
            "Avatar participation",
        ):
            self.assertIn(phrase, plane["authority"])

    def test_documentation_exposes_real_parity_and_never_claims_silent_replacement(self) -> None:
        contract = (ROOT / "docs" / "REWRITE_VARIANT_STORE.md").read_text(
            encoding="utf-8"
        )
        api = (ROOT / "docs" / "API_CLI_UI.md").read_text(encoding="utf-8")
        architecture = (ROOT / "docs" / "ARCHITECTURE.md").read_text(
            encoding="utf-8"
        )
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for phrase in (
            "WIS096",
            "WIS137",
            "rewriteRevisionEligible",
            "currentHeadMatchesBase",
            "orphaned",
            "UI, API, and CLI parity",
        ):
            self.assertIn(phrase, contract)
        self.assertIn("Editable Rewrite Variant custody", api)
        self.assertIn("`rewrite_variants` and `rewrite_variant_revisions`", architecture)
        self.assertIn("rewrite-variant revise", readme)
        self.assertIn("/rewrite-variants/{rewriteVariantId}/replay", readme)
        self.assertIn("Editable Rewrite Variant store", readme)


if __name__ == "__main__":
    unittest.main()
