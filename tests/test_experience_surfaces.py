from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.experience_store import (
    LEDGER_VERSION,
    REQUEST_SCHEMA_VERSION,
    blank_event_data,
    empty_provenance,
)
from hapa_wisdom_studio.experience_surfaces import EXPERIENCE_HUMAN_ACTOR
from hapa_wisdom_studio.server import WisdomHTTPServer


NOW = "2026-07-13T16:00:00Z"
DIGEST = "a" * 64
TOKEN = "experience-surface-token"


class ExperienceSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "experience-surfaces.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Experience Project"})
        self.other_project = self.request("/v1/projects", "POST", {"name": "Other Project"})
        with Database(self.db_path) as db:
            for card_id, revision_id in (("CARD-A", "rev-a"), ("CARD-B", "rev-b")):
                db.connection.execute(
                    """INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (card_id, card_id, "wisdom", "Tests", "", revision_id, DIGEST, NOW, NOW),
                )
                db.connection.execute(
                    """INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (revision_id, card_id, 1, None, "{}", "surface fixture", "test", NOW),
                )
            db.connection.commit()
        self.base = f"/v1/projects/{self.project['id']}/cards/CARD-A/experience"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {TOKEN}"
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def error(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> tuple[int, dict]:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, authenticated=authenticated)
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *args: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "experience", *args])
        return code, json.loads(output.getvalue())

    def append_request(
        self,
        *,
        key: str,
        event_type: str = "experience-note",
        target: str | None = None,
        project_id: str | None = None,
        card_id: str = "CARD-A",
        revision_id: str = "rev-a",
        actor_id: str = EXPERIENCE_HUMAN_ACTOR,
    ) -> dict:
        project_id = project_id or self.project["id"]
        tail = self.request(
            f"/v1/projects/{project_id}/cards/{card_id}/experience/tail"
        )
        corrects = target if event_type == "experience-corrected" else None
        supersedes = target if event_type == "experience-superseded" else None
        provenance = empty_provenance(actor_id=actor_id, actor_type="human")
        provenance["actor"]["avatarRole"] = "creative-director"
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "projectId": project_id,
            "cardId": card_id,
            "cardRevisionId": revision_id,
            "eventType": event_type,
            "contextFingerprint": DIGEST,
            "correctsEventId": corrects,
            "supersedesEventId": supersedes,
            "idempotencyKey": key,
            "expectedTail": tail,
            "provenance": provenance,
            "evidenceRefs": [],
            "eventData": blank_event_data(
                applicable=True,
                confidence=0.8,
                truthStatus="correction" if target else "human-asserted",
                noteDigest="b" * 64 if target else None,
            ),
            "occurredAt": NOW,
        }

    def test_authenticated_api_cli_lifecycle_and_response_parity(self) -> None:
        original_request = self.append_request(key="surface-original")
        original_result = self.request(
            f"{self.base}/events", "POST", original_request
        )
        original = original_result["event"]
        self.assertFalse(original_result["idempotent"])
        self.assertEqual(EXPERIENCE_HUMAN_ACTOR, original["provenance"]["actor"]["actorId"])

        code, retry = self.invoke_cli(
            "append",
            self.project["id"],
            "CARD-A",
            json.dumps(original_request),
        )
        self.assertEqual(0, code)
        self.assertTrue(retry["idempotent"])
        self.assertEqual(original_result["event"], retry["event"])
        self.assertEqual(original_result["projection"], retry["projection"])

        correction_request = self.append_request(
            key="surface-correction",
            event_type="experience-corrected",
            target=original["experienceEventId"],
        )
        correction_result = self.request(
            f"{self.base}/events/{original['experienceEventId']}/correct",
            "POST",
            correction_request,
        )
        correction = correction_result["event"]

        supersede_request = self.append_request(
            key="surface-supersession",
            event_type="experience-superseded",
            target=correction["experienceEventId"],
        )
        code, supersession_result = self.invoke_cli(
            "supersede",
            self.project["id"],
            "CARD-A",
            correction["experienceEventId"],
            json.dumps(supersede_request),
        )
        self.assertEqual(0, code)
        supersession = supersession_result["event"]

        read_cases = [
            ("tail", f"{self.base}/tail", ("tail", self.project["id"], "CARD-A")),
            ("list", self.base, ("list", self.project["id"], "CARD-A")),
            ("get", f"{self.base}/events/{original['experienceEventId']}", ("get", self.project["id"], "CARD-A", original["experienceEventId"])),
            ("projection", f"{self.base}/projection", ("projection", self.project["id"], "CARD-A")),
            ("health", f"{self.base}/health", ("health", self.project["id"], "CARD-A")),
        ]
        for label, path, command in read_cases:
            with self.subTest(label=label):
                api = self.request(path)
                code, cli_result = self.invoke_cli(*command)
                self.assertEqual(0, code)
                self.assertEqual(api, cli_result)

        listing = self.request(self.base)
        self.assertEqual(3, len(listing["events"]))
        projection = self.request(f"{self.base}/projection")
        self.assertEqual([supersession["experienceEventId"]], projection["currentEventIds"])
        self.assertEqual(original, self.request(f"{self.base}/events/{original['experienceEventId']}"))

        cursor = self.request(f"{self.base}/checkpoints", "POST", {})
        code, cli_cursor = self.invoke_cli(
            "checkpoint", self.project["id"], "CARD-A"
        )
        self.assertEqual((0, cursor), (code, cli_cursor))
        replay = self.request(f"{self.base}/replay", "POST", {"cursor": cursor})
        code, cli_replay = self.invoke_cli(
            "replay",
            self.project["id"],
            "CARD-A",
            "--cursor",
            json.dumps(cursor),
        )
        self.assertEqual((0, replay), (code, cli_replay))
        recovery = self.request(f"{self.base}/recover", "POST", {"cursor": cursor})
        code, cli_recovery = self.invoke_cli(
            "recover",
            self.project["id"],
            "CARD-A",
            "--cursor",
            json.dumps(cursor),
        )
        self.assertEqual((0, recovery), (code, cli_recovery))

        with Database(self.db_path) as db:
            rows = db.all(
                "SELECT ledger_version,record_json FROM card_experiences WHERE project_id=? ORDER BY chain_sequence",
                (self.project["id"],),
            )
            self.assertEqual({LEDGER_VERSION}, {row["ledger_version"] for row in rows})
            self.assertEqual(EXPERIENCE_HUMAN_ACTOR, db.one(
                "SELECT actor_id FROM card_experience_checkpoints WHERE id=?",
                (cursor["checkpointId"],),
            )["actor_id"])
            self.assertNotIn("private manuscript prose", json.dumps(rows))

    def test_auth_closed_inputs_scope_actor_and_raw_prose_fail_closed(self) -> None:
        read_paths = [
            self.base,
            f"{self.base}/tail",
            f"{self.base}/projection",
            f"{self.base}/health",
        ]
        for path in read_paths:
            with self.subTest(path=path):
                status, _ = self.error(path, authenticated=False)
                self.assertEqual(401, status)

        status, error = self.error(f"{self.base}/tail?extra=1")
        self.assertEqual(400, status)
        self.assertEqual("experience_input_invalid", error["code"])
        status, error = self.error(f"{self.base}/tail", body={})
        self.assertEqual(400, status)
        self.assertEqual("experience_input_invalid", error["code"])
        status, error = self.error(f"{self.base}/replay", "POST", {"cursor": None, "extra": True})
        self.assertEqual(400, status)
        self.assertEqual("experience_input_invalid", error["code"])

        spoofed = self.append_request(key="spoofed", actor_id="avatar:not-proven")
        status, error = self.error(f"{self.base}/events", "POST", spoofed)
        self.assertEqual(403, status)
        self.assertEqual("experience_actor_truth_mismatch", error["code"])

        wrong_scope = self.append_request(key="wrong-scope")
        wrong_scope["projectId"] = self.other_project["id"]
        status, error = self.error(f"{self.base}/events", "POST", wrong_scope)
        self.assertEqual(409, status)
        self.assertEqual("experience_scope_mismatch", error["code"])

        raw = self.append_request(key="raw")
        raw["eventData"]["writing"] = "private manuscript prose"
        status, error = self.error(f"{self.base}/events", "POST", raw)
        self.assertEqual(400, status)
        self.assertEqual("experience_raw_manuscript_forbidden", error["code"])

        smuggled = self.append_request(key="smuggled")
        smuggled["provenance"]["source"] = {
            "sourceType": "bounded-writing-digest",
            "sourceId": "private manuscript prose",
            "sourceDigest": DIGEST,
            "manuscriptVersionId": None,
            "unitId": None,
        }
        status, error = self.error(f"{self.base}/events", "POST", smuggled)
        self.assertEqual(400, status)
        self.assertEqual("experience_raw_manuscript_forbidden", error["code"])

        valid = self.request(f"{self.base}/events", "POST", self.append_request(key="valid"))["event"]
        cross = f"/v1/projects/{self.other_project['id']}/cards/CARD-A/experience/events/{valid['experienceEventId']}"
        status, error = self.error(cross)
        self.assertEqual(404, status)
        self.assertEqual("experience_event_unknown", error["code"])

        mismatch = self.append_request(
            key="bad-correction",
            event_type="experience-corrected",
            target=valid["experienceEventId"],
        )
        mismatch["correctsEventId"] = "experience-another"
        status, error = self.error(
            f"{self.base}/events/{valid['experienceEventId']}/correct",
            "POST",
            mismatch,
        )
        self.assertEqual(400, status)
        self.assertEqual("experience_operation_mismatch", error["code"])

        with Database(self.db_path) as db:
            self.assertEqual(1, db.one(
                "SELECT COUNT(*) AS count FROM card_experiences WHERE project_id=?",
                (self.project["id"],),
            )["count"])

    def test_cli_failures_are_structured_and_do_not_cross_scope(self) -> None:
        request = self.append_request(key="cli-spoof", actor_id="system:claimed")
        code, error = self.invoke_cli(
            "append",
            self.project["id"],
            "CARD-A",
            json.dumps(request),
        )
        self.assertEqual(2, code)
        self.assertEqual("experience_actor_truth_mismatch", error["code"])
        code, error = self.invoke_cli(
            "get",
            self.project["id"],
            "CARD-A",
            "experience-does-not-exist",
        )
        self.assertEqual(2, code)
        self.assertEqual("experience_event_unknown", error["code"])

    def test_legacy_proposal_replacement_surface_is_closed(self) -> None:
        status, error = self.error(
            "/v1/proposals/proposal-not-needed/decision",
            "POST",
            {
                "decision": "accept",
                "rationale": "Attempted legacy replacement",
                "replacementText": "private manuscript prose",
            },
        )
        self.assertEqual(400, status)
        self.assertIn("unsupported fields: replacementText", error["error"])
        status, error = self.error(
            "/v1/proposals/proposal-not-needed/decision",
            "POST",
            {"decision": "accept", "rationale": "spoof", "actorId": "avatar:false"},
        )
        self.assertEqual(400, status)
        self.assertIn("unsupported fields: actorId", error["error"])

        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            cli.parser().parse_args([
                "proposal-decide",
                "proposal-not-needed",
                "accept",
                "--replacement-file",
                "private.md",
            ])
        self.assertIn("unrecognized arguments: --replacement-file", stderr.getvalue())
        with Database(self.db_path) as db:
            project = db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )
            self.assertIsNone(project["current_manuscript_version_id"])


if __name__ == "__main__":
    unittest.main()
