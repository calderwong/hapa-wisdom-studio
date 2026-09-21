from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from tests.test_knowledge_belief_state import KnowledgeBeliefStateTests


TOKEN = "knowledge-surface-token"


class KnowledgeStateSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = KnowledgeBeliefStateTests("test_version_chain_idempotency_history_and_zero_write_replay")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.model = self.fixture.store.append(self.fixture._request())["model"]
        other = self.fixture.studio.create_project("Other Knowledge Surface")
        self.other_project_id = other["id"]
        self.fixture.studio.ingest_text(self.other_project_id, "# Other\n\nOther.\n", "other.md")
        self.environment = patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_QUIET": "1"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.fixture.db.path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path: str, method: str = "GET", body: dict | None = None, authenticated: bool = True) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=8)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
        with response:
            return response.status, json.loads(response.read())

    def test_read_lifecycle_keeps_four_perspectives_distinct_and_replays_zero_write(self) -> None:
        root = f"/v1/projects/{self.fixture.project_id}/knowledge-models"
        status, denied = self.request(root, authenticated=False)
        self.assertEqual(401, status)
        self.assertFalse(denied["ok"])
        status, listing = self.request(root)
        self.assertEqual(200, status)
        self.assertEqual([self.model], listing["items"])
        status, model = self.request(root + "/knowledge-model-main")
        self.assertEqual((200, self.model), (status, model))
        status, history = self.request(root + "/knowledge-model-main/history")
        self.assertEqual(1, history["revisionCount"])
        for kind in ("narrator", "focalizer", "character", "reader"):
            query = urllib.parse.urlencode({"revision": self.model["revisionId"], "occurrence": "temporal-occurrence-1", "perspectiveKind": kind})
            status, projection = self.request(root + f"/knowledge-model-main/state?{query}")
            self.assertEqual(200, status)
            self.assertTrue(all(item["access"]["perspective"]["perspectiveKind"] == kind for item in projection["entries"]))
        query = urllib.parse.urlencode({"revision": self.model["revisionId"], "occurrence": "temporal-occurrence-1", "readerPerspectiveId": "reader:implied", "focalizerPerspectiveId": "focalizer:mara"})
        status, irony = self.request(root + f"/knowledge-model-main/dramatic-irony?{query}")
        self.assertEqual(1, irony["candidateCount"])
        self.assertFalse(irony["literaryEffectAsserted"])
        status, replay = self.request(root + "/knowledge-model-main/replay")
        self.assertEqual(200, status)
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])

    def test_closed_queries_bodies_cross_project_and_mutations_fail_exactly(self) -> None:
        root = f"/v1/projects/{self.fixture.project_id}/knowledge-models"
        for path in (root + "?fallback=true", root + "/knowledge-model-main/state?revision=x&revision=y"):
            status, error = self.request(path)
            self.assertEqual(400, status)
            self.assertEqual("knowledge_state_input_invalid", error["code"])
        status, error = self.request(root, body={"unexpected": True})
        self.assertEqual(400, status)
        self.assertEqual("knowledge_state_input_invalid", error["code"])
        status, error = self.request(root, "POST", {})
        self.assertEqual(404, status)
        self.assertEqual("knowledge_state_route_unknown", error["code"])
        status, error = self.request(f"/v1/projects/{self.other_project_id}/knowledge-models/knowledge-model-main")
        self.assertEqual(404, status)
        self.assertEqual("knowledge_state_model_unknown", error["code"])

    def test_capabilities_publish_matrix_truth_boundary(self) -> None:
        for feature in ("point-in-time-pov-knowledge-matrix", "evidence-backed-pov-gap-candidates", "protected-strategic-withholding", "deterministic-knowledge-state-replay"):
            self.assertIn(feature, CAPABILITIES["features"])
        boundary = CAPABILITIES["truthBoundary"]["knowledgeStates"]
        self.assertIn("Empty cells", boundary)
        self.assertIn("protected", boundary)


if __name__ == "__main__":
    unittest.main()
