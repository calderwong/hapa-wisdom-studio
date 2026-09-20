from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.ai_job_handlers import MemoryHistoryPilotJobHandler
from hapa_wisdom_studio.ai_jobs import AIJobOrchestrator, build_action_request, build_submit_request
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.memory_role_contract import DIMENSIONS, RESULT_VERSION, digest_json
from hapa_wisdom_studio.story import StoryStudio


MODEL_REVISION = "sha256:" + "c" * 64


class PilotProviderFixture:
    def __init__(self):
        self.role_requests = []
        self.token_requests = []

    def invoke_memory_role(self, provider_id, request, *, model_id):
        self.role_requests.append(json.loads(json.dumps(request)))
        role = request["role"]
        capsule_id = request["snapshot"]["evidenceCapsules"][0]["capsuleId"]
        result = {
            "schemaVersion": RESULT_VERSION,
            "role": role,
            "summary": f"{role} bounded pilot summary",
            "dimensions": {
                dimension: [{
                    "content": f"{role} covered {dimension} for the bounded pilot.",
                    "disposition": "supported" if dimension == "evidence" else "unknown",
                    "evidenceCapsuleIds": [capsule_id],
                }]
                for dimension in DIMENSIONS
            },
            "unresolvedIssues": ["Human expansion review remains required."],
            "sourceExecutionIds": [item["executionId"] for item in request["peerResults"]],
            "reconciliation": {
                "agreements": ["Both roles used the same frozen evidence."],
                "disagreements": [],
                "abstentions": ["Unsupported claims remain unknown."],
            } if role == "green" else None,
        }
        return {
            "schemaVersion": "hapa.memory-role-provider-invocation.v1",
            "executionId": request["executionId"],
            "role": role,
            "inputSnapshotDigest": request["inputSnapshotDigest"],
            "promptRevision": request["promptRevision"],
            "promptDigest": "a" * 64,
            "configurationDigest": "b" * 64,
            "result": result,
            "resultDigest": digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": "fixture-provider-1",
                "adapterId": "fixture-memory-role-adapter",
                "adapterVersion": "1",
                "modelId": model_id,
                "modelVersion": MODEL_REVISION,
                "startedAt": "2026-09-20T06:00:00Z",
                "completedAt": "2026-09-20T06:00:01Z",
                "liveExecuted": True,
            },
            "authority": {},
        }

    def count_exact_chat_tokens(self, provider_id, model_id, messages):
        self.token_requests.append(json.loads(json.dumps(messages)))
        rendered = "<bos>" + "".join(
            f"<turn:{message['role']}>\n{message['content']}<end>\n" for message in messages
        ) + "<turn:assistant>\n"
        return {
            "schemaVersion": "hapa.exact-chat-token-count.v1",
            "providerId": provider_id,
            "providerVersion": "fixture-provider-1",
            "adapterId": "fixture-exact-tokenizer",
            "adapterVersion": "1",
            "modelId": model_id,
            "modelVersion": MODEL_REVISION,
            "chatTemplateDigest": "1" * 64,
            "promptTokenCount": max(1, len(rendered) // 4),
            "measurementMode": "synthetic-test-codepoint-tokenizer",
            "liveExecuted": False,
            "messagesDigest": digest_json(messages),
            "truthStatus": "synthetic-test",
            "productionEligible": False,
        }


class MemoryHistoryPilotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.db = Database(self.root / "pilot.sqlite3")
        self.addCleanup(self.db.close)
        self.project = StoryStudio(self.db).create_project("Memory history pilot fixture")
        self.source = self.root / "pilot.jsonl"
        rows = [{
            "timestamp": "2026-09-20T06:00:00Z",
            "type": "session_meta",
            "payload": {"session_id": "memory-history-pilot-fixture"},
        }]
        for index in range(1, 33):
            role = "user" if index % 2 else "assistant"
            rows.append({
                "timestamp": f"2026-09-20T06:00:{index:02d}Z",
                "type": "response_item",
                "payload": {
                    "type": "message", "id": f"message-{index}", "role": role,
                    "content": [{
                        "type": "input_text" if role == "user" else "output_text",
                        "text": f"Bounded Hapa memory pilot turn {index} with exact evidence.",
                    }],
                },
            })
        self.source.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.providers = PilotProviderFixture()
        self.handler = MemoryHistoryPilotJobHandler(self.db, self.providers)
        self.orchestrator = AIJobOrchestrator(self.db, {self.handler.kind: self.handler})

    def request(self):
        return build_submit_request(
            project_id=self.project["id"], kind="memory-history-pilot",
            idempotency_key="memory-history-pilot-submit", job_id="memory-history-pilot-fixture-job",
            job_input={
                "sourcePath": str(self.source), "expectedSha256": self.digest,
                "providerId": "fixture-provider", "modelId": "fixture-model",
                "expectedModelRevision": MODEL_REVISION,
                "plannedStopAfterStage": "evidence",
                "consent": {
                    "authorizedBy": "human:fixture-reviewer",
                    "authorizationId": "authorization:bounded-pilot-fixture",
                    "scope": "bounded-private-memory-pilot", "sourceDigest": self.digest,
                    "approvedAt": "2026-09-20T06:00:00Z",
                },
                "budgets": {
                    "maxSourceBytes": 1_000_000, "maxSourceEvents": 100,
                    "maxElapsedSeconds": 120, "maxDatabaseGrowthBytes": 50_000_000,
                    "maxProviderInvocations": 8, "minValidArtifactRate": 1.0,
                },
            },
        )

    def test_planned_stop_resumes_without_repeating_committed_stages(self):
        submitted = self.orchestrator.submit(self.request(), actor_id="human:fixture-reviewer")["job"]
        self.assertEqual(7, submitted["plan"]["unitCount"])

        stopped = self.orchestrator.run(submitted["jobId"])
        self.assertEqual("cancelled", stopped["state"])
        self.assertEqual(2, stopped["progress"]["completedUnitCount"])
        self.assertEqual(0, len(self.providers.role_requests))
        self.assertEqual(1, self.db.one("SELECT count(*) AS n FROM memory_imports")["n"])
        self.assertEqual(1, self.db.one("SELECT count(*) AS n FROM memory_evidence_capsules")["n"])

        self.orchestrator.store.resume(
            stopped["jobId"],
            build_action_request(
                "resume", idempotency_key="memory-history-pilot-resume",
                reason="Resume the bounded pilot from its committed evidence checkpoint.",
            ),
            actor_id="human:fixture-reviewer", trigger="resume-recovery",
        )
        completed = self.orchestrator.run(stopped["jobId"])
        self.assertEqual("completed", completed["state"])
        self.assertEqual(2, completed["currentAttempt"]["attemptNumber"])
        self.assertEqual(7, completed["progress"]["completedUnitCount"])
        self.assertEqual(3, len(self.providers.role_requests))
        self.assertGreaterEqual(len(self.providers.token_requests), 1)
        self.assertEqual(1, self.db.one("SELECT count(*) AS n FROM memory_imports")["n"])
        self.assertEqual(1, self.db.one("SELECT count(*) AS n FROM memory_evidence_capsules")["n"])
        public = completed["output"]["publicResult"]
        self.assertTrue(all(public["gates"].values()))
        self.assertFalse(public["expansionAuthorized"])
        self.assertTrue(public["humanExpansionGateRequired"])
        self.assertTrue(self.orchestrator.store.replay(stopped["jobId"])["valid"])

    def test_plan_rejects_consent_not_bound_to_source(self):
        request = self.request()
        request["input"]["consent"]["sourceDigest"] = "0" * 64
        with self.assertRaisesRegex(Exception, "consent"):
            self.orchestrator.submit(request, actor_id="human:fixture-reviewer")

    def test_storage_pressure_budget_fails_before_import_without_partial_memory(self):
        request = self.request()
        request["input"]["plannedStopAfterStage"] = None
        request["input"]["budgets"]["maxDatabaseGrowthBytes"] = 1
        submitted = self.orchestrator.submit(request, actor_id="human:fixture-reviewer")["job"]
        failed = self.orchestrator.run(submitted["jobId"])
        self.assertEqual("failed", failed["state"])
        errors = [
            item["error"]["code"] for item in failed["checkpoints"]
            if item["status"] == "failed"
        ]
        self.assertEqual(["memory_history_pilot_storage_budget_exceeded"], errors)
        self.assertEqual(0, self.db.one("SELECT count(*) AS n FROM memory_imports")["n"])
        self.assertTrue(self.orchestrator.store.replay(submitted["jobId"])["valid"])

    def test_report_schema_is_closed_and_registered(self):
        repository = Path(__file__).resolve().parents[1]
        schema = json.loads(
            (repository / "schemas" / "memory-history-pilot-report.schema.json").read_text(encoding="utf-8")
        )
        node = json.loads((repository / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertFalse(schema["additionalProperties"])
        for name in ("source", "provider", "job", "restartProof", "authority"):
            self.assertFalse(schema["properties"][name]["additionalProperties"])
        expected = "schemas/memory-history-pilot-report.schema.json"
        self.assertEqual(expected, node["interfaces"]["memoryHistoryPilotReportSchema"])
        self.assertEqual(expected, node["memoryOperationsPlane"]["schemas"]["memoryHistoryPilotReport"])


if __name__ == "__main__":
    unittest.main()
