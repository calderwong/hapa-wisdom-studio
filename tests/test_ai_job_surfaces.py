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


class DurableAIJobSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "studio.sqlite3"
        self.fixture = default_semantic_distillation_fixture()
        self.invocations: list[str] = []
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
            self.invocations.append(request["requestId"])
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

        self.registry.distillation_provenance = types.MethodType(provenance, self.registry)
        self.registry.invoke_distillation = types.MethodType(invoke, self.registry)

    def request(self, path, method="GET", body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=self.headers,
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status, json.loads(response.read())

    def invoke_cli(self, *command):
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def _project_with_manuscript(self) -> dict:
        _, project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Durable AI job fixture"},
        )
        self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": self.fixture["sourceText"], "sourceName": "fixture.md"},
        )
        return project

    def test_api_runs_waits_replays_and_idempotently_resubmits_exact_job(self):
        project = self._project_with_manuscript()
        path = f"/v1/projects/{project['id']}/ai-jobs"
        request = {
            "kind": "semantic-distillation",
            "idempotencyKey": "api-semantic-fixture-1",
            "input": {"unitType": "scene", "allowTest": True},
        }
        status, submitted = self.request(path, "POST", request)
        self.assertEqual(202, status)
        self.assertEqual(
            "not-claimed-by-job-orchestrator",
            submitted["job"]["authority"]["avatarParticipation"],
        )

        _, waited = self.request(
            f"{path}/{submitted['job']['jobId']}/wait?timeout=6"
        )
        job = waited["job"]
        self.assertFalse(waited["timedOut"])
        self.assertEqual("completed", job["state"])
        self.assertEqual(job["progress"]["totalUnitCount"], job["progress"]["completedUnitCount"])
        self.assertTrue(job["checkpoints"])
        self.assertTrue(job["output"]["publicResult"]["batches"])
        invocation_count = len(self.invocations)

        _, repeated = self.request(path, "POST", request)
        self.assertTrue(repeated["idempotentReplay"])
        self.assertFalse(repeated["workerLaunchRequested"])
        self.assertEqual(invocation_count, len(self.invocations))

        _, listing = self.request(f"{path}?kind=semantic-distillation&state=completed")
        self.assertEqual(1, listing["count"])
        _, shown = self.request(f"{path}/{job['jobId']}?events=true")
        self.assertTrue(shown["events"])
        _, replay = self.request(f"{path}/{job['jobId']}/replay")
        self.assertTrue(replay["valid"])

        cli_show = self.invoke_cli("ai-job", "show", project["id"], job["jobId"], "--events")
        self.assertEqual(shown["recordDigest"], cli_show["recordDigest"])
        cli_replay = self.invoke_cli("ai-job", "replay", project["id"], job["jobId"])
        self.assertEqual(replay["replayDigest"], cli_replay["replayDigest"])

    def test_routes_are_closed_project_scoped_and_recovery_is_readable(self):
        project = self._project_with_manuscript()
        other_status, other = self.request(
            "/v1/projects", "POST", {"name": "Other project"}
        )
        self.assertEqual(200, other_status)
        path = f"/v1/projects/{project['id']}/ai-jobs"
        _, submitted = self.request(
            path,
            "POST",
            {
                "kind": "semantic-distillation",
                "idempotencyKey": "api-semantic-fixture-2",
                "input": {"unitType": "scene", "allowTest": True},
            },
        )
        job_id = submitted["job"]["jobId"]
        self.request(f"{path}/{job_id}/wait?timeout=6")

        with self.assertRaises(urllib.error.HTTPError) as cross_project:
            self.request(f"/v1/projects/{other['id']}/ai-jobs/{job_id}")
        self.assertEqual(404, cross_project.exception.code)

        with self.assertRaises(urllib.error.HTTPError) as unknown_body:
            self.request(
                path,
                "POST",
                {
                    "kind": "semantic-distillation",
                    "idempotencyKey": "api-semantic-fixture-3",
                    "input": {},
                    "surprise": True,
                },
            )
        self.assertEqual(400, unknown_body.exception.code)
        error = json.loads(unknown_body.exception.read())
        self.assertEqual("ai_job_contract_invalid", error["code"])

        with self.assertRaises(urllib.error.HTTPError) as unknown_query:
            self.request(f"{path}?surprise=1")
        self.assertEqual(400, unknown_query.exception.code)

        with self.assertRaises(urllib.error.HTTPError) as nonfinite_wait:
            self.request(f"{path}/{job_id}/wait?timeout=nan")
        self.assertEqual(400, nonfinite_wait.exception.code)

        with self.assertRaises(urllib.error.HTTPError) as missing_list:
            self.request("/v1/projects/missing-project/ai-jobs")
        self.assertEqual(404, missing_list.exception.code)

        with self.assertRaises(urllib.error.HTTPError) as missing_recovery:
            self.request("/v1/projects/missing-project/ai-jobs/recover", "POST", {})
        self.assertEqual(404, missing_recovery.exception.code)

        status, recovery = self.request(f"{path}/recover", "POST", {})
        self.assertEqual(200, status)
        self.assertEqual(project["id"], recovery["projectId"])
        self.assertEqual([], recovery["recoveredJobIds"])

    def test_cli_queued_job_can_be_cancelled_and_resumed_by_the_api(self):
        project = self._project_with_manuscript()
        queued = self.invoke_cli(
            "ai-job",
            "submit",
            project["id"],
            "semantic-distillation",
            json.dumps({"unitType": "scene", "allowTest": True}),
            "--idempotency-key",
            "cli-queue-api-resume",
            "--queue-only",
        )
        job_id = queued["job"]["jobId"]
        self.assertEqual("queued", queued["job"]["state"])

        path = f"/v1/projects/{project['id']}/ai-jobs/{job_id}"
        _, cancelled = self.request(
            f"{path}/cancel",
            "POST",
            {
                "idempotencyKey": "api-cancel-cli-queue",
                "reason": "Exercise the cooperative API cancellation boundary.",
            },
        )
        self.assertEqual("cancelled", cancelled["job"]["state"])
        self.assertFalse(cancelled["job"]["cancelRequest"])
        self.assertTrue(cancelled["job"]["resumable"])

        status, resumed = self.request(
            f"{path}/resume",
            "POST",
            {
                "idempotencyKey": "api-resume-cli-queue",
                "reason": "Resume the exact checkpoint-preserving work.",
            },
        )
        self.assertEqual(202, status)
        self.assertIn(resumed["job"]["state"], {"retry", "running", "completed"})
        _, waited = self.request(f"{path}/wait?timeout=6")
        self.assertEqual("completed", waited["job"]["state"])
        self.assertEqual(2, waited["job"]["attemptCount"])
        self.assertEqual(
            waited["job"]["attempts"][0]["attemptId"],
            waited["job"]["attempts"][1]["parentAttemptId"],
        )


if __name__ == "__main__":
    unittest.main()
