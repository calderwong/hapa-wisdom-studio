from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.test_revision_acceptance_gate import assert_schema_instance
from tests import test_rewrite_variant_store as rewrite_fixture


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = (
    "rewrite-variant-create-request.schema.json",
    "rewrite-variant-revision-request.schema.json",
    "rewrite-variant.schema.json",
    "rewrite-variant-revision.schema.json",
    "rewrite-variant-replay.schema.json",
    "rewrite-variant-recovery.schema.json",
)


class RewriteVariantSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = rewrite_fixture.RewriteVariantStoreTests(methodName="runTest")
        self.fixture.setUp()

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def test_every_contract_is_draft_2020_12_and_recursively_closed(self) -> None:
        for name in SCHEMAS:
            path = ROOT / "schemas" / name
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema", document["$schema"]
            )
            self.assertIn("$id", document)
            stack = [(document, "$")]
            while stack:
                value, pointer = stack.pop()
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(
                            value.get("additionalProperties"),
                            False,
                            f"open object at {name}:{pointer}",
                        )
                    reference = value.get("$ref")
                    if isinstance(reference, str) and not reference.startswith(
                        ("#", "http://", "https://")
                    ):
                        self.assertTrue(
                            (path.parent / reference.split("#", 1)[0]).exists(),
                            f"missing {reference} from {name}",
                        )
                    stack.extend(
                        (child, f"{pointer}/{key}") for key, child in value.items()
                    )
                elif isinstance(value, list):
                    stack.extend(
                        (child, f"{pointer}/{index}")
                        for index, child in enumerate(value)
                    )

    def test_runtime_roots_revisions_replay_recovery_and_requests_match_contracts(self) -> None:
        captured = self.fixture.capture()
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        edit_request = self.fixture.edit_request(
            captured["currentRevision"], suffix="schema-edit"
        )
        edited = self.fixture.store.revise(
            self.fixture.project_id,
            root_id,
            edit_request,
            actor_id="requester:schema-editor",
        )
        instances = {
            "rewrite-variant-create-request.schema.json": self.fixture.capture_request(),
            "rewrite-variant-revision-request.schema.json": edit_request,
            "rewrite-variant.schema.json": edited["rewriteVariant"],
            "rewrite-variant-revision.schema.json": captured["currentRevision"],
            "rewrite-variant-replay.schema.json": self.fixture.store.replay(
                self.fixture.project_id, root_id
            ),
            "rewrite-variant-recovery.schema.json": self.fixture.store.recover(
                self.fixture.project_id
            ),
        }
        for name, instance in instances.items():
            with self.subTest(schema=name):
                assert_schema_instance(
                    testcase=self,
                    schema_path=ROOT / "schemas" / name,
                    instance=instance,
                )
        assert_schema_instance(
            testcase=self,
            schema_path=ROOT / "schemas" / "rewrite-variant-revision.schema.json",
            instance=edited["currentRevision"],
        )


if __name__ == "__main__":
    unittest.main()
