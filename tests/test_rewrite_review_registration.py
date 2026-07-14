from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.server import CAPABILITIES


ROOT = Path(__file__).resolve().parents[1]


class RewriteReviewRegistrationTests(unittest.TestCase):
    def test_node_manifest_registers_the_route_schema_plane_and_parity(self) -> None:
        node = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        interface = node["interfaces"]["rewriteVariantReview"]
        self.assertEqual(
            "http://127.0.0.1:8800/v1/projects/{projectId}/rewrite-variants/"
            "{rewriteVariantId}/review?revisionId={revisionId}",
            interface,
        )
        self.assertEqual(
            "schemas/rewrite-review-aggregate.schema.json",
            node["interfaces"]["rewriteReviewAggregateSchema"],
        )
        plane = node["rewriteVariantPlane"]
        self.assertEqual(
            "schemas/rewrite-review-aggregate.schema.json", plane["reviewSchema"]
        )
        self.assertIn("zero-write projection", plane["reviewBoundary"])
        for capability in (
            "trusted-read-only-rewrite-review",
            "rewrite-review-ui-api-cli-parity",
        ):
            self.assertIn(capability, node["capabilities"])
            self.assertIn(capability, CAPABILITIES["features"])

    def test_schema_and_release_inputs_are_present_and_closed(self) -> None:
        schema_path = ROOT / "schemas" / "rewrite-review-aggregate.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            "hapa.rewrite-review-aggregate.v1",
            schema["properties"]["schemaVersion"]["const"],
        )
        self.assertTrue((ROOT / "hapa_wisdom_studio" / "rewrite_review.py").is_file())
        self.assertTrue(schema_path.is_file())


if __name__ == "__main__":
    unittest.main()
