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

from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.cli import main
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class ModeHTTPAndCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        with Database(self.db_path) as db:
            cards = CardCatalog(db)
            cards.import_csv(CATALOG, "mode-surface-test")
            self.card_id = cards.list(limit=1)[0]["cardId"]
            studio = StoryStudio(db)
            self.project_id = studio.create_project("Mode HTTP fixture")["id"]
            studio.ingest_text(
                self.project_id,
                "# Chapter One\n\nMara reaches the locked gate before dawn. She refuses the offered key because accepting it would expose Ivo's secret.",
                "fixture.md",
                actor_id="human:test",
            )
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="mode-test-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer mode-test-token",
            "Content-Type": "application/json",
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path: str, *, method: str = "GET", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=self.headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())

    def test_real_evaluate_mode_has_http_list_show_replay_recover_and_cli_parity(self):
        base = f"/v1/projects/{self.project_id}/mode-runs"
        body = {
            "mode": "evaluate",
            "idempotencyKey": "http-evaluate-one",
            "input": {
                "analysisRequest": {
                    "mode": "evaluate",
                    "executionPath": "deterministic",
                    "cardIds": [self.card_id],
                    "unitType": "scene",
                    "context": "Test whether the dilemma is legible before the refusal.",
                    "protectedInvariants": ["Mara still refuses the key."],
                }
            },
        }
        status, created = self.request(base, method="POST", body=body)
        self.assertEqual(201, status)
        run = created["modeRun"]
        run_id = run["runId"]
        self.assertEqual("evaluate", run["mode"])
        self.assertFalse(run["authority"]["proseRewriteAllowed"])
        self.assertFalse(run["authority"]["acceptedHeadMutationPerformed"])

        retry_status, retried = self.request(base, method="POST", body=body)
        self.assertEqual(200, retry_status)
        self.assertTrue(retried["idempotentReplay"])

        _, listing = self.request(base + "?mode=evaluate")
        _, shown = self.request(f"{base}/{run_id}")
        _, replay = self.request(f"{base}/{run_id}/replay")
        _, recovery = self.request(f"{base}/recover")
        self.assertEqual(1, listing["count"])
        self.assertEqual(run_id, shown["runId"])
        self.assertTrue(replay["valid"])
        self.assertEqual(1, recovery["validCount"])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(
                [
                    "--db",
                    str(self.db_path),
                    "mode",
                    "show",
                    self.project_id,
                    run_id,
                ]
            )
        self.assertEqual(0, code)
        cli_run = json.loads(output.getvalue())
        self.assertEqual(shown, cli_run)

    def test_http_contract_rejects_cross_mode_fields_and_capabilities_advertise_parity(self):
        base = f"/v1/projects/{self.project_id}/mode-runs"
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(
                base,
                method="POST",
                body={
                    "mode": "evaluate",
                    "idempotencyKey": "invalid-cross-mode",
                    "input": {
                        "analysisRequest": {"writing": "A scene."},
                        "generationCommand": {},
                    },
                },
            )
        self.assertEqual(400, raised.exception.code)
        payload = json.loads(raised.exception.read())
        self.assertEqual("mode_contract_invalid", payload["code"])
        self.assertIn("distinct-creative-mode-orchestration", CAPABILITIES["features"])
        self.assertIn("mode-orchestration-ui-api-cli-parity", CAPABILITIES["features"])
        self.assertIn("modeOrchestration", CAPABILITIES["truthBoundary"])


if __name__ == "__main__":
    unittest.main()
