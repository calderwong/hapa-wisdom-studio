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
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.reverse_outline import (
    PLAN_EVENT_REQUEST_SCHEMA_VERSION,
    PLAN_REQUEST_SCHEMA_VERSION,
)
from hapa_wisdom_studio.server import WisdomHTTPServer


MANUSCRIPT = """# Chapter One

Mara reaches the sealed gate. The watch captain recognizes her.

The bridge begins to close. Mara chooses the old wall.

***

Ivo waits above the harbor. A lantern finds him.

He drops the compass. The watch bell rings.
"""


class ReverseOutlineSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "reverse-outline-surfaces.sqlite3"
        self.token = "reverse-outline-surface-token"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db_path, token=self.token
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects", "POST", {"name": "Reverse outline surface novel"}
        )
        self.ingest = self.request(
            f"/v1/projects/{self.project['id']}/ingest",
            "POST",
            {"content": MANUSCRIPT, "sourceName": "surface.md"},
        )
        self.other = self.request(
            "/v1/projects", "POST", {"name": "Other reverse outline novel"}
        )
        self.request(
            f"/v1/projects/{self.other['id']}/ingest",
            "POST",
            {"content": "# Chapter One\n\nPrivate other-project prose.", "sourceName": "other.md"},
        )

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
            headers["Authorization"] = f"Bearer {self.token}"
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

    def invoke_cli(self, *command: str, expected_status: int = 0) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(expected_status, status)
        return json.loads(output.getvalue())

    @staticmethod
    def plan_request(projection: dict, group: dict, plan_id: str) -> dict:
        original = list(group["sourceOrderUnitIds"])
        return {
            "schemaVersion": PLAN_REQUEST_SCHEMA_VERSION,
            "planId": plan_id,
            "rationale": "Consider whether the second source unit creates stronger narrative pressure.",
            "expectedManuscriptVersionId": projection["source"]["manuscriptVersionId"],
            "expectedManuscriptDigest": projection["source"]["manuscriptDigest"],
            "expectedHierarchyProjectionDigest": projection["source"][
                "hierarchyProjectionDigest"
            ],
            "groups": [
                {
                    "parentUnitId": group["parentUnitId"],
                    "unitType": group["unitType"],
                    "originalUnitIds": original,
                    "proposedUnitIds": list(reversed(original)),
                }
            ],
        }

    def test_api_and_cli_share_projection_plan_action_and_replay_contracts(self) -> None:
        project_id = self.project["id"]
        api_projection = self.request(f"/v1/projects/{project_id}/reverse-outline")
        cli_projection = self.invoke_cli("reverse-outline", "show", project_id)
        self.assertEqual(api_projection, cli_projection)
        self.assertEqual(
            {
                "goal",
                "conflictPressure",
                "decisionChange",
                "residue",
                "readerYield",
            },
            set(api_projection["cards"][0]["fields"]),
        )
        group = next(
            item
            for item in api_projection["groups"]
            if item["unitType"] == "scene" and len(item["sourceOrderUnitIds"]) > 1
        )
        request = self.plan_request(api_projection, group, "surface-outline-plan")
        with Database(self.db_path) as db:
            head_before = db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (project_id,),
            )["current_manuscript_version_id"]
            versions_before = db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (project_id,),
            )["count"]

        created = self.request(
            f"/v1/projects/{project_id}/reverse-outline/plans", "POST", request
        )
        shown = self.invoke_cli(
            "reverse-outline", "plan-show", project_id, "surface-outline-plan"
        )
        self.assertEqual(created, shown)
        self.assertEqual("proposed", created["state"]["status"])
        self.assertFalse(created["authority"]["manuscriptMutationPerformed"])
        self.assertFalse(created["authority"]["acceptedHeadMutationPerformed"])
        listed = self.invoke_cli("reverse-outline", "plan-list", project_id)
        self.assertEqual(1, listed["count"])
        self.assertEqual(created["plan"]["recordDigest"], listed["items"][0]["plan"]["recordDigest"])

        action = {
            "schemaVersion": PLAN_EVENT_REQUEST_SCHEMA_VERSION,
            "action": "cancel",
            "expectedCurrentEventId": created["state"]["currentEventId"],
            "expectedCurrentEventDigest": created["state"]["currentEventDigest"],
            "rationale": "Cancel this inert order experiment without changing prose.",
        }
        cancelled = self.invoke_cli(
            "reverse-outline",
            "plan-action",
            project_id,
            "surface-outline-plan",
            json.dumps(action),
        )
        api_shown = self.request(
            f"/v1/projects/{project_id}/reverse-outline/plans/surface-outline-plan"
        )
        self.assertEqual(cancelled, api_shown)
        self.assertEqual("cancelled", cancelled["state"]["status"])
        api_replay = self.request(
            f"/v1/projects/{project_id}/reverse-outline/plans/surface-outline-plan/replay"
        )
        cli_replay = self.invoke_cli(
            "reverse-outline", "plan-replay", project_id, "surface-outline-plan"
        )
        self.assertEqual(api_replay, cli_replay)
        self.assertTrue(api_replay["appendOnlyChainValid"])

        with Database(self.db_path) as db:
            self.assertEqual(
                head_before,
                db.one(
                    "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                    (project_id,),
                )["current_manuscript_version_id"],
            )
            self.assertEqual(
                versions_before,
                db.one(
                    "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                    (project_id,),
                )["count"],
            )

    def test_surfaces_fail_closed_for_auth_query_body_unknown_fields_and_scope(self) -> None:
        project_id = self.project["id"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/reverse-outline", authenticated=False
        )
        self.assertEqual(401, status)
        self.assertFalse(payload["ok"])

        status, payload = self.error(
            f"/v1/projects/{project_id}/reverse-outline?unexpected=1"
        )
        self.assertEqual(400, status)
        self.assertEqual("reverse_outline_input_invalid", payload["code"])
        status, payload = self.error(
            f"/v1/projects/{project_id}/reverse-outline", "GET", {"unexpected": True}
        )
        self.assertEqual(400, status)
        self.assertEqual("reverse_outline_input_invalid", payload["code"])

        projection = self.request(f"/v1/projects/{project_id}/reverse-outline")
        group = next(
            item for item in projection["groups"] if len(item["sourceOrderUnitIds"]) > 1
        )
        malformed = {
            **self.plan_request(projection, group, "surface-outline-malformed"),
            "applyToManuscript": True,
        }
        status, payload = self.error(
            f"/v1/projects/{project_id}/reverse-outline/plans", "POST", malformed
        )
        self.assertEqual(400, status)
        self.assertEqual("reverse_outline_input_invalid", payload["code"])
        with Database(self.db_path) as db:
            self.assertEqual(0, db.one("SELECT COUNT(*) AS count FROM reverse_outline_plans")["count"])

        created = self.request(
            f"/v1/projects/{project_id}/reverse-outline/plans",
            "POST",
            self.plan_request(projection, group, "surface-outline-scoped"),
        )
        status, payload = self.error(
            f"/v1/projects/{self.other['id']}/reverse-outline/plans/{created['plan']['planId']}"
        )
        self.assertEqual(404, status)
        self.assertEqual("reverse_outline_plan_unknown", payload["code"])
        cli_error = self.invoke_cli(
            "reverse-outline",
            "plan-show",
            self.other["id"],
            created["plan"]["planId"],
            expected_status=2,
        )
        self.assertEqual("reverse_outline_plan_unknown", cli_error["code"])


if __name__ == "__main__":
    unittest.main()
