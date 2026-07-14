import copy
import io
import json
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.card_protocol import (
    CARD_EXECUTOR_ID,
    CardProtocolError,
    CardProtocolExecutor,
    validate_card_protocol_run,
)
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.providers import ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class CardProtocolExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "card-protocol.sqlite3"
        self.db = Database(self.db_path)
        CardCatalog(self.db).import_csv(CATALOG, "test")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Card Protocol Harbor")
        self.story.ingest_text(
            self.project["id"],
            "# Chapter One\n\nMara made a promise. Then the gate opened without cause. Ivo kept watch from the wall.\n",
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
        self.executor = CardProtocolExecutor(self.db, self.registry)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def execute(self):
        return self.executor.execute(
            context_packet=self.packet,
            project_id=self.project["id"],
            card_id="NAR-009",
            role="primary",
            requester_actor_id="human:test",
            allow_test=True,
        )

    def test_seals_exact_card_protocol_score_guardrails_and_provenance(self):
        record = self.execute()
        self.assertEqual("hapa.card-protocol-run.v1", record["schemaVersion"])
        self.assertEqual(CARD_EXECUTOR_ID, record["advocateId"])
        self.assertEqual("provider-model", record["participantType"])
        self.assertEqual("not-invoked", record["avatarParticipation"])
        self.assertEqual(
            record["protocolSnapshot"]["scoreAnchors"][str(record["anchoredScore"]["value"])],
            record["anchoredScore"]["anchorText"],
        )
        self.assertEqual(
            record["protocolSnapshot"]["guardrails"],
            [item["guardrail"] for item in record["guardrailChecks"]],
        )
        self.assertEqual(record["evaluationUnitId"], record["action"]["target"])
        self.assertEqual("verified-exact-source", record["sourceValidation"]["status"])
        self.assertEqual("fake-test", record["providerId"])
        self.assertEqual("synthetic-test", record["truthStatus"])
        self.assertEqual(record, validate_card_protocol_run(record))

    def test_schema_is_strict_and_record_digest_detects_mutation(self):
        schema = json.loads((ROOT / "schemas" / "card-protocol-run.schema.json").read_text())
        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["$defs"]["protocolSnapshot"]["additionalProperties"])
        changed = copy.deepcopy(self.execute())
        changed["diagnosis"] = "Tampered after seal."
        with self.assertRaisesRegex(CardProtocolError, "digest"):
            validate_card_protocol_run(changed)

    def test_resealed_tampering_still_fails_every_sealed_truth_invariant(self):
        original = self.execute()

        def reseal(record):
            record["recordDigest"] = digest_text(json_dump({key: value for key, value in record.items() if key != "recordDigest"}))
            return record

        mutations = {
            "false-avatar": lambda item: item.update({
                "advocateId": "role-template:fake-avatar",
                "participantType": "avatar",
                "avatarParticipation": "invoked",
            }),
            "fabricated-quote-digest": lambda item: item["evidence"][0].update({"quoteDigest": "0" * 64}),
            "nested-extra-field": lambda item: item["protocolSnapshot"].update({"bypass": True}),
            "anchor-count-mismatch": lambda item: item["sourceValidation"].update({"anchorCount": 99}),
            "source-digest-mismatch": lambda item: item["sourceValidation"].update({"evaluationUnitDigest": "1" * 64}),
            "snapshot-card-mismatch": lambda item: item["protocolSnapshot"].update({"cardId": "NAR-FAKE"}),
            "action-summary-mismatch": lambda item: item.update({"oneBoundedAction": "Different hidden action"}),
            "provider-mismatch": lambda item: item.update({"providerId": "other-provider"}),
            "verification-version-mismatch": lambda item: item["providerProvenance"]["verification"].update({"modelVersion": "fixture-drift-v2"}),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                changed = copy.deepcopy(original)
                mutate(changed)
                with self.assertRaises(CardProtocolError):
                    validate_card_protocol_run(reseal(changed))

        changed = copy.deepcopy(original)
        execution = changed["providerProvenance"]["executionProvenance"]
        execution["startedAt"] = "not-a-date"
        execution["completedAt"] = "also-not-a-date"
        provenance = changed["providerProvenance"]
        response = {
            "schemaVersion": provenance["responseSchemaVersion"],
            "invocationId": provenance["invocationId"],
            "status": "completed",
            "identity": provenance["identity"],
            "baseState": provenance["baseState"],
            "executionProvenance": execution,
            "result": {
                "applicable": changed["applicable"],
                "applicabilityRationale": changed["applicabilityRationale"],
                "evidence": changed["evidence"],
                "counterevidence": changed["counterevidence"],
                "score": changed["anchoredScore"],
                "confidence": changed["confidence"],
                "diagnosis": changed["diagnosis"],
                "alternativeExplanations": changed["alternativeExplanations"],
                "action": changed["action"],
                "preserve": changed["preserve"],
                "preserveNote": changed["preserveNote"],
                "successTest": changed["successTest"],
                "guardrailChecks": changed["guardrailChecks"],
            },
            "authority": {
                "outputDisposition": "proposal-only",
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
            },
        }
        changed["providerResponseDigest"] = digest_text(json_dump(response))
        with self.assertRaisesRegex(CardProtocolError, "date-time"):
            validate_card_protocol_run(reseal(changed))

    def test_unverified_mismatched_and_production_fake_selection_fail_closed(self):
        self.registry.probes.clear()
        with self.assertRaises(ProviderRuntimeError) as unverified:
            self.executor.execute(
                context_packet=self.packet,
                project_id=self.project["id"],
                card_id="NAR-009",
                allow_test=True,
            )
        self.assertEqual("provider_verification_required", unverified.exception.code)
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.registry.probes["fake-test"]["modelId"] = "other-model"
        with self.assertRaises(ProviderRuntimeError) as mismatch:
            self.executor.execute(
                context_packet=self.packet,
                project_id=self.project["id"],
                card_id="NAR-009",
                allow_test=True,
            )
        self.assertEqual("provider_verification_mismatch", mismatch.exception.code)
        self.registry.probes["fake-test"]["modelId"] = "fake-structured-v1"
        with self.assertRaises(ProviderRuntimeError) as production:
            self.executor.execute(
                context_packet=self.packet,
                project_id=self.project["id"],
                card_id="NAR-009",
            )
        self.assertEqual("provider_not_production_eligible", production.exception.code)
        self.assertEqual(0, self.db.counts()["card_run_records"])

    def test_fabricated_provider_quote_fails_at_contract_boundary(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def fabricated(request, model_id):
            result, runtime = original(request, model_id)
            result["evidence"][0]["startOffset"] += 1
            result["evidence"][0]["endOffset"] += 1
            return result, runtime

        with patch.object(adapter, "generate_result", side_effect=fabricated):
            with self.assertRaises(ProviderRuntimeError) as caught:
                self.execute()
        self.assertEqual("provider_contract_invalid", caught.exception.code)
        self.assertEqual(0, self.db.counts()["card_run_records"])

    def test_accepted_head_change_during_inference_fails_before_seal(self):
        original = self.registry.invoke

        def advance_head(*args, **kwargs):
            result = original(*args, **kwargs)
            self.story.ingest_text(
                self.project["id"],
                "# Chapter One\n\nThe author advanced the accepted head while inference was running.\n",
                "advanced.md",
            )
            return result

        with patch.object(self.registry, "invoke", side_effect=advance_head):
            with self.assertRaisesRegex(CardProtocolError, "current accepted manuscript"):
                self.execute()
        self.assertEqual(0, self.db.counts()["analysis_runs"])
        self.assertEqual(0, self.db.counts()["card_run_records"])

    def test_artifact_drift_or_expired_probe_after_inference_leaves_zero_writes(self):
        adapter = self.registry.adapters["fake-test"]
        original_generate = adapter.generate_result
        engine = WisdomEngine(self.db, self.registry, allow_test_provider=True)
        request = {
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "verified-provider",
            "cardIds": ["NAR-009"],
        }
        protected_counts = (
            "analysis_runs", "card_run_records", "card_experiences", "revision_transactions",
            "proposals", "opportunity_tickets", "events",
        )
        baseline = self.db.counts()

        def drifted(request, model_id):
            result, runtime = original_generate(request, model_id)
            return result, {**runtime, "modelVersion": "fixture-drift-v2"}

        with patch.object(adapter, "generate_result", side_effect=drifted):
            with self.assertRaises(ProviderRuntimeError) as drift:
                engine.run(request, actor_id="human:artifact-drift")
        self.assertEqual("provider_verification_mismatch", drift.exception.code)
        for key in protected_counts:
            self.assertEqual(baseline[key], self.db.counts()[key], key)

        original_invoke = self.registry.invoke

        def expire_after_inference(*args, **kwargs):
            invocation = original_invoke(*args, **kwargs)
            self.registry.probes["fake-test"]["expiresAt"] = "2000-01-01T00:00:00Z"
            return invocation

        with patch.object(self.registry, "invoke", side_effect=expire_after_inference):
            with self.assertRaises(ProviderRuntimeError) as expired:
                engine.run(request, actor_id="human:expired-canary")
        self.assertEqual("provider_verification_mismatch", expired.exception.code)
        for key in protected_counts:
            self.assertEqual(baseline[key], self.db.counts()[key], key)

    def test_engine_seals_atomically_and_api_cli_return_identical_records(self):
        engine = WisdomEngine(self.db, self.registry, allow_test_provider=True)
        result = engine.run({
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "verified-provider",
            "cardIds": ["NAR-009"],
            "intentStatement": "Make the turn causal while preserving the spare voice.",
            "protectedInvariants": ["spare voice"],
        }, actor_id="human:test")
        self.assertTrue(result["execution"]["semantic"])
        self.assertEqual("fake-test", result["execution"]["providerId"])
        self.assertEqual([], result["execution"]["participants"])
        self.assertEqual("not-invoked", result["execution"]["avatarParticipation"])
        self.assertEqual(1, self.db.counts()["analysis_runs"])
        self.assertEqual(1, self.db.counts()["card_run_records"])
        self.assertEqual(result["cardRuns"], engine.get_run(result["runId"])["cardRuns"])

        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "run-show", result["runId"]])
        self.assertEqual(0, code)
        cli_record = json.loads(output.getvalue())["cardRuns"]

        server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token="test-token")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_address[1]}/v1/runs/{result['runId']}",
                headers={"Authorization": "Bearer test-token"},
            )
            with urllib.request.urlopen(request, timeout=4) as response:
                api_record = json.loads(response.read())["cardRuns"]
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)
        self.assertEqual(result["cardRuns"], cli_record)
        self.assertEqual(result["cardRuns"], api_record)

        row = self.db.one("SELECT id FROM card_run_records WHERE run_id=?", (result["runId"],))
        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute("UPDATE card_run_records SET role='sentinel' WHERE id=?", (row["id"],))
        self.db.connection.rollback()
        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute("DELETE FROM card_run_records WHERE id=?", (row["id"],))
        self.db.connection.rollback()

    def test_second_card_failure_leaves_zero_run_experience_or_proposal_writes(self):
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result
        calls = 0

        def fail_second(request, model_id):
            nonlocal calls
            calls += 1
            result, runtime = original(request, model_id)
            if calls == 2:
                result.pop("successTest")
            return result, runtime

        engine = WisdomEngine(self.db, self.registry, allow_test_provider=True)
        before = self.db.counts()
        with patch.object(adapter, "generate_result", side_effect=fail_second):
            with self.assertRaises(ProviderRuntimeError):
                engine.run({
                    "projectId": self.project["id"],
                    "mode": "evaluate",
                    "executionPath": "verified-provider",
                    "cardIds": ["NAR-009", "REV-023"],
                }, actor_id="human:test")
        after = self.db.counts()
        for key in ("analysis_runs", "card_run_records", "card_experiences", "revision_transactions", "proposals"):
            self.assertEqual(before[key], after[key], key)

    def test_authenticated_runs_api_uses_the_same_verified_executor(self):
        # Promote only this in-memory fixture instance so the production gate and
        # complete API path can be tested without making fake-test selectable in
        # shipped configuration.
        adapter = self.registry.adapters["fake-test"]
        adapter.test_only = False
        adapter.production_eligible = True
        self.registry.set_selection("fake-test", "fake-structured-v1")
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db_path, token="test-token", provider_registry=self.registry
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
            with urllib.request.urlopen(urllib.request.Request(base + "/v1/readiness", headers=headers), timeout=4) as response:
                readiness = json.loads(response.read())
            self.assertTrue(readiness["operations"]["cardReasoning"]["available"])
            body = json.dumps({
                "projectId": self.project["id"],
                "mode": "evaluate",
                "executionPath": "verified-provider",
                "cardIds": ["NAR-009"],
                "actorId": "human:api-test",
            }).encode()
            request = urllib.request.Request(base + "/v1/runs", data=body, method="POST", headers=headers)
            with urllib.request.urlopen(request, timeout=4) as response:
                created = json.loads(response.read())
            self.assertEqual("hapa.card-protocol-run.v1", created["cardRuns"][0]["schemaVersion"])
            self.assertEqual("fake-test", created["execution"]["providerId"])
            get = urllib.request.Request(base + f"/v1/runs/{created['runId']}", headers=headers)
            with urllib.request.urlopen(get, timeout=4) as response:
                stored = json.loads(response.read())
            self.assertEqual(created["cardRuns"], stored["cardRuns"])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_golden_scene_card_evidence_ambiguity_and_voice_guardrails(self):
        fixture_root = ROOT / "tests" / "fixtures" / "golden_narratives" / "short_scene"
        text = (fixture_root / "source.md").read_text(encoding="utf-8")
        expected = json.loads((fixture_root / "expected.json").read_text(encoding="utf-8"))
        project = self.story.create_project("Third Bell Golden")
        self.story.ingest_text(project["id"], text, "third-bell.md")
        anchors = expected["anchors"]
        oracle = {item["cardId"]: item for item in expected["cardEvidence"]}
        adapter = self.registry.adapters["fake-test"]
        original = adapter.generate_result

        def anchor(anchor_id):
            item = anchors[anchor_id]
            return {
                "quote": item["quote"],
                "quoteDigest": item["quoteSha256"],
                "startOffset": item["start"],
                "endOffset": item["end"],
                "sourceDigest": expected["source"]["sha256"],
                "truthStatus": "source-text",
            }

        def golden_result(request, model_id):
            result, runtime = original(request, model_id)
            card_id = request["card"]["cardId"]
            finding = oracle[card_id]
            result["evidence"] = [anchor(item) for item in finding["anchorIds"]]
            result["applicabilityRationale"] = finding["expectedFinding"]
            result["diagnosis"] = finding["expectedFinding"]
            score = 2 if finding["polarity"] == "ambiguous" else 4
            result["score"] = {
                "value": score,
                "anchorText": request["card"]["scoreAnchors"][str(score)],
                "rationale": finding["expectedFinding"],
                "comparison": request["card"]["compareAgainst"],
            }
            result["action"]["target"] = request["contextPacket"]["evaluationUnitId"]
            result["guardrailChecks"] = [
                {"guardrail": item, "status": "pass", "rationale": "The proposal preserves this Card guardrail."}
                for item in request["card"]["guardrails"]
            ]
            if card_id == "NAR-007":
                result["alternativeExplanations"] = finding["ambiguity"]["mustPreserve"] and [
                    "Nyra recognizes a signal",
                    "Nyra independently decides to open the gate",
                    "Tomas's reaction influences her",
                ]
                result["preserveNote"] = "Preserve the unresolved cause of the gate opening."
            elif card_id == "REV-023":
                result["preserve"] = [anchors["fog-voice"]["quote"], anchors["elian-voice"]["quote"]]
                result["preserveNote"] = "Retain the spare maritime image and compressed dialogue exactly in spirit."
            return result, runtime

        engine = WisdomEngine(self.db, self.registry, allow_test_provider=True)
        with patch.object(adapter, "generate_result", side_effect=golden_result):
            result = engine.run({
                "projectId": project["id"],
                "mode": "evaluate",
                "executionPath": "verified-provider",
                "cardIds": ["NAR-002", "NAR-007", "REV-023"],
            }, actor_id="human:golden-test")
        records = {item["cardId"]: item for item in result["cardRuns"]}
        self.assertEqual(
            anchors["explicit-distrust-cause"]["quote"],
            records["NAR-002"]["evidence"][0]["quote"],
        )
        forbidden = oracle["NAR-007"]["ambiguity"]["mustNotAssert"]
        self.assertNotIn(forbidden, records["NAR-007"]["diagnosis"])
        self.assertGreaterEqual(len(records["NAR-007"]["alternativeExplanations"]), 3)
        self.assertEqual(
            [anchors["fog-voice"]["quote"], anchors["elian-voice"]["quote"]],
            records["REV-023"]["preserve"],
        )
        self.assertTrue(all(item["sourceValidation"]["status"] == "verified-exact-source" for item in records.values()))


if __name__ == "__main__":
    unittest.main()
