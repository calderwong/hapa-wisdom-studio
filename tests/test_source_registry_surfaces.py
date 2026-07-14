from __future__ import annotations

import io
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio import server as server_module
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.source_registry import DEFAULT_SOURCE_ROOT, SourceRegistry


TOKEN = "source-registry-surface-token"


class SourceRegistrySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "must-remain-uncreated.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def api(self, path: str, *, auth: bool = True) -> dict:
        headers = {"Authorization": f"Bearer {TOKEN}"} if auth else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read())

    def cli(self, *command: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        return exit_code, json.loads(output.getvalue())

    @staticmethod
    def error(error: urllib.error.HTTPError) -> dict:
        return json.loads(error.read())

    def test_every_registry_read_requires_authentication(self):
        document = SourceRegistry().document()
        locator_id = document["entries"][0]["opaqueCitationAudit"]["markers"][0]["locatorId"]
        paths = [
            "/v1/source-registry",
            "/v1/source-registry/entries/S1",
            f"/v1/source-registry/citations/{locator_id}",
            "/v1/source-registry/replay",
            "/v1/source-registry/audit",
        ]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path, auth=False)
            self.assertEqual(401, caught.exception.code)

    def test_api_and_cli_are_read_only_path_safe_and_exactly_equivalent(self):
        api_document = self.api("/v1/source-registry")
        cli_code, cli_document = self.cli("source-registry", "document")
        self.assertEqual(0, cli_code)
        self.assertEqual(api_document, cli_document)

        locator_id = api_document["entries"][0]["opaqueCitationAudit"]["markers"][0]["locatorId"]
        api_entry = self.api("/v1/source-registry/entries/S1")
        cli_code, cli_entry = self.cli("source-registry", "entry", "S1")
        self.assertEqual(0, cli_code)
        self.assertEqual(api_entry, cli_entry)

        api_citation = self.api(f"/v1/source-registry/citations/{locator_id}")
        cli_code, cli_citation = self.cli("source-registry", "citation", locator_id)
        self.assertEqual(0, cli_code)
        self.assertEqual(api_citation, cli_citation)
        self.assertEqual("report-local-opaque-citation-marker", api_citation["locatorKind"])
        self.assertEqual(
            "unresolved-not-recoverable-from-pinned-corpus",
            api_citation["externalResolutionStatus"],
        )

        api_replay = self.api("/v1/source-registry/replay")
        api_audit = self.api("/v1/source-registry/audit")
        cli_code, cli_replay = self.cli("source-registry", "replay")
        audit_code, cli_audit = self.cli("source-registry", "audit")
        self.assertEqual((0, 0), (cli_code, audit_code))
        self.assertEqual(api_replay, api_audit)
        self.assertEqual(api_replay, cli_replay)
        self.assertEqual(api_replay, cli_audit)
        self.assertTrue(api_replay["deterministic"])

        public_payload = json.dumps(
            [api_document, api_entry, api_citation, api_replay],
            ensure_ascii=False,
        )
        self.assertNotIn("/Users/", public_payload)
        self.assertNotIn("file://", public_payload)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), public_payload)
        self.assertNotIn(str(self.root), public_payload)
        self.assertFalse(self.db_path.exists(), "read-only registry surfaces must not open the Studio database")

    def test_unknown_ids_and_closed_queries_keep_structured_errors(self):
        with self.assertRaises(urllib.error.HTTPError) as missing_source:
            self.api("/v1/source-registry/entries/S7")
        self.assertEqual(404, missing_source.exception.code)
        error = self.error(missing_source.exception)
        self.assertEqual(
            {
                "ok": False,
                "code": "source_registry_source_unknown",
                "message": "Unknown source registry ID",
                "details": {"sourceId": "S7"},
            },
            error,
        )

        with self.assertRaises(urllib.error.HTTPError) as bad_query:
            self.api("/v1/source-registry?sourceRoot=/private")
        self.assertEqual(400, bad_query.exception.code)
        query_error = self.error(bad_query.exception)
        self.assertEqual("source_registry_request_invalid", query_error["code"])
        self.assertEqual({"fields": ["sourceRoot"]}, query_error["details"])

        cli_code, cli_error = self.cli("source-registry", "citation", "not-a-locator")
        self.assertEqual(2, cli_code)
        self.assertEqual("source_registry_locator_unknown", cli_error["code"])
        self.assertEqual({"locatorId": "not-a-locator"}, cli_error["details"])

    def test_source_drift_fails_closed_in_api_and_cli_without_leaking_custody_path(self):
        copied = self.root / "source-custody"
        shutil.copytree(DEFAULT_SOURCE_ROOT, copied)
        registry = SourceRegistry(copied)
        changed = copied / "deep-research-report (4).md"
        changed.write_bytes(changed.read_bytes() + b"\n")

        with patch.object(server_module, "SourceRegistry", return_value=registry):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api("/v1/source-registry/replay")
        self.assertEqual(409, caught.exception.code)
        api_error = self.error(caught.exception)
        self.assertEqual("source_registry_source_drift", api_error["code"])
        self.assertEqual("deep-research-report (4).md", api_error["details"]["fileName"])

        with patch.object(cli, "SourceRegistry", return_value=registry):
            cli_code, cli_error = self.cli("source-registry", "replay")
        self.assertEqual(2, cli_code)
        self.assertEqual("source_registry_source_drift", cli_error["code"])

        serialized = json.dumps([api_error, cli_error])
        self.assertNotIn(str(copied), serialized)
        self.assertNotIn("/Users/", serialized)


if __name__ == "__main__":
    unittest.main()
