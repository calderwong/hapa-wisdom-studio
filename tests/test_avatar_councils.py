from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.avatar_councils import AvatarCouncilError, AvatarCouncilStore
from hapa_wisdom_studio.avatar_executor import HermesAvatarExecutor
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.provider_contract import build_provider_request


WRITING = "Mara made a promise. Then the gate opened without cause."
CAPABILITY_ID = "story.evaluate"


def resolved_actor(index: int) -> dict:
    actor_id = f"agent-wisdom-editor-{index}"
    return {
        "schemaVersion": "hapa.resolved-actor.v1",
        "requestedAgentId": actor_id,
        "resolved": True,
        "actorId": actor_id,
        "role": "card-advocate",
        "displayName": f"Wisdom Editor {index}",
        "registry": {
            "endpoint": "http://127.0.0.1:8737",
            "service": "hapa-agent-registry-node",
            "version": "0.1.0",
            "contract": "hapa.registry-business-capability.v1",
            "checkedAt": "2026-07-13T08:00:00Z",
            "recordDigest": digest_text(f"registry-record-{index}"),
        },
        "avatar": {"status": "succeeded", "name": f"quill-{index}"},
        "publicCapabilities": [
            {
                "id": CAPABILITY_ID,
                "version": "1.0.0",
                "description": "Evaluate bounded story material.",
                "requiredPermissions": [],
            }
        ],
        "actionTypes": [CAPABILITY_ID],
        "artifactTypes": ["card-evaluation"],
        "requiredCapabilities": [CAPABILITY_ID],
        "missingCapabilities": [],
        "allowedAuthorities": ["discovery"],
        "authorityBoundary": "capability-advertisement-only",
        "participationStatus": "eligible-not-invoked",
        "reason": None,
    }


def model_result(index: int, *, failed: bool = False) -> dict:
    return {
        "applicable": not failed,
        "applicabilityRationale": "The visible source contains a promise and an uncaused turn.",
        "evidence": [{"quote": "Mara made a promise."}],
        "counterevidence": [],
        "score": {
            "value": (0, 2, 4)[index - 1],
            "rationale": f"Seat {index} applies its Card's exact score anchor.",
            "comparison": "The visible turn is compared with its adjacent setup.",
        },
        "confidence": 0.6 + index / 10,
        "diagnosis": f"Seat {index} identifies a distinct bounded diagnosis.",
        "alternativeExplanations": ["The bridge may appear outside this unit."],
        "action": {
            "kind": ("recommendation", "revision-proposal", "storyboard-proposal")[index - 1],
            "summary": f"Seat {index} proposes one bounded response.",
        },
        "preserve": ["spare voice"],
        "preserveNote": "Keep the spare voice and wider mystery.",
        "successTest": {
            "method": "blind comparison",
            "criterion": f"Readers can test seat {index}'s local claim.",
        },
        "guardrailChecks": [
            {
                "guardrailIndex": 0,
                "status": "risk" if index == 3 else "pass",
                "rationale": "The bounded proposal keeps the protected voice visible.",
            }
        ],
    }


class MemoryHermesClient:
    """In-memory fake lifecycle: no network listener, credential, token, or file."""

    def __init__(self, profile_id: str, index: int, *, state: str = "completed"):
        self.profile_id = profile_id
        self.index = index
        self.state = state
        self.run_id = f"fake-run-{index}"
        self.session_id = f"fake-session-{index}"

    @staticmethod
    def auth_document() -> dict:
        return {"configured": True, "source": "synthetic-test-client"}

    def request(self, method: str, path: str, *, body=None, accept="application/json", timeout=None, raw=False):
        if method == "GET" and path == "/health":
            return {"status": "ok", "platform": "fake-hermes-contract", "version": "0.17.0-test"}
        if method == "GET" and path == "/v1/capabilities":
            return {
                "model": self.profile_id,
                "features": {
                    "run_submission": True,
                    "run_status": True,
                    "run_events_sse": True,
                    "run_stop": True,
                    "run_approval_response": True,
                    "approval_events": True,
                },
            }
        if method == "GET" and path == "/v1/models":
            return {"data": [{"id": self.profile_id}]}
        if method == "GET" and path == "/v1/toolsets":
            return {"data": []}
        if method == "POST" and path == "/v1/runs":
            return {"run_id": self.run_id, "status": "started"}
        if method == "GET" and path == f"/v1/runs/{self.run_id}/events" and raw:
            event_name = "run.completed" if self.state == "completed" else "run.failed"
            event = {"event": event_name, "run_id": self.run_id, "timestamp": self.index}
            return {"status": 200, "headers": {}, "body": f"data: {json.dumps(event)}\n\n"}
        if method == "GET" and path == f"/v1/runs/{self.run_id}":
            response = {
                "run_id": self.run_id,
                "status": self.state,
                "session_id": self.session_id,
                "model": self.profile_id,
            }
            if self.state == "completed":
                response["output"] = json.dumps(model_result(self.index))
            return response
        raise AssertionError(f"unexpected fake Hermes request: {method} {path}")


