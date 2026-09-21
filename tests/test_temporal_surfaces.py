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

from hapa_wisdom_studio.db import Database, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.temporal_model import (
    AUTHORITY,
    COMPILER_PROVENANCE_SCHEMA_VERSION,
    DURATION_SCHEMA_VERSION,
    EVENT_SCHEMA_VERSION,
    FREQUENCY_SCHEMA_VERSION,
    OCCURRENCE_SCHEMA_VERSION,
    POSITION_SCHEMA_VERSION,
    RELATION_SCHEMA_VERSION,
    TemporalModelStore,
    build_append_request,
    seal_compiler_provenance,
    seal_discourse_occurrence,
    seal_duration,
    seal_frequency,
    seal_story_event,
    seal_story_position,
    seal_story_relation,
)


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "temporal-surface-token"


class TemporalSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "temporal-surface.sqlite3"
        self.environment = patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_QUIET": "1"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        manuscript = "# One\n\nAt dusk the bell rings.\n\n***\n\nAt dawn the gate opens.\n"
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            project = studio.create_project("Temporal Surface")
            self.project_id = project["id"]
            ingest = studio.ingest_text(self.project_id, manuscript, "temporal.md")
            self.version_id = ingest["manuscriptVersionId"]
            self.manuscript_digest = ingest["contentDigest"]
            self.hierarchy = HierarchyStore(db).inspect(self.project_id, self.version_id)
            scenes = [item for item in self.hierarchy["units"] if item["type"] == "scene"]
            self.assertGreaterEqual(len(scenes), 2)
            self.scenes = scenes[:2]
            self.now = utc_now()
            self.model = self._append_model(db)
            other = studio.create_project("Other Temporal Surface")
            self.other_project_id = other["id"]
            studio.ingest_text(self.other_project_id, "# Other\n\nOther.\n", "other.md")
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    @staticmethod
    def _duration(source_id: str, value: float, unit: str) -> dict:
        return seal_duration({"schemaVersion": DURATION_SCHEMA_VERSION, "kind": "exact", "minimum": value, "maximum": value, "unit": unit, "sourceBindingIds": [source_id]})

    def _append_model(self, db: Database) -> dict:
        store = TemporalModelStore(db)
        sources = [store.hierarchy_source_binding(self.project_id, self.version_id, scene["unitId"], f"surface-source-{index}") for index, scene in enumerate(self.scenes, start=1)]
        events = []
        occurrences = []
        for index, source in enumerate(sources, start=1):
            source_id = source["sourceBindingId"]
            position = seal_story_position({"schemaVersion": POSITION_SCHEMA_VERSION, "storyOrdinal": 1, "calendarTime": None, "precision": "exact", "sourceBindingIds": [source_id]})
            frequency = seal_frequency({"schemaVersion": FREQUENCY_SCHEMA_VERSION, "frequencyMode": "singulative", "repetitionMode": "none", "storyOccurrenceCount": 1, "discoursePresentationCount": 1, "sourceBindingIds": [source_id]})
            events.append(seal_story_event({"schemaVersion": EVENT_SCHEMA_VERSION, "eventId": f"surface-event-{index}", "stableKey": f"surface/event-{index}", "storyObjectIds": [], "storyPosition": position, "storyDuration": self._duration(source_id, 1, "story-beats"), "frequency": frequency, "sourceBindingIds": [source_id], "truthStatus": "source-supported"}))
            occurrences.append(seal_discourse_occurrence({"schemaVersion": OCCURRENCE_SCHEMA_VERSION, "occurrenceId": f"surface-occurrence-{index}", "eventId": f"surface-event-{index}", "discourseOrdinal": index, "presentationMode": "scene", "displacement": "none", "referenceOccurrenceId": None, "hierarchyUnitIds": [self.scenes[index - 1]["unitId"]], "discourseDuration": self._duration(source_id, 5, "words"), "sourceBindingIds": [source_id], "truthStatus": "source-supported"}))
        relation = seal_story_relation({"schemaVersion": RELATION_SCHEMA_VERSION, "relationId": "surface-relation-before", "stableKey": "surface/relation-before", "fromEventId": "surface-event-1", "toEventId": "surface-event-2", "relationType": "before", "sourceBindingIds": [item["sourceBindingId"] for item in sources], "truthStatus": "source-supported"})
        compiler = seal_compiler_provenance({"schemaVersion": COMPILER_PROVENANCE_SCHEMA_VERSION, "actorId": "system:temporal-surface", "actorKind": "system", "invocationId": "surface-compile", "producerId": "hapa-temporal-surface-test", "producerVersion": "1.0.0", "modelId": None, "modelVersion": None, "adapterId": None, "adapterVersion": None, "promptId": None, "promptVersion": None, "createdAt": self.now, "truthBoundary": "temporal-analysis-candidate-not-canon", "avatarParticipationClaimed": False})
        head = db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,))["current_manuscript_version_id"]
        head_digest = db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (head,))["content_digest"]
        request = build_append_request(request_id="surface-temporal-request", idempotency_key="surface-temporal-idempotency", model_id="surface-temporal-model", revision_id="surface-temporal-revision", model_version="1.0.0", change_class="initial", project_id=self.project_id, manuscript_version_id=self.version_id, manuscript_digest=self.manuscript_digest, accepted_head_version_id=head, accepted_head_digest=head_digest, hierarchy_manifest_id=self.hierarchy["manifestId"], hierarchy_projection_digest=self.hierarchy["projectionDigest"], expected_parent_revision_id=None, expected_parent_record_digest=None, source_bindings=sources, story_events=events, story_relations=[relation], discourse_occurrences=occurrences, discourse_transitions=[], compiler_provenance=compiler, actor_id="system:temporal-surface", created_at=self.now, authority=AUTHORITY)
        return store.append(request)["model"]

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

    def test_authenticated_read_lifecycle_is_scoped_body_free_and_zero_write(self) -> None:
        root = f"/v1/projects/{self.project_id}/temporal-models"
        status, denied = self.request(root, authenticated=False)
        self.assertEqual(401, status)
        self.assertFalse(denied["ok"])
        status, listing = self.request(root)
        self.assertEqual(200, status)
        self.assertEqual([self.model], listing["items"])
        status, model = self.request(root + "/surface-temporal-model")
        self.assertEqual((200, self.model), (status, model))
        status, history = self.request(root + "/surface-temporal-model/history")
        self.assertEqual(200, status)
        self.assertEqual(1, history["revisionCount"])
        status, tickets = self.request(root + "/surface-temporal-model/tickets?revision=surface-temporal-revision&status=open")
        self.assertEqual(200, status)
        self.assertGreaterEqual(tickets["count"], 2)
        self.assertTrue(all(item["currentStatus"] == "open" for item in tickets["items"]))
        status, replay = self.request(root + "/surface-temporal-model/replay")
        self.assertEqual(200, status)
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])
        self.assertEqual(self.model["recordDigest"], replay["headRecordDigest"])
        self.assertNotIn("bell rings", json.dumps({"model": model, "tickets": tickets, "replay": replay}))

    def test_closed_queries_bodies_cross_project_and_mutations_fail_exactly(self) -> None:
        root = f"/v1/projects/{self.project_id}/temporal-models"
        for path in (root + "?fallback=true", root + "/surface-temporal-model/tickets?status=open&status=open"):
            status, error = self.request(path)
            self.assertEqual(400, status)
            self.assertEqual("temporal_model_input_invalid", error["code"])
        status, error = self.request(root, body={"unexpected": True})
        self.assertEqual(400, status)
        self.assertEqual("temporal_model_input_invalid", error["code"])
        status, error = self.request(root, "POST", {})
        self.assertEqual(404, status)
        self.assertEqual("temporal_model_route_unknown", error["code"])
        status, error = self.request(f"/v1/projects/{self.other_project_id}/temporal-models/surface-temporal-model")
        self.assertEqual(404, status)
        self.assertEqual("temporal_model_unknown", error["code"])
        status, error = self.request(root + "/missing/other")
        self.assertEqual(404, status)
        self.assertEqual("temporal_model_route_unknown", error["code"])

    def test_capabilities_and_manifest_publish_temporal_truth_boundary(self) -> None:
        for capability in ("append-only-story-discourse-temporal-models", "body-free-temporal-workspace", "deterministic-temporal-model-replay", "inspectable-temporal-conflict-tickets"):
            self.assertIn(capability, CAPABILITIES["features"])
        boundary = CAPABILITIES["truthBoundary"]["temporalModels"]
        self.assertIn("remain separate", boundary)
        self.assertIn("never resolve", boundary)
        manifest = json.loads((ROOT / "hapa-node.json").read_text())
        plane = manifest["temporalModelPlane"]
        self.assertEqual("temporal-analysis-candidate-not-canon", plane["authority"])
        self.assertFalse(plane["canonMutationAllowed"])
        self.assertFalse(plane["acceptedHeadMutationAllowed"])
        for key in ("temporalModelAppendRequestSchema", "temporalModelRevisionSchema", "temporalModelReplaySchema", "temporalConflictTicketSchema", "temporalTicketReviewSchema"):
            self.assertTrue((ROOT / manifest["interfaces"][key]).is_file())


if __name__ == "__main__":
    unittest.main()
