from __future__ import annotations

import copy
import json
import tempfile
import threading
import types
import unittest
from pathlib import Path

from hapa_wisdom_studio.ai_job_handlers import (
    SemanticDistillationJobHandler,
    build_default_ai_job_handlers,
)
from hapa_wisdom_studio.ai_jobs import (
    AIJobOrchestrator,
    build_action_request,
    build_submit_request,
)
from hapa_wisdom_studio.ai_job_runtime import AIJobRuntime
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    default_semantic_distillation_fixture,
)
from hapa_wisdom_studio.story import StoryStudio


class AIJobHandlerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db = Database(root / "studio.sqlite3")
        self.addCleanup(self.db.close)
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
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.invocations = 0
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
            self.invocations += 1
            return real_invoke(request, allow_test=True)

        self.registry.distillation_provenance = types.MethodType(provenance, self.registry)
        self.registry.invoke_distillation = types.MethodType(invoke, self.registry)

        studio = StoryStudio(self.db)
        self.project = studio.create_project("Durable semantic job")
        ingest = studio.ingest_text(
            self.project["id"], self.fixture["sourceText"], "fixture.md"
        )
        self.version_id = ingest["manuscriptVersionId"]

    def test_semantic_handler_replays_checkpoint_and_idempotent_domain_append_after_interruption(self):
        handler = SemanticDistillationJobHandler(self.db, self.registry)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        request = build_submit_request(
            project_id=self.project["id"],
            kind=handler.kind,
            idempotency_key="semantic-job-submit",
            job_input={
                "manuscriptVersionId": self.version_id,
                "unitType": "scene",
                "allowTest": True,
            },
            job_id="semantic-job-fixture",
        )
        submitted = service.submit(request, actor_id="human:test")
        self.assertGreaterEqual(submitted["job"]["plan"]["unitCount"], 1)
        self.assertEqual(
            submitted["job"]["plan"]["unitCount"],
            len({
                affected
                for unit in submitted["job"]["plan"]["units"]
                for affected in unit["affectedUnitIds"]
            }),
        )

        real_finalize = handler.finalize

        def interrupted_finalize(job, state, outputs):
            real_finalize(job, state, outputs)
            raise RuntimeError("simulated stop after domain append")

        handler.finalize = interrupted_finalize
        partial = service.run("semantic-job-fixture")
        self.assertEqual("partial", partial["state"])
        self.assertEqual(
            partial["progress"]["totalUnitCount"], partial["progress"]["completedUnitCount"]
        )
        invocation_count = self.invocations
        stored_count = self.db.one(
            "SELECT COUNT(*) AS count FROM semantic_distillation_batches WHERE project_id=?",
            (self.project["id"],),
        )["count"]
        self.assertEqual(partial["progress"]["totalUnitCount"], stored_count)

        handler.finalize = real_finalize
        service.store.resume(
            "semantic-job-fixture",
            build_action_request(
                "resume",
                idempotency_key="semantic-job-resume",
                reason="Resume exact local materialization after simulated process stop.",
            ),
            actor_id="human:test",
        )
        completed = service.run("semantic-job-fixture")
        self.assertEqual("completed", completed["state"])
        self.assertEqual(invocation_count, self.invocations)
        self.assertTrue(service.store.replay("semantic-job-fixture")["valid"])
        self.assertEqual("not-invoked", completed["output"]["publicResult"]["avatarParticipation"])
        self.assertFalse(
            completed["output"]["publicResult"]["acceptedHeadMutationPerformed"]
        )

    def test_default_registry_covers_every_durable_workflow_kind(self):
        handlers = build_default_ai_job_handlers(self.db, self.registry)
        self.assertEqual(
            {
                "semantic-distillation",
                "card-answers",
                "card-council",
                "storyboard-generation",
                "rewrite-generation",
                "memory-import",
                "memory-compaction",
                "memory-role-inference",
                "memory-benchmark",
                "memory-history-pilot",
                "creative-actor",
                "scene-work",
            },
            set(handlers),
        )

    def test_runtime_launches_and_waits_for_a_restart_safe_background_job(self):
        runtime = AIJobRuntime(self.db.path, self.registry)
        request = build_submit_request(
            project_id=self.project["id"],
            kind="semantic-distillation",
            idempotency_key="background-semantic-submit",
            job_input={
                "manuscriptVersionId": self.version_id,
                "unitType": "scene",
                "allowTest": True,
            },
            job_id="background-semantic-job",
        )
        submitted = runtime.submit(request, actor_id="human:test")
        self.assertTrue(submitted["workerLaunchRequested"])
        waited = runtime.wait("background-semantic-job", timeout_seconds=5)
        self.assertFalse(waited["timedOut"])
        self.assertEqual("completed", waited["job"]["state"])
        self.assertEqual([], runtime.active_job_ids())

    def test_explicit_recovery_does_not_close_a_live_local_worker(self):
        started = threading.Event()
        release = threading.Event()
        real_invoke = self.registry.invoke_distillation

        def blocking_invoke(registry, request, allow_test=False):
            started.set()
            release.wait(timeout=3)
            return real_invoke(request, allow_test=True)

        self.registry.invoke_distillation = types.MethodType(
            blocking_invoke, self.registry
        )
        runtime = AIJobRuntime(self.db.path, self.registry)
        request = build_submit_request(
            project_id=self.project["id"],
            kind="semantic-distillation",
            idempotency_key="live-recovery-submit",
            job_input={
                "manuscriptVersionId": self.version_id,
                "unitType": "scene",
                "allowTest": True,
            },
            job_id="live-recovery-job",
        )
        runtime.submit(request, actor_id="human:test")
        self.assertTrue(started.wait(timeout=2))
        recovery = runtime.recover(self.project["id"])
        self.assertEqual([], recovery["recoveredJobIds"])
        self.assertIn("live-recovery-job", recovery["unchangedJobIds"])
        self.assertEqual("running", runtime.get("live-recovery-job")["state"])
        release.set()
        waited = runtime.wait("live-recovery-job", timeout_seconds=5)
        self.assertEqual("completed", waited["job"]["state"])

    def test_ai_job_schema_documents_are_closed_and_parseable(self):
        schema_root = Path(__file__).resolve().parents[1] / "schemas"
        for name in (
            "ai-job-submit-request.schema.json",
            "ai-job-action-request.schema.json",
            "ai-job.schema.json",
            "ai-job-list.schema.json",
            "ai-job-replay.schema.json",
            "ai-job-recovery.schema.json",
            "ai-job-lease.schema.json",
            "ai-job-heartbeat.schema.json",
        ):
            document = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema", document["$schema"]
            )
            self.assertFalse(document["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
