from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.narrative_threads import COMMAND_VERSION, NarrativeThreadStore, _scene_digest
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "narrative-thread-surface-token"
TEXT = "# One\n\nThe black bell rang. Mara crossed the gate. The harbor opened.\n"


class NarrativeThreadSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "narrative-thread-surface.sqlite3"
        self.environment = patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_QUIET": "1"}); self.environment.start(); self.addCleanup(self.environment.stop)
        with Database(self.db_path) as db:
            studio = StoryStudio(db); self.project_id = studio.create_project("Promise Surface")["id"]
            imported = studio.ingest_text(self.project_id, TEXT, "promise.md")
            self.version = db.one("SELECT * FROM manuscript_versions WHERE id=?", (imported["manuscriptVersionId"],))
            self.chunk = db.one("SELECT * FROM chunks WHERE manuscript_version_id=?", (self.version["id"],))
            self.scenes = self._scenes(db)
            store = NarrativeThreadStore(db)
            store.append(self.project_id, self._command("record:promise-open", "thread:promise", "open", 1, "The black bell rang.", gap=2))
            store.append(self.project_id, self._command("record:later", "thread:later", "open", 3, "The harbor opened.", gap=2))
            self.other_project_id = studio.create_project("Other Promise Surface")["id"]
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"; self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=3)

    def _scenes(self, db: Database) -> dict[int, dict]:
        result = {}; now = utc_now()
        with db.transaction() as cx:
            for ordinal in (1, 3):
                scene_id = f"scene:{ordinal}"; revision_id = f"scene-revision:{ordinal}"; payload = json_dump({"ordinal": ordinal})
                cx.execute("INSERT INTO story_objects(id,project_id,object_type,stable_key,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (scene_id, self.project_id, "scene", f"scene-{ordinal}", revision_id, now, now))
                cx.execute("INSERT INTO story_object_revisions(id,story_object_id,revision_number,parent_revision_id,payload_json,source_refs_json,truth_status,confidence,derived_by,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (revision_id, scene_id, 1, None, payload, "[]", "source-derived", 1.0, "surface-test", "human:test", now))
                row = dict(cx.execute("SELECT * FROM story_object_revisions WHERE id=?", (revision_id,)).fetchone())
                result[ordinal] = {"sceneId": scene_id, "sceneRevisionId": revision_id, "sceneRevisionDigest": _scene_digest(row), "sceneOrdinal": ordinal}
        return result

    def _evidence(self, evidence_id: str, role: str, quote: str) -> dict:
        start = TEXT.index(quote)
        item = {"evidenceId": evidence_id, "projectId": self.project_id, "manuscriptVersionId": self.version["id"], "manuscriptDigest": self.version["content_digest"], "chunkId": self.chunk["id"], "chunkDigest": self.chunk["content_digest"], "startOffset": start, "endOffset": start + len(quote), "quote": quote, "quoteDigest": digest_text(quote), "role": role, "truthStatus": "source-text"}
        item["recordDigest"] = digest_text(json_dump(item)); return item

    def _command(self, record_id: str, thread_id: str, operation: str, scene: int, quote: str, gap: int) -> dict:
        return {"schemaVersion": COMMAND_VERSION, "recordId": record_id, "threadId": thread_id, "expectedParentRecordId": None, "expectedParentRecordDigest": None, "operation": operation, "threadTypes": ["promise"], "parentThreadId": None, "title": f"Promise {thread_id}", "statement": f"{operation} {thread_id}", "sceneBinding": self.scenes[scene], "semanticBinding": None, "temporalBinding": None, "evidence": [self._evidence(f"evidence:{record_id}", "opening", quote)], "certainty": "confirmed", "confidence": .95, "scopeLevel": 3, "payoffScale": None, "payoffAssessment": "not-applicable", "dormantSceneGap": gap, "provenance": {"actorId": "human:author", "actorType": "human", "executionId": None, "runId": None, "providerId": None, "modelId": None, "invocationId": None, "method": "thread-review", "methodVersion": "1.0.0", "truthStatus": "human-interpretation"}, "rationale": "Evidence-bound thread state."}

    def request(self, path: str, method: str = "GET", body: dict | None = None, authenticated: bool = True) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None; headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        if data is not None: headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try: response = urllib.request.urlopen(request, timeout=8)
        except urllib.error.HTTPError as error: return error.code, json.loads(error.read())
        with response: return response.status, json.loads(response.read())

    def test_authenticated_projection_history_and_zero_write_replay(self) -> None:
        root = f"/v1/projects/{self.project_id}/narrative-threads"
        status, denied = self.request(root, authenticated=False); self.assertEqual(401, status); self.assertFalse(denied["ok"])
        status, projection = self.request(root); self.assertEqual(200, status); self.assertEqual(2, projection["recordCount"])
        self.assertEqual(2, len(projection["threads"])); self.assertTrue(any(item["alertType"] == "dormant" for item in projection["alerts"]))
        status, history = self.request(root + "/history"); self.assertEqual(200, status); self.assertEqual(2, history["recordCount"]); self.assertEqual(projection["headRecordDigest"], history["records"][-1]["recordDigest"])
        before = projection["projectionDigest"]; status, replay = self.request(root + "/replay"); self.assertEqual(200, status); self.assertTrue(replay["healthy"]); self.assertEqual(before, replay["projection"]["projectionDigest"])
        self.assertEqual(before, self.request(root)[1]["projectionDigest"])

    def test_closed_reads_cross_project_and_mutations_fail_exactly(self) -> None:
        root = f"/v1/projects/{self.project_id}/narrative-threads"
        for path in (root + "?fallback=true", root + "/history?limit=1"):
            status, error = self.request(path); self.assertEqual(400, status); self.assertEqual("narrative_thread_input_invalid", error["code"])
        status, error = self.request(root, body={"unexpected": True}); self.assertEqual(400, status); self.assertEqual("narrative_thread_input_invalid", error["code"])
        status, error = self.request(root, "POST", {}); self.assertEqual(404, status); self.assertEqual("narrative_thread_route_unknown", error["code"])
        status, projection = self.request(f"/v1/projects/{self.other_project_id}/narrative-threads"); self.assertEqual(200, status); self.assertEqual([], projection["threads"])
        status, error = self.request("/v1/projects/unknown-project/narrative-threads"); self.assertEqual(404, status); self.assertEqual("narrative_thread_project_unknown", error["code"])
        status, error = self.request(root + "/missing"); self.assertEqual(404, status); self.assertEqual("narrative_thread_route_unknown", error["code"])

    def test_capabilities_manifest_and_history_schema_publish_truth_boundary(self) -> None:
        for capability in ("append-only-narrative-thread-ledger", "source-linked-promise-thread-workspace", "deterministic-narrative-thread-replay", "inspectable-narrative-thread-alerts"):
            self.assertIn(capability, CAPABILITIES["features"])
        self.assertIn("not literary judgments", CAPABILITIES["truthBoundary"]["narrativeThreads"])
        manifest = json.loads((ROOT / "hapa-node.json").read_text()); plane = manifest["narrativeThreadPlane"]
        self.assertFalse(plane["canonMutationAllowed"]); self.assertFalse(plane["acceptedHeadMutationAllowed"])
        for key in ("narrativeThreadCommandSchema", "narrativeThreadRecordSchema", "narrativeThreadProjectionSchema", "narrativeThreadHistorySchema", "narrativeThreadReplaySchema"):
            self.assertTrue((ROOT / manifest["interfaces"][key]).is_file())


if __name__ == "__main__": unittest.main()
