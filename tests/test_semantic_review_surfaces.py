from __future__ import annotations

import copy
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
from hapa_wisdom_studio.distillation_store import SemanticDistillationStore
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    default_semantic_distillation_fixture,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.semantic_review_workbench import COMMAND_VERSION
from hapa_wisdom_studio.server import REVISION_HUMAN_ACTOR, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


class SemanticReviewSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "semantic-review-surfaces.sqlite3"
        fixture = default_semantic_distillation_fixture()
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            self.project = studio.create_project("Semantic review parity")
            imported = studio.ingest_text(self.project["id"], fixture["sourceText"], "parity.md")
            studio.distill(self.project["id"], imported["manuscriptVersionId"])
            hierarchy = studio.hierarchy_manifest(self.project["id"], imported["manuscriptVersionId"])
            unit_row = next(item for item in hierarchy["units"] if item["unitId"] == hierarchy["rootUnitId"])
            unit = {
                "projectId": self.project["id"],
                "manuscriptVersionId": imported["manuscriptVersionId"],
                "manuscriptDigest": hierarchy["manuscriptDigest"],
                "hierarchyManifestId": hierarchy["manifestId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                "unitId": unit_row["unitId"],
                "unitType": unit_row["type"],
                "startOffset": unit_row["startOffset"],
                "endOffset": unit_row["endOffset"],
                "unitDigest": unit_row["contentDigest"],
                "sourceChunkIds": unit_row["sourceChunkIds"],
            }
            request = build_distillation_request(unit, fixture["sourceText"], fixture["provenance"])
            result = {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": copy.deepcopy(fixture["providerResult"]["candidates"]),
            }
            SemanticDistillationStore(db).append_batch(seal_distillation_candidates(request, result))

        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="semantic-review-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer semantic-review-token",
            "Content-Type": "application/json",
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body=None, *, authenticated: bool = True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self.headers if authenticated else {"Content-Type": "application/json"}
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read())

    def error(self, path: str, method: str = "GET", body=None, *, authenticated: bool = True):
        try:
            self.request(path, method, body, authenticated=authenticated)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
        self.fail("expected HTTP error")

    def invoke_cli(self, *args: str):
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    @staticmethod
    def candidate_ref(candidate: dict) -> dict:
        return {
            "sourceKind": candidate["sourceKind"],
            "revisionId": candidate["revisionId"],
            "revisionDigest": candidate["revisionDigest"],
        }

    def command(self, projection: dict, candidate: dict, review_id: str) -> dict:
        return {
            "schemaVersion": COMMAND_VERSION,
            "reviewId": review_id,
            "expectedParentReviewId": projection["reviewHead"]["reviewId"],
            "expectedParentRecordDigest": projection["reviewHead"]["recordDigest"],
            "operations": [{
                "operationId": f"operation-{review_id}",
                "operation": "accept",
                "sourceCandidates": [self.candidate_ref(candidate)],
                "outputs": [],
                "rationale": "The authenticated human retains this exact revision as a non-canon candidate.",
            }],
            "rationale": "Surface-parity semantic review decision.",
        }

    def test_api_and_cli_append_the_same_projection_lineage(self):
        project_id = self.project["id"]
        api_queue = self.request(f"/v1/projects/{project_id}/semantic-review")
        cli_queue = self.invoke_cli("semantic-review", "queue", project_id)
        self.assertEqual(api_queue["projectionDigest"], cli_queue["projectionDigest"])
        self.assertIn("world-system", api_queue["coverage"]["storyObjectTypes"])
        self.assertIn("causal", api_queue["coverage"]["relationshipTypes"])
        candidate = next(item for item in api_queue["items"] if item["candidateClass"] == "relationship")

        first = self.request(
            f"/v1/projects/{project_id}/semantic-review",
            "POST",
            self.command(api_queue, candidate, "surface-semantic-review-1"),
        )
        self.assertEqual(REVISION_HUMAN_ACTOR, first["actorId"])
        self.assertFalse(first["authority"]["acceptedHeadMutationPerformed"])
        after_api = self.request(f"/v1/projects/{project_id}/semantic-review")
        after_cli = self.invoke_cli("semantic-review", "queue", project_id)
        self.assertEqual(after_api["projectionDigest"], after_cli["projectionDigest"])

        replay_api = self.request(
            f"/v1/projects/{project_id}/semantic-review/surface-semantic-review-1/replay"
        )
        replay_cli = self.invoke_cli(
            "semantic-review", "replay", project_id, "surface-semantic-review-1"
        )
        self.assertEqual(replay_api, replay_cli)
        self.assertFalse(replay_api["writePerformed"])

        next_candidate = next(
            item for item in after_api["items"]
            if item["review"]["status"] == "pending-human-review"
        )
        second_command = self.command(after_api, next_candidate, "surface-semantic-review-2")
        second = self.invoke_cli(
            "semantic-review",
            "append",
            project_id,
            json.dumps(second_command),
            "--actor",
            REVISION_HUMAN_ACTOR,
        )
        self.assertEqual(first["recordDigest"], second["parentRecordDigest"])
        final_api = self.request(f"/v1/projects/{project_id}/semantic-review")
        self.assertEqual(second["recordDigest"], final_api["reviewHead"]["recordDigest"])
        recovery_api = self.request(f"/v1/projects/{project_id}/semantic-review/recover")
        recovery_cli = self.invoke_cli("semantic-review", "recover", project_id)
        self.assertEqual(recovery_api, recovery_cli)

    def test_routes_are_authenticated_closed_and_human_attributed(self):
        project_id = self.project["id"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/semantic-review",
            authenticated=False,
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])
        status, payload = self.error(
            f"/v1/projects/{project_id}/semantic-review?unexpected=1"
        )
        self.assertEqual(400, status)
        self.assertEqual("semantic_review_filter_invalid", payload["code"])
        status, payload = self.error(
            f"/v1/projects/{project_id}/semantic-review?currentVersionOnly=maybe"
        )
        self.assertEqual(400, status)
        self.assertEqual("semantic_review_filter_invalid", payload["code"])

        queue = self.request(f"/v1/projects/{project_id}/semantic-review")
        candidate = queue["items"][0]
        body = self.command(queue, candidate, "surface-semantic-review-actor-override")
        body["actorId"] = "provider:model"
        status, payload = self.error(
            f"/v1/projects/{project_id}/semantic-review", "POST", body
        )
        self.assertEqual(403, status)
        self.assertEqual("semantic_review_authority_invalid", payload["code"])


if __name__ == "__main__":
    unittest.main()