class MemoryHermesExecutor(HermesAvatarExecutor):
    def __init__(self, db: Database, clients: dict[str, MemoryHermesClient]):
        self.clients = clients
        super().__init__(db)

    def _client(self, binding):
        return self.clients[binding["profileId"]]


class AvatarCouncilTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.clients = {
            f"wisdom-profile-{index}": MemoryHermesClient(f"wisdom-profile-{index}", index)
            for index in range(1, 5)
        }
        self.executor = MemoryHermesExecutor(self.db, self.clients)
        self.store = AvatarCouncilStore(self.db, executor=self.executor)

    @staticmethod
    def attestation(index: int) -> dict:
        return {
            "dedicatedProfile": True,
            "noMcp": True,
            "pluginSuppression": "verified",
            "configurationDigest": digest_text(f"fake-hardened-profile-{index}"),
        }

    def binding(self, index: int) -> dict:
        profile = f"wisdom-profile-{index}"
        return self.executor.create_binding(
            resolved_actor(index),
            profile_id=profile,
            endpoint=f"http://127.0.0.1:{9100 + index}",
            expected_model_id=profile,
            capability_id=CAPABILITY_ID,
            provider_version="0.17.0-test",
            model_version=f"synthetic-model-{index}",
            registry_event_sequence=index,
            profile_attestation=self.attestation(index),
            actor_id="human:test",
        )

    def request(self, index: int, role: str, binding: dict) -> dict:
        return build_provider_request(
            mode="evaluate",
            context_packet={
                "schemaVersion": "hapa.writing-context-packet.v1",
                "projectId": None,
                "manuscriptVersionId": None,
                "evaluationUnitId": "unit-avatar-council-test",
                "unitType": "scene",
                "developmentStage": "draft",
                "writing": WRITING,
                "intentStatement": "Clarify one local cause while preserving ambiguity.",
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
                "cardId": f"NAR-00{index}",
                "cardRevisionId": f"card-revision-{index}",
                "role": role,
                "claim": f"Card {index} tests one bounded narrative claim.",
                "activationWhen": "A local story turn needs evaluation.",
                "evaluationProtocol": "Trace setup, turn, and consequence through exact source evidence.",
                "evidenceToExtract": ["setup", "consequence"],
                "scoreAnchors": {
                    "0": "No usable bridge is present.",
                    "2": "One local bridge remains incomplete.",
                    "4": "The bridge is integrated and testable.",
                },
                "compareAgainst": "Adjacent turns in the same scene.",
                "boundedAdvice": "Propose one bounded response.",
                "successTest": "Readers identify the local cause.",
                "guardrails": ["Preserve ambiguity"],
            },
            registry_agent_id=f"agent-wisdom-editor-{index}",
            role="card-advocate",
            executor_profile_id=f"wisdom-profile-{index}",
            registry_binding=binding["registryBinding"],
            accepted_head_digest=digest_text(WRITING),
            prompt_template={"id": "prompt:avatar-council", "version": "1.0.0", "digest": digest_text("avatar-council-prompt")},
            tool_policy={"id": "policy:avatar-readonly", "version": "1.0.0", "digest": digest_text("avatar-council-policy")},
            requester_actor_id="human:test",
            allowed_tools=[],
            invocation_id=f"avatar-council-invocation-{index}",
        )

    def completed_jobs(self, count: int = 3) -> list[str]:
        roles = ("primary", "companion", "sentinel")
        jobs = []
        for index in range(1, count + 1):
            binding = self.binding(index)
            started = self.executor.start(
                self.request(index, roles[index - 1], binding),
                actor_id="human:test",
            )
            completed = self.executor.refresh(started["jobId"], actor_id="human:test")
            self.assertEqual("completed", completed["state"])
            jobs.append(started["jobId"])
        return jobs

    def test_three_fake_lifecycle_seats_expose_observable_roster_dissent_and_independent_seals(self):
        jobs = self.completed_jobs()
        created = self.store.create(jobs, actor_id="human:test")
        sealed = self.store.seal(created["councilId"], actor_id="human:test")

        self.assertEqual("completed", sealed["state"])
        self.assertEqual(3, sealed["seatCount"])
        self.assertTrue(sealed["completion"]["allVerifiedExecuted"])
        self.assertTrue(sealed["independentOutputSeals"])
        self.assertTrue(sealed["roleSeparation"]["uniqueRegistryActors"])
        self.assertTrue(sealed["dissent"]["present"])
        self.assertEqual("complete", sealed["dissent"]["state"])
        self.assertEqual(3, len(sealed["dissent"]["positions"]))
        self.assertIn("score", {item["dimension"] for item in sealed["dissent"]["differences"]})
        self.assertTrue(sealed["seal"]["independentOutputSeals"])
        self.assertFalse(sealed["seal"]["partialResultsAccepted"])
        self.assertEqual(3, len(set(sealed["seal"]["orderedResponseDigests"])))
        for index, seat in enumerate(sealed["seats"], start=1):
            self.assertEqual(f"agent-wisdom-editor-{index}", seat["participant"]["actorId"])
            self.assertEqual("card-advocate", seat["participant"]["logicalRole"])
            self.assertEqual("hermes-agent", seat["provider"]["providerId"])
            self.assertEqual(CAPABILITY_ID, seat["capability"]["id"])
            self.assertEqual("completed", seat["status"])
            self.assertGreaterEqual(seat["durationMs"], 0)
            self.assertEqual("verified-executed", seat["participant"]["avatarParticipation"])
            self.assertTrue(seat["toolAuthority"]["valid"])
            self.assertTrue(seat["independentOutputSeal"]["valid"])
            self.assertIsNotNone(seat["sealedResult"]["result"])
        self.assertTrue(self.store.replay(sealed["councilId"])["valid"])
        self.assertEqual(sealed, self.store.list()["items"][0])

    def test_failed_seat_and_partial_dissent_remain_visible_but_cannot_be_sealed(self):
        jobs = self.completed_jobs(2)
        self.clients["wisdom-profile-3"].state = "failed"
        binding = self.binding(3)
        started = self.executor.start(
            self.request(3, "sentinel", binding),
            actor_id="human:test",
        )
        failed = self.executor.refresh(started["jobId"], actor_id="human:test")
        self.assertEqual("failed", failed["state"])
        jobs.append(started["jobId"])

        council = self.store.create(jobs, actor_id="human:test")
        self.assertEqual("failed", council["state"])
        self.assertTrue(council["terminal"])
        self.assertEqual(2, council["completion"]["verifiedExecuted"])
        self.assertEqual(1, council["completion"]["failed"])
        self.assertEqual("partial-visible-no-verdict", council["dissent"]["state"])
        self.assertEqual(2, len(council["dissent"]["positions"]))
        self.assertFalse(council["dissent"]["partialResultsAccepted"])
        self.assertEqual([council["seats"][2]["seatId"]], council["councilFailure"]["seatIds"])
        self.assertIsNotNone(council["seats"][2]["failure"])
        self.assertIsNone(council["seal"])
        with self.assertRaisesRegex(AvatarCouncilError, "every independent Avatar seat"):
            self.store.seal(council["councilId"], actor_id="human:test")

    def test_three_card_maximum_actor_role_and_execution_separation_fail_before_council_write(self):
        jobs = self.completed_jobs()
        with self.assertRaisesRegex(AvatarCouncilError, "one to three"):
            self.store.create([*jobs, "avatarjob-fourth"], actor_id="human:test")
        with self.assertRaisesRegex(AvatarCouncilError, "distinct executor job"):
            self.store.create([jobs[0], jobs[0]], actor_id="human:test")

        binding = self.executor.get_binding("agent-wisdom-editor-1", "card-advocate")
        repeated_actor_request = self.request(1, "companion", binding)
        repeated_actor_request["invocationId"] = "avatar-council-invocation-repeated-actor"
        repeated_actor_request["card"]["cardId"] = "NAR-099"
        repeated_actor_request["card"]["cardRevisionId"] = "card-revision-duplicate-actor"
        repeated_actor = self.executor.start(repeated_actor_request, actor_id="human:test")
        repeated_actor = self.executor.refresh(repeated_actor["jobId"], actor_id="human:test")
        with self.assertRaisesRegex(AvatarCouncilError, "distinct Registry actors"):
            self.store.create([jobs[0], repeated_actor["jobId"]], actor_id="human:test")

    def test_tool_authority_must_allow_each_start_and_council_create_and_seal(self):
        binding = self.binding(1)
        with self.assertRaises(Exception):
            self.executor.start(
                self.request(1, "primary", binding),
                actor_id="agent:untrusted",
            )
        failed_job = self.db.one(
            "SELECT id FROM avatar_execution_jobs ORDER BY created_at DESC LIMIT 1"
        )["id"]
        council = self.store.create([failed_job], actor_id="human:test")
        self.assertFalse(council["seats"][0]["toolAuthority"]["valid"])
        self.assertEqual("missing-or-invalid", council["seats"][0]["toolAuthority"]["decision"])
        self.assertFalse(council["toolAuthority"]["allSeatStartsAllowed"])
        self.assertFalse(council["completion"]["allVerifiedExecuted"])
        with self.assertRaises(AvatarCouncilError):
            self.store.seal(council["councilId"], actor_id="human:test")

        binding_two = self.binding(2)
        started_two = self.executor.start(
            self.request(2, "primary", binding_two), actor_id="human:test"
        )
        completed_two = self.executor.refresh(started_two["jobId"], actor_id="human:test")
        with self.assertRaisesRegex(AvatarCouncilError, "Tool Authority denied"):
            self.store.create([completed_two["jobId"]], actor_id="agent:untrusted")
        allowed = self.store.create([completed_two["jobId"]], actor_id="human:test")
        with self.assertRaisesRegex(AvatarCouncilError, "Tool Authority denied"):
            self.store.seal(allowed["councilId"], actor_id="agent:untrusted")
        sealed = self.store.seal(allowed["councilId"], actor_id="human:test")
        audits = self.executor.tool_authority.list(action="propose", decision="allow")
        operations = {item["exactTarget"]["operation"] for item in audits["items"]}
        self.assertTrue({"create", "revise"}.issubset(operations))
        self.assertIsNotNone(sealed["toolAuthority"]["createRecordId"])

    def test_council_and_seal_are_append_only_and_exact_create_is_idempotent(self):
        jobs = self.completed_jobs(1)
        first = self.store.create(jobs, actor_id="human:test")
        second = self.store.create(jobs, actor_id="human:test")
        self.assertEqual(first["councilId"], second["councilId"])
        sealed = self.store.seal(first["councilId"], actor_id="human:test")
        replayed = self.store.seal(first["councilId"], actor_id="human:test")
        self.assertEqual(sealed["seal"], replayed["seal"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE avatar_councils SET requested_by='tamper' WHERE id=?",
                (first["councilId"],),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE avatar_council_seals SET sealed_by='tamper' WHERE council_id=?",
                (first["councilId"],),
            )

    def test_published_contracts_are_closed_and_match_runtime_top_level_documents(self):
        root = Path(__file__).resolve().parents[1]
        names = [
            "avatar-council-create-request",
            "avatar-council-seal-request",
            "avatar-council",
            "avatar-council-list",
            "avatar-council-replay",
        ]
        schemas = {
            name: json.loads((root / "schemas" / f"{name}.schema.json").read_text())
            for name in names
        }
        for schema in schemas.values():
            self.assertEqual("object", schema["type"])
            self.assertFalse(schema["additionalProperties"])
        jobs = self.completed_jobs(1)
        council = self.store.seal(
            self.store.create(jobs, actor_id="human:test")["councilId"],
            actor_id="human:test",
        )
        listed = self.store.list()
        replay = self.store.replay(council["councilId"])
        self.assertEqual(set(schemas["avatar-council"]["required"]), set(council))
        self.assertEqual(set(schemas["avatar-council-list"]["required"]), set(listed))
        self.assertEqual(set(schemas["avatar-council-replay"]["required"]), set(replay))


if __name__ == "__main__":
    unittest.main()
