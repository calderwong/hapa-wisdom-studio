from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from hapa_wisdom_studio.character_workspace import CharacterWorkspace, CharacterWorkspaceError
from hapa_wisdom_studio.db import Database, json_dump, new_id, utc_now
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


TOKEN = "character-workspace-token"
MANUSCRIPT = """# One
Mara Vale watched Jon Gray cross the gate. Mara Vale wanted the truth.

# Two
Jon Gray hid the map from Mara Vale. Jon Gray feared the harbor bell.
"""


def complete_profile(goal: str = "Learn who controls the harbor.") -> dict:
    return {
        "goals": [goal],
        "needs": ["Trust evidence over reputation."],
        "fears": ["Becoming the keeper she opposes."],
        "identityCommitments": ["I protect the people outside the gate."],
        "copingStrategies": ["Turns uncertainty into investigation."],
        "arc": {
            "openingState": "Certain that distance preserves integrity.",
            "pressure": "Every clue requires an ally.",
            "turningPoint": "She risks telling Jon the truth.",
            "change": "She chooses accountable interdependence.",
            "residue": "Trust remains costly rather than effortless.",
        },
    }


class CharacterWorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "characters.sqlite3"
        self.db = Database(self.db_path)
        self.addCleanup(self.db.close)
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Character Harbor")
        self.project_id = self.project["id"]
        imported = self.story.ingest_text(self.project_id, MANUSCRIPT, "harbor.md")
        self.story.distill(self.project_id, imported["manuscriptVersionId"])
        self.workspace = CharacterWorkspace(self.db)
        listed = self.workspace.list(self.project_id)
        self.assertGreaterEqual(listed["count"], 2)
        self.mara = next(item for item in listed["items"] if item["name"] == "Mara Vale")
        self.jon = next(item for item in listed["items"] if item["name"] == "Jon Gray")

    def test_profile_append_preserves_source_and_exposes_immutable_history(self) -> None:
        before = self.workspace.get(self.project_id, self.mara["characterId"])
        self.assertEqual("available", before["sourceEvidence"]["state"])
        source_before = before["sourceEvidence"]
        result = self.workspace.append_profile_revision(
            self.project_id,
            self.mara["characterId"],
            before["character"]["currentRevisionId"],
            complete_profile(),
            actor_id="requester:authenticated-api",
        )
        self.assertTrue(result["changed"])
        self.assertEqual(2, result["character"]["revisionNumber"])
        self.assertEqual("human-asserted", result["character"]["truthStatus"])
        self.assertEqual(source_before, result["sourceEvidence"])
        self.assertEqual(2, len(result["revisionHistory"]))
        self.assertEqual("human-character-profile-edit", result["revisionHistory"][0]["derivedBy"])
        self.assertEqual("requester:authenticated-api", result["revisionHistory"][0]["actorId"])
        self.assertFalse(result["authority"]["sourceMutation"])
        self.assertFalse(result["authority"]["canonMutation"])

    def test_stale_cross_project_and_unsupported_writes_fail_closed(self) -> None:
        current = self.workspace.get(self.project_id, self.mara["characterId"])
        self.workspace.append_profile_revision(
            self.project_id,
            self.mara["characterId"],
            current["character"]["currentRevisionId"],
            complete_profile(),
            actor_id="requester:authenticated-api",
        )
        with self.assertRaises(CharacterWorkspaceError) as stale:
            self.workspace.append_profile_revision(
                self.project_id,
                self.mara["characterId"],
                current["character"]["currentRevisionId"],
                complete_profile("A stale overwrite."),
                actor_id="requester:authenticated-api",
            )
        self.assertEqual(409, stale.exception.status)
        with self.assertRaises(CharacterWorkspaceError) as invalid:
            self.workspace.append_profile_revision(
                self.project_id,
                self.mara["characterId"],
                self.workspace.get(self.project_id, self.mara["characterId"])["character"]["currentRevisionId"],
                {**complete_profile(), "canon": True},
                actor_id="requester:authenticated-api",
            )
        self.assertEqual(["canon"], invalid.exception.details["unsupportedFields"])
        other = self.story.create_project("Other Project")
        with self.assertRaises(CharacterWorkspaceError) as cross_project:
            self.workspace.get(other["id"], self.mara["characterId"])
        self.assertEqual(404, cross_project.exception.status)

    def test_relationships_cross_link_and_absent_linked_stores_are_explicit(self) -> None:
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO story_edges(id,project_id,source_object_id,relationship,target_object_id,
                   status,evidence_json,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("edge"), self.project_id, self.mara["characterId"], "distrusts",
                    self.jon["characterId"], "active", "[]", "human:test", utc_now(),
                ),
            )
        detail = self.workspace.get(self.project_id, self.mara["characterId"])
        relation = detail["relationships"][0]
        self.assertEqual(self.jon["characterId"], relation["counterpart"]["objectId"])
        self.assertEqual("Jon Gray", relation["counterpart"]["label"])
        self.assertEqual("story-edge-record", relation["authority"])
        self.assertIn(detail["coreference"]["state"], {"not-recorded", "no-resolutions-recorded"})
        self.assertEqual("not-recorded", detail["knowledge"]["state"])

    def test_latest_bound_knowledge_revision_is_cross_linked_without_reclassification(self) -> None:
        record = {
            "modelId": "knowledge-model-harbor",
            "revisionId": "knowledge-revision-harbor",
            "modelVersion": "1.0.0",
            "recordDigest": "a" * 64,
            "createdAt": utc_now(),
            "truthBoundary": "narrative-epistemic-claim-not-canon",
            "authority": {"canonMutation": False},
            "identityBindings": [{
                "identityBindingId": "identity-mara",
                "characterObjectIds": [self.mara["characterId"]],
            }],
            "claims": [{
                "claimId": "claim-harbor-map",
                "proposition": "Jon possesses the harbor map.",
                "truthStatus": "source-supported",
            }],
            "accessStates": [{
                "accessId": "access-mara-map",
                "claimId": "claim-harbor-map",
                "perspective": {"perspectiveId": "character:mara", "identityBindingId": "identity-mara"},
                "stateKind": "belief",
                "epistemicStatus": "suspects",
                "effectiveAt": {"eventId": "event-gate"},
            }],
        }
        with self.db.transaction() as cx:
            cx.execute(
                """CREATE TABLE knowledge_state_revisions(
                   revision_id TEXT PRIMARY KEY, model_id TEXT, sequence INTEGER,
                   project_id TEXT, record_json TEXT)"""
            )
            cx.execute(
                "INSERT INTO knowledge_state_revisions VALUES(?,?,?,?,?)",
                (record["revisionId"], record["modelId"], 1, self.project_id, json_dump(record)),
            )
        detail = self.workspace.get(self.project_id, self.mara["characterId"])
        self.assertEqual("linked-character-state", detail["knowledge"]["state"])
        self.assertEqual("Jon possesses the harbor map.", detail["knowledge"]["entries"][0]["claim"]["proposition"])
        self.assertEqual("source-supported", detail["knowledge"]["entries"][0]["claim"]["truthStatus"])
        self.assertEqual("a" * 64, detail["knowledge"]["entries"][0]["modelRecordDigest"])

    def test_relationship_network_preserves_history_time_versions_and_perspective(self) -> None:
        version_id = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project_id,),
        )["current_manuscript_version_id"]
        old_id = new_id("edge")
        current_id = new_id("edge")
        evidence = [{
            "manuscriptVersionId": version_id,
            "hierarchyUnitId": "scene-gate",
            "effectiveAt": {"eventId": "event-gate"},
        }]
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO story_edges(id,project_id,source_object_id,relationship,target_object_id,
                   status,evidence_json,actor_id,supersedes_edge_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (old_id, self.project_id, self.mara["characterId"], "owes a debt to",
                 self.jon["characterId"], "superseded", json_dump(evidence), "human:test", None, "2026-01-01T00:00:00Z"),
            )
            cx.execute(
                """INSERT INTO story_edges(id,project_id,source_object_id,relationship,target_object_id,
                   status,evidence_json,actor_id,supersedes_edge_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (current_id, self.project_id, self.mara["characterId"], "trusts",
                 self.jon["characterId"], "active", json_dump(evidence), "human:test", old_id, "2026-01-02T00:00:00Z"),
            )
            record = {
                "modelId": "knowledge-network", "revisionId": "knowledge-network-r1", "modelVersion": "1.0.0",
                "recordDigest": "b" * 64, "createdAt": utc_now(),
                "truthBoundary": "narrative-epistemic-claim-not-canon", "authority": {"canonMutation": False},
                "identityBindings": [{"identityBindingId": "identity-mara", "characterObjectIds": [self.mara["characterId"]]}],
                "claims": [{"claimId": "claim-jon-debt", "proposition": "Jon believes the debt is settled.", "truthStatus": "source-supported"}],
                "accessStates": [{"accessId": "access-mara-debt", "claimId": "claim-jon-debt", "perspective": {"perspectiveId": "character:mara", "identityBindingId": "identity-mara"}, "stateKind": "belief", "epistemicStatus": "disbelieves", "effectiveAt": {"eventId": "event-gate"}}],
            }
            cx.execute(
                """CREATE TABLE knowledge_state_revisions(
                   revision_id TEXT PRIMARY KEY, model_id TEXT, sequence INTEGER,
                   project_id TEXT, record_json TEXT)"""
            )
            cx.execute(
                "INSERT INTO knowledge_state_revisions VALUES(?,?,?,?,?)",
                (record["revisionId"], record["modelId"], 1, self.project_id, json_dump(record)),
            )
        network = self.workspace.relationship_network(self.project_id)
        self.assertEqual("hapa.character-relationship-network.v1", network["schemaVersion"])
        self.assertEqual(2, network["counts"]["relationships"])
        self.assertEqual(1, network["counts"]["currentRelationships"])
        self.assertEqual(1, network["counts"]["historicalRelationships"])
        previous = next(item for item in network["edges"] if item["relationshipId"] == old_id)
        current = next(item for item in network["edges"] if item["relationshipId"] == current_id)
        self.assertFalse(previous["current"])
        self.assertTrue(current["current"])
        self.assertEqual(old_id, current["supersedesRelationshipId"])
        self.assertEqual("obligation", previous["navigationFacet"])
        self.assertEqual("attachment", current["navigationFacet"])
        self.assertEqual(version_id, current["timeReferences"][0]["manuscriptVersionId"])
        self.assertEqual(self.mara["currentRevisionId"], current["sourceRevisionId"])
        self.assertEqual(self.jon["currentRevisionId"], current["targetRevisionId"])
        self.assertEqual("character:mara", network["perspectives"][0]["perspectiveId"])
        self.assertEqual("disbelieves", network["beliefEntries"][0]["access"]["epistemicStatus"])
        self.assertEqual("navigation-only-not-story-truth", network["authority"]["facetClassification"])
        self.assertFalse(network["authority"]["canonMutation"])


class CharacterWorkspaceSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "surface.sqlite3"
        with Database(self.db_path) as db:
            story = StoryStudio(db)
            project = story.create_project("Character API")
            self.project_id = project["id"]
            imported = story.ingest_text(self.project_id, MANUSCRIPT, "api.md")
            story.distill(self.project_id, imported["manuscriptVersionId"])
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=3); self.temp.cleanup()

    def request(self, path: str, method: str = "GET", body: dict | None = None, *, auth: bool = True) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if auth:
            headers["Authorization"] = f"Bearer {TOKEN}"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())

    def test_authenticated_closed_api_and_optimistic_profile_append(self) -> None:
        listing = self.request(f"/v1/projects/{self.project_id}/characters")
        character = listing["items"][0]
        detail = self.request(f"/v1/projects/{self.project_id}/characters/{character['characterId']}")
        result = self.request(
            f"/v1/projects/{self.project_id}/characters/{character['characterId']}/profile-revisions",
            "POST",
            {"expectedRevisionId": detail["character"]["currentRevisionId"], "profile": complete_profile()},
        )
        self.assertTrue(result["changed"])
        self.assertEqual("requester:authenticated-api", result["revisionHistory"][0]["actorId"])
        bad_cases = (
            (f"/v1/projects/{self.project_id}/characters?path=x", "GET", None, 400, True),
            (f"/v1/projects/{self.project_id}/characters", "GET", None, 401, False),
            (
                f"/v1/projects/{self.project_id}/characters/{character['characterId']}/profile-revisions",
                "POST",
                {"expectedRevisionId": detail["character"]["currentRevisionId"], "profile": complete_profile(), "actorId": "human:spoof"},
                400,
                True,
            ),
            (
                f"/v1/projects/{self.project_id}/characters/{character['characterId']}/profile-revisions",
                "POST",
                {"expectedRevisionId": detail["character"]["currentRevisionId"], "profile": complete_profile("stale")},
                409,
                True,
            ),
        )
        for path, method, body, status, auth in bad_cases:
            with self.subTest(path=path, status=status), self.assertRaises(urllib.error.HTTPError) as caught:
                self.request(path, method, body, auth=auth)
            self.assertEqual(status, caught.exception.code)

    def test_relationship_network_route_is_authenticated_closed_and_read_only(self) -> None:
        network = self.request(f"/v1/projects/{self.project_id}/character-network")
        self.assertEqual("hapa.character-relationship-network.v1", network["schemaVersion"])
        self.assertTrue(network["authority"]["readOnly"])
        with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
            self.request(f"/v1/projects/{self.project_id}/character-network", auth=False)
        self.assertEqual(401, unauthenticated.exception.code)
        with self.assertRaises(urllib.error.HTTPError) as open_query:
            self.request(f"/v1/projects/{self.project_id}/character-network?perspective=forged")
        self.assertEqual(400, open_query.exception.code)


if __name__ == "__main__":
    unittest.main()
