from __future__ import annotations

import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests import test_rewrite_variant_store as rewrite_fixture


class RewriteVariantHTTPCLIParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = rewrite_fixture.RewriteVariantStoreTests(methodName="runTest")
        self.fixture.setUp()
        self.token = "rewrite-variant-surface-token"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.fixture.db.path,
            token=self.token,
            provider_registry=self.fixture.provider,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.fixture.tearDown()

    def request(self, path, method="GET", body=None, *, auth=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        value = urllib.request.Request(
            self.base_url + path, data=data, method=method, headers=headers
        )
        with urllib.request.urlopen(value, timeout=10) as response:
            return response.status, json.loads(response.read())

    def error(self, path, method="GET", body=None, *, auth=True):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, auth=auth)
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(
                ["--db", str(self.fixture.db.path), *arguments]
            )
        self.assertEqual(0, status)
        return json.loads(output.getvalue())

    def test_real_api_and_cli_share_capture_revision_inspection_replay_and_recovery(self) -> None:
        project = self.fixture.project_id
        base = f"/v1/projects/{project}"
        status, api_template = self.request(f"{base}/rewrite-variant-template")
        self.assertEqual(200, status)
        self.assertEqual(
            api_template,
            self.invoke_cli("rewrite-variant", "template", project),
        )
        create_request = api_template["sources"][0]["createRequest"]
        head_before = self.fixture.story.get_project(project)[
            "current_manuscript_version_id"
        ]
        status, captured = self.request(
            f"{base}/rewrite-variants", "POST", create_request
        )
        self.assertEqual(201, status)
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        self.assertEqual(
            "requester:authenticated-api", captured["rewriteVariant"]["actorId"]
        )
        _, inspected = self.request(f"{base}/rewrite-variants/{root_id}")
        self.assertEqual(
            inspected,
            self.invoke_cli("rewrite-variant", "show", project, root_id),
        )
        edit_request = self.fixture.edit_request(
            inspected["currentRevision"], suffix="http-edit"
        )
        status, revised = self.request(
            f"{base}/rewrite-variants/{root_id}/revisions",
            "POST",
            edit_request,
        )
        self.assertEqual(201, status)
        revision_id = revised["currentRevision"]["revisionId"]
        _, exact_revision = self.request(
            f"{base}/rewrite-variants/{root_id}/revisions/{revision_id}"
        )
        self.assertEqual(
            exact_revision,
            self.invoke_cli(
                "rewrite-variant",
                "show",
                project,
                root_id,
                "--revision",
                revision_id,
            ),
        )
        _, api_list = self.request(f"{base}/rewrite-variants")
        self.assertEqual(
            api_list,
            self.invoke_cli("rewrite-variant", "list", project),
        )
        _, api_replay = self.request(f"{base}/rewrite-variants/{root_id}/replay")
        self.assertEqual(
            api_replay,
            self.invoke_cli("rewrite-variant", "replay", project, root_id),
        )
        _, api_recovery = self.request(f"{base}/rewrite-variants/recover")
        self.assertEqual(
            api_recovery,
            self.invoke_cli("rewrite-variant", "recover", project),
        )
        self.assertEqual(
            head_before,
            self.fixture.story.get_project(project)["current_manuscript_version_id"],
        )

    def test_real_api_auth_queries_actor_identity_and_routes_fail_closed(self) -> None:
        project = self.fixture.project_id
        base = f"/v1/projects/{project}/rewrite-variants"
        status, payload = self.error(base, auth=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])
        status, payload = self.error(base + "?apply=true")
        self.assertEqual(400, status)
        self.assertEqual("rewrite_variant_contract_invalid", payload["code"])
        spoofed = self.fixture.capture_request("http-spoof")
        spoofed["actorId"] = "avatar:spoofed"
        status, payload = self.error(base, "POST", spoofed)
        self.assertEqual(403, status)
        self.assertEqual("rewrite_variant_actor_truth_invalid", payload["code"])
        status, payload = self.error(base + "/missing")
        self.assertEqual(404, status)
        self.assertEqual("rewrite_variant_unknown", payload["code"])


if __name__ == "__main__":
    unittest.main()
