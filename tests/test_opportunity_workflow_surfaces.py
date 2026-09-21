from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer


class OpportunityWorkflowSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "opportunity-surfaces.sqlite3"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token="opportunity-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Opportunity surface"})
        self._insert_ticket()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None, *, authenticated: bool = True) -> dict:
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer opportunity-token"
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=6) as response:
            return json.loads(response.read())

    def error(self, path: str, method: str = "GET", body: dict | None = None, *, authenticated: bool = True) -> tuple[int, dict]:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, authenticated=authenticated)
        return caught.exception.code, json.loads(caught.exception.read())

    def _insert_ticket(self) -> None:
        stamp = utc_now()
        with Database(self.db_path) as db, db.transaction() as cx:
            cx.execute(
                """INSERT INTO analysis_runs(
                   id,project_id,mode,status,context_packet_json,selected_cards_json,
                   agent_roster_json,output_json,created_by,created_at,completed_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "run-surface",
                    self.project["id"],
                    "evaluate",
                    "complete",
                    json_dump({"evaluationUnitId": "scene-surface", "unitType": "scene"}),
                    "[]", "[]", "{}", "surface", stamp, stamp,
                ),
            )
            cx.execute(
                """INSERT INTO opportunity_tickets(
                   id,project_id,card_id,run_id,scope,title,evidence_json,priority,
                   dependency_status,status,expected_gain,regression_risk,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "ticket-surface", self.project["id"], None, "run-surface", "scene",
                    "Resolve the surface turn", json_dump([{"kind": "exact-source", "unitId": "scene-surface"}]),
                    75, "ready", "observed", 1.0, 0.2, stamp, stamp,
                ),
            )

    def test_authenticated_projection_transition_recovery_and_closed_actor_contract(self) -> None:
        self.assertIn("append-only-opportunity-workflow", CAPABILITIES["features"])
        path = f"/v1/projects/{self.project['id']}/opportunities"
        status, _ = self.error(path, authenticated=False)
        self.assertEqual(401, status)
        projection = self.request(path)
        self.assertEqual("ticket-surface", projection["nextAction"]["ticketId"])
        self.assertEqual("review-eligibility", projection["nextAction"]["action"])
        item = projection["items"][0]
        transitioned = self.request(
            path + "/ticket-surface/transitions",
            "POST",
            {
                "toState": "eligible",
                "reason": "Exact source evidence is present and dependencies are ready.",
                "authorPriority": 88,
                "expectedTailEventDigest": item["tailEventDigest"],
            },
        )
        self.assertEqual("eligible", transitioned["status"])
        self.assertEqual(88, transitioned["authorPriority"])
        self.assertEqual("requester:authenticated-api", transitioned["history"][0]["actorId"])
        self.assertTrue(self.request(path + "/recover")["healthy"])

        status, body = self.error(
            path + "/ticket-surface/transitions",
            "POST",
            {
                "actorId": "human:forged",
                "toState": "queued",
                "reason": "Attempt to forge actor identity.",
                "expectedTailEventDigest": transitioned["tailEventDigest"],
            },
        )
        self.assertEqual(403, status)
        self.assertEqual("opportunity_workflow_authority_invalid", body["code"])


if __name__ == "__main__":
    unittest.main()
