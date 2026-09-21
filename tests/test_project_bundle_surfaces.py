from __future__ import annotations

import base64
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
from hapa_wisdom_studio.project_bundle import ProjectBundle
from hapa_wisdom_studio.server import WisdomHTTPServer


class ProjectBundleSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "studio.sqlite3"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.database, token="bundle-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Portable API Novel"})
        self.request(
            f"/v1/projects/{self.project['id']}/ingest",
            "POST",
            {"sourceName": "portable.md", "content": "# One\n\nThe source remains exact."},
        )

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={"Authorization": "Bearer bundle-token", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())

    def test_authenticated_preview_and_export_use_explicit_scope(self) -> None:
        project_id = self.project["id"]
        preview = self.request(f"/v1/projects/{project_id}/project-bundles/preview?scope=private")
        self.assertTrue(preview["verified"])
        self.assertFalse(preview["writePerformed"])
        self.assertTrue(preview["manifest"]["scope"]["restoreCapable"])
        exported = self.request(
            f"/v1/projects/{project_id}/project-bundles/export", "POST", {"scope": "public"}
        )
        self.assertEqual("public", exported["scope"])
        self.assertFalse(exported["manifest"]["scope"]["containsBodies"])
        archive = self.root / "api-public.zip"
        archive.write_bytes(base64.b64decode(exported["bundleBase64"]))
        self.assertTrue(ProjectBundle.verify(archive)["verified"])

    def test_cli_private_drill_reconstructs_current_project_projection(self) -> None:
        work_root = self.root / "drill"
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main([
                "--db", str(self.database), "project-bundle", "drill", self.project["id"], str(work_root)
            ])
        result = json.loads(output.getvalue())
        self.assertEqual(0, code)
        self.assertTrue(result["ok"])
        self.assertTrue(result["custodyEquivalent"])
        self.assertFalse(result["qualityMeasured"])


if __name__ == "__main__":
    unittest.main()
