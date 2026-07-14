from __future__ import annotations

import base64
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
from hapa_wisdom_studio.server import WisdomHTTPServer


class ContentArtifactSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "artifact-surfaces.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="artifact-surface-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Artifact surface project"},
        )
        self.other_project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Other artifact project"},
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
            headers["Authorization"] = "Bearer artifact-surface-token"
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=8) as response:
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

    def invoke_cli(self, *command: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def api_snapshot(self, text: str, reference_id: str) -> dict:
        return self.request(
            f"/v1/projects/{self.project['id']}/content-artifacts/snapshots",
            "POST",
            {
                "contentText": text,
                "referenceId": reference_id,
                "attributes": {"label": reference_id},
                "actorId": "human:surface-test",
            },
        )

    def test_api_cli_put_list_inspect_read_export_replay_and_verify_parity(self) -> None:
        project_id = self.project["id"]
        base_text = "# Harbor\n\nMara reaches the sealed gate."
        target_text = "# Harbor\n\nMara reaches the sealed gate before dawn."
        base = self.api_snapshot(base_text, "aref-surface-base")
        idempotent = self.api_snapshot(base_text, "aref-surface-base")
        self.assertTrue(idempotent["idempotentReplay"])
        self.assertIsNone(idempotent["eventId"])
        alias = self.invoke_cli(
            "content-artifact",
            "put-snapshot",
            project_id,
            "--text",
            base_text,
            "--reference-id",
            "aref-surface-base-alias",
            "--attributes",
            '{"label":"Base alias"}',
        )
        self.assertTrue(alias["deduplicated"])
        self.assertFalse(alias["idempotentReplay"])
        target = self.invoke_cli(
            "content-artifact",
            "put-snapshot",
            project_id,
            "--text",
            target_text,
            "--reference-id",
            "aref-surface-target",
            "--attributes",
            '{"label":"CLI target"}',
            "--actor-id",
            "human:surface-test",
        )

        file_text = "A snapshot loaded from an explicit CLI file."
        source_file = self.root / "explicit-source.md"
        source_file.write_text(file_text, encoding="utf-8")
        file_result = self.invoke_cli(
            "content-artifact",
            "put-snapshot",
            project_id,
            "--file",
            str(source_file),
            "--encoding",
            "utf-8",
            "--reference-id",
            "aref-surface-file",
        )
        self.assertEqual("explicit-source.md", file_result["reference"]["attributes"]["sourceName"])

        base_digest = base["reference"]["artifact"]["digest"]
        target_digest = target["reference"]["artifact"]["digest"]
        diff_text = "@@ -1 +1 @@\n-sealed gate.\n+sealed gate before dawn."
        api_diff = self.request(
            f"/v1/projects/{project_id}/content-artifacts/diffs",
            "POST",
            {
                "contentText": diff_text,
                "referenceId": "aref-surface-api-diff",
                "attributes": {
                    "baseArtifactDigest": base_digest,
                    "targetArtifactDigest": target_digest,
                    "changeSummary": "Make the time pressure explicit.",
                },
            },
        )
        cli_diff = self.invoke_cli(
            "content-artifact",
            "put-diff",
            project_id,
            "--text",
            "A second immutable diff representation.",
            "--base-digest",
            base_digest,
            "--target-digest",
            target_digest,
            "--reference-id",
            "aref-surface-cli-diff",
            "--change-summary",
            "Exercise the CLI diff contract.",
        )
        self.assertEqual("manuscript-diff", api_diff["reference"]["classification"]["artifactKind"])
        self.assertEqual("manuscript-diff", cli_diff["reference"]["classification"]["artifactKind"])

        api_list = self.request(f"/v1/projects/{project_id}/content-artifacts")
        cli_list = self.invoke_cli("content-artifact", "list", project_id)
        self.assertEqual(api_list, cli_list)
        self.assertEqual(6, api_list["count"])
        serialized_list = json.dumps(api_list)
        self.assertNotIn(base_text, serialized_list)
        self.assertNotIn(target_text, serialized_list)
        self.assertNotIn(file_text, serialized_list)

        api_inspect = self.request(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-target"
        )
        cli_inspect = self.invoke_cli(
            "content-artifact",
            "inspect",
            project_id,
            "aref-surface-target",
        )
        self.assertEqual(api_inspect, cli_inspect)

        api_read = self.request(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-target/content"
        )
        cli_read = self.invoke_cli(
            "content-artifact",
            "read",
            project_id,
            "aref-surface-target",
        )
        self.assertEqual(api_read, cli_read)
        self.assertEqual(target_text, api_read["content"])
        self.assertTrue(api_read["verified"])

        api_inline_export = self.request(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-target/export",
            "POST",
            {"representation": "base64"},
        )
        self.assertEqual(target_text.encode("utf-8"), base64.b64decode(api_inline_export["content"]))
        exported_path = self.root / "target-export.md"
        cli_export = self.invoke_cli(
            "content-artifact",
            "export",
            project_id,
            "aref-surface-target",
            str(exported_path),
        )
        self.assertTrue(cli_export["verified"])
        self.assertEqual(target_text, exported_path.read_text(encoding="utf-8"))

        api_replay = self.request(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-target/replay"
        )
        cli_replay = self.invoke_cli(
            "content-artifact",
            "replay",
            project_id,
            "aref-surface-target",
        )
        self.assertEqual(api_replay, cli_replay)
        api_verify = self.request(f"/v1/projects/{project_id}/content-artifacts/verify")
        cli_verify = self.invoke_cli("content-artifact", "verify", project_id)
        self.assertEqual(api_verify, cli_verify)
        self.assertTrue(api_verify["valid"])

        events = self.request("/v1/events?limit=1000")
        serialized_events = json.dumps(events)
        self.assertNotIn(base_text, serialized_events)
        self.assertNotIn(target_text, serialized_events)
        self.assertNotIn(file_text, serialized_events)

        status, conflict = self.error(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {
                "contentText": "Conflicting bytes cannot replace an immutable reference.",
                "referenceId": "aref-surface-base",
                "attributes": {"label": "aref-surface-base"},
                "actorId": "human:surface-test",
            },
        )
        self.assertEqual(409, status)
        self.assertEqual("artifact_store_reference_conflict", conflict["code"])

    def test_api_is_authenticated_closed_path_free_and_project_scoped(self) -> None:
        project_id = self.project["id"]
        other_id = self.other_project["id"]
        status, _ = self.error(
            f"/v1/projects/{project_id}/content-artifacts",
            authenticated=False,
        )
        self.assertEqual(401, status)

        secret = self.root / "must-not-be-read.txt"
        secret.write_text("SERVER PATH SECRET MUST NOT LEAK", encoding="utf-8")
        status, error = self.error(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {"filePath": str(secret)},
        )
        self.assertEqual(400, status)
        self.assertEqual("artifact_store_input_invalid", error["code"])
        self.assertNotIn("SERVER PATH SECRET", json.dumps(error))

        status, error = self.error(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {"contentBase64": "not base64!"},
        )
        self.assertEqual(400, status)
        self.assertEqual("artifact_store_input_invalid", error["code"])
        status, _ = self.error(
            f"/v1/projects/{project_id}/content-artifacts?path={secret}",
        )
        self.assertEqual(400, status)

        binary = b"\x00\x01\xffbinary artifact"
        uploaded = self.request(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {
                "contentBase64": base64.b64encode(binary).decode("ascii"),
                "mediaType": "application/octet-stream",
                "referenceId": "aref-surface-binary",
            },
        )
        self.assertIsNone(uploaded["reference"]["classification"]["encoding"])
        status, text_error = self.error(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-binary/content"
        )
        self.assertEqual(409, status)
        self.assertEqual("artifact_store_encoding_unsupported", text_error["code"])
        binary_read = self.request(
            f"/v1/projects/{project_id}/content-artifacts/aref-surface-binary/content?representation=base64"
        )
        self.assertEqual(binary, base64.b64decode(binary_read["content"]))

        status, ownership = self.error(
            f"/v1/projects/{other_id}/content-artifacts/aref-surface-binary/content?representation=base64"
        )
        self.assertEqual(404, status)
        self.assertEqual("artifact_store_ownership_failed", ownership["code"])
        status, owner_put = self.error(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {
                "contentText": "Cross-project owner attempt.",
                "ownerType": "project",
                "ownerId": other_id,
            },
        )
        self.assertEqual(404, status)
        self.assertEqual("artifact_store_ownership_failed", owner_put["code"])

    def test_inline_api_and_local_cli_bundle_export_restore_are_verified(self) -> None:
        project_id = self.project["id"]
        self.api_snapshot("Portable bundle fixture.", "aref-surface-portable")
        inline = self.request(
            f"/v1/projects/{project_id}/content-artifacts/bundles/export",
            "POST",
            {},
        )
        self.assertEqual("base64", inline["representation"])
        self.assertTrue(inline["verified"])
        self.assertNotIn("bundlePath", inline)
        restored = self.request(
            f"/v1/projects/{project_id}/content-artifacts/bundles/restore",
            "POST",
            {"bundleBase64": inline["bundleBase64"], "actorId": "human:restore-test"},
        )
        self.assertTrue(restored["verified"])
        self.assertTrue(restored["idempotentReplay"])
        self.assertEqual(1, restored["replayedReferences"])

        forbidden_destination = self.root / "api-must-not-write.zip"
        status, _ = self.error(
            f"/v1/projects/{project_id}/content-artifacts/bundles/export",
            "POST",
            {"destination": str(forbidden_destination)},
        )
        self.assertEqual(400, status)
        self.assertFalse(forbidden_destination.exists())
        status, _ = self.error(
            f"/v1/projects/{project_id}/content-artifacts/bundles/restore",
            "POST",
            {"bundlePath": str(forbidden_destination)},
        )
        self.assertEqual(400, status)

        cli_bundle = self.root / "cli-artifacts.hapa.zip"
        exported = self.invoke_cli(
            "content-artifact",
            "export-bundle",
            project_id,
            str(cli_bundle),
        )
        self.assertTrue(exported["verified"])
        self.assertTrue(cli_bundle.is_file())
        cli_restore = self.invoke_cli(
            "content-artifact",
            "restore-bundle",
            project_id,
            str(cli_bundle),
            "--actor-id",
            "human:cli-restore",
        )
        self.assertTrue(cli_restore["verified"])
        self.assertTrue(cli_restore["idempotentReplay"])


if __name__ == "__main__":
    unittest.main()
