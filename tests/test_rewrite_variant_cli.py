from __future__ import annotations

import argparse
import json
import unittest

from hapa_wisdom_studio.rewrite_variant_cli import (
    add_rewrite_variant_parser,
    execute_rewrite_variant_command,
)
from hapa_wisdom_studio.rewrite_variant_store import RewriteVariantError
from tests import test_rewrite_variant_store as rewrite_fixture


class RewriteVariantCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = rewrite_fixture.RewriteVariantStoreTests(methodName="runTest")
        self.fixture.setUp()
        self.parser = argparse.ArgumentParser()
        commands = self.parser.add_subparsers(dest="command", required=True)
        add_rewrite_variant_parser(commands)

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def execute(self, *arguments: str):
        args = self.parser.parse_args(["rewrite-variant", *arguments])
        return execute_rewrite_variant_command(
            args, self.fixture.db, self.fixture.provider
        )

    def test_cli_captures_revises_inspects_and_replays_the_same_append_only_records(self) -> None:
        request = self.fixture.capture_request("cli")
        captured = self.execute(
            "capture", self.fixture.project_id, json.dumps(request)
        )
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        self.assertEqual("requester:cli", captured["rewriteVariant"]["actorId"])
        self.assertEqual(
            captured["rewriteVariant"],
            self.execute("show", self.fixture.project_id, root_id)["rewriteVariant"],
        )
        edit = self.fixture.edit_request(
            captured["currentRevision"], suffix="cli-edit"
        )
        revised = self.execute(
            "revise", self.fixture.project_id, root_id, json.dumps(edit)
        )
        revision_id = revised["currentRevision"]["revisionId"]
        exact = self.execute(
            "show",
            self.fixture.project_id,
            root_id,
            "--revision",
            revision_id,
        )
        self.assertEqual(revised["currentRevision"], exact)
        self.assertEqual(
            root_id,
            self.execute("list", self.fixture.project_id)["items"][0][
                "rewriteVariantId"
            ],
        )
        self.assertTrue(
            self.execute("replay", self.fixture.project_id, root_id)["valid"]
        )
        self.assertEqual(
            [],
            self.execute("recover", self.fixture.project_id)[
                "orphanedMaterializationBranchIds"
            ],
        )

    def test_cli_template_is_honest_and_actor_spoof_or_non_object_input_fails_closed(self) -> None:
        template = self.execute("template", self.fixture.project_id)
        self.assertEqual(1, template["sourceCount"])
        self.assertEqual(1, template["uncapturedCount"])
        spoof = self.fixture.capture_request("spoof")
        spoof["actorId"] = "system:spoofed"
        with self.assertRaises(RewriteVariantError) as caught:
            self.execute(
                "capture", self.fixture.project_id, json.dumps(spoof)
            )
        self.assertEqual("rewrite_variant_actor_truth_invalid", caught.exception.code)
        with self.assertRaises(RewriteVariantError) as malformed:
            self.execute("capture", self.fixture.project_id, "[]")
        self.assertEqual("rewrite_variant_contract_invalid", malformed.exception.code)


if __name__ == "__main__":
    unittest.main()
