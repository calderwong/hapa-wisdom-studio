from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.mode_orchestrator import (
    ModeOrchestrationError,
    ModeOrchestrator,
    build_mode_execution_result,
)
from hapa_wisdom_studio.mode_surfaces import handle_mode_get, handle_mode_post
from hapa_wisdom_studio.story import StoryStudio


class SurfaceBackend:
    def execute(self, project_id, mode, value, *, actor_id):
        return build_mode_execution_result(
            mode,
            primary_reference={
                "kind": "analysis-run",
                "id": "analysis-one",
                "revisionId": None,
                "recordDigest": None,
            },
            references=[],
            payload={"projectId": project_id, "actorId": actor_id},
        )


class ModeSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.project_id = StoryStudio(self.db).create_project("Mode surfaces")["id"]
        self.service = ModeOrchestrator(self.db, SurfaceBackend())
        self.base = f"/v1/projects/{self.project_id}/mode-runs"
        self.body = {
            "mode": "evaluate",
            "idempotencyKey": "surface-evaluate-one",
            "input": {
                "analysisRequest": {
                    "writing": "A source scene.",
                    "context": "Evaluate this scene.",
                }
            },
        }

    def test_post_list_show_replay_and_recover_have_surface_parity(self):
        created = handle_mode_post(
            self.service,
            self.base,
            {},
            self.body,
            actor_id="requester:authenticated-api",
        )
        self.assertIsNotNone(created)
        self.assertEqual(201, created.status)
        run_id = created.document["modeRun"]["runId"]

        retried = handle_mode_post(
            self.service,
            self.base,
            {},
            self.body,
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(200, retried.status)
        self.assertTrue(retried.document["idempotentReplay"])

        listing = handle_mode_get(self.service, self.base, {"mode": ["evaluate"]})
        shown = handle_mode_get(self.service, f"{self.base}/{run_id}", {})
        replay = handle_mode_get(self.service, f"{self.base}/{run_id}/replay", {})
        recovery = handle_mode_get(self.service, f"{self.base}/recover", {})
        self.assertEqual(1, listing.document["count"])
        self.assertEqual(run_id, shown.document["runId"])
        self.assertTrue(replay.document["valid"])
        self.assertEqual(1, recovery.document["validCount"])

    def test_surfaces_are_closed_project_scoped_and_do_not_claim_unknown_routes(self):
        self.assertIsNone(handle_mode_get(self.service, "/v1/projects/x/other", {}))
        self.assertIsNone(
            handle_mode_post(
                self.service,
                "/v1/projects/x/other",
                {},
                {},
                actor_id="requester:authenticated-api",
            )
        )
        with self.assertRaises(ModeOrchestrationError) as query:
            handle_mode_get(self.service, self.base, {"unexpected": ["1"]})
        self.assertEqual("mode_contract_invalid", query.exception.code)
        with self.assertRaises(ModeOrchestrationError) as route:
            handle_mode_get(self.service, f"{self.base}/unknown/action", {})
        self.assertEqual("mode_route_unknown", route.exception.code)

    def test_api_actor_is_not_accepted_from_the_closed_body(self):
        body = dict(self.body)
        body["actorId"] = "human:spoofed"
        with self.assertRaises(ModeOrchestrationError) as raised:
            handle_mode_post(
                self.service,
                self.base,
                {},
                body,
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("mode_contract_invalid", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
