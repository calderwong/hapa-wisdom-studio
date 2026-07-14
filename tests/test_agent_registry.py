from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.agent_registry import (
    AgentRegistryClient,
    AgentRegistryConfigError,
    validate_agent_registry_document,
    validate_agent_registry_list_document,
    validate_resolved_actor_document,
)


TOKEN = "local-registry-super-secret"
AGENT_ID = "agent-wisdom-editor"


def capability_contract(agent_id: str = AGENT_ID) -> dict:
    return {
        "contract": "hapa.registry-business-capability.v1",
        "agent_id": agent_id,
        "name": "Wisdom Editor",
        "owner": "writers-studio",
        "lifecycle": "active",
        "capabilities": [
            {
                "id": "story.evaluate",
                "version": "1.2.0",
                "description": "Evaluate bounded story material.",
                "required_permissions": [],
            },
            {
                "id": "story.rewrite.propose",
                "version": "1.0.0",
                "description": "Propose, but never accept, a revision.",
                "required_permissions": ["writing:discover"],
            },
        ],
        "endpoints": [
            {
                "id": "agent-card",
                "url": "http://127.0.0.1:8800/v1/agent-card",
                "method": "GET",
                "protocol": "http",
                "required_permissions": [],
            }
        ],
        "supported_action_types": ["story.evaluate", "story.rewrite.propose"],
        "supported_artifact_types": ["card-evaluation", "revision-proposal"],
        "shell_refs": [
            {
                "shell_id": "shell-wisdom-editor",
                "node_id": "hapa-wisdom-studio",
                "scope_key": "writing:local",
                "required_permissions": [],
            }
        ],
    }


def agent_record(agent_id: str = AGENT_ID) -> dict:
    return {
        "agent_id": agent_id,
        "name": "Wisdom Editor",
        "created_at": 1,
        "updated_at": 2,
        "created_by": "test",
        "updated_by": "test",
        "avatar_name": "violet-quill",
        "avatar_status": "succeeded",
        "avatar_job_id": "avatar-job-1",
        "avatar_base_url": "http://127.0.0.1:8731",
        "avatar_error": None,
        "avatar_result_json": None,
        "business_capability_contract": capability_contract(agent_id),
    }


class RegistryState:
    def __init__(self):
        self.private_field = False
        self.identity_mismatch = False
        self.requests: list[str] = []


class FakeRegistry:
    def __init__(self):
        self.state = RegistryState()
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

            def do_GET(self):  # noqa: N802
                state.requests.append(self.path)
                if self.path == "/health":
                    self.send_json(200, {"ok": True, "service": "hapa-agent-registry-node"})
                    return
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self.send_json(401, {"ok": False, "error": f"do-not-leak:{TOKEN}"})
                    return
                if self.path == "/v1/capabilities":
                    self.send_json(
                        200,
                        {"ok": True, "service": "hapa-agent-registry-node", "api_version": "0.1.0"},
                    )
                    return
                if self.path == "/v1/agents":
                    self.send_json(200, {"ok": True, "agents": [agent_record()]})
                    return
                if self.path == f"/v1/agents/{AGENT_ID}/business-capabilities":
                    contract = capability_contract("agent-other" if state.identity_mismatch else AGENT_ID)
                    if state.private_field:
                        contract["credential_token"] = TOKEN
                    self.send_json(200, {"ok": True, "agent": contract})
                    return
                if self.path == f"/v1/agents/{AGENT_ID}":
                    record = agent_record("agent-other" if state.identity_mismatch else AGENT_ID)
                    self.send_json(200, {"ok": True, "agent": record})
                    return
                self.send_json(404, {"ok": False, "error": "NOT_FOUND"})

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


class AgentRegistryClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.token_file = Path(self.temp.name) / "registry.token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")
        self.env = patch.dict(
            os.environ,
            {
                "TEST_HAPA_REGISTRY_TOKEN": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_ENABLED": "",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def client(self, endpoint: str, token_file: Path | None = None, *, enabled: bool = True) -> AgentRegistryClient:
        return AgentRegistryClient(
            endpoint,
            enabled=enabled,
            token_env="TEST_HAPA_REGISTRY_TOKEN",
            token_file=self.token_file if token_file is None else token_file,
            timeout=0.5,
        )

    def test_online_document_and_exact_id_resolution_are_secret_free(self):
        with FakeRegistry() as registry:
            client = self.client(registry.endpoint)
            status = client.document()
            actor = client.resolve(AGENT_ID, "Developmental Editor", ["story.evaluate"])

        self.assertEqual(status["status"], "online")
        self.assertEqual(status["registry"]["version"], "0.1.0")
        self.assertEqual(status["registry"]["contract"], "hapa.registry-business-capability.v1")
        self.assertEqual(status["auth"], {"configured": True, "source": "file"})
        self.assertTrue(actor["resolved"])
        self.assertEqual(actor["actorId"], AGENT_ID)
        self.assertEqual(actor["requestedAgentId"], AGENT_ID)
        self.assertEqual(actor["role"], "Developmental Editor")
        self.assertNotEqual(actor["actorId"], actor["role"])
        self.assertEqual(actor["allowedAuthorities"], ["discovery"])
        self.assertEqual(actor["authorityBoundary"], "capability-advertisement-only")
        self.assertEqual(actor["participationStatus"], "eligible-not-invoked")
        self.assertEqual(len(actor["registry"]["recordDigest"]), 64)
        serialized = json.dumps({"status": status, "actor": actor})
        self.assertNotIn(TOKEN, serialized)
        self.assertNotIn(str(self.token_file), serialized)
        validate_agent_registry_document(status)
        validate_resolved_actor_document(actor)

    def test_same_registry_actor_can_fill_a_separately_requested_logical_role(self):
        with FakeRegistry() as registry:
            client = self.client(registry.endpoint)
            critic = client.resolve(AGENT_ID, "Critic")
            continuity = client.resolve(AGENT_ID, "Continuity Sentinel")
        self.assertEqual(critic["actorId"], continuity["actorId"])
        self.assertEqual(critic["role"], "Critic")
        self.assertEqual(continuity["role"], "Continuity Sentinel")

    def test_capability_mismatch_preserves_discovery_evidence_but_denies_resolution(self):
        with FakeRegistry() as registry:
            actor = self.client(registry.endpoint).resolve(
                AGENT_ID,
                "Storyboard Artist",
                ["story.storyboard.generate"],
            )
        self.assertFalse(actor["resolved"])
        self.assertIsNone(actor["actorId"])
        self.assertEqual(actor["reason"]["code"], "registry_capability_mismatch")
        self.assertEqual(actor["missingCapabilities"], ["story.storyboard.generate"])
        self.assertEqual(actor["allowedAuthorities"], ["discovery"])
        self.assertEqual(actor["participationStatus"], "not-participating")
        self.assertEqual(len(actor["registry"]["recordDigest"]), 64)

    def test_role_template_without_agent_id_never_resolves_or_participates(self):
        with FakeRegistry() as registry:
            actor = self.client(registry.endpoint).resolve(None, "Line Editor", ["story.evaluate"])
        self.assertFalse(actor["resolved"])
        self.assertIsNone(actor["actorId"])
        self.assertEqual(actor["role"], "Line Editor")
        self.assertEqual(actor["reason"]["code"], "agent_id_required")
        self.assertEqual(actor["participationStatus"], "not-participating")

    def test_list_is_normalized_stable_and_discovery_only(self):
        with FakeRegistry() as registry:
            result = self.client(registry.endpoint).list()
        self.assertEqual(result["status"], "online")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["agents"][0]["actorId"], AGENT_ID)
        self.assertEqual(result["agents"][0]["allowedAuthorities"], ["discovery"])
        self.assertNotIn("endpoints", result["agents"][0])
        validate_agent_registry_list_document(result)

    def test_offline_registry_is_visible_and_never_falls_back_to_a_role(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        client = self.client(f"http://127.0.0.1:{port}")
        status = client.document()
        listing = client.list()
        actor = client.resolve(AGENT_ID, "Critic")
        self.assertEqual(status["status"], "offline")
        self.assertEqual(status["error"]["code"], "registry_offline")
        self.assertEqual(listing["status"], "offline")
        self.assertEqual(listing["agents"], [])
        self.assertFalse(actor["resolved"])
        self.assertIsNone(actor["actorId"])
        self.assertEqual(actor["reason"]["code"], "registry_offline")

    def test_missing_credentials_are_disabled_not_anonymous_or_online(self):
        with FakeRegistry() as registry:
            client = AgentRegistryClient(
                registry.endpoint,
                token_env="TEST_HAPA_REGISTRY_TOKEN",
                timeout=0.5,
            )
            status = client.document()
        self.assertEqual(status["status"], "disabled")
        self.assertTrue(status["enabled"])
        self.assertEqual(status["auth"], {"configured": False, "source": "none"})
        self.assertEqual(status["error"]["code"], "registry_credentials_missing")

    def test_private_or_malformed_registry_fields_are_rejected_without_echo(self):
        with FakeRegistry() as registry:
            registry.state.private_field = True
            actor = self.client(registry.endpoint).resolve(AGENT_ID, "Critic")
        self.assertFalse(actor["resolved"])
        self.assertEqual(actor["reason"]["code"], "registry_response_rejected")
        serialized = json.dumps(actor)
        self.assertNotIn(TOKEN, serialized)
        self.assertNotIn("credential_token", serialized)

    def test_exact_id_substitution_is_rejected(self):
        with FakeRegistry() as registry:
            registry.state.identity_mismatch = True
            actor = self.client(registry.endpoint).resolve(AGENT_ID, "Critic")
        self.assertFalse(actor["resolved"])
        self.assertIsNone(actor["actorId"])
        self.assertEqual(actor["reason"]["code"], "registry_response_rejected")

    def test_auth_errors_never_echo_the_supplied_secret(self):
        bad_file = Path(self.temp.name) / "bad.token"
        bad_secret = "wrong-but-still-sensitive"
        bad_file.write_text(bad_secret, encoding="utf-8")
        with FakeRegistry() as registry:
            status = self.client(registry.endpoint, bad_file).document()
        self.assertEqual(status["error"]["code"], "registry_auth_failed")
        self.assertNotIn(bad_secret, json.dumps(status))
        self.assertNotIn(TOKEN, json.dumps(status))

    def test_non_loopback_and_credential_shaped_urls_are_rejected(self):
        with self.assertRaises(AgentRegistryConfigError) as remote:
            AgentRegistryClient("https://example.com:8737", enabled=False)
        self.assertNotIn("example.com", str(remote.exception))
        secret = "url-secret"
        with self.assertRaises(AgentRegistryConfigError) as query:
            AgentRegistryClient(f"http://127.0.0.1:8737?token={secret}", enabled=False)
        self.assertNotIn(secret, str(query.exception))

    def test_resolution_inputs_reject_ambiguous_identity_and_capability_shapes(self):
        client = AgentRegistryClient("http://127.0.0.1:8737", enabled=False)
        with self.assertRaises(AgentRegistryConfigError):
            client.resolve(42, "Critic")  # type: ignore[arg-type]
        with self.assertRaises(AgentRegistryConfigError):
            client.resolve(AGENT_ID, "Critic", "story.evaluate")  # type: ignore[arg-type]

    def test_closed_validators_reject_extra_fields_and_false_participation(self):
        with FakeRegistry() as registry:
            actor = self.client(registry.endpoint).resolve(AGENT_ID, "Critic")
        actor["extra"] = True
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            validate_resolved_actor_document(actor)
        actor.pop("extra")
        actor["participationStatus"] = "participated"
        with self.assertRaisesRegex(ValueError, "unsupported"):
            validate_resolved_actor_document(actor)


if __name__ == "__main__":
    unittest.main()
