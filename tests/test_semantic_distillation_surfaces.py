from __future__ import annotations

import copy
import io
import json
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    default_semantic_distillation_fixture,
)
from hapa_wisdom_studio.server import WisdomHTTPServer


def incremental_scene_source(changed: bool = False) -> str:
    scenes = [
        "Aster opens the copper gate at dawn.",
        "Bram hides the blue ledger beneath the stair.",
        "Cyra chooses the eastern road before noon.",
        "Dane hears the harbor bell after the storm.",
        "Esme returns the borrowed key at dusk.",
    ]
    if changed:
        scenes[2] = "Cyra burns the map and chooses the western road before noon."
    return "\n\n***\n\n".join(scenes)


class SemanticDistillationSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "studio.sqlite3"
        self.fixture = default_semantic_distillation_fixture()
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
            timeout=0.1,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        self.registry.probe(
            "fake-test",
            depth="canary",
            model_id="fake-structured-v1",
        )
        self._install_provider_fixture()
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="test-token",
            provider_registry=self.registry,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer test-token",
            "Content-Type": "application/json",
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def _install_provider_fixture(self) -> None:
        candidates = copy.deepcopy(self.fixture["providerResult"]["candidates"])

        def generate(adapter, request, model_id):
            return {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": copy.deepcopy(candidates),
            }, {
                "providerVersion": "test-fixture-1.0.0",
                "modelVersion": "fixture-1.0.0",
            }

        adapter = self.registry.adapters["fake-test"]
        adapter.generate_distillation = types.MethodType(generate, adapter)
        real_provenance = self.registry.distillation_provenance
        real_invoke = self.registry.invoke_distillation

        def provenance(registry, invocation_id=None, requested_at=None, allow_test=False):
            return real_provenance(
                invocation_id=invocation_id,
                requested_at=requested_at,
                allow_test=True,
            )

        def invoke(registry, request, allow_test=False):
            return real_invoke(request, allow_test=True)

        self.registry.distillation_provenance = types.MethodType(
            provenance,
            self.registry,
        )
        self.registry.invoke_distillation = types.MethodType(invoke, self.registry)

    def request(self, path, method="GET", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=self.headers,
        )
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.loads(response.read())

    def invoke_cli(self, *command):
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def test_api_and_cli_share_candidate_review_replay_and_recovery(self):
        project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Semantic surface fixture"},
        )
        self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": self.fixture["sourceText"], "sourceName": "fixture.md"},
        )
        plan = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-plan?unitType=scene"
        )
        self.assertGreaterEqual(plan["eligibleUnitCount"], 1)
        self.assertFalse(plan["authority"]["canonMutationAvailable"])

        run = self.request(
            f"/v1/projects/{project['id']}/semantic-distillations",
            "POST",
            {"hierarchyUnitId": plan["units"][0]["unitId"]},
        )
        self.assertEqual(6, run["candidateCount"])
        self.assertTrue(run["providerParticipation"]["participated"])
        self.assertEqual("not-invoked", run["avatarParticipation"])
        self.assertEqual("unchanged", run["reviewQueue"]["canonLayer"])

        queue = self.request(
            f"/v1/projects/{project['id']}/semantic-candidates?history=1"
        )
        self.assertEqual(6, queue["counts"]["total"])
        revision_id = queue["items"][0]["revisionId"]
        shown = self.request(
            f"/v1/projects/{project['id']}/semantic-candidates/{revision_id}"
        )
        self.assertEqual(revision_id, shown["revisionId"])

        decision = self.request(
            f"/v1/projects/{project['id']}/semantic-candidates/{revision_id}/review",
            "POST",
            {
                "decision": "confirm-candidate",
                "rationale": "The exact cited span supports this candidate for continued review.",
            },
        )
        self.assertEqual("confirmed-candidate-not-canon", decision["projectedStatus"])
        self.assertFalse(decision["canonMutationPerformed"])

        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.request(
                f"/v1/projects/{project['id']}/semantic-candidates/{revision_id}/review",
                "POST",
                {
                    "decision": "reject",
                    "rationale": "This intentionally uses a stale review head.",
                    "expectedDecisionId": None,
                },
            )
        self.assertEqual(409, stale.exception.code)

        replay = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-batches/{run['batchId']}/replay",
            "POST",
            {},
        )
        self.assertTrue(replay["valid"])
        recovery = self.request(
            f"/v1/projects/{project['id']}/semantic-distillations/recover",
            "POST",
            {},
        )
        self.assertTrue(recovery["valid"])

        cli_queue = self.invoke_cli(
            "semantic-candidates",
            project["id"],
            "--history",
        )
        self.assertEqual(queue["counts"]["total"], cli_queue["counts"]["total"])
        cli_shown = self.invoke_cli(
            "semantic-candidate-show",
            project["id"],
            revision_id,
        )
        self.assertEqual(decision["decisionId"], cli_shown["review"]["latestDecision"]["decisionId"])
        cli_replay = self.invoke_cli("semantic-distillation-replay", run["batchId"])
        self.assertEqual(replay["replayDigest"], cli_replay["replayDigest"])
        cli_recovery = self.invoke_cli(
            "semantic-distillation-recover",
            project["id"],
        )
        self.assertEqual(recovery["candidateCount"], cli_recovery["candidateCount"])

    def test_incremental_plan_run_status_replay_and_recovery_share_closed_surfaces(self):
        project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Incremental surface fixture"},
        )
        base = self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": incremental_scene_source(), "sourceName": "incremental.md"},
        )
        base_plan = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-plan?unitType=scene"
        )
        self.assertEqual(5, base_plan["eligibleUnitCount"])
        for unit in base_plan["units"]:
            self.request(
                f"/v1/projects/{project['id']}/semantic-distillations",
                "POST",
                {
                    "manuscriptVersionId": base["manuscriptVersionId"],
                    "hierarchyUnitId": unit["unitId"],
                },
            )
        target = self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {
                "content": incremental_scene_source(changed=True),
                "sourceName": "incremental.md",
            },
        )
        plan_path = (
            f"/v1/projects/{project['id']}/semantic-distillation-incremental-plan"
            "?unitType=scene"
        )
        plan = self.request(plan_path)
        self.assertEqual(base["manuscriptVersionId"], plan["baseManuscriptVersionId"])
        self.assertEqual(target["manuscriptVersionId"], plan["targetManuscriptVersionId"])
        self.assertEqual(2, plan["summary"]["reusedUnitCount"])
        self.assertEqual(3, plan["summary"]["recomputedUnitCount"])
        self.assertFalse(plan["authority"]["writePerformed"])

        run = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-incremental-runs",
            "POST",
            {"unitType": "scene"},
        )
        self.assertEqual(2, run["summary"]["reusedUnitCount"])
        self.assertEqual(3, run["summary"]["providerInvocationCount"])
        self.assertFalse(run["authority"]["acceptedHeadMutation"])

        status = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-incremental-runs/{run['runId']}"
        )
        self.assertEqual(run["runDigest"], status["run"]["runDigest"])
        encoded_status = json.dumps(status)
        self.assertNotIn("Cyra burns the map", encoded_status)
        self.assertNotIn('"providerResult":', encoded_status)

        replay = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-incremental-runs/{run['runId']}/replay",
            "POST",
            {},
        )
        self.assertTrue(replay["valid"])
        self.assertFalse(replay["writePerformed"])
        recovery = self.request(
            f"/v1/projects/{project['id']}/semantic-distillation-incremental-runs/recover",
            "POST",
            {},
        )
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["runCount"])

        cli_plan = self.invoke_cli(
            "semantic-distill-incremental-plan",
            project["id"],
            "--unit-type",
            "scene",
        )
        self.assertEqual(plan["planDigest"], cli_plan["planDigest"])
        cli_status = self.invoke_cli("semantic-distill-incremental-show", run["runId"])
        self.assertEqual(run["runDigest"], cli_status["run"]["runDigest"])
        cli_replay = self.invoke_cli("semantic-distill-incremental-replay", run["runId"])
        self.assertEqual(replay["runDigest"], cli_replay["runDigest"])
        cli_recovery = self.invoke_cli(
            "semantic-distill-incremental-recover",
            project["id"],
        )
        self.assertEqual(recovery["runCount"], cli_recovery["runCount"])

        with self.assertRaises(urllib.error.HTTPError) as unknown_query:
            self.request(plan_path + "&unexpected=1")
        self.assertEqual(400, unknown_query.exception.code)
        with self.assertRaises(urllib.error.HTTPError) as nonempty_get:
            self.request(plan_path, "GET", {"unexpected": True})
        self.assertEqual(400, nonempty_get.exception.code)
        with self.assertRaises(urllib.error.HTTPError) as unknown_body:
            self.request(
                f"/v1/projects/{project['id']}/semantic-distillation-incremental-runs",
                "POST",
                {"unexpected": True},
            )
        self.assertEqual(400, unknown_body.exception.code)


if __name__ == "__main__":
    unittest.main()
