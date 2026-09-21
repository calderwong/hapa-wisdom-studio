from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from hapa_wisdom_studio.server import WisdomHTTPServer


TOKEN = "public-docs-surface-token"


class PublicDocsSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=Path(self.temp.name) / "studio.sqlite3",
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, *, auth: bool = True) -> dict:
        headers = {"Authorization": f"Bearer {TOKEN}"} if auth else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())

    def test_authenticated_index_and_document_keep_body_out_of_index(self) -> None:
        index = self.request("/v1/public-docs")
        self.assertEqual("hapa.wisdom-public-doc-index.v1", index["schemaVersion"])
        self.assertTrue(index["documents"])
        self.assertNotIn("body", index["documents"][0])
        document = self.request(f"/v1/public-docs/{index['defaultDocumentId']}")
        self.assertEqual("hapa.wisdom-public-doc.v1", document["schemaVersion"])
        self.assertIn("Hapa Wisdom Studio", document["body"])
        self.assertNotIn(str(Path(__file__).resolve().parents[1]), str(index) + str(document["provenance"]))

    def test_auth_query_unknown_and_path_inputs_fail_closed(self) -> None:
        cases = (
            ("/v1/public-docs", False, 401),
            ("/v1/public-docs?path=README.md", True, 400),
            ("/v1/public-docs?path", True, 400),
            ("/v1/public-docs/missing", True, 404),
            ("/v1/public-docs/%2E%2E%2FREADME.md", True, 404),
            ("/v1/public-docs/docs%2FPRODUCT_DESIGN.md", True, 404),
        )
        for path, auth, status in cases:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.request(path, auth=auth)
            self.assertEqual(status, caught.exception.code)


if __name__ == "__main__":
    unittest.main()
