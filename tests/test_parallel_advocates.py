import copy
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.agent_registry import AgentRegistryClient
from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, json_dump, json_load
from hapa_wisdom_studio.parallel_advocates import (
    CouncilCancelToken,
    ParallelAdvocateCouncilConfigError,
    ParallelAdvocateCouncilError,
    ParallelCardAdvocateCouncil,
    _ReadOnlyWorkerDatabase,
    validate_parallel_advocate_council,
)
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class ParallelCardAdvocateCouncilTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "parallel-advocates.sqlite3"
        self.db = Database(self.db_path)
        CardCatalog(self.db).import_csv(CATALOG, "test")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Peer-Blind Council Harbor")
        self.story.ingest_text(
            self.project["id"],
            (
                "# Chapter One\n\n"
                "Mara made a promise before the rain. The gate opened without cause. "
                "Ivo kept watch from the wall, speaking in a spare and guarded voice.\n"
            ),
            "harbor.md",
        )
        self.packet = WisdomEngine(self.db).build_context_packet({
            "projectId": self.project["id"],
            "mode": "evaluate",
            "intentStatement": "Make the turn causal while preserving the spare voice.",
            "protectedInvariants": ["spare voice"],
        })
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.council = ParallelCardAdvocateCouncil(
            self.db,
            self.registry,
            allow_test_provider=True,
        )
        self.selections = [
            {"cardId": "NAR-009", "role": "primary"},
            {"cardId": "REV-023", "role": "companion"},
            {"cardId": "NAR-007", "role": "sentinel"},
        ]

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def execute(self, **overrides):
        arguments = {
            "context_packet": self.packet,
            "project_id": self.project["id"],
            "selections": self.selections,
            "analysis_run_id": "run-parallel-advocate-test",
            "requester_actor_id": "human:test",
            "timeout_seconds": 2.0,
        }
        arguments.update(overrides)
        return self.council.execute(**arguments)

    def protected_counts(self):
        counts = self.db.counts()
        return {
            key: counts[key]
            for key in (
                "analysis_runs", "card_run_records", "card_experiences",
                "revision_transactions", "proposals", "opportunity_tickets", "events",
            )
        }

    def test_three_provider_calls_actually_overlap_and_are_peer_blind(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result
        rendezvous = threading.Barrier(3)
        lock = threading.Lock()
        active = 0
        maximum_active = 0
        requests = []
        arrival_times = []

        def overlapping(request, model_id):
            nonlocal active, maximum_active
            with lock:
                active += 1
                maximum_active = max(maximum_active, active)
                requests.append(copy.deepcopy(request))
                arrival_times.append(time.monotonic())
            try:
                rendezvous.wait(timeout=1)
                time.sleep(0.02)
                return original(request, model_id)
            finally:
                with lock:
                    active -= 1

        baseline = self.protected_counts()
        with patch.object(adapter, "generate_result", side_effect=overlapping):
            report = self.execute()

        self.assertEqual("completed", report["state"])
        self.assertEqual("evaluate", report["request"]["mode"])
        self.assertEqual(3, maximum_active)
        self.assertLess(max(arrival_times) - min(arrival_times), 0.5)
        self.assertEqual(3, report["concurrency"]["observedMaximumConcurrentSeats"])
        self.assertTrue(report["seal"]["sealed"])
        self.assertTrue(report["seal"]["peerBlindnessAttested"])
        self.assertFalse(report["seal"]["partialResultsAccepted"])
        self.assertEqual(3, len(requests))
        self.assertEqual({"NAR-009", "REV-023", "NAR-007"}, {item["card"]["cardId"] for item in requests})
        for request in requests:
            self.assertEqual(1, len([request["card"]]))
            serialized = json_dump(request)
            self.assertNotIn("peerOutput", serialized)
            self.assertNotIn("advocateCouncil", serialized)
        for seat in report["seats"]:
            self.assertEqual("completed", seat["status"])
            self.assertEqual([seat["cardId"]], seat["peerBlindness"]["visibleCardIds"])
            self.assertEqual([], seat["peerBlindness"]["peerOutputDigestsVisible"])
            self.assertEqual("provider-model", seat["participant"]["participantType"])
            self.assertEqual("not-invoked", seat["participant"]["avatarParticipation"])
            self.assertIsNone(seat["participant"]["executorProof"])
            self.assertEqual("fake-test", seat["provider"]["providerId"])
            self.assertIsInstance(seat["durationMs"], int)
        records = report["cardRuns"]
        self.assertEqual(3, len({item["protocolRunId"] for item in records}))
        self.assertEqual(3, len({item["providerProvenance"]["invocationId"] for item in records}))
        self.assertEqual(3, len({item["providerProvenance"]["identity"]["executorSessionId"] for item in records}))
        # The executor phase is read/inference-only. Persistence belongs to the
        # analysis engine's one post-seal transaction.
        self.assertEqual(baseline, self.protected_counts())
        self.assertEqual(report, validate_parallel_advocate_council(report))

    def test_worker_database_is_hard_read_only(self):
        worker_db = _ReadOnlyWorkerDatabase(self.db_path)
        try:
            self.assertEqual(1, worker_db.connection.execute("PRAGMA query_only").fetchone()[0])
            self.assertIsNotNone(worker_db.one("SELECT id FROM projects WHERE id=?", (self.project["id"],)))
            with self.assertRaises(sqlite3.OperationalError):
                worker_db.connection.execute(
                    "INSERT OR REPLACE INTO metadata(key,value) VALUES('worker-write','forbidden')"
                )
        finally:
            worker_db.close()

    def test_one_failed_seat_publishes_no_partial_runs_or_seal(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def fail_one(request, model_id):
            result, runtime = original(request, model_id)
            if request["card"]["cardId"] == "REV-023":
                result.pop("successTest")
            return result, runtime

        baseline = self.protected_counts()
        with patch.object(adapter, "generate_result", side_effect=fail_one):
            report = self.execute()
        self.assertEqual("failed", report["state"])
        self.assertEqual(1, report["completion"]["failed"])
        self.assertEqual(2, report["completion"]["completed"])
        self.assertEqual([], report["cardRuns"])
        self.assertIsNone(report["seal"])
        self.assertFalse(report["completion"]["allCompleted"])
        self.assertEqual("advocate_council_seat_failed", report["councilFailure"]["code"])
        self.assertEqual(baseline, self.protected_counts())
        self.assertEqual(report, validate_parallel_advocate_council(report))

    def test_execute_error_document_keeps_single_seat_failure_visible(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def malformed(request, model_id):
            result, runtime = original(request, model_id)
            result.pop("successTest")
            return result, runtime

        with patch.object(adapter, "generate_result", side_effect=malformed):
            with self.assertRaises(ParallelAdvocateCouncilError) as caught:
                self.council.execute_or_raise(
                    context_packet=self.packet,
                    project_id=self.project["id"],
                    selections=[{"cardId": "NAR-009", "role": "primary"}],
                    analysis_run_id="run-visible-single-seat-error",
                    requester_actor_id="human:test",
                    timeout_seconds=1,
                )
        document = caught.exception.document()
        self.assertEqual("provider_contract_invalid", document["code"])
        self.assertEqual("failed", document["advocateCouncil"]["state"])
        self.assertEqual([], document["advocateCouncil"]["cardRuns"])
        self.assertIsNone(document["advocateCouncil"]["seal"])

    def test_timeout_rejects_late_provider_completion_and_never_changes_attempt(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result
        entered = threading.Event()
        release = threading.Event()
        late_finished = threading.Event()

        def slow_one(request, model_id):
            if request["card"]["cardId"] == "NAR-009":
                entered.set()
                release.wait(timeout=2)
                try:
                    return original(request, model_id)
                finally:
                    late_finished.set()
            return original(request, model_id)

        baseline = self.protected_counts()
        with patch.object(adapter, "generate_result", side_effect=slow_one):
            report = self.execute(timeout_seconds=0.08)
            self.assertTrue(entered.is_set())
            frozen = copy.deepcopy(report)
            release.set()
            self.assertTrue(late_finished.wait(timeout=2))
            time.sleep(0.03)

        self.assertEqual("timed-out", report["state"])
        self.assertGreaterEqual(report["completion"]["timedOut"], 1)
        self.assertEqual([], report["cardRuns"])
        self.assertIsNone(report["seal"])
        self.assertEqual("advocate_council_timeout", report["councilFailure"]["code"])
        self.assertEqual(frozen, report)
        self.assertEqual(baseline, self.protected_counts())
        self.assertEqual(report, validate_parallel_advocate_council(report))

    def test_cancel_rejects_all_late_outputs_without_claiming_remote_stop(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result
        all_entered = threading.Event()
        release = threading.Event()
        lock = threading.Lock()
        entered = 0
        exited = 0
        all_exited = threading.Event()

        def blocked(request, model_id):
            nonlocal entered, exited
            with lock:
                entered += 1
                if entered == 3:
                    all_entered.set()
            release.wait(timeout=2)
            try:
                return original(request, model_id)
            finally:
                with lock:
                    exited += 1
                    if exited == 3:
                        all_exited.set()

        token = CouncilCancelToken()
        baseline = self.protected_counts()

        def request_cancel():
            self.assertTrue(all_entered.wait(timeout=2))
            token.cancel(actor_id="human:director", reason="Stop this council before sealing.")

        canceller = threading.Thread(target=request_cancel)
        canceller.start()
        with patch.object(adapter, "generate_result", side_effect=blocked):
            report = self.execute(cancel_token=token)
            frozen = copy.deepcopy(report)
            release.set()
            self.assertTrue(all_exited.wait(timeout=2))
            time.sleep(0.03)
        canceller.join(timeout=2)

        self.assertEqual("cancelled", report["state"])
        self.assertEqual([], report["cardRuns"])
        self.assertIsNone(report["seal"])
        self.assertEqual("human:director", report["cancellation"]["actorId"])
        self.assertIn("remote stop is not claimed", json_dump(report))
        self.assertEqual(frozen, report)
        self.assertEqual(baseline, self.protected_counts())
        self.assertEqual(report, validate_parallel_advocate_council(report))

    def test_hard_three_card_and_unique_role_preflight(self):
        for selections in (
            [*self.selections, {"cardId": "NAR-002", "role": "companion"}],
            [self.selections[0], self.selections[0]],
            [{"cardId": "NAR-009", "role": "companion"}],
            [
                {"cardId": "NAR-009", "role": "primary"},
                {"cardId": "REV-023", "role": "primary"},
            ],
        ):
            with self.subTest(selections=selections):
                with self.assertRaises(ParallelAdvocateCouncilConfigError):
                    self.execute(selections=selections)

    def test_registry_discovery_never_upgrades_provider_model_to_avatar(self):
        resolution = AgentRegistryClient(enabled=False).resolve(
            "agent-card-advocate",
            "primary-card-advocate",
            ["story.evaluate"],
        )
        report = self.execute(selections=[{
            "cardId": "NAR-009",
            "role": "primary",
            "registryResolution": resolution,
        }])
        participant = report["seats"][0]["participant"]
        self.assertEqual(resolution, participant["registryResolution"])
        self.assertEqual("registry-unresolved-not-participating", participant["identityDisposition"])
        self.assertEqual("provider-model", participant["participantType"])
        self.assertEqual("not-invoked", participant["avatarParticipation"])
        self.assertIsNone(participant["executorProof"])

    def test_analysis_persists_all_seats_only_after_completed_council_seal(self):
        before = self.db.counts()
        result = WisdomEngine(
            self.db,
            self.registry,
            allow_test_provider=True,
        ).run({
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "verified-provider",
            "cardIds": ["NAR-009", "REV-023", "NAR-007"],
            "intentStatement": "Make the turn causal while preserving the spare voice.",
            "protectedInvariants": ["spare voice"],
        }, actor_id="human:council-integration")

        council = result["advocateCouncil"]
        self.assertEqual("completed", council["state"])
        self.assertTrue(council["seal"]["sealed"])
        self.assertEqual(council["cardRuns"], result["cardRuns"])
        self.assertEqual(before["analysis_runs"] + 1, self.db.counts()["analysis_runs"])
        self.assertEqual(before["card_run_records"] + 3, self.db.counts()["card_run_records"])
        self.assertEqual(before["card_experiences"] + 3, self.db.counts()["card_experiences"])
        self.assertEqual(before["revision_transactions"] + 1, self.db.counts()["revision_transactions"])
        self.assertEqual(before["proposals"] + 1, self.db.counts()["proposals"])
        stored = WisdomEngine(self.db).get_run(result["runId"])
        self.assertEqual(council, stored["output"]["advocateCouncil"])
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='analysis-run.completed' AND aggregate_id=?",
            (result["runId"],),
        )
        payload = json_load(event["payload_json"], {})
        self.assertEqual(council["councilId"], payload["advocateCouncilId"])
        self.assertEqual(council["recordDigest"], payload["advocateCouncilRecordDigest"])
        self.assertEqual(council["seal"]["sealDigest"], payload["advocateCouncilSealDigest"])

    def test_resealed_tampering_still_fails_contract_validation(self):
        report = self.execute()
        mutations = {
            "avatar-claim": lambda item: item["seats"][0]["participant"].update({
                "participantType": "avatar", "avatarParticipation": "invoked"
            }),
            "peer-output": lambda item: item["seats"][0]["peerBlindness"]["peerOutputDigestsVisible"].append("0" * 64),
            "partial-seal": lambda item: item["completion"].update({"failed": 1}),
            "record-removal": lambda item: item["cardRuns"].pop(),
            "provider-drift": lambda item: item["seats"][0]["provider"].update({"modelId": "other-model"}),
            "provenance-digest-drift": lambda item: item["seats"][0].update({"providerProvenanceDigest": "0" * 64}),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                changed = copy.deepcopy(report)
                mutate(changed)
                changed["recordDigest"] = digest_text(json_dump({
                    key: value for key, value in changed.items() if key != "recordDigest"
                }))
                with self.assertRaises(ParallelAdvocateCouncilConfigError):
                    validate_parallel_advocate_council(changed)

    def test_published_schemas_are_closed_and_manifestable(self):
        request_schema = json.loads((ROOT / "schemas" / "parallel-card-advocate-request.schema.json").read_text())
        council_schema = json.loads((ROOT / "schemas" / "parallel-card-advocate-council.schema.json").read_text())
        self.assertFalse(request_schema["additionalProperties"])
        self.assertEqual(3, request_schema["properties"]["maxCards"]["const"])
        self.assertEqual(3, request_schema["properties"]["seats"]["maxItems"])
        self.assertFalse(council_schema["additionalProperties"])
        self.assertFalse(council_schema["$defs"]["seatOutcome"]["additionalProperties"])
        self.assertEqual(0, council_schema["$defs"]["peerBlindness"]["properties"]["peerOutputDigestsVisible"]["maxItems"])


if __name__ == "__main__":
    unittest.main()
