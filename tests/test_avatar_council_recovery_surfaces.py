from __future__ import annotations

import argparse
import io
import json
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.avatar_council_cli import execute_avatar_council_command
from hapa_wisdom_studio.avatar_council_surfaces import (
    handle_avatar_council_get,
    handle_avatar_council_post,
)
from hapa_wisdom_studio.avatar_councils import AvatarCouncilError
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests import test_avatar_council_recovery as recovery_fixtures
from tests import test_revision_acceptance_gate as schema_tools


class AvatarCouncilRecoverySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = recovery_fixtures.AvatarCouncilRecoveryTests(
            "test_failed_seat_retry_creates_append_only_successor_and_preserves_partial_evidence"
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.parent, self.binding = self.fixture.failed_parent()
        self.replacement = self.fixture.replacement_job(self.binding, suffix="surfaces")
        self.request = self.fixture.retry_request(
            self.parent,
            self.parent["seats"][2]["seatId"],
            self.replacement,
            key="surface-retry",
        )

    @staticmethod
    def namespace(command: str, **kwargs):
        return argparse.Namespace(avatar_council_command=command, **kwargs)

    def test_api_and_cli_expose_the_same_recovery_choices_retry_replay_and_restart_recovery(self):
        council_id = self.parent["councilId"]
        api_recovery = handle_avatar_council_get(
            self.fixture.fixture.db,
            ["v1", "avatar-councils", council_id, "recovery"],
            {},
        )
        cli_recovery = execute_avatar_council_command(
            self.fixture.fixture.db,
            self.namespace("recovery", council_id=council_id),
        )
        self.assertEqual(api_recovery, cli_recovery)
        self.assertTrue(api_recovery["retryEligible"])

        api_retry = handle_avatar_council_post(
            self.fixture.fixture.db,
            ["v1", "avatar-councils", council_id, "recovery", "retry"],
            self.request,
            actor_id="requester:authenticated-api",
        )
        cli_retry = execute_avatar_council_command(
            self.fixture.fixture.db,
            self.namespace(
                "retry",
                council_id=council_id,
                expected_parent_projection_digest=self.request["expectedParentProjectionDigest"],
                idempotency_key=self.request["idempotencyKey"],
                replacement=[
                    f"{self.request['replacements'][0]['seatId']}={self.request['replacements'][0]['jobId']}"
                ],
            ),
        )
        self.assertEqual(api_retry, cli_retry)

        api_replay = handle_avatar_council_get(
            self.fixture.fixture.db,
            ["v1", "avatar-councils", council_id, "recovery", "replay"],
            {},
        )
        cli_replay = execute_avatar_council_command(
            self.fixture.fixture.db,
            self.namespace("recovery-replay", council_id=council_id),
        )
        self.assertEqual(api_replay, cli_replay)
        self.assertTrue(api_replay["valid"])

        api_recover = handle_avatar_council_post(
            self.fixture.fixture.db,
            ["v1", "avatar-councils", council_id, "recovery", "recover"],
            {},
        )
        cli_recover = execute_avatar_council_command(
            self.fixture.fixture.db,
            self.namespace("recover", council_id=council_id),
        )
        self.assertEqual(api_recover, cli_recover)
        self.assertFalse(api_recover["externalMutationPerformed"])
        self.assertFalse(api_recover["experienceMutationPerformed"])

    def test_recovery_routes_are_closed_and_authenticated_actor_cannot_be_substituted(self):
        council_id = self.parent["councilId"]
        spoofed = dict(self.request)
        spoofed["actorId"] = "human:spoofed"
        with self.assertRaisesRegex(AvatarCouncilError, "authenticated API authority"):
            handle_avatar_council_post(
                self.fixture.fixture.db,
                ["v1", "avatar-councils", council_id, "recovery", "retry"],
                spoofed,
            )
        with self.assertRaisesRegex(AvatarCouncilError, "accepts no request fields"):
            handle_avatar_council_post(
                self.fixture.fixture.db,
                ["v1", "avatar-councils", council_id, "recovery", "recover"],
                {"force": True},
            )
        with self.assertRaisesRegex(AvatarCouncilError, "unsupported query fields"):
            handle_avatar_council_get(
                self.fixture.fixture.db,
                ["v1", "avatar-councils", council_id, "recovery"],
                {"projectId": ["wrong-scope"]},
            )

    def test_registered_http_and_json_cli_preserve_exact_recovery_lineage(self):
        token = "synthetic-avatar-council-recovery-token"
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.fixture.fixture.db.path,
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
            value = urllib.request.Request(base + path, data=data, method=method, headers=headers)
            with urllib.request.urlopen(value, timeout=5) as response:
                return json.loads(response.read())

        def invoke_cli(*arguments: str):
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(
                    ["--db", str(self.fixture.fixture.db.path), "avatar-council", *arguments]
                )
            self.assertEqual(0, status)
            return json.loads(output.getvalue())

        council_id = self.parent["councilId"]
        replacement = self.request["replacements"][0]
        try:
            self.assertEqual(
                request(f"/v1/avatar-councils/{council_id}/recovery"),
                invoke_cli("recovery", council_id),
            )
            result = request(
                f"/v1/avatar-councils/{council_id}/recovery/retry",
                "POST",
                self.request,
            )
            self.assertEqual(
                result,
                invoke_cli(
                    "retry",
                    council_id,
                    "--expected-parent-projection-digest",
                    self.request["expectedParentProjectionDigest"],
                    "--idempotency-key",
                    self.request["idempotencyKey"],
                    "--replacement",
                    f"{replacement['seatId']}={replacement['jobId']}",
                ),
            )
            self.assertEqual(
                request(f"/v1/avatar-councils/{council_id}/recovery/replay"),
                invoke_cli("recovery-replay", council_id),
            )
            self.assertEqual(
                request(f"/v1/avatar-councils/{council_id}/recovery/recover", "POST", {}),
                invoke_cli("recover", council_id),
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_published_recovery_contracts_are_closed_and_match_runtime_top_levels(self):
        root = Path(__file__).resolve().parents[1]
        documents = {
            "avatar-council-retry-request": self.request,
            "avatar-council-recovery": self.fixture.store.get(self.parent["councilId"]),
            "avatar-council-recovery-replay": self.fixture.store.replay(self.parent["councilId"]),
            "avatar-council-recovery-run": self.fixture.store.recover(self.parent["councilId"]),
        }
        for name, document in documents.items():
            schema = json.loads((root / "schemas" / f"{name}.schema.json").read_text())
            self.assertEqual("object", schema["type"])
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(document))
            schema_tools.assert_schema_instance(
                self,
                root / "schemas" / f"{name}.schema.json",
                document,
            )


if __name__ == "__main__":
    unittest.main()
