from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.ai_job_handlers import (
    MemoryBenchmarkJobHandler,
    MemoryCompactionJobHandler,
    MemoryImportJobHandler,
    SceneWorkJobHandler,
)
from hapa_wisdom_studio.ai_jobs import AIJobOrchestrator, build_action_request, build_submit_request
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.scene_role_canary import RESULT_VERSION, digest_json, validate_request
from hapa_wisdom_studio.story import StoryStudio


class SceneRegistryFixture:
    def __init__(self, *, fail_narrator_once: bool = False):
        self.fail_narrator_once = fail_narrator_once
        self.calls: list[str] = []

    def invoke_scene_role(self, provider_id, request, *, model_id):
        checked = validate_request(request)
        self.calls.append(checked["role"])
        if checked["role"] == "narrator" and self.fail_narrator_once:
            self.fail_narrator_once = False
            raise RuntimeError("fixture provider outage")
        result = {
            "schemaVersion": RESULT_VERSION,
            "role": checked["role"],
            "executionId": checked["executionId"],
            "sceneId": checked["sceneId"],
            "characterInstanceId": checked["characterInstanceId"],
            "proposedAction": "Mara turns the token without revealing the route.",
            "dialogue": "It opens only questions now.",
            "intention": "Keep the route secret.",
            "prose": "The bell sounds while Mara turns the old token.",
            "evidenceRefs": [item["evidenceId"] for item in checked["evidence"]],
            "actorResultDigests": list(checked["actorResultDigests"]),
            "constraintAcknowledgements": list(checked["constraints"]),
        }
        return {
            "schemaVersion": "hapa.scene-role-provider-invocation.v1",
            "role": checked["role"],
            "executionId": checked["executionId"],
            "requestDigest": checked["requestDigest"],
            "promptRevision": checked["promptRevision"],
            "promptDigest": "a" * 64,
            "result": result,
            "resultDigest": digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": "fixture-runtime-1",
                "adapterId": "fixture-adapter",
                "adapterVersion": "1",
                "modelId": model_id,
                "modelVersion": "sha256:" + "b" * 64,
                "startedAt": "2026-09-20T00:00:00Z",
                "completedAt": "2026-09-20T00:00:01Z",
                "durationMs": 1_000,
                "liveExecuted": True,
            },
            "resourceReceipt": {"reportedByRuntime": False},
            "authority": {
                "outputDisposition": "scene-proposal-only",
                "worldAdjudicationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }


class MemoryAIJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.project = StoryStudio(self.db).create_project("Memory job fixture")

    def request(self, kind, key, job_input):
        return build_submit_request(
            project_id=self.project["id"],
            kind=kind,
            idempotency_key=key,
            job_input=job_input,
            job_id=f"job-{key}",
        )

    def test_memory_import_freezes_source_digest_and_replays_domain_identity(self):
        source = self.root / "rollout.jsonl"
        source.write_text(
            "\n".join([
                json.dumps({"type": "session_meta", "payload": {"session_id": "job-import-fixture"}}),
                json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": "Remember the brass key."}}),
            ]) + "\n",
            encoding="utf-8",
        )
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        handler = MemoryImportJobHandler(self.db)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(
            self.request(handler.kind, "memory-import", {"sourcePath": str(source), "expectedSha256": digest}),
            actor_id="human:test",
        )
        completed = service.run("job-memory-import")
        self.assertEqual("completed", completed["state"])
        public = completed["output"]["publicResult"]
        self.assertEqual(digest, public["blobDigest"])
        self.assertGreaterEqual(public["occurrenceCount"], 1)
        self.assertFalse(public["idempotentReplay"])
        self.assertTrue(service.store.replay(completed["jobId"])["valid"])

    def test_source_drift_fails_before_import_mutation(self):
        source = self.root / "drift.jsonl"
        source.write_text(json.dumps({"type": "session_meta", "payload": {"session_id": "drift"}}) + "\n", encoding="utf-8")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        handler = MemoryImportJobHandler(self.db)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(self.request(handler.kind, "drift", {"sourcePath": str(source), "expectedSha256": digest}), actor_id="human:test")
        source.write_text(source.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
        failed = service.run("job-drift")
        self.assertEqual("failed", failed["state"])
        self.assertEqual(0, self.db.one("SELECT count(*) AS n FROM memory_imports")["n"])

    def test_scene_retry_reuses_actor_checkpoint_after_narrator_outage(self):
        registry = SceneRegistryFixture(fail_narrator_once=True)
        handler = SceneWorkJobHandler(self.db, registry)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        service.submit(
            self.request(handler.kind, "scene", {"providerId": "fixture", "modelId": "fixture-model"}),
            actor_id="human:test",
        )
        partial = service.run("job-scene")
        self.assertEqual("partial", partial["state"])
        self.assertEqual(["creative-actor", "narrator"], registry.calls)
        service.store.resume(
            "job-scene",
            build_action_request("resume", idempotency_key="scene-resume", reason="provider restored"),
            actor_id="human:test",
        )
        completed = service.run("job-scene")
        self.assertEqual("completed", completed["state"])
        self.assertEqual(["creative-actor", "narrator", "narrator"], registry.calls)
        public = completed["output"]["publicResult"]
        self.assertEqual([public["actorResultDigest"]], public["narratorBoundActorResultDigests"])

    def test_compaction_units_checkpoint_independently_and_resume_without_duplicates(self):
        handler = MemoryCompactionJobHandler(self.db)
        calls: list[str] = []

        def compile_node(request):
            calls.append(request["summary"])
            if request["summary"] == "second" and calls.count("second") == 1:
                raise RuntimeError("partial fixture")
            digest = hashlib.sha256(request["summary"].encode()).hexdigest()
            return {
                "nodeId": f"node-{request['summary']}", "level": "episode",
                "coverageManifest": {"manifestId": f"manifest-{digest[:8]}", "occurrenceCount": 2},
                "recordDigest": digest, "idempotentReplay": False,
            }

        handler.memory.compile_compaction_node = compile_node
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        requests = [{"level": "episode", "summary": value} for value in ("first", "second")]
        service.submit(self.request(handler.kind, "compact", {"requests": requests}), actor_id="human:test")
        self.assertEqual("partial", service.run("job-compact")["state"])
        service.store.resume(
            "job-compact",
            build_action_request("resume", idempotency_key="compact-resume", reason="retry"),
            actor_id="human:test",
        )
        self.assertEqual("completed", service.run("job-compact")["state"])
        self.assertEqual(["first", "second", "second"], calls)

    def test_benchmark_partial_retry_uses_attempt_isolated_workspaces(self):
        handler = MemoryBenchmarkJobHandler(self.db)
        service = AIJobOrchestrator(self.db, {handler.kind: handler})
        report = {
            "profile": {"profileId": "novel-50k", "targetWordCount": 50_000},
            "reportDigest": "c" * 64,
            "budgetEvaluation": {"passed": True},
            "authority": {"realModelInvocationCount": 0, "bodyFreeReport": True},
        }
        calls: list[Path] = []

        def run_fixture(profile, work_root):
            calls.append(Path(work_root))
            if len(calls) == 1:
                raise RuntimeError("simulated partial output")
            return report

        with patch("hapa_wisdom_studio.ai_job_handlers.run_profile", side_effect=run_fixture), patch(
            "hapa_wisdom_studio.ai_job_handlers.validate_profile_report", side_effect=lambda value: value
        ):
            service.submit(
                self.request(handler.kind, "benchmark", {"profiles": ["novel-50k"], "workRoot": str(self.root / "bench")}),
                actor_id="human:test",
            )
            self.assertEqual("failed", service.run("job-benchmark")["state"])
            service.store.resume(
                "job-benchmark",
                build_action_request("resume", idempotency_key="bench-resume", reason="retry"),
                actor_id="human:test",
            )
            self.assertEqual("completed", service.run("job-benchmark")["state"])
        self.assertNotEqual(calls[0], calls[1])
        self.assertIn("attempt-1", str(calls[0]))
        self.assertIn("attempt-2", str(calls[1]))


if __name__ == "__main__":
    unittest.main()
