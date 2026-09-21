from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.server import WisdomHTTPServer


TOKEN = "agent-telemetry-surface-token"


class AgentTelemetrySurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Telemetry fixture"})

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None, *, auth: bool = True) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {TOKEN}"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())

    def test_api_cli_parity_auth_and_project_scope(self) -> None:
        path = f"/v1/projects/{self.project['id']}/agent-telemetry"
        api = self.request(path)
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "agent-telemetry", self.project["id"]])
        self.assertEqual(0, code)
        cli_result = json.loads(output.getvalue())
        for result in (api, cli_result):
            self.assertEqual("hapa.wisdom-agent-telemetry.v1", result["schemaVersion"])
            self.assertEqual(self.project["id"], result["projectId"])
            self.assertTrue(result["privacy"]["bodyFree"])
            self.assertTrue(result["authority"]["readOnly"])
            self.assertEqual("unavailable", result["executions"]["tokens"]["state"])
        self.assertEqual(api["reportDigest"], cli_result["reportDigest"])

        with self.assertRaises(urllib.error.HTTPError) as unauthorized:
            self.request(path, auth=False)
        self.assertEqual(401, unauthorized.exception.code)

        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.request("/v1/projects/missing/agent-telemetry")
        self.assertEqual(404, missing.exception.code)

    def test_query_fields_fail_closed(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(f"/v1/projects/{self.project['id']}/agent-telemetry?prompt=leak")
        self.assertEqual(400, caught.exception.code)


if __name__ == "__main__":
    unittest.main()
