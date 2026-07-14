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
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.heuristic_semantic_migration import COMMAND_VERSION
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT.parent / "boba-tea-strum-set" / "hapa_card_catalog.csv"


class HeuristicSemanticMigrationHTTPSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "heuristic-semantic-http.sqlite3"
        with Database(self.db_path) as db:
            CardCatalog(db).import_csv(CATALOG, "migration-http-test")
            studio = StoryStudio(db)
            self.project = studio.create_project("Migration HTTP parity")
            imported = studio.ingest_text(
                self.project["id"],
                "# Harbor\n\nMara crossed the harbor before dawn. Because the bell rang, Ivo opened the gate.\n",
                "harbor.md",
            )
            studio.distill(self.project["id"], imported["manuscriptVersionId"])
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="heuristic-semantic-migration-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer heuristic-semantic-migration-token",
            "Content-Type": "application/json",
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(
        self,
        path: str,
        method: str = "GET",
        body=None,
        *,
        authenticated: bool = True,
    ) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self.headers if authenticated else {"Content-Type": "application/json"}
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def error(self, path: str, method: str = "GET", body=None, *, authenticated: bool = True):
        try:
            self.request(path, method, body, authenticated=authenticated)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
        self.fail("expected HTTP error")

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_authenticated_api_and_cli_share_exact_read_projections(self) -> None:
        project_id = self.project["id"]
        surfaces = (
            (
                "heuristic-semantic-migration-template",
                ("template", project_id),
                "hapa.heuristic-semantic-migration-template.v1",
            ),
            (
                "heuristic-semantic-projection",
                ("projection", project_id),
                "hapa.heuristic-semantic-migration-projection.v1",
            ),
            (
                "heuristic-semantic-migrations",
                ("list", project_id),
                "hapa.heuristic-semantic-migration-list.v1",
            ),
            (
                "heuristic-semantic-migrations/recover",
                ("recover", project_id),
                "hapa.heuristic-semantic-migration-recovery.v1",
            ),
        )
        for route, cli_args, schema_version in surfaces:
            api_document = self.request(f"/v1/projects/{project_id}/{route}")
            cli_document = self.invoke_cli("semantic-migration", *cli_args)
            self.assertEqual(schema_version, api_document["schemaVersion"])
            self.assertEqual(api_document, cli_document)
        projection = self.request(
            f"/v1/projects/{project_id}/heuristic-semantic-projection"
        )
        self.assertGreater(projection["counts"]["unmigratedLegacyCount"], 0)
        self.assertEqual(0, projection["counts"]["activeSemanticSuccessorCount"])
        self.assertTrue(projection["legacyHistoryRecoverable"])

    def test_routes_require_auth_and_reject_open_query_or_command_shapes(self) -> None:
        project_id = self.project["id"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/heuristic-semantic-projection",
            authenticated=False,
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])
        status, payload = self.error(
            f"/v1/projects/{project_id}/heuristic-semantic-migration-template?unexpected=1"
        )
        self.assertEqual(400, status)
        self.assertEqual(
            "heuristic_semantic_migration_contract_invalid",
            payload["code"],
        )
        status, payload = self.error(
            f"/v1/projects/{project_id}/heuristic-semantic-migrations",
            "POST",
            {"schemaVersion": COMMAND_VERSION, "unexpected": True},
        )
        self.assertEqual(400, status)
        self.assertEqual(
            "heuristic_semantic_migration_contract_invalid",
            payload["code"],
        )
        status, payload = self.error(
            f"/v1/projects/{project_id}/heuristic-semantic-migrations/unknown-migration"
        )
        self.assertEqual(404, status)
        self.assertEqual("heuristic_semantic_migration_unknown", payload["code"])


if __name__ == "__main__":
    unittest.main()
