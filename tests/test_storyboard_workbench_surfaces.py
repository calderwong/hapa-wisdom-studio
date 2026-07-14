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
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.storyboard_workbench import COMMAND_REQUEST_VERSION


MANUSCRIPT = """# Chapter One

Mara reaches the sealed harbor gate before dawn. The captain recognizes her.

Mara chooses the old wall. The bell rings and Ivo loses the safe route.
"""


def beat_payload(title: str, turn: str) -> dict:
    return {
        "title": title,
        "goal": "Cross the gate without exposing Ivo.",
        "pressure": "The watch changes at dawn.",
        "conflict": "The captain recognizes Mara.",
        "purpose": "Close one safe route.",
        "characterIntent": "Mara wants the captain to look away.",
        "action": "Mara offers an obsolete harbor token.",
        "obstacle": "The captain remembers who carried it.",
        "turn": turn,
        "decision": "Mara runs for the old wall.",
        "stateChange": "Concealment becomes pursuit.",
        "residue": "Ivo is now implicated.",
        "readerYield": "A recognition payoff and a sharper question.",
        "causalLinks": [],
        "involvedCharacterIds": [],
    }


class StoryboardWorkbenchSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "storyboard-workbench-surfaces.sqlite3"
        self.token = "storyboard-workbench-surface-token"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db_path, token=self.token
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects", "POST", {"name": "Workbench surface novel"}
        )
        self.request(
            f"/v1/projects/{self.project['id']}/ingest",
            "POST",
            {"content": MANUSCRIPT, "sourceName": "surface.md"},
        )
        self.other = self.request(
            "/v1/projects", "POST", {"name": "Other workbench novel"}
        )
        self.request(
            f"/v1/projects/{self.other['id']}/ingest",
            "POST",
            {"content": "# Chapter One\n\nOther project prose.", "sourceName": "other.md"},
        )
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            self.source = studio.create_beat(
                self.project["id"],
                "surface-recognition",
                beat_payload("Recognition", "The captain says Ivo's name."),
                decision_state="accepted",
            )
            self.split_source = studio.create_beat(
                self.project["id"],
                "surface-bell",
                beat_payload("Bell", "The captain reaches for the bell rope."),
                decision_state="accepted",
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

    def invoke_cli(self, *args: str, expected_status: int = 0) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(expected_status, status)
        return json.loads(output.getvalue())

    @staticmethod
    def command(template: dict, command_id: str, operation: str, operation_payload: dict) -> dict:
        return {
            "schemaVersion": COMMAND_REQUEST_VERSION,
            "commandId": command_id,
            "operation": operation,
            "rationale": "Keep this modular architecture proposal inspectable.",
            "expectedManuscriptVersionId": template["expectedManuscriptVersionId"],
            "expectedManuscriptDigest": template["expectedManuscriptDigest"],
            "expectedStoryboardProjectionDigest": template[
                "expectedStoryboardProjectionDigest"
            ],
            "operationPayload": operation_payload,
        }

    def test_api_and_cli_share_submit_show_replay_list_and_recovery_contracts(self) -> None:
        project_id = self.project["id"]
        api_template = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/template"
        )
        cli_template = self.invoke_cli(
            "storyboard-workbench", "template", project_id
        )
        self.assertEqual(api_template, cli_template)

        edit = self.command(
            api_template,
            "surface-workbench-edit",
            "edit",
            {
                "artifactId": self.source["artifactId"],
                "expectedRevisionId": self.source["currentRevisionId"],
                "payload": beat_payload(
                    "Recognition tightens", "The captain names Ivo and rings the bell."
                ),
            },
        )
        api_created = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/commands",
            "POST",
            edit,
        )
        cli_shown = self.invoke_cli(
            "storyboard-workbench", "show", project_id, "surface-workbench-edit"
        )
        self.assertEqual(api_created, cli_shown)
        self.assertEqual("completed", api_created["state"]["status"])
        self.assertTrue(api_created["authority"]["proposalOnly"])

        next_template = self.invoke_cli(
            "storyboard-workbench", "template", project_id
        )
        split = self.command(
            next_template,
            "surface-workbench-split",
            "split",
            {
                "artifactId": self.split_source["artifactId"],
                "expectedRevisionId": self.split_source["currentRevisionId"],
                "outputs": [
                    {
                        "stableKey": "surface-bell-reach",
                        "payload": beat_payload(
                            "Reach for the bell", "The captain takes the bell rope."
                        ),
                    },
                    {
                        "stableKey": "surface-bell-ring",
                        "payload": beat_payload(
                            "Ring the bell", "The first bell note crosses the harbor."
                        ),
                    },
                ],
            },
        )
        cli_created = self.invoke_cli(
            "storyboard-workbench",
            "submit",
            project_id,
            json.dumps(split),
        )
        api_shown = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/commands/surface-workbench-split"
        )
        self.assertEqual(cli_created, api_shown)
        self.assertEqual(2, api_shown["state"]["materializedStepCount"])

        api_replay = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/commands/surface-workbench-split/replay"
        )
        cli_replay = self.invoke_cli(
            "storyboard-workbench",
            "replay",
            project_id,
            "surface-workbench-split",
        )
        self.assertEqual(api_replay, cli_replay)
        self.assertTrue(api_replay["outputsValid"])

        api_list = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/commands"
        )
        cli_list = self.invoke_cli(
            "storyboard-workbench", "list", project_id
        )
        self.assertEqual(api_list, cli_list)
        self.assertEqual(2, api_list["count"])

        api_recovery = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/recover",
            "POST",
            {},
        )
        cli_recovery = self.invoke_cli(
            "storyboard-workbench", "recover", project_id
        )
        self.assertEqual(api_recovery, cli_recovery)
        self.assertFalse(api_recovery["writePerformed"])

    def test_surfaces_fail_closed_for_auth_query_body_actor_unknown_fields_and_scope(self) -> None:
        project_id = self.project["id"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/storyboard-workbench/template",
            authenticated=False,
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])

        status, payload = self.error(
            f"/v1/projects/{project_id}/storyboard-workbench/template?unexpected=1"
        )
        self.assertEqual(400, status)
        self.assertEqual("storyboard_workbench_contract_invalid", payload["code"])

        status, payload = self.error(
            f"/v1/projects/{project_id}/storyboard-workbench/template",
            "GET",
            {"unexpected": True},
        )
        self.assertEqual(400, status)
        self.assertEqual("storyboard_workbench_contract_invalid", payload["code"])

        template = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/template"
        )
        command = self.command(
            template,
            "surface-workbench-invalid",
            "edit",
            {
                "artifactId": self.source["artifactId"],
                "expectedRevisionId": self.source["currentRevisionId"],
                "payload": beat_payload("Changed", "The bell rope breaks."),
            },
        )
        command["actorId"] = "human:forged"
        status, payload = self.error(
            f"/v1/projects/{project_id}/storyboard-workbench/commands",
            "POST",
            command,
        )
        self.assertEqual(403, status)
        self.assertEqual("storyboard_workbench_authority_invalid", payload["code"])

        command.pop("actorId")
        command["unexpected"] = True
        status, payload = self.error(
            f"/v1/projects/{project_id}/storyboard-workbench/commands",
            "POST",
            command,
        )
        self.assertEqual(400, status)
        self.assertEqual("storyboard_workbench_contract_invalid", payload["code"])

        command.pop("unexpected")
        created = self.request(
            f"/v1/projects/{project_id}/storyboard-workbench/commands",
            "POST",
            command,
        )
        status, payload = self.error(
            f"/v1/projects/{self.other['id']}/storyboard-workbench/commands/{created['command']['commandId']}"
        )
        self.assertEqual(404, status)
        self.assertEqual("storyboard_workbench_command_unknown", payload["code"])


if __name__ == "__main__":
    unittest.main()
