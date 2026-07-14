from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.agent_registry import AgentRegistryClient
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.provider_contract import build_provider_request
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests.test_avatar_executor import FakeHermes, PROFILE_ID, TOKEN as HERMES_TOKEN


REGISTRY_TOKEN = "registry-surface-token"
AGENT_ID = "agent-wisdom-editor"
ROLE = "card-advocate"
CAPABILITY = "story.evaluate"


def capability_contract() -> dict:
    return {
        "contract": "hapa.registry-business-capability.v1",
        "agent_id": AGENT_ID,
        "name": "Wisdom Editor",
        "owner": "writers-studio",
        "lifecycle": "active",
        "capabilities": [
            {
                "id": CAPABILITY,
                "version": "1.0.0",
                "description": "Evaluate bounded story material.",
                "required_permissions": [],
            }
        ],
        "endpoints": [],
        "supported_action_types": [CAPABILITY],
        "supported_artifact_types": ["card-evaluation"],
        "shell_refs": [],
    }


def agent_record() -> dict:
    return {
        "agent_id": AGENT_ID,
        "name": "Wisdom Editor",
        "created_at": 1,
        "updated_at": 2,
        "created_by": "fixture",
        "updated_by": "fixture",
        "avatar_name": "violet-quill",
        "avatar_status": "succeeded",
        "avatar_job_id": "avatar-job-1",
        "avatar_base_url": "http://127.0.0.1:8731",
        "avatar_error": None,
        "avatar_result_json": None,
        "business_capability_contract": capability_contract(),
    }


class FakeRegistry:
    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def reply(self, status: int, value: dict) -> None:
                body = json.dumps(value).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                if self.path == "/health":
                    self.reply(200, {"ok": True, "service": "hapa-agent-registry-node"})
                    return
                if self.headers.get("Authorization") != f"Bearer {REGISTRY_TOKEN}":
                    self.reply(401, {"ok": False, "error": "UNAUTHORIZED"})
                    return
                if self.path == "/v1/capabilities":
                    self.reply(200, {"ok": True, "service": "hapa-agent-registry-node", "api_version": "0.1.0"})
                elif self.path == "/v1/agents":
                    self.reply(200, {"ok": True, "agents": [agent_record()]})
                elif self.path == f"/v1/agents/{AGENT_ID}":
                    self.reply(200, {"ok": True, "agent": agent_record()})
                elif self.path == f"/v1/agents/{AGENT_ID}/business-capabilities":
                    self.reply(200, {"ok": True, "agent": capability_contract()})
                else:
                    self.reply(404, {"ok": False, "error": "NOT_FOUND"})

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


class AvatarExecutorSurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db_path = root / "studio.sqlite3"
        self.registry_token_file = root / "registry.token"
        self.registry_token_file.write_text(REGISTRY_TOKEN + "\n", encoding="utf-8")
        self.hermes_token_file = root / "hermes.token"
        self.hermes_token_file.write_text(HERMES_TOKEN + "\n", encoding="utf-8")
        self.environment = patch.dict(
            os.environ,
            {
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE": str(self.registry_token_file),
                "HAPA_WISDOM_STUDIO_HERMES_TOKEN": "",
                "HAPA_WISDOM_STUDIO_HERMES_TOKEN_FILE": str(self.hermes_token_file),
                "HAPA_WISDOM_STUDIO_QUIET": "1",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.writing = "Mara made a promise. Then the gate opened without cause."

    def start_studio(self, registry: FakeRegistry):
        client = AgentRegistryClient(
            registry.endpoint,
            token_file=self.registry_token_file,
            timeout=0.5,
        )
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="studio-token",
            agent_registry=client,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_address[1]}"

    @staticmethod
    def api(base: str, path: str, method: str = "GET", body: dict | None = None, *, raw: bool = False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": "Bearer studio-token"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = response.read()
            return (response.headers, payload.decode("utf-8")) if raw else json.loads(payload)

    @staticmethod
    def binding_body(endpoint: str) -> dict:
        return {
            "agentId": AGENT_ID,
            "role": ROLE,
            "profileId": PROFILE_ID,
            "endpoint": endpoint,
            "expectedModelId": PROFILE_ID,
            "capabilityId": CAPABILITY,
            "providerVersion": "0.17.0",
            "modelVersion": "fixture-model-2026-07-13",
            "registryEventSequence": 42,
            "allowedToolsets": [],
            "profileAttestation": {
                "dedicatedProfile": True,
                "noMcp": True,
                "pluginSuppression": "verified",
                "configurationDigest": digest_text("hardened-profile-v1"),
            },
            "actorId": "human:operator",
        }

    def provider_request(self, binding: dict) -> dict:
        return build_provider_request(
            mode="evaluate",
            context_packet={
                "schemaVersion": "hapa.writing-context-packet.v1",
                "projectId": None,
                "manuscriptVersionId": None,
                "evaluationUnitId": "unit-surface",
                "unitType": "scene",
                "developmentStage": "draft",
                "writing": self.writing,
                "intentStatement": "Clarify one local cause.",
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
                "claim": "Scene turns should have causal bridges.",
                "activationWhen": "A scene turn feels uncaused.",
                "evaluationProtocol": "Trace setup, turn, and consequence.",
                "evidenceToExtract": ["setup", "consequence"],
                "scoreAnchors": {"0": "No bridge.", "2": "One weak bridge.", "4": "Integrated bridges."},
                "compareAgainst": "Adjacent turns.",
                "boundedAdvice": "Clarify one bridge.",
                "successTest": "Readers identify the local cause.",
                "guardrails": ["Preserve ambiguity"],
            },
            registry_agent_id=AGENT_ID,
            role=ROLE,
            executor_profile_id=PROFILE_ID,
            registry_binding=binding["registryBinding"],
            accepted_head_digest=digest_text(self.writing),
            prompt_template={"id": "prompt:card", "version": "1.0.0", "digest": digest_text("prompt-v1")},
            tool_policy={"id": "policy:hermes", "version": "1.0.0", "digest": digest_text("policy-v1")},
            requester_actor_id="human:operator",
            allowed_tools=[],
            invocation_id="invocation-surface",
        )

    def invoke_cli(self, registry_endpoint: str, *args: str) -> dict:
        output = io.StringIO()
        with patch.dict(
            os.environ,
            {"HAPA_WISDOM_STUDIO_AGENT_REGISTRY_URL": registry_endpoint},
        ), redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(code, 0)
        return json.loads(output.getvalue())

    def test_authenticated_api_lifecycle_sse_readiness_and_cli_parity(self):
        with FakeRegistry() as registry, FakeHermes() as hermes:
            server, thread, base = self.start_studio(registry)
            try:
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    urllib.request.urlopen(base + "/v1/avatar-executor", timeout=3)
                self.assertEqual(denied.exception.code, 401)

                binding = self.api(
                    base,
                    "/v1/avatar-executor/bindings",
                    "POST",
                    self.binding_body(hermes.endpoint),
                )
                status = self.api(base, "/v1/avatar-executor?probe=true")
                readiness = self.api(base, "/v1/readiness?probe=true")
                started = self.api(
                    base,
                    "/v1/avatar-executor/jobs",
                    "POST",
                    {
                        "request": self.provider_request(binding),
                        "timeoutSeconds": 30,
                        "fallbackPolicy": "none",
                        "actorId": "human:operator",
                    },
                )
                completed = self.api(
                    base,
                    f"/v1/avatar-executor/jobs/{started['jobId']}/refresh",
                    "POST",
                    {},
                )
                replay = self.api(base, f"/v1/avatar-executor/jobs/{started['jobId']}/replay")
                headers, sse = self.api(
                    base,
                    f"/v1/avatar-executor/jobs/{started['jobId']}/events?format=sse",
                    raw=True,
                )
                api_history = self.api(
                    base,
                    f"/v1/avatar-executor/jobs/{started['jobId']}?history=true",
                )
                cli_bindings = self.invoke_cli(registry.endpoint, "avatar-executor", "bindings")
                cli_history = self.invoke_cli(
                    registry.endpoint,
                    "avatar-executor",
                    "show",
                    started["jobId"],
                    "--history",
                )
                cli_replay = self.invoke_cli(
                    registry.endpoint,
                    "avatar-executor",
                    "replay",
                    started["jobId"],
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

        self.assertEqual(binding["registryAgentId"], AGENT_ID)
        self.assertEqual(binding["role"], ROLE)
        self.assertEqual(binding["executor"]["profileId"], PROFILE_ID)
        self.assertTrue(status["available"])
        self.assertEqual(status["readyBindingCount"], 1)
        self.assertTrue(readiness["operations"]["avatarParticipation"]["available"])
        self.assertEqual(completed["state"], "completed")
        self.assertEqual(
            completed["sealedOutput"]["response"]["identity"]["registryAgentId"],
            AGENT_ID,
        )
        self.assertTrue(replay["valid"])
        self.assertIn("text/event-stream", headers.get("Content-Type"))
        self.assertEqual("no-store", headers.get("Cache-Control"))
        self.assertEqual("no-referrer", headers.get("Referrer-Policy"))
        self.assertEqual("DENY", headers.get("X-Frame-Options"))
        self.assertEqual("nosniff", headers.get("X-Content-Type-Options"))
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy"))
        self.assertIn("event: avatar-execution.completed", sse)
        self.assertEqual(cli_bindings["items"], [binding])
        self.assertEqual(cli_history, api_history)
        self.assertEqual(cli_replay, replay)


if __name__ == "__main__":
    unittest.main()
