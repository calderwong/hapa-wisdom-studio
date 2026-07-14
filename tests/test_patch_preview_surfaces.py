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
from hapa_wisdom_studio.branch_diff import SEMANTIC_SUMMARY_SCHEMA_VERSION, canonical_unified_diff
from hapa_wisdom_studio.patch_preview import CREATE_REQUEST_SCHEMA_VERSION
from hapa_wisdom_studio.server import WisdomHTTPServer


BASE = "# Chapter One\n\nAt harbor, Mara waits. Mara listens.\n"
TARGET = "# Chapter One\n\nAt harbor, Mara waits until dawn. Mara listens.\n"


class PatchPreviewSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "patch-preview-surfaces.sqlite3"
        self.token = "patch-preview-surface-token"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=self.token)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Patch Preview Surface"})
        self.ingest = self.request(
            f"/v1/projects/{self.project['id']}/ingest", "POST",
            {"content": BASE, "sourceName": "base.md"},
        )
        self.request(f"/v1/projects/{self.project['id']}/distill", "POST", {})
        objects = self.request(f"/v1/projects/{self.project['id']}/story-objects")["items"]
        self.scene = next(item for item in objects if item["object_type"] == "scene")
        self.base_reference = self.snapshot(BASE, "aref-patch-surface-base")
        self.target_reference = self.snapshot(TARGET, "aref-patch-surface-target")
        exact_diff = canonical_unified_diff(
            BASE, TARGET,
            self.base_reference["artifact"]["digest"],
            self.target_reference["artifact"]["digest"],
        )
        self.diff_reference = self.request(
            f"/v1/projects/{self.project['id']}/content-artifacts/diffs", "POST",
            {
                "contentText": exact_diff,
                "referenceId": "aref-patch-surface-diff",
                "attributes": {
                    "baseArtifactDigest": self.base_reference["artifact"]["digest"],
                    "targetArtifactDigest": self.target_reference["artifact"]["digest"],
                    "changeSummary": "Exact patch preview surface fixture.",
                },
            },
        )["reference"]
        self.request(
            f"/v1/projects/{self.project['id']}/revision-branches", "POST",
            {
                "branchId": "branch-patch-surface",
                "branchKey": "patch-surface",
                "baselineSnapshotReferenceId": self.base_reference["referenceId"],
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
            },
        )
        self.diff = self.request(
            f"/v1/projects/{self.project['id']}/revision-branches/branch-patch-surface/diffs", "POST",
            {
                "diffId": "diff-patch-surface",
                "targetSnapshotReferenceId": self.target_reference["referenceId"],
                "diffReferenceId": self.diff_reference["referenceId"],
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
                "expectedParentDiffId": None,
                "scope": [{
                    "scopeId": "scope-patch-surface",
                    "baseStartOffset": 0,
                    "baseEndOffset": len(BASE),
                    "storyObjectIds": [self.scene["id"]],
                }],
                "affectedStoryObjectIds": [self.scene["id"]],
                "semanticSummary": {
                    "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                    "summary": "Clarify dawn pressure.",
                    "intent": "Expose the exact waiting deadline.",
                    "narrativeEffects": ["The scene gains a deadline."],
                    "continuityRisks": ["Time references need review."],
                },
            },
        )["diff"]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None, *, auth: bool = True) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def error(self, path: str, method: str = "GET", body: dict | None = None, *, auth: bool = True) -> tuple[int, dict]:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, auth=auth)
        return caught.exception.code, json.loads(caught.exception.read())

    def snapshot(self, content: str, reference_id: str) -> dict:
        return self.request(
            f"/v1/projects/{self.project['id']}/content-artifacts/snapshots", "POST",
            {"contentText": content, "referenceId": reference_id, "attributes": {"label": reference_id}},
        )["reference"]

    def invoke_cli(self, *command: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            result = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, result)
        return json.loads(output.getvalue())

    def create_request(self) -> dict:
        template = self.request(
            f"/v1/projects/{self.project['id']}/revision-diffs/{self.diff['diffId']}/patch-preview-template"
        )
        return {
            "schemaVersion": CREATE_REQUEST_SCHEMA_VERSION,
            "proposalId": "preview-surface",
            "revisionId": "preview-surface-revision-1",
            "requestId": "preview-surface-request-1",
            "idempotencyKey": "preview-surface-idempotency-1",
            "branchId": self.diff["branchId"],
            "diffId": self.diff["diffId"],
            "expectedDiffRecordDigest": self.diff["recordDigest"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "title": "Exact surface preview",
            "rationale": "Review exact source and dependency impact before a future trial.",
            "operations": template["operations"],
        }

    def test_api_and_cli_have_same_exact_proposal_lifecycle(self) -> None:
        project_id = self.project["id"]
        created = self.request(
            f"/v1/projects/{project_id}/patch-previews", "POST", self.create_request()
        )
        api_preview = created["preview"]
        cli_preview = self.invoke_cli(
            "patch-preview", "show", project_id, "preview-surface"
        )
        self.assertEqual(api_preview, cli_preview)
        self.assertEqual(
            self.request(f"/v1/projects/{project_id}/patch-previews"),
            self.invoke_cli("patch-preview", "list", project_id),
        )
        self.assertEqual(
            self.request(f"/v1/projects/{project_id}/patch-previews/preview-surface/replay"),
            self.invoke_cli("patch-preview", "replay", project_id, "preview-surface"),
        )
        self.assertFalse(api_preview["authority"]["acceptedHeadMutationPerformed"])
        self.assertFalse(api_preview["trialReadiness"]["trialCreated"])

    def test_surface_fails_closed_for_auth_query_actor_and_forbidden_operation(self) -> None:
        project_id = self.project["id"]
        status, payload = self.error(f"/v1/projects/{project_id}/patch-previews", auth=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])
        status, payload = self.error(f"/v1/projects/{project_id}/patch-previews?leak=1")
        self.assertEqual(400, status)
        self.assertEqual("patch_preview_input_invalid", payload["code"])
        request = self.create_request()
        request["actorId"] = "human:spoofed"
        status, payload = self.error(f"/v1/projects/{project_id}/patch-previews", "POST", request)
        self.assertEqual(400, status)
        self.assertEqual("patch_preview_input_invalid", payload["code"])
        request = self.create_request()
        request["operations"] = [{
            "schemaVersion": "hapa.patch-preview-operation.v1",
            "operationId": "op-accept",
            "kind": "accept",
            "spanId": self.diff["changedSpans"][0]["spanId"],
            "selected": True,
            "rationale": "Forbidden acceptance attempt.",
        }]
        status, payload = self.error(f"/v1/projects/{project_id}/patch-previews", "POST", request)
        self.assertEqual(403, status)
        self.assertEqual("patch_preview_forbidden_operation", payload["code"])


if __name__ == "__main__":
    unittest.main()
