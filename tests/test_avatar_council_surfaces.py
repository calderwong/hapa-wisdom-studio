from __future__ import annotations

import argparse
import io
import json
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.avatar_council_cli import execute_avatar_council_command
from hapa_wisdom_studio.avatar_council_surfaces import (
    handle_avatar_council_get,
    handle_avatar_council_post,
)
from hapa_wisdom_studio.avatar_councils import AvatarCouncilError
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests.test_avatar_councils import AvatarCouncilTests


class AvatarCouncilSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = AvatarCouncilTests(
            "test_three_fake_lifecycle_seats_expose_observable_roster_dissent_and_independent_seals"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.jobs = self.fixture.completed_jobs(2)

    @staticmethod
    def cli(command: str, **kwargs):
        return argparse.Namespace(avatar_council_command=command, **kwargs)

    def test_api_and_cli_consume_the_same_roster_seal_and_replay_documents(self):
        created = handle_avatar_council_post(
            self.fixture.db,
            ["v1", "avatar-councils"],
            {"jobIds": self.jobs},
        )
        api_show = handle_avatar_council_get(
            self.fixture.db,
            ["v1", "avatar-councils", created["councilId"]],
            {},
        )
        cli_show = execute_avatar_council_command(
            self.fixture.db,
            self.cli("show", council_id=created["councilId"]),
        )
        self.assertEqual(api_show, cli_show)

        api_list = handle_avatar_council_get(
            self.fixture.db,
            ["v1", "avatar-councils"],
            {"limit": ["25"]},
        )
        cli_list = execute_avatar_council_command(
            self.fixture.db,
            self.cli("list", project_id=None, limit=25),
        )
        self.assertEqual(api_list, cli_list)

        sealed = handle_avatar_council_post(
            self.fixture.db,
            ["v1", "avatar-councils", created["councilId"], "seal"],
            {},
        )
        self.assertIsNotNone(sealed["seal"])
        replay = handle_avatar_council_get(
            self.fixture.db,
            ["v1", "avatar-councils", created["councilId"], "replay"],
            {},
        )
        cli_replay = execute_avatar_council_command(
            self.fixture.db,
            self.cli("replay", council_id=created["councilId"]),
        )
        self.assertEqual(replay, cli_replay)
        self.assertTrue(replay["valid"])

    def test_authenticated_api_identity_cannot_be_substituted_by_request_body(self):
        with self.assertRaisesRegex(AvatarCouncilError, "authenticated API authority"):
            handle_avatar_council_post(
                self.fixture.db,
                ["v1", "avatar-councils"],
                {"jobIds": self.jobs, "actorId": "human:spoofed"},
            )
        with self.assertRaisesRegex(AvatarCouncilError, "accepts no request fields"):
            created = handle_avatar_council_post(
                self.fixture.db,
                ["v1", "avatar-councils"],
                {"jobIds": self.jobs},
            )
            handle_avatar_council_post(
                self.fixture.db,
                ["v1", "avatar-councils", created["councilId"], "seal"],
                {"force": True},
            )

    def test_registered_http_and_cli_routes_preserve_the_same_documents(self):
        token = "synthetic-avatar-council-test-token"
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.fixture.db.path,
            token=token,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def request(path: str, method: str = "GET", body=None):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Authorization": f"Bearer {token}"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            value = urllib.request.Request(
                base + path,
                data=data,
                method=method,
                headers=headers,
            )
            with urllib.request.urlopen(value, timeout=5) as response:
                return json.loads(response.read())

        def invoke_cli(*arguments: str):
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(
                    ["--db", str(self.fixture.db.path), "avatar-council", *arguments]
                )
            self.assertEqual(0, status)
            return json.loads(output.getvalue())

        try:
            created = request(
                "/v1/avatar-councils",
                "POST",
                {"jobIds": self.jobs},
            )
            council_id = created["councilId"]
            self.assertEqual(
                request(f"/v1/avatar-councils/{council_id}"),
                invoke_cli("show", council_id),
            )
            self.assertEqual(
                request("/v1/avatar-councils?limit=25"),
                invoke_cli("list", "--limit", "25"),
            )
            sealed = request(
                f"/v1/avatar-councils/{council_id}/seal",
                "POST",
                {},
            )
            self.assertIsNotNone(sealed["seal"])
            self.assertEqual(
                request(f"/v1/avatar-councils/{council_id}/replay"),
                invoke_cli("replay", council_id),
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
