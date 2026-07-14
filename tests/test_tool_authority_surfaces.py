from __future__ import annotations

import argparse
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.tool_authority import (
    POLICY_VERSION,
    ToolAuthorityError,
    ToolAuthorityStore,
    authority_target,
)
from hapa_wisdom_studio.tool_authority_cli import (
    add_tool_authority_parser,
    execute_tool_authority_command,
)
from hapa_wisdom_studio.tool_authority_surfaces import handle_tool_authority_get


class ToolAuthoritySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.store = ToolAuthorityStore(self.db)
        self.project_id = "project-authority-surfaces"
        self.target = authority_target(
            project_id=self.project_id,
            resource_type="mode-run",
            resource_id="mode-authority-surface",
            operation="evaluate",
            request_binding={"mode": "evaluate"},
        )
        self.initial = self.store.authorize(
            actor_id="human:author",
            action="propose",
            scope="mode-run",
            target=self.target,
            idempotency_key="surface-initial-decision",
        )

    def test_policy_and_project_audit_routes_are_read_authority_enforced(self):
        policy = handle_tool_authority_get(
            self.store,
            "/v1/tool-authority/policy",
            {},
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(200, policy.status)
        self.assertEqual(POLICY_VERSION, policy.document["policyVersion"])

        listing = handle_tool_authority_get(
            self.store,
            f"/v1/projects/{self.project_id}/tool-authority/audit",
            {"decision": ["allow"], "limit": ["20"]},
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(200, listing.status)
        self.assertGreaterEqual(listing.document["count"], 2)
        self.assertTrue(
            any(item["action"] == "read" for item in listing.document["items"])
        )

        shown = handle_tool_authority_get(
            self.store,
            f"/v1/projects/{self.project_id}/tool-authority/audit/{self.initial['recordId']}",
            {},
            actor_id="requester:authenticated-api",
        )
        replayed = handle_tool_authority_get(
            self.store,
            f"/v1/projects/{self.project_id}/tool-authority/audit/{self.initial['recordId']}/replay",
            {},
            actor_id="requester:authenticated-api",
        )
        recovered = handle_tool_authority_get(
            self.store,
            f"/v1/projects/{self.project_id}/tool-authority/audit/recover",
            {},
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(self.initial["recordId"], shown.document["recordId"])
        self.assertTrue(replayed.document["valid"])
        self.assertTrue(recovered.document["valid"])
        self.assertFalse(recovered.document["repairPerformed"])

    def test_routes_queries_and_project_scope_are_closed(self):
        self.assertIsNone(
            handle_tool_authority_get(
                self.store,
                "/v1/projects/x/not-authority",
                {},
                actor_id="requester:authenticated-api",
            )
        )
        with self.assertRaises(ToolAuthorityError) as query:
            handle_tool_authority_get(
                self.store,
                f"/v1/projects/{self.project_id}/tool-authority/audit",
                {"body": ["secret"]},
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("tool_authority_contract_invalid", query.exception.code)
        with self.assertRaises(ToolAuthorityError) as missing:
            handle_tool_authority_get(
                self.store,
                f"/v1/projects/other-project/tool-authority/audit/{self.initial['recordId']}",
                {},
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("tool_authority_record_unknown", missing.exception.code)
        with self.assertRaises(ToolAuthorityError) as route:
            handle_tool_authority_get(
                self.store,
                f"/v1/projects/{self.project_id}/tool-authority/audit/x/unknown",
                {},
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("tool_authority_route_unknown", route.exception.code)

    def test_unresolved_requester_is_denied_and_the_denial_is_audited(self):
        with self.assertRaises(ToolAuthorityError) as raised:
            handle_tool_authority_get(
                self.store,
                f"/v1/projects/{self.project_id}/tool-authority/audit",
                {},
                actor_id="unresolved-requester",
            )
        self.assertEqual("tool_authority_denied", raised.exception.code)
        audit = self.store.get(raised.exception.audit_record["recordId"])
        self.assertEqual("deny", audit["decision"])
        self.assertEqual("unresolved", audit["resolvedIdentity"]["resolutionState"])

    def test_cli_policy_list_show_replay_and_recover_have_parity(self):
        parser = argparse.ArgumentParser()
        commands = parser.add_subparsers(dest="command", required=True)
        add_tool_authority_parser(commands)
        policy = execute_tool_authority_command(
            parser.parse_args(["tool-authority", "policy"]), self.db
        )
        listing = execute_tool_authority_command(
            parser.parse_args(
                ["tool-authority", "list", self.project_id, "--limit", "50"]
            ),
            self.db,
        )
        shown = execute_tool_authority_command(
            parser.parse_args(
                ["tool-authority", "show", self.project_id, self.initial["recordId"]]
            ),
            self.db,
        )
        replayed = execute_tool_authority_command(
            parser.parse_args(
                ["tool-authority", "replay", self.project_id, self.initial["recordId"]]
            ),
            self.db,
        )
        recovered = execute_tool_authority_command(
            parser.parse_args(["tool-authority", "recover", self.project_id]), self.db
        )
        self.assertEqual(POLICY_VERSION, policy["policyVersion"])
        self.assertGreaterEqual(listing["count"], 1)
        self.assertEqual(self.initial["recordId"], shown["recordId"])
        self.assertTrue(replayed["valid"])
        self.assertTrue(recovered["valid"])


if __name__ == "__main__":
    unittest.main()
