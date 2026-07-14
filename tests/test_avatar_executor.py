from __future__ import annotations

import copy
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.avatar_executor import (
    AvatarExecutorConfigError,
    AvatarExecutorError,
    HermesAvatarExecutor,
    MAX_SSE_EVENT_BYTES,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.provider_contract import build_provider_request


TOKEN = "hermes-loopback-test-token"
AGENT_ID = "agent-wisdom-editor"
PROFILE_ID = "wisdom-writer"
CAPABILITY_ID = "story.evaluate"


def resolved_actor(*, resolved: bool = True) -> dict:
    return {
        "schemaVersion": "hapa.resolved-actor.v1",
        "requestedAgentId": AGENT_ID,
        "resolved": resolved,
        "actorId": AGENT_ID if resolved else None,
        "role": "card-advocate",
        "displayName": "Wisdom Editor",
        "registry": {
            "endpoint": "http://127.0.0.1:8737",
            "service": "hapa-agent-registry-node",
            "version": "0.1.0",
            "contract": "hapa.registry-business-capability.v1",
            "checkedAt": "2026-07-13T08:00:00Z",
            "recordDigest": digest_text("registry-record-v1") if resolved else None,
        },
        "avatar": {"status": "succeeded", "name": "violet-quill"},
        "publicCapabilities": [
            {
                "id": CAPABILITY_ID,
                "version": "1.0.0",
                "description": "Evaluate bounded story material.",
                "requiredPermissions": [],
            }
        ] if resolved else [],
        "actionTypes": [CAPABILITY_ID] if resolved else [],
        "artifactTypes": ["card-evaluation"] if resolved else [],
        "requiredCapabilities": [CAPABILITY_ID],
        "missingCapabilities": [] if resolved else [CAPABILITY_ID],
        "allowedAuthorities": ["discovery"] if resolved else [],
        "authorityBoundary": "capability-advertisement-only",
        "participationStatus": "eligible-not-invoked" if resolved else "not-participating",
        "reason": None if resolved else {
            "code": "registry_offline",
            "message": "Registry identity is unavailable.",
        },
    }


def raw_result(*, quote: str = "Mara made a promise.") -> dict:
    return {
        "applicable": True,
        "applicabilityRationale": "The visible source contains a promise and a subsequent turn.",
        "evidence": [{"quote": quote}],
        "counterevidence": [],
        "score": {
            "value": 2,
            "rationale": "One local bridge is visible, while the wider scene remains outside scope.",
            "comparison": "The visible turn remains weaker than a fully motivated adjacent turn.",
        },
        "confidence": 0.72,
        "diagnosis": "The gate turn needs one source-supported causal bridge.",
        "alternativeExplanations": ["The bridge may appear outside this bounded unit."],
        "action": {"kind": "revision-proposal", "summary": "Add one bounded causal bridge."},
        "preserve": ["spare voice"],
        "preserveNote": "Keep the spare voice and the wider mystery.",
        "successTest": {
            "method": "blind comparison",
            "criterion": "Readers identify the local cause without added exposition.",
        },
        "guardrailChecks": [
            {"guardrailIndex": 0, "status": "pass", "rationale": "Only the local bridge changes."}
        ],
    }


class HermesState:
    def __init__(self):
        self.model = PROFILE_ID
        self.status = "completed"
        self.output = json.dumps(raw_result())
        self.session_id = "session_fixture"
        self.toolsets: list[dict] = []
        self.tool_events: list[str] = []
        self.event_payloads: list[dict] | None = None
        self.calls: list[dict] = []
        self.approvals: list[str] = []
        self.stops = 0


class FakeHermes:
    def __init__(self):
        self.state = HermesState()
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def send_json(self, status: int, value: dict) -> None:
                body = json.dumps(value).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def authorized(self) -> bool:
                if self.headers.get("Authorization") == f"Bearer {TOKEN}":
                    return True
                self.send_json(401, {"error": {"message": "invalid key"}})
                return False

            def do_GET(self):  # noqa: N802
                state.calls.append({"method": "GET", "path": self.path})
                if self.path == "/health":
                    self.send_json(200, {"status": "ok", "platform": "hermes-agent", "version": "0.17.0"})
                    return
                if not self.authorized():
                    return
                if self.path == "/v1/capabilities":
                    self.send_json(200, {
                        "object": "hermes.api_server.capabilities",
                        "platform": "hermes-agent",
                        "model": state.model,
                        "auth": {"type": "bearer", "required": True},
                        "runtime": {"mode": "server_agent", "tool_execution": "server"},
                        "features": {
                            "run_submission": True,
                            "run_status": True,
                            "run_events_sse": True,
                            "run_stop": True,
                            "run_approval_response": True,
                            "approval_events": True,
                        },
                        "endpoints": {},
                    })
                    return
                if self.path == "/v1/models":
                    self.send_json(200, {"object": "list", "data": [{"id": state.model}]})
                    return
                if self.path == "/v1/toolsets":
                    self.send_json(200, {"object": "list", "platform": "api_server", "data": state.toolsets})
                    return
                if self.path == "/v1/runs/run_fixture":
                    payload = {
                        "object": "hermes.run",
                        "run_id": "run_fixture",
                        "status": state.status,
                        "session_id": state.session_id,
                        "model": state.model,
                    }
                    if state.status == "completed":
                        payload.update({"output": state.output, "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}})
                    elif state.status == "failed":
                        payload["error"] = "fixture failed"
                    self.send_json(200, payload)
                    return
                if self.path == "/v1/runs/run_fixture/events":
                    events = state.event_payloads if state.event_payloads is not None else [
                            {
                                "event": "reasoning.available",
                                "run_id": "run_fixture",
                                "timestamp": 1,
                                "text": "private chain of thought must not persist",
                            },
                            *[
                                {"event": "tool.started", "run_id": "run_fixture", "timestamp": 2, "tool": tool}
                                for tool in state.tool_events
                            ],
                            {
                                "event": "approval.request" if state.status == "waiting_for_approval" else "run.completed",
                                "run_id": "run_fixture",
                                "timestamp": 3,
                            },
                        ]
                    body = "".join(f"data: {json.dumps(item)}\n\n" for item in events).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_json(404, {"error": {"message": "not found"}})

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                state.calls.append({"method": "POST", "path": self.path, "body": body})
                if not self.authorized():
                    return
                if self.path == "/v1/runs":
                    self.send_json(202, {"run_id": "run_fixture", "status": "started"})
                    return
                if self.path == "/v1/runs/run_fixture/approval":
                    state.approvals.append(body.get("choice"))
                    state.status = "running"
                    self.send_json(200, {
                        "object": "hermes.run.approval_response",
                        "run_id": "run_fixture",
                        "choice": body.get("choice"),
                        "resolved": 1,
                    })
                    return
                if self.path == "/v1/runs/run_fixture/stop":
                    state.stops += 1
                    state.status = "cancelled"
                    self.send_json(200, {"run_id": "run_fixture", "status": "stopping"})
                    return
                self.send_json(404, {"error": {"message": "not found"}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()


class AvatarExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.token_file = Path(self.temp.name) / "hermes.token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")
        self.env = patch.dict(os.environ, {"TEST_HERMES_TOKEN": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.writing = "Mara made a promise. Then the gate opened without cause."

    @staticmethod
    def attestation() -> dict:
        return {
            "dedicatedProfile": True,
            "noMcp": True,
            "pluginSuppression": "verified",
            "configurationDigest": digest_text("hardened-hermes-config-v1"),
        }

    def executor(self) -> HermesAvatarExecutor:
        return HermesAvatarExecutor(
            self.db,
            token_env="TEST_HERMES_TOKEN",
            token_file=self.token_file,
            http_timeout=1.0,
        )

    def binding(self, executor: HermesAvatarExecutor, endpoint: str, **options) -> dict:
        return executor.create_binding(
            resolved_actor(),
            profile_id=PROFILE_ID,
            endpoint=endpoint,
            expected_model_id=PROFILE_ID,
            capability_id=CAPABILITY_ID,
            provider_version="0.17.0",
            model_version="fixture-model-2026-07-13",
            registry_event_sequence=42,
            profile_attestation=self.attestation(),
            **options,
        )

    def request(
        self,
        binding: dict,
        *,
        allowed_tools: list[dict] | None = None,
        invocation_id: str = "invocation-hermes-test",
    ) -> dict:
        return build_provider_request(
            mode="evaluate",
            context_packet={
                "schemaVersion": "hapa.writing-context-packet.v1",
                "projectId": None,
                "manuscriptVersionId": None,
                "evaluationUnitId": "unit-test",
                "unitType": "scene",
                "developmentStage": "draft",
                "writing": self.writing,
                "intentStatement": "Make the local turn causal while preserving ambiguity.",
                "protectedInvariants": ["spare voice"],
                "changeBudget": "local",
                "truthLabels": {
                    "sourceText": ["writing"],
                    "authorIntent": ["intentStatement", "protectedInvariants"],
                    "readerObservation": [],
                    "agentInference": [],
                    "canonFact": [],
                    "hypothesis": [],
                },
            },
            card={
                "cardId": "NAR-009",
                "cardRevisionId": "revision-test",
                "role": "primary",
                "claim": "Scene turns should have source-supported causal bridges.",
                "activationWhen": "A scene turn feels uncaused.",
                "evaluationProtocol": "Trace setup, turn, and consequence through source spans.",
                "evidenceToExtract": ["causal setup", "consequence"],
                "scoreAnchors": {
                    "0": "No causal bridge is present.",
                    "2": "One bridge exists but remains weak or local.",
                    "4": "Multiple integrated bridges create clear consequence.",
                },
                "compareAgainst": "Adjacent turns in the same scene.",
                "boundedAdvice": "Clarify one causal bridge.",
                "successTest": "Readers identify why the gate opens.",
                "guardrails": ["Preserve ambiguity"],
            },
            registry_agent_id=AGENT_ID,
            role="card-advocate",
            executor_profile_id=PROFILE_ID,
            registry_binding=binding["registryBinding"],
            accepted_head_digest=digest_text(self.writing),
            prompt_template={"id": "prompt:card-evaluator", "version": "1.0.0", "digest": digest_text("prompt-v1")},
            tool_policy={"id": "policy:hermes-readonly", "version": "1.0.0", "digest": digest_text("policy-v1")},
            requester_actor_id="human:test",
            allowed_tools=allowed_tools or [],
            invocation_id=invocation_id,
        )

    def test_completed_run_is_sealed_with_identity_session_and_append_only_lineage(self):
        with FakeHermes() as hermes:
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(self.request(binding), actor_id="human:test")
            completed = executor.refresh(started["jobId"])

        self.assertEqual(started["state"], "running")
        self.assertEqual(completed["state"], "completed")
        self.assertEqual(completed["binding"]["registryAgentId"], AGENT_ID)
        self.assertEqual(completed["binding"]["role"], "card-advocate")
        self.assertEqual(completed["binding"]["executor"]["profileId"], PROFILE_ID)
        response = completed["sealedOutput"]["response"]
        self.assertEqual(response["identity"]["registryAgentId"], AGENT_ID)
        self.assertEqual(response["identity"]["executorSessionId"], "session_fixture")
        self.assertEqual(response["executionProvenance"]["providerId"], "hermes-agent")
        self.assertFalse(response["authority"]["acceptedHeadWritePerformed"])
        self.assertFalse(response["authority"]["externalMutationPerformed"])
        self.assertEqual(executor.replay(completed["jobId"])["valid"], True)
        self.assertTrue(any(call["path"] == "/v1/runs" for call in hermes.state.calls))
        authority = executor.tool_authority.list(
            action="external-mutation", decision="allow"
        )
        self.assertEqual(1, authority["count"])
        self.assertTrue(authority["items"][0]["humanAuthorization"]["oneTime"])
        self.assertIsNotNone(authority["items"][0]["exactTarget"]["externalNodeId"])
        self.assertFalse(authority["items"][0]["bodyPersisted"])
        submitted = next(call["body"] for call in hermes.state.calls if call["path"] == "/v1/runs")
        self.assertEqual(submitted["model"], PROFILE_ID)
        self.assertTrue(submitted["session_id"].startswith("hws_"))
        self.assertNotIn("private chain of thought", json.dumps(completed))
        reasoning = next(
            event for event in completed["events"]
            if event["eventType"] == "avatar-execution.remote.reasoning.available"
        )
        self.assertFalse(reasoning["payload"]["remoteEvent"]["contentPersisted"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE avatar_execution_outputs SET sealed_by='tamper' WHERE job_id=?",
                (completed["jobId"],),
            )

    def test_unsafe_or_unattested_profile_bindings_fail_closed(self):
        executor = self.executor()
        with self.assertRaises(AvatarExecutorConfigError):
            executor.create_binding(
                resolved_actor(),
                profile_id=PROFILE_ID,
                endpoint="https://example.com:8642",
                expected_model_id=PROFILE_ID,
                capability_id=CAPABILITY_ID,
                provider_version="0.17.0",
                model_version="fixture-v1",
                profile_attestation=self.attestation(),
            )
        with FakeHermes() as hermes:
            with self.assertRaisesRegex(AvatarExecutorError, "attestation"):
                executor.create_binding(
                    resolved_actor(),
                    profile_id=PROFILE_ID,
                    endpoint=hermes.endpoint,
                    expected_model_id=PROFILE_ID,
                    capability_id=CAPABILITY_ID,
                    provider_version="0.17.0",
                    model_version="fixture-v1",
                )
            with self.assertRaisesRegex(AvatarExecutorError, "read-only"):
                self.binding(executor, hermes.endpoint, allowed_toolsets=["terminal"])
            with self.assertRaisesRegex(AvatarExecutorError, "exact eligible Registry"):
                executor.create_binding(
                    resolved_actor(resolved=False),
                    profile_id=PROFILE_ID,
                    endpoint=hermes.endpoint,
                    expected_model_id=PROFILE_ID,
                    capability_id=CAPABILITY_ID,
                    provider_version="0.17.0",
                    model_version="fixture-v1",
                    profile_attestation=self.attestation(),
                )

    def test_runtime_profile_or_tool_authority_mismatch_never_invokes_avatar(self):
        with FakeHermes() as hermes:
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            hermes.state.model = "different-profile"
            with self.assertRaisesRegex(AvatarExecutorError, "explicitly bound"):
                executor.start(self.request(binding, invocation_id="invocation-profile-mismatch"))
            self.assertFalse(any(call["path"] == "/v1/runs" for call in hermes.state.calls))

        with FakeHermes() as hermes:
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            hermes.state.toolsets = [{"name": "terminal", "enabled": True, "configured": True, "tools": ["terminal"]}]
            with self.assertRaisesRegex(AvatarExecutorError, "outside this role"):
                executor.start(self.request(binding, invocation_id="invocation-tool-mismatch"))
            self.assertFalse(any(call["path"] == "/v1/runs" for call in hermes.state.calls))

    def test_nonhuman_external_start_is_denied_audited_and_never_posts_run(self):
        with FakeHermes() as hermes:
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            with self.assertRaises(AvatarExecutorError) as raised:
                executor.start(
                    self.request(binding, invocation_id="invocation-authority-denied"),
                    actor_id="agent:writer",
                )
            self.assertEqual("avatar_tool_authority_denied", raised.exception.code)
            self.assertEqual([], hermes.state.calls)
            audit = executor.tool_authority.list(
                action="external-mutation", decision="deny"
            )
            self.assertEqual(1, audit["count"])
            self.assertEqual("avatar-execution", audit["items"][0]["scope"])
            self.assertFalse(audit["items"][0]["bodyPersisted"])

    def test_binding_mutations_are_exact_proposals_and_nonhuman_denials_do_not_append(self):
        with FakeHermes() as hermes:
            executor = self.executor()
            with self.assertRaises(AvatarExecutorError) as denied:
                self.binding(
                    executor,
                    hermes.endpoint,
                    actor_id="agent:binding-spoof",
                )
            self.assertEqual("avatar_tool_authority_denied", denied.exception.code)
            self.assertEqual([], executor.list_bindings())

            binding = self.binding(executor, hermes.endpoint)
            disabled = executor.disable_binding(
                binding["registryAgentId"],
                binding["role"],
                actor_id="human:binding-reviewer",
            )
            self.assertEqual("disabled", disabled["status"])
            audit = executor.tool_authority.list(action="propose")
            self.assertEqual(3, audit["count"])
            self.assertEqual(
                {"bind", "disable"},
                {item["exactTarget"]["operation"] for item in audit["items"]},
            )
            self.assertEqual(
                1,
                sum(item["decision"] == "deny" for item in audit["items"]),
            )
            self.assertTrue(all(not item["bodyPersisted"] for item in audit["items"]))

    def test_missing_token_and_offline_runtime_are_visible_without_fallback(self):
        with FakeHermes() as hermes:
            executor = HermesAvatarExecutor(
                self.db,
                token_env="TEST_HERMES_TOKEN",
                token_file=None,
                http_timeout=0.3,
            )
            binding = self.binding(executor, hermes.endpoint)
            with self.assertRaisesRegex(AvatarExecutorError, "token"):
                executor.start(self.request(binding), fallback_policy="explicit-only")
            row = self.db.one("SELECT id FROM avatar_execution_jobs ORDER BY created_at DESC LIMIT 1")
            failed = executor.get_job(row["id"], include_events=True)
            self.assertEqual(failed["state"], "failed")
            self.assertEqual(failed["fallbackPolicy"], "explicit-only")
            self.assertFalse(any(event["payload"].get("fallbackExecuted") for event in failed["events"]))

    def test_approval_is_human_bounded_and_persistent_scope_is_forbidden(self):
        with FakeHermes() as hermes:
            hermes.state.status = "waiting_for_approval"
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(self.request(binding))
            executor.ingest_events(started["jobId"])
            waiting = executor.get_job(started["jobId"])
            self.assertEqual(waiting["state"], "waiting-for-approval")
            with self.assertRaisesRegex(AvatarExecutorError, "persistent"):
                executor.approve(started["jobId"], "always")
            resumed = executor.approve(started["jobId"], "once", actor_id="human:reviewer")
            self.assertEqual(resumed["state"], "running")
            self.assertEqual(hermes.state.approvals, ["once"])
            approval = next(event for event in resumed["events"] if event["eventType"] == "avatar-execution.approval-responded")
            self.assertFalse(approval["payload"]["persistent"])

    def test_cancel_and_timeout_call_stop_without_claiming_completion(self):
        with FakeHermes() as hermes:
            hermes.state.status = "running"
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(self.request(binding))
            cancelling = executor.cancel(started["jobId"])
            self.assertEqual(cancelling["state"], "cancel-requested")
            cancelled = executor.refresh(started["jobId"])
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertEqual(hermes.state.stops, 1)
            self.assertIsNone(cancelled["sealedOutput"])

        with FakeHermes() as hermes:
            hermes.state.status = "running"
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(
                self.request(binding, invocation_id="invocation-timeout-test"),
                timeout_seconds=1,
            )
            future = datetime.now(timezone.utc) + timedelta(minutes=5)
            with patch("hapa_wisdom_studio.avatar_executor.utc_now", return_value=future.isoformat().replace("+00:00", "Z")):
                timed_out = executor.refresh(
                    started["jobId"], actor_id="human:timeout-reviewer"
                )
            self.assertEqual(timed_out["state"], "timed-out")
            self.assertIsNone(timed_out["sealedOutput"])
            self.assertEqual(hermes.state.stops, 1)
            timeout_authority = executor.tool_authority.list(
                actor_id="human:timeout-reviewer",
                action="external-mutation",
            )
            self.assertEqual(1, timeout_authority["count"])
            self.assertEqual(
                "cancel", timeout_authority["items"][0]["exactTarget"]["operation"]
            )

    def test_malformed_or_fabricated_output_is_recorded_as_rejected_not_participation(self):
        with FakeHermes() as hermes:
            hermes.state.output = json.dumps(raw_result(quote="This quote was fabricated."))
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(self.request(binding))
            with self.assertRaises(AvatarExecutorError):
                executor.refresh(started["jobId"])
            rejected = executor.get_job(started["jobId"], include_events=True)
            self.assertEqual(rejected["state"], "failed")
            self.assertIsNone(rejected["sealedOutput"])
            self.assertEqual(
                rejected["events"][-1]["payload"]["avatarParticipation"],
                "invoked-output-rejected",
            )

    def test_unexpected_tool_event_is_cancelled_and_persisted_only_as_body_free_receipt(self):
        with FakeHermes() as hermes:
            hermes.state.tool_events = ["terminal"]
            executor = self.executor()
            binding = self.binding(executor, hermes.endpoint)
            started = executor.start(
                self.request(binding, invocation_id="invocation-unexpected-tool")
            )
            with self.assertRaises(AvatarExecutorError) as caught:
                executor.refresh(started["jobId"], actor_id="human:security-reviewer")
            self.assertEqual("hermes_remote_event_rejected", caught.exception.code)
            rejected = executor.get_job(started["jobId"], include_events=True)

        self.assertEqual("failed", rejected["state"])
        self.assertIsNone(rejected["sealedOutput"])
        self.assertEqual(1, hermes.state.stops)
        self.assertFalse(any(
            event["eventType"] == "avatar-execution.remote.tool.started"
            for event in rejected["events"]
        ))
        receipt = next(
            event["payload"] for event in rejected["events"]
            if event["eventType"] == "avatar-execution.remote-event-rejected"
        )
        self.assertEqual("unauthorized-tool-event", receipt["violation"]["reasonCode"])
        self.assertFalse(receipt["violation"]["bodyPersisted"])
        self.assertEqual("unknown", receipt["violation"]["priorRemoteSideEffectsStatus"])
        self.assertEqual("authorized-stop-confirmed", receipt["violation"]["stopDisposition"])
        self.assertTrue(receipt["violation"]["stopConfirmed"])
        self.assertNotIn("terminal", json.dumps(receipt))
        cancel_audit = executor.tool_authority.list(
            actor_id="human:security-reviewer",
            action="external-mutation",
        )
        self.assertEqual(1, cancel_audit["count"])
        self.assertEqual("cancel", cancel_audit["items"][0]["exactTarget"]["operation"])

    def test_secret_unknown_and_oversized_remote_events_become_digest_only_receipts(self):
        cases = [
            (
                "private-field",
                [{"event": "run.completed", "run_id": "run_fixture", "timestamp": 3, "api_key": "EVENT-SECRET-SENTINEL"}],
            ),
            (
                "event-type-unknown",
                [{"event": "run.telemetry", "run_id": "run_fixture", "timestamp": 3, "message": "unknown-body-sentinel"}],
            ),
            (
                "event-too-large",
                [{"event": "reasoning.available", "run_id": "run_fixture", "timestamp": 3, "text": "X" * MAX_SSE_EVENT_BYTES}],
            ),
        ]
        for index, (reason_code, events) in enumerate(cases):
            with self.subTest(reason_code=reason_code), FakeHermes() as hermes:
                hermes.state.event_payloads = events
                executor = self.executor()
                binding = self.binding(executor, hermes.endpoint)
                started = executor.start(
                    self.request(binding, invocation_id=f"invocation-event-violation-{index}")
                )
                with self.assertRaises(AvatarExecutorError) as caught:
                    executor.refresh(started["jobId"], actor_id="human:security-reviewer")
                self.assertEqual("hermes_remote_event_rejected", caught.exception.code)
                rejected = executor.get_job(started["jobId"], include_events=True)
                receipt = next(
                    event["payload"] for event in rejected["events"]
                    if event["eventType"] == "avatar-execution.remote-event-rejected"
                )
                serialized = json.dumps(rejected)
                self.assertEqual("failed", rejected["state"])
                self.assertEqual(reason_code, receipt["violation"]["reasonCode"])
                self.assertFalse(receipt["violation"]["bodyPersisted"])
                self.assertRegex(receipt["violation"]["remoteEventDigest"], r"^[a-f0-9]{64}$")
                self.assertNotIn("EVENT-SECRET-SENTINEL", serialized)
                self.assertNotIn("unknown-body-sentinel", serialized)
                self.assertNotIn("remoteEvent", receipt)
                self.assertEqual(1, hermes.state.stops)


if __name__ == "__main__":
    unittest.main()
