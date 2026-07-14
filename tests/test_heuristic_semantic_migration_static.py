from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.server import CAPABILITIES


ROOT = Path(__file__).resolve().parents[1]


class HeuristicSemanticMigrationStaticSurfaceTests(unittest.TestCase):
    def test_manifest_registers_live_routes_closed_schemas_and_plane(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        interfaces = manifest["interfaces"]
        for key in (
            "heuristicSemanticMigrationTemplate",
            "heuristicSemanticProjection",
            "heuristicSemanticMigrations",
            "heuristicSemanticMigration",
            "heuristicSemanticMigrationRollback",
            "heuristicSemanticMigrationReplay",
            "heuristicSemanticMigrationRecovery",
        ):
            self.assertIn(key, interfaces)
        schema_keys = (
            "heuristicSemanticMigrationCommonSchema",
            "heuristicSemanticMigrationCommandSchema",
            "heuristicSemanticMigrationRevisionSchema",
            "heuristicSemanticMigrationPutResultSchema",
            "heuristicSemanticMigrationTemplateSchema",
            "heuristicSemanticMigrationProjectionSchema",
            "heuristicSemanticMigrationSchema",
            "heuristicSemanticMigrationListSchema",
            "heuristicSemanticMigrationReplaySchema",
            "heuristicSemanticMigrationRecoverySchema",
        )
        for key in schema_keys:
            path = ROOT / interfaces[key]
            self.assertTrue(path.is_file(), key)
            json.loads(path.read_text(encoding="utf-8"))
        plane = manifest["heuristicSemanticMigrationPlane"]
        self.assertIn("never edit source or semantic records", plane["authorityBoundary"])
        self.assertIn("stale or ambiguous", plane["mixedVersionBoundary"])
        for capability in (
            "append-only-heuristic-semantic-migration",
            "mixed-legacy-semantic-projection",
            "exact-provider-revision-successors",
            "heuristic-semantic-migration-ui-api-cli-parity",
        ):
            self.assertIn(capability, manifest["capabilities"])
            self.assertIn(capability, CAPABILITIES["features"])

    def test_accessible_distill_workbench_is_loaded_after_shared_surfaces(self) -> None:
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        javascript = (ROOT / "web" / "semantic-migration.js").read_text(
            encoding="utf-8"
        )
        css = (ROOT / "web" / "semantic-migration.css").read_text(encoding="utf-8")
        self.assertLess(
            html.index('<script src="/rewrite-variants.js" defer></script>'),
            html.index('<script src="/tool-authority.js" defer></script>'),
        )
        self.assertLess(
            html.index('<script src="/tool-authority.js" defer></script>'),
            html.index('<script src="/semantic-migration.js" defer></script>'),
        )
        self.assertIn('id="semantic-migration-panel"', javascript)
        self.assertIn('aria-labelledby="semantic-migration-title"', javascript)
        self.assertIn("The Studio performs no automatic text matching", javascript)
        self.assertIn("heuristic-semantic-migrations", javascript)
        self.assertIn("heuristic-semantic-migrations/recover", javascript)
        self.assertIn("@media (max-width: 600px)", css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", css)


if __name__ == "__main__":
    unittest.main()
