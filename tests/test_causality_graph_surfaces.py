from __future__ import annotations

import copy
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.causality_graph import (
    ANCHOR_REF_SCHEMA_VERSION,
    AUTHORITY,
    EDGE_SCHEMA_VERSION,
    NODE_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
    SELECTION_SCHEMA_VERSION,
    SOURCE_SCHEMA_VERSION,
    seal_causality_edge,
    seal_causality_node,
    seal_evidence_anchor_reference,
    seal_selection_sync,
    seal_source_record,
)
from hapa_wisdom_studio.causality_surfaces import CAUSALITY_SURFACE_ACTOR
from hapa_wisdom_studio.db import Database, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
TOKEN = "causality-surface-token"


class CausalityGraphSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "causality-surface.sqlite3"
        self.environment = patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_QUIET": "1"})
        self.environment.start()
        self.addCleanup(self.environment.stop)

        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            project = studio.create_project("Causality Surface")
            self.project_id = project["id"]
            ingest = studio.ingest_text(
                self.project_id,
                "# Chapter One\n\nThe bell rings. Mara opens the sealed gate.\n",
                "causal.md",
            )
            self.version_id = ingest["manuscriptVersionId"]
            self.manuscript_digest = ingest["contentDigest"]
            self.accepted_version_before = studio.get_project(self.project_id)[
                "current_manuscript_version_id"
            ]
            hierarchy = HierarchyStore(db).inspect(self.project_id, self.version_id)
            self.hierarchy = hierarchy
            self.unit = next(item for item in hierarchy["units"] if item["type"] == "scene")
            self.now = utc_now()
            for story_id, stable_key in (
                ("story-causal-surface-a", "causal-surface-a"),
                ("story-causal-surface-b", "causal-surface-b"),
            ):
                db.connection.execute(
                    """INSERT INTO story_objects(
                       id,project_id,object_type,stable_key,created_at,updated_at)
                       VALUES(?,?,?,?,?,?)""",
                    (story_id, self.project_id, "scene", stable_key, self.now, self.now),
                )
            db.connection.commit()
            other = studio.create_project("Other Causality Surface")
            self.other_project_id = other["id"]
            studio.ingest_text(self.other_project_id, "# Other\n\nOther text.\n", "other.md")
            db.connection.commit()

        self.client_request = self._client_request()
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def _selection(self, story_ids: list[str]) -> dict:
        return seal_selection_sync({
            "schemaVersion": SELECTION_SCHEMA_VERSION,
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "hierarchyManifestId": self.hierarchy["manifestId"],
            "hierarchyProjectionDigest": self.hierarchy["projectionDigest"],
            "hierarchyUnitIds": [self.unit["unitId"]],
            "storyObjectIds": story_ids,
        })

    def _anchor(self, anchor_id: str, role: str) -> dict:
        return seal_evidence_anchor_reference({
            "schemaVersion": ANCHOR_REF_SCHEMA_VERSION,
            "anchorId": anchor_id,
            "anchorDigest": digest_text(anchor_id),
            "anchorOrigin": "explicit-sealed-anchor-reference",
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "manuscriptDigest": self.manuscript_digest,
            "hierarchyManifestId": self.hierarchy["manifestId"],
            "hierarchyProjectionDigest": self.hierarchy["projectionDigest"],
            "hierarchyUnitId": self.unit["unitId"],
            "unitDigest": self.unit["contentDigest"],
            "truthStatus": "source-text",
            "role": role,
            "sealStatus": "sealed",
            "sealedBy": "system:test",
            "sealedAt": self.now,
        })

    def _client_request(
        self,
        *,
        suffix: str = "root",
        parent_id: str | None = None,
        parent_digest: str | None = None,
    ) -> dict:
        source = seal_source_record({
            "schemaVersion": SOURCE_SCHEMA_VERSION,
            "sourceBindingId": "source-causal-surface",
            "sourceType": "explicit-sealed-graph-input",
            "recordId": "explicit-causal-surface",
            "revisionId": "explicit-causal-surface-v1",
            "recordDigest": digest_text("explicit-causal-surface-v1"),
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "hierarchyUnitId": self.unit["unitId"],
            "reviewStatus": "explicitly-sealed-not-canon",
            "truthStatus": "hypothesis",
            "sealStatus": "sealed",
            "sealedBy": "system:test",
            "sealedAt": self.now,
        })
        nodes = [
            seal_causality_node({
                "schemaVersion": NODE_SCHEMA_VERSION,
                "nodeId": f"surface-node-{index}",
                "stableKey": f"surface/node-{index}",
                "nodeType": node_type,
                "sourceBindingIds": [source["sourceBindingId"]],
                "evidenceAnchors": [self._anchor(f"surface-node-anchor-{index}", "context")],
                "selectionSync": self._selection([story_id]),
                "truthStatus": "human-explicit-hypothesis",
            })
            for index, (node_type, story_id) in enumerate((
                ("cause", "story-causal-surface-a"),
                ("consequence", "story-causal-surface-b"),
            ))
        ]
        edge = seal_causality_edge({
            "schemaVersion": EDGE_SCHEMA_VERSION,
            "edgeId": "surface-edge-and-then",
            "stableKey": "surface/edge-and-then",
            "sourceNodeId": "surface-node-0",
            "targetNodeId": "surface-node-1",
            "relationType": "and-then",
            "strength": "weak",
            "supportStatus": "adjacency-only",
            "sourceBindingIds": [source["sourceBindingId"]],
            "evidenceAnchors": [self._anchor("surface-edge-anchor", "adjacency")],
            "selectionSync": self._selection(
                ["story-causal-surface-a", "story-causal-surface-b"]
            ),
            "truthStatus": "explicit-adjacency-only",
        })
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "requestId": f"surface-request-{suffix}",
            "idempotencyKey": f"surface-idempotency-{suffix}",
            "graphId": "surface-graph",
            "revisionId": f"surface-revision-{suffix}",
            "manuscriptVersionId": self.version_id,
            "manuscriptDigest": self.manuscript_digest,
            "hierarchyManifestId": self.hierarchy["manifestId"],
            "hierarchyProjectionDigest": self.hierarchy["projectionDigest"],
            "expectedParentRevisionId": parent_id,
            "expectedParentRecordDigest": parent_digest,
            "sourceRecords": [source],
            "nodes": nodes,
            "edges": [edge],
            "createdAt": self.now,
        }

    def request(
        self,
        path: str,
        method: str = "GET",
        body: dict | bytes | None = None,
        *,
        authenticated: bool = True,
    ) -> tuple[int, dict]:
        data = body if isinstance(body, bytes) else (
            json.dumps(body).encode("utf-8") if body is not None else None
        )
        headers: dict[str, str] = {}
        if authenticated:
            headers["Authorization"] = f"Bearer {TOKEN}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        try:
            response = urllib.request.urlopen(request, timeout=8)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
        with response:
            return response.status, json.loads(response.read())

    def invoke_cli(self, *command: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "causality", *command])
        return code, json.loads(output.getvalue())

    def test_authenticated_api_cli_lifecycle_parity_is_body_free_and_non_canon(self) -> None:
        path = f"/v1/projects/{self.project_id}/causality-graphs"
        status, appended = self.request(path, "POST", self.client_request)
        cli_code, cli_retry = self.invoke_cli(
            "append",
            self.project_id,
            json.dumps(self.client_request),
        )
        self.assertEqual(200, status)
        self.assertEqual(0, cli_code)
        self.assertFalse(appended["idempotentReplay"])
        self.assertTrue(cli_retry["idempotentReplay"])
        self.assertEqual(appended["graph"], cli_retry["graph"])
        graph = appended["graph"]
        self.assertEqual(CAUSALITY_SURFACE_ACTOR, graph["actorId"])
        self.assertEqual(AUTHORITY, graph["authority"])
        self.assertEqual("and-then", graph["edges"][0]["relationType"])
        self.assertEqual("adjacency-only", graph["edges"][0]["supportStatus"])
        self.assertEqual(3, len(graph["selectionIndex"]["items"]))

        status, api_list = self.request(path)
        cli_code, cli_list = self.invoke_cli("list", self.project_id)
        self.assertEqual((200, 0), (status, cli_code))
        self.assertEqual(api_list, cli_list)
        self.assertEqual([graph], api_list["items"])

        graph_path = path + "/surface-graph"
        status, api_graph = self.request(graph_path)
        cli_code, cli_graph = self.invoke_cli("get", self.project_id, "surface-graph")
        self.assertEqual((200, 0), (status, cli_code))
        self.assertEqual(api_graph, cli_graph)
        self.assertEqual(graph, api_graph)

        status, api_replay = self.request(graph_path + "/replay")
        cli_code, cli_replay = self.invoke_cli("replay", self.project_id, "surface-graph")
        self.assertEqual((200, 0), (status, cli_code))
        self.assertEqual(api_replay, cli_replay)
        self.assertTrue(api_replay["deterministic"])
        self.assertEqual(graph["recordDigest"], api_replay["headRecordDigest"])

        cli_code, recovery = self.invoke_cli("recover", self.project_id, "surface-graph")
        self.assertEqual(0, cli_code)
        self.assertTrue(recovery["valid"])
        self.assertFalse(recovery["mutationPerformed"])

        encoded = json.dumps({"graph": graph, "replay": api_replay}, ensure_ascii=False)
        self.assertNotIn("Mara opens", encoded)
        with Database(self.db_path) as db:
            project = StoryStudio(db).get_project(self.project_id)
            self.assertEqual(self.accepted_version_before, project["current_manuscript_version_id"])

    def test_auth_closed_queries_bodies_scope_actor_authority_and_unknowns_fail_exactly(self) -> None:
        path = f"/v1/projects/{self.project_id}/causality-graphs"
        for method, body in (("GET", None), ("POST", self.client_request)):
            status, denied = self.request(
                path,
                method,
                body,
                authenticated=False,
            )
            self.assertEqual(401, status)
            self.assertFalse(denied["ok"])

        for field, value in (
            ("actorId", "avatar:spoofed"),
            ("authority", AUTHORITY),
            ("projectId", self.other_project_id),
            ("requestDigest", "0" * 64),
            ("canonMutationPerformed", True),
        ):
            with self.subTest(field=field):
                request = copy.deepcopy(self.client_request)
                request[field] = value
                status, error = self.request(path, "POST", request)
                self.assertEqual(403, status)
                self.assertEqual("causality_graph_authority_spoof_forbidden", error["code"])

        for query in ("?fallback=true", "?fallback="):
            status, error = self.request(path + query)
            self.assertEqual(400, status)
            self.assertEqual("causality_graph_input_invalid", error["code"])
        status, error = self.request(path, "GET", {"unexpected": True})
        self.assertEqual(400, status)
        self.assertEqual("causality_graph_input_invalid", error["code"])
        status, error = self.request(path + "/missing")
        self.assertEqual(404, status)
        self.assertEqual("causality_graph_unknown", error["code"])
        status, error = self.request(path + "/missing/other")
        self.assertEqual(404, status)
        self.assertEqual("causality_graph_route_unknown", error["code"])

        cross_path = f"/v1/projects/{self.other_project_id}/causality-graphs"
        status, error = self.request(cross_path, "POST", self.client_request)
        self.assertEqual(409, status)
        self.assertEqual("causality_graph_cross_project_reference", error["code"])

        code, error = self.invoke_cli("append", self.project_id, "{")
        self.assertEqual(2, code)
        self.assertEqual("causality_graph_input_invalid", error["code"])

    def test_stale_parent_and_tamper_errors_match_api_and_cli(self) -> None:
        path = f"/v1/projects/{self.project_id}/causality-graphs"
        status, first = self.request(path, "POST", self.client_request)
        self.assertEqual(200, status)
        stale = self._client_request(
            suffix="stale",
            parent_id="surface-revision-not-head",
            parent_digest="0" * 64,
        )
        status, api_error = self.request(path, "POST", stale)
        cli_code, cli_error = self.invoke_cli(
            "append",
            self.project_id,
            json.dumps(stale),
        )
        self.assertEqual(409, status)
        self.assertEqual(2, cli_code)
        self.assertEqual(api_error, cli_error)
        self.assertEqual("causality_graph_stale_parent", api_error["code"])

        drifted = copy.deepcopy(self._client_request(suffix="drift"))
        drifted["nodes"][0]["stableKey"] = "surface/drifted"
        status, api_error = self.request(path, "POST", drifted)
        cli_code, cli_error = self.invoke_cli(
            "append",
            self.project_id,
            json.dumps(drifted),
        )
        self.assertEqual(409, status)
        self.assertEqual(2, cli_code)
        self.assertEqual(api_error, cli_error)
        self.assertEqual("causality_graph_digest_drift", api_error["code"])
        self.assertEqual(
            first["graph"],
            self.request(path + "/surface-graph")[1],
        )

    def test_capabilities_manifest_schemas_and_docs_publish_candidate_boundary(self) -> None:
        for capability in (
            "immutable-causality-graph-revisions",
            "evidence-bound-typed-causality-analysis",
            "deterministic-causality-graph-replay-and-recovery",
            "body-free-causality-selection-sync",
        ):
            self.assertIn(capability, CAPABILITIES["features"])
        boundary = CAPABILITIES["truthBoundary"]["causalityGraphs"]
        self.assertIn("candidate analysis", boundary)
        self.assertIn("and-then", boundary)
        self.assertIn("never", boundary)

        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertIn("causalityGraphPlane", manifest)
        for key in (
            "causalityGraphAppendRequestSchema",
            "causalityGraphSchema",
            "causalityGraphReplaySchema",
            "causalityGraphRecoverySchema",
        ):
            self.assertTrue((ROOT / manifest["interfaces"][key]).is_file())
        self.assertEqual(
            "http://127.0.0.1:8800/v1/projects/{projectId}/causality-graphs",
            manifest["interfaces"]["causalityGraphs"],
        )
        plane = manifest["causalityGraphPlane"]
        self.assertEqual("candidate-analysis-not-canon", plane["authority"])
        self.assertFalse(plane["rawProseStored"])
        self.assertFalse(plane["acceptedHeadMutationAllowed"])

        docs = "\n".join(
            (ROOT / name).read_text(encoding="utf-8")
            for name in ("README.md", "docs/API_CLI_UI.md", "docs/ARCHITECTURE.md")
        )
        self.assertIn("causality-graphs", docs)
        self.assertIn("causality append", docs)
        self.assertIn("adjacency", docs)


if __name__ == "__main__":
    unittest.main()
