from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from hapa_wisdom_studio.cli import main
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.tool_authority import ToolAuthorityStore, authority_target


class ToolAuthorityHTTPAndCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        with Database(self.db_path) as db:
            self.project_id = StoryStudio(db).create_project(
                "Authority surface fixture"
            )["id"]
            store = ToolAuthorityStore(db)
            self.initial = store.authorize(
                actor_id="human:fixture",
                action="propose",
                scope="mode-run",
                target=authority_target(
                    project_id=self.project_id,
                    resource_type="mode-run",
                    resource_id="authority-http-fixture",
                    operation="evaluate",
                    request_binding={"fixture": True},
                ),
                idempotency_key="authority-http-fixture",
            )
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="authority-test-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path: str, *, method: str = "GET", auth: bool = True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer authority-test-token"
        request = urllib.request.Request(
            self.base + path,
            data=b"{}" if method != "GET" else None,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())

    def invoke_cli(self, *arguments: str):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--db", str(self.db_path), *arguments])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_real_http_and_cli_share_policy_inspection_replay_and_recovery(self):
        base = f"/v1/projects/{self.project_id}/tool-authority/audit"
        policy_status, policy = self.request("/v1/tool-authority/policy")
        list_status, listing = self.request(base + "?decision=allow&limit=50")
        _, shown = self.request(f"{base}/{self.initial['recordId']}")
        _, replayed = self.request(f"{base}/{self.initial['recordId']}/replay")
        _, recovered = self.request(f"{base}/recover")
        self.assertEqual(200, policy_status)
        self.assertEqual(200, list_status)
        self.assertEqual("deny", policy["defaultDecision"])
        self.assertTrue(any(item["action"] == "read" for item in listing["items"]))
        self.assertEqual(self.initial["recordId"], shown["recordId"])
        self.assertTrue(replayed["valid"])
        self.assertTrue(recovered["valid"])
        self.assertFalse(recovered["repairPerformed"])

        self.assertEqual(
            policy["policyDigest"],
            self.invoke_cli("tool-authority", "policy")["policyDigest"],
        )
        self.assertEqual(
            shown,
            self.invoke_cli(
                "tool-authority", "show", self.project_id, self.initial["recordId"]
            ),
        )
        self.assertTrue(
            self.invoke_cli(
                "tool-authority", "replay", self.project_id, self.initial["recordId"]
            )["valid"]
        )
        self.assertTrue(
            self.invoke_cli("tool-authority", "recover", self.project_id)["valid"]
        )

    def test_http_auth_queries_and_generic_mutation_fail_closed(self):
        base = f"/v1/projects/{self.project_id}/tool-authority/audit"
        with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
            self.request(base, auth=False)
        self.assertEqual(401, unauthenticated.exception.code)
        with self.assertRaises(urllib.error.HTTPError) as query:
            self.request(base + "?body=manuscript")
        self.assertEqual(400, query.exception.code)
        self.assertEqual(
            "tool_authority_contract_invalid",
            json.loads(query.exception.read())["code"],
        )
        with self.assertRaises(urllib.error.HTTPError) as mutation:
            self.request("/v1/tool-authority/policy", method="POST")
        self.assertEqual(404, mutation.exception.code)
        self.assertIn("closed-role-action-tool-authority", CAPABILITIES["features"])
        self.assertIn("tool-authority-ui-api-cli-parity", CAPABILITIES["features"])
        self.assertIn("toolAuthority", CAPABILITIES["truthBoundary"])


if __name__ == "__main__":
    unittest.main()
