from __future__ import annotations

import io
import json
import os
import socket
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
from hapa_wisdom_studio.analysis import DETERMINISTIC_ACTOR_ID, WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database, json_load
from hapa_wisdom_studio.server import CANONICAL_CARD_CATALOG_ID, WisdomHTTPServer


CATALOG = str(Path.home() / "Desktop" / "boba-tea-strum-set" / "hapa_card_catalog.csv")
TOKEN = "surface-registry-secret"
AGENT_ID = "agent-wisdom-editor"
ROLE = "continuity-sentinel"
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
                "version": "1.2.0",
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


class FakeAgentRegistry:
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
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self.reply(401, {"ok": False, "error": "UNAUTHORIZED"})
                    return
                if self.path == "/v1/capabilities":
                    self.reply(
                        200,
                        {"ok": True, "service": "hapa-agent-registry-node", "api_version": "0.1.0"},
                    )
                    return
                if self.path == "/v1/agents":
                    self.reply(200, {"ok": True, "agents": [agent_record()]})
                    return
                if self.path == f"/v1/agents/{AGENT_ID}":
                    self.reply(200, {"ok": True, "agent": agent_record()})
                    return
                if self.path == f"/v1/agents/{AGENT_ID}/business-capabilities":
                    self.reply(200, {"ok": True, "agent": capability_contract()})
                    return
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


class AgentRegistrySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "surface.sqlite3"
        self.token_file = self.root / "registry.token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")
        self.environment = patch.dict(
            os.environ,
            {
                "HAPA_AGENT_REGISTRY_TOKEN": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN": "",
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE": str(self.token_file),
                "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_ENABLED": "1",
                "HAPA_WISDOM_STUDIO_QUIET": "1",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def registry_client(self, endpoint: str, timeout: float = 0.5) -> AgentRegistryClient:
        return AgentRegistryClient(endpoint, token_file=self.token_file, timeout=timeout)

    def start_studio(self, registry_client: AgentRegistryClient) -> tuple[WisdomHTTPServer, threading.Thread, str]:
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="studio-test-token",
            agent_registry=registry_client,
            canonical_catalog_path=CATALOG,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, f"http://127.0.0.1:{server.server_address[1]}"

    @staticmethod
    def api(base: str, path: str, method: str = "GET", body: dict | None = None, *, auth: bool = True) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if auth:
            headers["Authorization"] = "Bearer studio-test-token"
        request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.loads(response.read())

    def invoke_cli(self, endpoint: str, *command: str) -> dict:
        output = io.StringIO()
        with patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_AGENT_REGISTRY_URL": endpoint}), redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def test_authenticated_api_status_list_and_exact_resolution(self):
        with FakeAgentRegistry() as registry:
            server, thread, base = self.start_studio(self.registry_client(registry.endpoint))
            try:
                for path in ("/v1/agent-registry", "/v1/agent-registry/agents"):
                    with self.assertRaises(urllib.error.HTTPError) as denied:
                        self.api(base, path, auth=False)
                    self.assertEqual(401, denied.exception.code)

                status = self.api(base, "/v1/agent-registry")
                listing = self.api(base, "/v1/agent-registry/agents")
                resolution = self.api(
                    base,
                    "/v1/agent-registry/resolve",
                    "POST",
                    {
                        "agentId": AGENT_ID,
                        "role": ROLE,
                        "requiredCapabilities": [CAPABILITY],
                    },
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

        self.assertEqual("online", status["status"])
        self.assertEqual("hapa.registry-business-capability.v1", status["registry"]["contract"])
        self.assertEqual([AGENT_ID], [item["actorId"] for item in listing["agents"]])
        self.assertTrue(resolution["resolved"])
        self.assertEqual(AGENT_ID, resolution["actorId"])
        self.assertEqual(ROLE, resolution["role"])
        self.assertNotEqual(resolution["actorId"], resolution["role"])
        self.assertEqual([CAPABILITY], resolution["requiredCapabilities"])
        self.assertEqual(["discovery"], resolution["allowedAuthorities"])
        self.assertEqual("eligible-not-invoked", resolution["participationStatus"])
        self.assertEqual("succeeded", resolution["avatar"]["status"])

    def test_cli_status_list_and_resolve_match_the_public_contract(self):
        with FakeAgentRegistry() as registry:
            status = self.invoke_cli(registry.endpoint, "agent-registry", "status")
            listing = self.invoke_cli(registry.endpoint, "agent-registry", "list")
            resolution = self.invoke_cli(
                registry.endpoint,
                "agent-registry",
                "resolve",
                AGENT_ID,
                "--role",
                ROLE,
                "--capability",
                CAPABILITY,
            )

        self.assertEqual("hapa.agent-registry-client.v1", status["schemaVersion"])
        self.assertEqual("hapa.agent-registry-list.v1", listing["schemaVersion"])
        self.assertEqual(1, listing["count"])
        self.assertEqual("hapa.resolved-actor.v1", resolution["schemaVersion"])
        self.assertEqual(AGENT_ID, resolution["actorId"])
        self.assertEqual(ROLE, resolution["role"])
        self.assertEqual(["discovery"], resolution["allowedAuthorities"])
        self.assertEqual("capability-advertisement-only", resolution["authorityBoundary"])
        self.assertEqual("eligible-not-invoked", resolution["participationStatus"])

    def test_run_persists_registry_identity_role_capability_and_authority_without_claiming_participation(self):
        with FakeAgentRegistry() as registry:
            server, thread, base = self.start_studio(self.registry_client(registry.endpoint))
            try:
                self.api(
                    base,
                    "/v1/cards/import",
                    "POST",
                    {"catalogId": CANONICAL_CARD_CATALOG_ID},
                )
                result = self.api(
                    base,
                    "/v1/runs",
                    "POST",
                    {
                        "actorId": "human:surface-test",
                        "mode": "evaluate",
                        "writing": "Mara crossed the harbor before dawn, but hid the broken compass from Ivo.",
                        "context": "The secret should create pressure without resolving Mara's motive.",
                        "intentStatement": "Preserve ambiguity while clarifying causal pressure.",
                        "protectedInvariants": ["Mara's motive remains ambiguous"],
                        "cardIds": ["NAR-002"],
                        "agentRoster": [
                            {
                                "actorId": "role-template:continuity-seat",
                                "registryAgentId": AGENT_ID,
                                "displayName": "Continuity Seat",
                                "role": ROLE,
                                "requiredCapabilities": [CAPABILITY],
                                "authority": "evaluate-only",
                            }
                        ],
                    },
                )
                stored = self.api(base, f"/v1/runs/{result['runId']}")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
            cli_stored = self.invoke_cli(registry.endpoint, "run-show", result["runId"])

        with Database(self.db_path) as db:
            event_row = db.one(
                "SELECT payload_json FROM events WHERE event_type=? AND aggregate_id=?",
                ("analysis-run.completed", result["runId"]),
            )
            experience_actors = [
                row["actor_id"]
                for row in db.all(
                    "SELECT actor_id FROM card_experiences WHERE run_id=? ORDER BY created_at",
                    (result["runId"],),
                )
            ]

        self.assertIsNotNone(stored)
        binding = stored["agent_roster"][0]
        self.assertEqual(binding, cli_stored["agent_roster"][0])
        self.assertEqual(AGENT_ID, binding["roleBinding"]["registryAgentId"])
        self.assertEqual("role-template:continuity-seat", binding["roleBinding"]["actorId"])
        resolution = binding["registryResolution"]
        self.assertTrue(resolution["resolved"])
        self.assertEqual(AGENT_ID, resolution["actorId"])
        self.assertEqual(ROLE, resolution["role"])
        self.assertEqual([CAPABILITY], resolution["requiredCapabilities"])
        self.assertEqual(["discovery"], resolution["allowedAuthorities"])
        self.assertEqual("eligible-not-invoked", resolution["participationStatus"])
        self.assertRegex(resolution["registry"]["recordDigest"], r"^[a-f0-9]{64}$")

        execution = stored["output"]["execution"]
        self.assertEqual([], execution["participants"])
        self.assertEqual("not-invoked", execution["avatarParticipation"])
        self.assertEqual("eligible-not-invoked", execution["actorResolutions"][0]["participationStatus"])
        self.assertEqual([DETERMINISTIC_ACTOR_ID], experience_actors)
        self.assertNotIn(AGENT_ID, experience_actors)
        event = json_load(event_row["payload_json"], {})
        self.assertEqual([AGENT_ID], event["resolvedEligibleActorIds"])
        self.assertEqual("not-invoked", event["avatarParticipation"])

    def test_offline_api_cli_and_run_remain_explicitly_unresolved(self):
        unused = socket.socket()
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
        unused.close()
        endpoint = f"http://127.0.0.1:{port}"
        offline_client = self.registry_client(endpoint, timeout=0.1)
        server, thread, base = self.start_studio(offline_client)
        try:
            api_status = self.api(base, "/v1/agent-registry")
            api_resolution = self.api(
                base,
                "/v1/agent-registry/resolve",
                "POST",
                {"agentId": AGENT_ID, "role": ROLE, "requiredCapabilities": [CAPABILITY]},
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
        cli_status = self.invoke_cli(endpoint, "agent-registry", "status")
        cli_resolution = self.invoke_cli(
            endpoint,
            "agent-registry",
            "resolve",
            AGENT_ID,
            "--role",
            ROLE,
            "--capability",
            CAPABILITY,
        )

        with Database(self.db_path) as db:
            CardCatalog(db).import_csv(CATALOG, "registry-offline-test")
            engine = WisdomEngine(db, agent_registry=offline_client)
            result = engine.run(
                {
                    "mode": "evaluate",
                    "writing": "Mara crossed the harbor before dawn.",
                    "cardIds": ["NAR-002"],
                    "agentRoster": [
                        {
                            "actorId": "role-template:offline-seat",
                            "registryAgentId": AGENT_ID,
                            "role": ROLE,
                            "requiredCapabilities": [CAPABILITY],
                        }
                    ],
                }
            )
            stored = engine.get_run(result["runId"])

        for status in (api_status, cli_status):
            self.assertEqual("offline", status["status"])
            self.assertEqual("registry_offline", status["error"]["code"])
        for resolution in (api_resolution, cli_resolution):
            self.assertFalse(resolution["resolved"])
            self.assertIsNone(resolution["actorId"])
            self.assertEqual([], resolution["allowedAuthorities"])
            self.assertEqual("not-participating", resolution["participationStatus"])
            self.assertEqual("registry_offline", resolution["reason"]["code"])
        stored_resolution = stored["agent_roster"][0]["registryResolution"]
        self.assertFalse(stored_resolution["resolved"])
        self.assertIsNone(stored_resolution["actorId"])
        self.assertEqual("not-participating", stored_resolution["participationStatus"])
        self.assertEqual([], stored["output"]["execution"]["participants"])
        self.assertEqual("not-invoked", stored["output"]["execution"]["avatarParticipation"])


if __name__ == "__main__":
    unittest.main()
