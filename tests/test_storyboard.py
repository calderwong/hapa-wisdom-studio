import io
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.storyboard import (
    StaleStoryArtifactError,
    StoryboardError,
    stable_story_artifact_id,
)


MANUSCRIPT = """# Chapter One

Mara reaches the sealed harbor gate before dawn. She needs to enter without exposing Ivo.

The watch captain recognizes her. Mara chooses the old wall, leaving her promise visibly broken.
"""

STORYBOARD_PAYLOAD = {
    "title": "The Harbor Return",
    "logline": "Mara returns to a city that no longer trusts her.",
    "dramaticQuestion": "Will truth cost Mara the belonging she came home to reclaim?",
    "thematicThroughline": "Belonging without truth becomes another exile.",
    "sequenceStrategy": "Each return closes one safe route and exposes one older promise.",
    "endingPromise": "Mara tells the costly truth in public.",
    "notes": "Working architecture; not manuscript canon.",
}

SCENE_PAYLOAD = {
    "title": "The Sealed Gate",
    "goal": "Enter the city without exposing Ivo.",
    "pressure": "The watch changes at dawn.",
    "conflict": "The captain recognizes Mara and asks for the truth.",
    "decision": "Mara climbs the old wall instead of answering.",
    "stateChange": "Mara changes from returning citizen to visible trespasser.",
    "residue": "The captain can now prove that Mara returned.",
    "readerYield": "Resolve sharpened by the cost of avoidance.",
    "causalLinks": [],
    "involvedCharacterIds": [],
}

BEAT_PAYLOAD = {
    "title": "Recognition",
    "purpose": "Remove the safe route through the gate.",
    "characterIntent": "Mara wants the captain to look away.",
    "action": "She offers an obsolete harbor token.",
    "obstacle": "The captain remembers who carried that token.",
    "turn": "He says Ivo's name.",
    "decision": "Mara runs for the old wall.",
    "stateChange": "Concealment becomes pursuit.",
    "residue": "Ivo is now implicated.",
    "readerYield": "A recognition payoff and a sharper question.",
    "causalLinks": [],
    "involvedCharacterIds": [],
}


class StoryboardStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "storyboard.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Storyboard Novel")
        self.studio.ingest_text(self.project["id"], MANUSCRIPT, "harbor.md")
        self.manuscript_head = self.studio.get_project(self.project["id"])[
            "current_manuscript_version_id"
        ]
        self.hierarchy = self.studio.hierarchy_manifest(self.project["id"])

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def create_board(self, **options):
        return self.studio.create_storyboard(
            self.project["id"], "main architecture", STORYBOARD_PAYLOAD, **options
        )

    def test_stable_identity_source_projection_and_manuscript_head_boundary(self):
        scene_unit = next(
            unit for unit in self.hierarchy["units"] if unit["type"] == "scene"
        )
        board = self.create_board(
            decision_state="proposed",
            source_unit_ids=[scene_unit["unitId"]],
            manuscript_version_id=self.hierarchy["manuscriptVersionId"],
            hierarchy_projection_digest=self.hierarchy["projectionDigest"],
        )
        expected = stable_story_artifact_id(
            self.project["id"], "storyboard", "MAIN   ARCHITECTURE"
        )
        self.assertEqual(expected, board["artifactId"])
        self.assertEqual("proposed", board["revision"]["decisionState"])
        self.assertEqual(
            [scene_unit["unitId"]],
            board["revision"]["links"]["hierarchy"]["sourceUnitIds"],
        )
        self.assertEqual(
            self.hierarchy["projectionDigest"],
            board["revision"]["links"]["hierarchy"]["projectionDigest"],
        )
        self.assertTrue(board["manuscriptHeadUnchanged"])
        self.assertEqual(
            self.manuscript_head,
            self.studio.get_project(self.project["id"])["current_manuscript_version_id"],
        )
        with self.assertRaises(StoryboardError):
            self.create_board()
        self.assertEqual(
            1,
            self.db.one("SELECT COUNT(*) AS count FROM story_artifacts")["count"],
        )

    def test_strict_payload_and_links_fail_closed_without_partial_writes(self):
        malformed = {**SCENE_PAYLOAD}
        malformed.pop("readerYield")
        before = self.db.counts().copy()
        with self.assertRaises(StoryboardError):
            self.studio.create_scene_card(
                self.project["id"], "malformed", malformed
            )
        with self.assertRaises(StoryboardError):
            self.studio.create_scene_card(
                self.project["id"],
                "bad source",
                SCENE_PAYLOAD,
                source_unit_ids=["unit-scene-does-not-exist"],
            )
        with self.assertRaises(StoryboardError):
            self.studio.create_scene_card(
                self.project["id"],
                "bad object",
                {**SCENE_PAYLOAD, "involvedCharacterIds": ["character-missing"]},
                story_object_ids=["character-missing"],
            )
        after = self.db.counts()
        self.assertEqual(before["story_artifacts"], after["story_artifacts"])
        self.assertEqual(
            before["story_artifact_revisions"], after["story_artifact_revisions"]
        )

    def test_hierarchy_parent_alternatives_and_causal_links(self):
        board = self.create_board()
        first = self.studio.create_scene_card(
            self.project["id"],
            "gate route",
            SCENE_PAYLOAD,
            parent_artifact_id=board["artifactId"],
            alternative_group_key="opening routes",
        )
        alternate_payload = {
            **SCENE_PAYLOAD,
            "title": "The Harbor Tunnel",
            "decision": "Mara enters through the flooded tunnel.",
            "causalLinks": [
                {
                    "relation": "echoes",
                    "artifactId": first["artifactId"],
                    "description": "Both routes make concealment physically costly.",
                }
            ],
        }
        second = self.studio.create_scene_card(
            self.project["id"],
            "tunnel route",
            alternate_payload,
            parent_artifact_id=board["artifactId"],
            alternative_artifact_ids=[first["artifactId"]],
            alternative_group_key="opening routes",
        )
        self.assertEqual(first["alternativeGroupId"], second["alternativeGroupId"])
        self.assertEqual(
            first["artifactId"],
            second["revision"]["payload"]["causalLinks"][0]["artifactId"],
        )
        beat = self.studio.create_beat(
            self.project["id"],
            "recognition",
            BEAT_PAYLOAD,
            parent_artifact_id=second["artifactId"],
        )
        self.assertEqual(second["artifactId"], beat["revision"]["links"]["parentArtifactId"])
        revised_beat = self.studio.revise_story_artifact(
            self.project["id"],
            beat["artifactId"],
            beat["currentRevisionId"],
            decision_state="proposed",
        )
        self.assertEqual(
            second["artifactId"],
            revised_beat["revision"]["links"]["parentArtifactId"],
        )

    def test_linear_append_stale_parent_is_atomic_and_revisions_are_immutable(self):
        board = self.create_board()
        first_revision = board["currentRevisionId"]
        revised = self.studio.revise_story_artifact(
            self.project["id"],
            board["artifactId"],
            first_revision,
            decision_state="accepted",
            payload={**STORYBOARD_PAYLOAD, "notes": "Human accepted architecture."},
        )
        before = self.db.counts()["story_artifact_revisions"]
        with self.assertRaises(StaleStoryArtifactError):
            self.studio.revise_story_artifact(
                self.project["id"], board["artifactId"], first_revision, decision_state="rejected"
            )
        self.assertEqual(before, self.db.counts()["story_artifact_revisions"])
        self.assertEqual(revised["currentRevisionId"], self.studio.get_story_artifact(
            self.project["id"], board["artifactId"]
        )["currentRevisionId"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE story_artifact_revisions SET decision_state='rejected' WHERE id=?",
                (revised["currentRevisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM story_artifact_revisions WHERE id=?",
                (revised["currentRevisionId"],),
            )
        self.db.connection.rollback()

    def test_recovery_replays_digests_and_repairs_only_head_pointer(self):
        board = self.create_board()
        first_revision = board["currentRevisionId"]
        revised = self.studio.revise_story_artifact(
            self.project["id"], board["artifactId"], first_revision, decision_state="deferred"
        )
        valid_digest = self.studio.recover_storyboard_store(self.project["id"])[
            "projectionDigest"
        ]
        self.db.connection.execute(
            "UPDATE story_artifacts SET current_revision_id=? WHERE id=?",
            (first_revision, board["artifactId"]),
        )
        self.db.connection.commit()
        broken = self.studio.recover_storyboard_store(self.project["id"])
        self.assertFalse(broken["verified"])
        self.assertEqual([board["artifactId"]], broken["invalidHeadPointerArtifactIds"])
        repaired = self.studio.rebuild_storyboard_projection(self.project["id"])
        self.assertTrue(repaired["verified"])
        self.assertEqual([board["artifactId"]], repaired["repairedArtifactIds"])
        self.assertEqual(valid_digest, repaired["projectionDigest"])
        self.assertEqual(revised["currentRevisionId"], repaired["artifacts"][0]["storedHeadRevisionId"])
        self.assertTrue(repaired["manuscriptHeadUnchanged"])
        self.assertEqual(
            self.manuscript_head,
            self.studio.get_project(self.project["id"])["current_manuscript_version_id"],
        )

    def test_record_digest_corruption_is_reported_and_never_repaired(self):
        board = self.create_board()
        self.db.connection.execute("DROP TRIGGER story_artifact_revisions_no_update")
        self.db.connection.execute(
            "UPDATE story_artifact_revisions SET record_digest=? WHERE id=?",
            ("0" * 64, board["currentRevisionId"]),
        )
        self.db.connection.commit()
        report = self.studio.recover_storyboard_store(self.project["id"], repair=True)
        self.assertFalse(report["verified"])
        self.assertEqual([board["artifactId"]], report["corruptChainArtifactIds"])
        self.assertEqual([], report["repairedArtifactIds"])


class StoryboardAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "storyboard-api.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db_path, token="storyboard-token"
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer storyboard-token",
            "Content-Type": "application/json",
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers or {}
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            return response.status, json.loads(response.read())

    def test_authenticated_create_list_inspect_revise_and_recover(self):
        _, project = self.request(
            "/v1/projects", "POST", {"name": "API Storyboard"}, self.headers
        )
        _, ingest = self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": MANUSCRIPT, "sourceName": "api.md"},
            self.headers,
        )
        _, hierarchy = self.request(
            f"/v1/projects/{project['id']}/hierarchy", headers=self.headers
        )
        scene = next(unit for unit in hierarchy["units"] if unit["type"] == "scene")
        _, artifact = self.request(
            f"/v1/projects/{project['id']}/story-artifacts",
            "POST",
            {
                "artifactType": "storyboard",
                "stableKey": "main",
                "payload": STORYBOARD_PAYLOAD,
                "sourceUnitIds": [scene["unitId"]],
                "manuscriptVersionId": ingest["manuscriptVersionId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            },
            self.headers,
        )
        self.assertTrue(artifact["manuscriptHeadUnchanged"])
        _, listing = self.request(
            f"/v1/projects/{project['id']}/story-artifacts?type=storyboard",
            headers=self.headers,
        )
        self.assertEqual([artifact["artifactId"]], [item["artifactId"] for item in listing["items"]])
        _, inspected = self.request(
            f"/v1/projects/{project['id']}/story-artifacts/{artifact['artifactId']}?history=true",
            headers=self.headers,
        )
        self.assertEqual(1, len(inspected["history"]))
        _, revised = self.request(
            f"/v1/projects/{project['id']}/story-artifacts/{artifact['artifactId']}/revisions",
            "POST",
            {
                "expectedParentRevisionId": artifact["currentRevisionId"],
                "decisionState": "accepted",
            },
            self.headers,
        )
        self.assertEqual(2, revised["revision"]["revisionNumber"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                f"/v1/projects/{project['id']}/story-artifacts/{artifact['artifactId']}/revisions",
                "POST",
                {
                    "expectedParentRevisionId": artifact["currentRevisionId"],
                    "decisionState": "rejected",
                },
                self.headers,
            )
        self.assertEqual(409, caught.exception.code)
        error = json.loads(caught.exception.read())
        self.assertEqual("stale_story_artifact_parent", error["code"])
        _, recovery = self.request(
            f"/v1/projects/{project['id']}/story-artifacts/recover",
            "POST",
            {"repair": False},
            self.headers,
        )
        self.assertTrue(recovery["verified"])
        self.assertEqual(2, recovery["revisionCount"])

    def test_story_artifact_routes_require_authentication(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/v1/projects/missing/story-artifacts")
        self.assertEqual(401, caught.exception.code)


class StoryboardCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "storyboard-cli.sqlite3"
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            self.project = studio.create_project("CLI Storyboard")

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, status)
        return json.loads(output.getvalue())

    def test_cli_matches_create_list_show_revise_and_rebuild(self):
        created = self.invoke(
            "story-artifact-create",
            self.project["id"],
            "storyboard",
            "main",
            "--payload",
            json.dumps(STORYBOARD_PAYLOAD),
            "--decision-state",
            "proposed",
        )
        listing = self.invoke("story-artifact-list", self.project["id"], "--type", "storyboard")
        self.assertEqual(created["artifactId"], listing["items"][0]["artifactId"])
        revised = self.invoke(
            "story-artifact-revise",
            self.project["id"],
            created["artifactId"],
            created["currentRevisionId"],
            "--decision-state",
            "accepted",
        )
        shown = self.invoke(
            "story-artifact-show",
            self.project["id"],
            created["artifactId"],
            "--history",
        )
        self.assertEqual(revised["currentRevisionId"], shown["currentRevisionId"])
        self.assertEqual(2, len(shown["history"]))
        recovered = self.invoke("story-artifact-recover", self.project["id"])
        rebuilt = self.invoke("story-artifact-rebuild", self.project["id"])
        self.assertTrue(recovered["verified"])
        self.assertTrue(rebuilt["verified"])
        self.assertEqual(recovered["projectionDigest"], rebuilt["projectionDigest"])


class StoryboardSchemaTests(unittest.TestCase):
    def test_storyboard_schemas_are_strict_json_documents(self):
        schema_root = Path(__file__).resolve().parents[1] / "schemas"
        for name in (
            "story-artifact.schema.json",
            "story-artifact-create.schema.json",
            "story-artifact-revision-request.schema.json",
            "story-artifact-recovery.schema.json",
        ):
            document = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", document["$schema"])
            self.assertFalse(document["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
