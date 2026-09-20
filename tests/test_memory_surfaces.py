from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.cookies import SimpleCookie
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.memory import MemoryStore
from hapa_wisdom_studio.server import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    WisdomHTTPServer,
)


TOKEN = "memory-surface-test-token"


class MemorySurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "studio.sqlite3"
        rollout = self.root / "rollout.jsonl"
        records = [
            {
                "timestamp": "2026-09-20T00:00:00Z", "type": "session_meta", "ordinal": 0,
                "payload": {"session_id": "surface-memory-fixture"},
            },
            {
                "timestamp": "2026-09-20T00:00:01Z", "type": "response_item", "ordinal": 1,
                "payload": {
                    "type": "message", "id": "message-1", "role": "user",
                    "content": [{"type": "input_text", "text": "The brass key remains under the lantern."}],
                },
            },
        ]
        rollout.write_text("\n".join(json.dumps(item) for item in records) + "\n", encoding="utf-8")
        with Database(self.db_path) as db:
            self.imported = MemoryStore(db).import_codex_rollout(rollout, title="Surface fixture")
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db_path, token=TOKEN
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.bearer = {
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers or {},
        )
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        raw = response.read()
        return response.code, json.loads(raw), response.headers

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_authenticated_reads_are_closed_and_match_cli(self) -> None:
        status, error, _ = self.request("/v1/memory/doctor")
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", error["code"])

        status, doctor, _ = self.request("/v1/memory/doctor", headers=self.bearer)
        self.assertEqual(200, status)
        self.assertEqual(
            self.invoke_cli("memory", "doctor")["recordCounts"],
            doctor["recordCounts"],
        )

        status, coverage, _ = self.request(
            f"/v1/memory/imports/{self.imported['importId']}", headers=self.bearer
        )
        self.assertEqual(200, status)
        self.assertEqual(self.imported["coverage"], coverage)

        status, phase, _ = self.request(
            f"/v1/memory/imports/{self.imported['importId']}/occurrences?offset=0&limit=1",
            headers=self.bearer,
        )
        self.assertEqual(200, status)
        self.assertEqual(self.imported["importId"], phase["importId"])
        self.assertEqual(1, len(phase["items"]))
        self.assertEqual(1, phase["exactRepresentationCount"])
        self.assertEqual(0, phase["legacyFallbackCount"])
        self.assertEqual(1, phase["items"][0]["witness"]["sourceLine"])
        self.assertEqual("witness-bound", phase["items"][0]["witness"]["representationBinding"])
        self.assertIn("representationRecordDigest", phase["items"][0]["witness"])

        status, queried, _ = self.request(
            "/v1/memory/query?q=brass%20key&limit=5", headers=self.bearer
        )
        self.assertEqual(200, status)
        self.assertTrue(queried["items"])

        status, error, _ = self.request(
            "/v1/memory/doctor?surprise=1", headers=self.bearer
        )
        self.assertEqual(400, status)
        self.assertEqual("memory_surface_contract_invalid", error["code"])

        status, overview, _ = self.request(
            "/v1/memory/experience-overview", headers=self.bearer
        )
        self.assertEqual(200, status)
        self.assertFalse(overview["authority"]["modelInvocationPerformed"])
        self.assertEqual(2, overview["root"]["occurrenceCount"])
        self.assertNotIn("brass key", json.dumps(overview))

        status, inspector, _ = self.request(
            "/v1/memory/inspector-overview?projectId=project-fixture",
            headers=self.bearer,
        )
        self.assertEqual(200, status)
        self.assertEqual(2, inspector["counts"]["actual"])
        self.assertTrue(inspector["authority"]["inspectorEditsAppendAnnotationsOnly"])
        self.assertFalse(inspector["authority"]["sourceMutationPerformed"])
        self.assertNotIn("brass key", json.dumps(inspector))

        status, candidates, _ = self.request(
            "/v1/wisdom-candidates", headers=self.bearer
        )
        self.assertEqual(200, status)
        self.assertEqual([], candidates["items"])

    def test_inspector_edits_append_entries_without_mutating_source(self) -> None:
        with Database(self.db_path) as db:
            before_occurrences = db.one("SELECT COUNT(*) AS n FROM memory_occurrences")["n"]
        request = {
            "targetType": "actual",
            "targetId": "memory-actual-root",
            "entryKind": "proposal",
            "note": "Review the source boundary before adopting this interpretation.",
            "rationale": "The Actual lens records occurrence custody, not omniscient truth.",
            "clientRequestId": "surface-inspector-proposal-1",
            "parentAnnotationId": None,
        }
        status, created, _ = self.request(
            "/v1/memory/inspector-annotations", "POST", request, self.bearer
        )
        self.assertEqual(201, status)
        self.assertEqual("candidate-not-applied", created["status"])
        self.assertFalse(created["authority"]["sourceMutationPerformed"])
        self.assertFalse(created["authority"]["canonMutationPerformed"])

        status, replayed, _ = self.request(
            "/v1/memory/inspector-annotations", "POST", request, self.bearer
        )
        self.assertEqual(201, status)
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(created["annotationId"], replayed["annotationId"])

        status, listed, _ = self.request(
            "/v1/memory/inspector-annotations?targetType=actual&targetId=memory-actual-root",
            headers=self.bearer,
        )
        self.assertEqual(200, status)
        self.assertEqual(1, listed["count"])
        self.assertEqual(created["annotationId"], listed["items"][0]["annotationId"])
        invalid = dict(request)
        invalid["targetId"] = "missing-source-root"
        invalid["clientRequestId"] = "surface-inspector-proposal-missing"
        status, error, _ = self.request(
            "/v1/memory/inspector-annotations", "POST", invalid, self.bearer
        )
        self.assertEqual(404, status)
        self.assertEqual("memory_inspector_annotation_target_unknown", error["code"])
        with Database(self.db_path) as db:
            self.assertEqual(before_occurrences, db.one("SELECT COUNT(*) AS n FROM memory_occurrences")["n"])
            with self.assertRaisesRegex(Exception, "append-only"):
                db.connection.execute(
                    "UPDATE memory_inspector_annotations SET entry_kind='decision' WHERE annotation_id=?",
                    (created["annotationId"],),
                )

    def test_portable_export_and_browser_mutation_preserve_security_boundaries(self) -> None:
        status, manifest, _ = self.request("/v1/memory/export", headers=self.bearer)
        self.assertEqual(200, status)
        encoded = json.dumps(manifest, sort_keys=True)
        self.assertNotIn(str(self.root), encoded)
        self.assertNotIn("brass key", encoded)

        status, session, headers = self.request("/session")
        self.assertEqual(200, status)
        self.assertEqual(CSRF_HEADER_NAME, session["csrfHeader"])
        cookies = SimpleCookie()
        for value in headers.get_all("Set-Cookie"):
            cookies.load(value)
        cookie_header = "; ".join(
            f"{name}={morsel.value}" for name, morsel in cookies.items()
        )
        browser = {"Cookie": cookie_header, "Content-Type": "application/json"}
        status, error, _ = self.request(
            "/v1/memory/export-verifications",
            "POST",
            {"manifest": manifest},
            browser,
        )
        self.assertEqual(403, status)
        self.assertEqual("csrf_validation_failed", error["code"])

        status, verified, _ = self.request(
            "/v1/memory/export-verifications",
            "POST",
            {"manifest": manifest},
            {
                **browser,
                "Origin": self.base,
                "Sec-Fetch-Site": "same-origin",
                CSRF_HEADER_NAME: cookies[CSRF_COOKIE_NAME].value,
            },
        )
        self.assertEqual(200, status)
        self.assertTrue(verified["valid"])

        status, verified_bearer, _ = self.request(
            "/v1/memory/export-verifications",
            "POST",
            {"manifest": manifest},
            {**self.bearer, "Origin": "https://attacker.invalid"},
        )
        self.assertEqual(200, status)
        self.assertEqual(manifest["manifestDigest"], verified_bearer["manifestDigest"])

    def test_legacy_import_without_representation_links_remains_visible_and_truth_labeled(self) -> None:
        with Database(self.db_path) as db:
            db.connection.executescript(
                """DROP TRIGGER memory_witness_representations_no_delete;
                   DROP TRIGGER memory_occurrence_representations_no_delete;
                   DELETE FROM memory_witness_representations;
                   DELETE FROM memory_occurrence_representations;"""
            )
            db.connection.commit()
        status, phase, _ = self.request(
            f"/v1/memory/imports/{self.imported['importId']}/occurrences?offset=0&limit=1",
            headers=self.bearer,
        )
        self.assertEqual(200, status)
        self.assertEqual(1, len(phase["items"]))
        self.assertEqual(0, phase["exactRepresentationCount"])
        self.assertEqual(1, phase["legacyFallbackCount"])
        self.assertEqual(
            "legacy-occurrence-record",
            phase["items"][0]["witness"]["representationBinding"],
        )
        self.assertIsNone(phase["items"][0]["witness"]["representationRecordDigest"])


if __name__ == "__main__":
    unittest.main()
