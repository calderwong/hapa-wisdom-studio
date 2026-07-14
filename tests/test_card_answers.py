import copy
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_answers import (
    CARD_ANSWER_CAPABILITY,
    CARD_ANSWER_EVIDENCE_POLICY_VERSION,
    CARD_ANSWER_PROVIDER_RESULT_VERSION,
    MAX_APPLICABILITY_RATIONALE_CHARACTERS,
    TRUSTED_QUARANTINE_ANSWER,
    CardAnswerEngine,
    CardAnswerError,
    card_answer_model_result_schema,
    card_answer_model_prompt,
    card_answer_prompt_template,
    card_answer_tool_policy,
    normalize_card_answer_model_result,
    validate_card_answer_provider_result,
)
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.card_answer_service import CardAnswerService
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.providers import semantic_distillation_prompt_template
from hapa_wisdom_studio.semantic_distiller import build_distillation_request, seal_distillation_candidates
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT.parent / "boba-tea-strum-set" / "hapa_card_catalog.csv"
SOURCE = (
    "# Chapter One\n\n"
    "Mara opened the brass gate before dawn.\n\n"
    "Mara wanted to leave.\n\n"
    "Mara chose to remain.\n"
)


class CardAnswerEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "card-answers.sqlite3")
        imported = CardCatalog(self.db).import_csv(CATALOG)
        self.assertEqual(160, imported["rows"])
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Card Answer Harbor")
        imported_manuscript = self.studio.ingest_text(self.project["id"], SOURCE, "harbor.md")
        self.version_id = imported_manuscript["manuscriptVersionId"]
        self.engine = CardAnswerEngine(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def execution_factory(prefix="coverage"):
        def factory(index, _count):
            return {
                "invocationId": f"{prefix}-invocation-{index}",
                "provider": {"id": "fake-card-answer-provider", "version": "1.0.0"},
                "adapter": {"id": "fake-card-answer-adapter", "version": "1.0.0"},
                "model": {"id": "fixture-card-answer-model", "version": "2026.07.13"},
                "promptTemplate": card_answer_prompt_template(),
                "toolPolicy": card_answer_tool_policy(),
                "verification": {
                    "artifactId": f"{prefix}-card-answer-canary",
                    "artifactDigest": digest_text(f"{prefix}-card-answer-canary"),
                    "verifiedAt": "2026-07-13T00:00:00Z",
                    "expiresAt": "2026-07-14T00:00:00Z",
                    "capability": copy.deepcopy(CARD_ANSWER_CAPABILITY),
                    "testOnly": True,
                    "productionEligible": False,
                },
                "requestedAt": "2026-07-13T00:00:01Z",
            }

        return factory

    def plan(self, prefix="coverage"):
        return self.engine.plan(
            self.project["id"],
            self.execution_factory(prefix),
            cards_per_request=40,
            coverage_id=f"{prefix}-id",
            allow_test=True,
        )

    @staticmethod
    def invocations(plan, *, changed_supported=False):
        all_cards = [card for request in plan["requests"] for card in request["cards"]]
        supported_id, conflicting_id, not_applicable_id = [card["cardId"] for card in all_cards[:3]]
        invocations = []
        for request in plan["requests"]:
            unit_id = request["scope"]["units"][0]["unitId"]
            answers = []
            for card in request["cards"]:
                status = "insufficient-evidence"
                evidence = []
                counterevidence = []
                evidence_gap = "The bounded passage does not supply the evidence requested by this Card."
                if card["cardId"] == supported_id:
                    status = "supported"
                    evidence = [{
                        "hierarchyUnitId": unit_id,
                        "quote": "Mara opened the brass gate before dawn.",
                    }]
                    evidence_gap = None
                elif card["cardId"] == conflicting_id:
                    status = "conflicting"
                    evidence = [{"hierarchyUnitId": unit_id, "quote": "Mara wanted to leave."}]
                    counterevidence = [{"hierarchyUnitId": unit_id, "quote": "Mara chose to remain."}]
                    evidence_gap = None
                elif card["cardId"] == not_applicable_id:
                    status = "not-applicable"
                    evidence_gap = None
                answer_text = f"{status} for {card['cardId']} in this bounded passage."
                if changed_supported and status == "supported":
                    answer_text = f"The current passage newly supports {card['cardId']}."
                answers.append({
                    "cardId": card["cardId"],
                    "cardRevisionId": card["cardRevisionId"],
                    "status": status,
                    "answer": answer_text,
                    "confidence": 0.72 if status in {"supported", "conflicting"} else 0.58,
                    "applicabilityRationale": "The classification applies only to the sealed source scope.",
                    "evidenceGap": evidence_gap,
                    "alternatives": [{
                        "statement": "Another bounded passage could change this classification.",
                        "confidence": 0.31,
                    }],
                    "evidenceQuotes": evidence,
                    "counterevidenceQuotes": counterevidence,
                })
            result = {
                "schemaVersion": CARD_ANSWER_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "answers": answers,
            }
            expectation = request["executionExpectation"]
            invocations.append({
                "schemaVersion": "hapa.card-answer-provider-invocation.v1",
                "requestId": request["requestId"],
                "invocationId": expectation["invocationId"],
                "executionProvenance": {
                    "providerId": expectation["provider"]["id"],
                    "providerVersion": expectation["provider"]["version"],
                    "adapterId": expectation["adapter"]["id"],
                    "adapterVersion": expectation["adapter"]["version"],
                    "modelId": expectation["model"]["id"],
                    "modelVersion": expectation["model"]["version"],
                    "promptTemplate": copy.deepcopy(expectation["promptTemplate"]),
                    "toolPolicy": copy.deepcopy(expectation["toolPolicy"]),
                    "tools": [],
                    "startedAt": "2026-07-13T00:00:02Z",
                    "completedAt": "2026-07-13T00:00:03Z",
                },
                "verification": copy.deepcopy(expectation["verification"]),
                "providerResult": result,
                "providerResultDigest": digest_text(json_dump(result)),
                "authority": {
                    "outputDisposition": "provider-inference-for-semantic-ledger",
                    "canonWritePerformed": False,
                    "acceptedHeadWritePerformed": False,
                    "externalMutationPerformed": False,
                    "avatarParticipation": "not-invoked",
                },
            })
        return invocations

    def test_exactly_160_current_answers_cover_all_first_class_statuses(self):
        plan = self.plan()
        self.assertEqual(4, plan["requestCount"])
        self.assertEqual(160, sum(len(request["cards"]) for request in plan["requests"]))
        result = self.engine.seal_and_append(plan, self.invocations(plan), allow_test=True)
        self.assertEqual(160, result["answerCount"])
        self.assertEqual(
            {"supported": 1, "conflicting": 1, "insufficient-evidence": 157, "not-applicable": 1},
            result["statusCounts"],
        )
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual([], result["participants"])
        self.assertEqual("not-invoked", result["avatarParticipation"])
        self.assertEqual("not-canon", result["canonStatus"])
        self.assertFalse(result["acceptedHeadMutationPerformed"])
        self.assertEqual(160, self.db.counts()["semantic_assertions"])
        self.assertEqual(160, self.db.counts()["semantic_assertion_revisions"])
        events = self.db.all("SELECT * FROM events WHERE aggregate_type='semantic-assertion' ORDER BY sequence")
        self.assertEqual(160, len(events))
        self.assertEqual({"semantic-assertion.created"}, {event["event_type"] for event in events})

        supported = self.engine.coverage(self.project["id"], status="supported")
        self.assertEqual(1, supported["filteredCount"])
        answer = supported["items"][0]
        self.assertEqual("provider-inference", answer["truthStatus"])
        self.assertEqual("system:hapa-wisdom-card-answer-engine", answer["providerProvenance"]["identity"]["registryAgentId"])
        self.assertEqual("not-invoked", answer["avatarParticipation"])
        anchor = answer["evidence"][0]
        version = self.db.one("SELECT content FROM manuscript_versions WHERE id=?", (self.version_id,))
        self.assertEqual(anchor["quote"], version["content"][anchor["startOffset"]:anchor["endOffset"]])

    def test_exact_coverage_finalizer_is_idempotent_after_domain_append(self):
        plan = self.plan("restart-safe-coverage")
        invocations = self.invocations(plan)
        binding_sequence = int(
            self.db.connection.execute(
                "SELECT COALESCE(MAX(sequence),0) FROM events"
            ).fetchone()[0]
        )
        first = self.engine.seal_and_append(
            plan,
            invocations,
            allow_test=True,
            binding_event_sequence=binding_sequence,
        )
        first_counts = {
            "batches": self.db.one(
                "SELECT COUNT(*) AS count FROM semantic_batches"
            )["count"],
            "revisions": self.db.one(
                "SELECT COUNT(*) AS count FROM semantic_assertion_revisions"
            )["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
        }
        replay = self.engine.seal_and_append(
            plan,
            invocations,
            allow_test=True,
            binding_event_sequence=binding_sequence,
        )
        self.assertEqual(first, replay)
        self.assertEqual(
            first_counts,
            {
                "batches": self.db.one(
                    "SELECT COUNT(*) AS count FROM semantic_batches"
                )["count"],
                "revisions": self.db.one(
                    "SELECT COUNT(*) AS count FROM semantic_assertion_revisions"
                )["count"],
                "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
            },
        )
    def test_incomplete_identity_fails_atomically_but_fabricated_evidence_quarantines_one_card(self):
        plan = self.plan("invalid")
        incomplete = self.invocations(plan)
        incomplete[-1]["providerResult"]["answers"].pop()
        incomplete[-1]["providerResultDigest"] = digest_text(json_dump(incomplete[-1]["providerResult"]))
        with self.assertRaisesRegex(CardAnswerError, "every requested"):
            self.engine.seal_and_append(plan, incomplete, allow_test=True)
        self.assertEqual(0, self.db.counts()["semantic_assertions"])
        self.assertEqual(0, self.db.counts()["semantic_batches"])

        fabricated = self.invocations(plan)
        supported = next(
            answer
            for invocation in fabricated
            for answer in invocation["providerResult"]["answers"]
            if answer["status"] == "supported"
        )
        supported["evidenceQuotes"][0]["quote"] = "This sentence was never in the manuscript."
        rejected_provider_prose = supported["answer"]
        owner = next(invocation for invocation in fabricated if supported in invocation["providerResult"]["answers"])
        owner["providerResultDigest"] = digest_text(json_dump(owner["providerResult"]))
        result = self.engine.seal_and_append(plan, fabricated, allow_test=True)
        self.assertEqual(160, result["answerCount"])
        self.assertEqual(
            {"supported": 0, "conflicting": 1, "insufficient-evidence": 158, "not-applicable": 1},
            result["statusCounts"],
        )
        self.assertEqual(160, self.db.counts()["semantic_assertions"])
        self.assertEqual(1, self.db.counts()["semantic_batches"])
        validation = result["evidenceValidation"]
        self.assertEqual(160, validation["trackedAnswerCount"])
        self.assertEqual(159, validation["acceptedAnswerCount"])
        self.assertEqual(1, validation["quarantinedAnswerCount"])
        self.assertEqual(1, validation["rejectedEvidenceCount"])
        self.assertEqual({"fabricated_anchor": 1}, validation["rejectionReasonCounts"])

        quarantined = next(
            item for item in result["coverage"]["items"]
            if item["details"]["answerOrigin"] == "trusted-evidence-quarantine"
        )
        self.assertEqual(supported["cardId"], quarantined["details"]["cardId"])
        self.assertEqual(supported["cardRevisionId"], quarantined["details"]["cardRevisionId"])
        self.assertEqual("insufficient-evidence", quarantined["details"]["status"])
        self.assertEqual(TRUSTED_QUARANTINE_ANSWER, quarantined["statement"])
        self.assertEqual([], quarantined["evidence"])
        self.assertEqual([], quarantined["counterevidence"])
        self.assertEqual([], quarantined["alternatives"])
        self.assertEqual("fake-card-answer-provider", quarantined["providerProvenance"]["executionProvenance"]["providerId"])
        self.assertEqual("fixture-card-answer-model", quarantined["providerProvenance"]["executionProvenance"]["modelId"])

        event = self.db.one(
            "SELECT payload_json FROM events WHERE aggregate_id=? ORDER BY sequence DESC LIMIT 1",
            (quarantined["semanticId"],),
        )
        payload = json.loads(event["payload_json"])
        self.assertEqual("trusted-evidence-quarantine", payload["answerOrigin"])
        self.assertEqual("quarantined", payload["evidenceValidation"]["disposition"])
        self.assertNotIn("quote", payload)
        sealed_rows = self.db.all("SELECT payload_json FROM semantic_assertion_revisions")
        serialized_sealed = "\n".join(row["payload_json"] for row in sealed_rows) + event["payload_json"]
        self.assertNotIn("This sentence was never in the manuscript.", serialized_sealed)
        self.assertNotIn(rejected_provider_prose, serialized_sealed)

    def test_malformed_and_ambiguous_evidence_quarantine_only_affected_answers(self):
        plan = self.plan("adversarial-evidence")
        invocations = self.invocations(plan)
        answers = [answer for invocation in invocations for answer in invocation["providerResult"]["answers"]]
        supported = next(answer for answer in answers if answer["status"] == "supported")
        conflicting = next(answer for answer in answers if answer["status"] == "conflicting")
        insufficient = next(answer for answer in answers if answer["status"] == "insufficient-evidence")

        supported["evidenceQuotes"] = [{"hierarchyUnitId": plan["requests"][0]["scope"]["units"][0]["unitId"]}]
        conflicting["counterevidenceQuotes"][0]["quote"] = "Mara"
        insufficient["evidenceQuotes"] = "not-an-array"
        rejected_prose = {supported["answer"], conflicting["answer"], insufficient["answer"]}
        for invocation in invocations:
            invocation["providerResultDigest"] = digest_text(json_dump(invocation["providerResult"]))

        result = self.engine.seal_and_append(plan, invocations, allow_test=True)
        self.assertEqual(160, result["answerCount"])
        self.assertEqual(3, result["evidenceValidation"]["quarantinedAnswerCount"])
        self.assertGreaterEqual(result["evidenceValidation"]["rejectedEvidenceCount"], 3)
        self.assertIn("malformed_evidence", result["evidenceValidation"]["rejectionReasonCounts"])
        self.assertIn("ambiguous_anchor", result["evidenceValidation"]["rejectionReasonCounts"])
        self.assertTrue(result["coverage"]["complete"])
        quarantined_ids = {
            item["details"]["cardId"]
            for item in result["coverage"]["items"]
            if item["details"]["answerOrigin"] == "trusted-evidence-quarantine"
        }
        self.assertEqual({supported["cardId"], conflicting["cardId"], insufficient["cardId"]}, quarantined_ids)
        accepted = [
            item for item in result["coverage"]["items"]
            if item["details"]["answerOrigin"] == "provider-output"
        ]
        self.assertEqual(157, len(accepted))
        serialized = "\n".join(
            row["payload_json"]
            for row in self.db.all("SELECT payload_json FROM semantic_assertion_revisions")
        )
        for prose in rejected_prose:
            self.assertNotIn(prose, serialized)
        body_free_events = self.db.all(
            "SELECT payload_json FROM events WHERE aggregate_type='semantic-assertion'"
        )
        self.assertEqual(160, len(body_free_events))
        self.assertTrue(all('"quote"' not in row["payload_json"] for row in body_free_events))

    def test_service_preserves_complete_coverage_when_one_provider_answer_is_quarantined(self):
        owner = self

        class ProviderStub:
            def __init__(self):
                self.provenance_index = 0
                self.invocation_index = 0

            def card_answer_provenance(self, *, allow_test=False):
                self.provenance_index += 1
                return owner.execution_factory("service-quarantine")(self.provenance_index, 4)

            def invoke_card_answers(self, request, *, allow_test=False):
                self.invocation_index += 1
                invocation = owner.invocations({"requests": [request]})[0]
                if self.invocation_index == 1:
                    supported = next(
                        answer for answer in invocation["providerResult"]["answers"]
                        if answer["status"] == "supported"
                    )
                    supported["evidenceQuotes"][0]["quote"] = "provider-only fabricated line"
                    invocation["providerResultDigest"] = digest_text(json_dump(invocation["providerResult"]))
                return invocation

        service = CardAnswerService(self.db, ProviderStub())
        result = service.run(
            self.project["id"],
            cards_per_request=40,
            allow_test=True,
        )
        self.assertEqual(160, result["answerCount"])
        self.assertEqual(1, result["evidenceValidation"]["quarantinedAnswerCount"])
        self.assertTrue(result["coverage"]["complete"])
        self.assertEqual(160, self.db.counts()["semantic_assertion_revisions"])

    def test_accepted_head_drift_fails_before_any_semantic_write(self):
        plan = self.plan("head-drift")
        invocations = self.invocations(plan)
        self.studio.ingest_text(self.project["id"], SOURCE + "\nA new accepted ending.\n", "harbor-v2.md")
        with self.assertRaisesRegex(CardAnswerError, "accepted manuscript head changed"):
            self.engine.seal_and_append(plan, invocations, allow_test=True)
        self.assertEqual(0, self.db.counts()["semantic_assertions"])
        self.assertEqual(0, self.db.counts()["semantic_batches"])

    def test_rerun_appends_linear_revisions_and_status_filter_matches_projection(self):
        first_plan = self.plan("first")
        first = self.engine.seal_and_append(first_plan, self.invocations(first_plan), allow_test=True)
        first_supported = first["coverage"]["items"][0]["semanticId"]

        second_plan = self.plan("second")
        second = self.engine.seal_and_append(
            second_plan,
            self.invocations(second_plan, changed_supported=True),
            allow_test=True,
        )
        self.assertTrue(second["coverage"]["complete"])
        self.assertEqual(160, self.db.counts()["semantic_assertions"])
        self.assertEqual(320, self.db.counts()["semantic_assertion_revisions"])
        self.assertEqual(2, len(self.engine.semantic.history(first_supported, project_id=self.project["id"])))
        event_types = {
            row["event_type"]
            for row in self.db.all("SELECT event_type FROM events WHERE aggregate_type='semantic-assertion'")
        }
        self.assertEqual({"semantic-assertion.created", "semantic-assertion.revised"}, event_types)
        for status, expected in second["statusCounts"].items():
            projection = self.engine.coverage(self.project["id"], status=status)
            self.assertEqual(expected, projection["filteredCount"])
            self.assertTrue(all(item["details"]["status"] == status for item in projection["items"]))

    def test_distillation_candidates_are_navigation_only_not_canon(self):
        hierarchy = self.engine.hierarchies.inspect(self.project["id"], self.version_id)
        root = next(unit for unit in hierarchy["units"] if unit["unitId"] == hierarchy["rootUnitId"])
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (self.version_id,))
        provenance = {
            "invocationId": "semantic-context-invocation",
            "providerId": "fake-test-provider",
            "providerVersion": "1.0.0",
            "adapterId": "hapa-fake-adapter",
            "adapterVersion": "1.3.0",
            "modelId": "fixture-semantic-model",
            "modelVersion": "2026.07.13",
            "promptTemplate": semantic_distillation_prompt_template(),
            "requestedAt": "2026-07-13T00:00:00Z",
        }
        request = build_distillation_request(
            {
                "projectId": self.project["id"],
                "manuscriptVersionId": version["id"],
                "manuscriptDigest": version["content_digest"],
                "hierarchyManifestId": hierarchy["manifestId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                "unitId": root["unitId"],
                "unitType": root["type"],
                "startOffset": root["startOffset"],
                "endOffset": root["endOffset"],
                "unitDigest": root["contentDigest"],
                "sourceChunkIds": root["sourceChunkIds"],
            },
            SOURCE,
            provenance,
        )
        provider_result = {
            "schemaVersion": "hapa.semantic-distillation-provider-result.v1",
            "requestId": request["requestId"],
            "candidates": [{
                "candidateKey": "entity:mara",
                "semanticKind": "entity",
                "statement": "Mara is an acting character in the passage.",
                "status": "supported",
                "confidence": 0.9,
                "subject": {"kind": "entity", "label": "Mara"},
                "predicate": "appears-in",
                "object": None,
                "scopeQuote": "Mara opened the brass gate before dawn.",
                "evidenceQuotes": ["Mara opened the brass gate before dawn."],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            }],
        }
        self.engine.distillations.append_batch(seal_distillation_candidates(request, provider_result))
        plan = self.plan("with-semantic-context")
        for card_request in plan["requests"]:
            context = card_request["semanticContext"]
            self.assertEqual("candidate-navigation-only", context["disposition"])
            self.assertEqual("not-canon", context["canonStatus"])
            self.assertEqual(1, len(context["items"]))
            self.assertEqual("not-canon", context["items"][0]["canonStatus"])

    def test_schemas_and_model_contract_are_closed(self):
        for name, version in (
            ("card-answer-request.schema.json", "hapa.card-answer-request.v1"),
            ("card-answer-provider-result.schema.json", "hapa.card-answer-provider-result.v1"),
            ("card-answer-provider-invocation.schema.json", "hapa.card-answer-provider-invocation.v1"),
            ("card-answer-coverage-plan.schema.json", "hapa.card-answer-coverage-plan.v1"),
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])
        invocation_schema = json.loads(
            (ROOT / "schemas" / "card-answer-provider-invocation.schema.json").read_text(encoding="utf-8")
        )
        self.assertIn("answerAudit", invocation_schema["required"])
        self.assertEqual(
            CARD_ANSWER_EVIDENCE_POLICY_VERSION,
            invocation_schema["$defs"]["answerAudit"]["properties"]["policyVersion"]["const"],
        )
        plan = self.plan("schema")
        model_schema = card_answer_model_result_schema(plan["requests"][0])
        self.assertFalse(model_schema["additionalProperties"])
        self.assertEqual(40, model_schema["properties"]["answers"]["minItems"])
        self.assertEqual(40, model_schema["properties"]["answers"]["maxItems"])
        rationale_schema = model_schema["properties"]["answers"]["items"]["properties"]["applicabilityRationale"]
        self.assertEqual(MAX_APPLICABILITY_RATIONALE_CHARACTERS, rationale_schema["maxLength"])
        raw_answer_schema = model_schema["properties"]["answers"]["items"]
        self.assertNotIn("cardRevisionId", raw_answer_schema["required"])
        self.assertNotIn("cardRevisionId", raw_answer_schema["properties"])
        self.assertIn("Do not emit cardRevisionId", card_answer_model_prompt(plan["requests"][0]))
        self.assertIn(
            f"no more than {MAX_APPLICABILITY_RATIONALE_CHARACTERS} Unicode characters",
            card_answer_model_prompt(plan["requests"][0]),
        )
        provider_schema = json.loads(
            (ROOT / "schemas" / "card-answer-provider-result.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            MAX_APPLICABILITY_RATIONALE_CHARACTERS,
            provider_schema["$defs"]["answer"]["properties"]["applicabilityRationale"]["maxLength"],
        )

    def test_applicability_rationale_limit_is_enforced_before_semantic_assembly(self):
        plan = self.plan("rationale-limit")
        provider_result = self.invocations(plan)[0]["providerResult"]
        provider_result["answers"][0]["applicabilityRationale"] = "R" * MAX_APPLICABILITY_RATIONALE_CHARACTERS
        validated = validate_card_answer_provider_result(provider_result, plan["requests"][0])
        self.assertEqual(
            MAX_APPLICABILITY_RATIONALE_CHARACTERS,
            len(validated["answers"][0]["applicabilityRationale"]),
        )

        provider_result["answers"][0]["applicabilityRationale"] += "X"
        with self.assertRaisesRegex(CardAnswerError, "applicabilityRationale exceeds 200 characters"):
            validate_card_answer_provider_result(provider_result, plan["requests"][0])
        self.assertEqual(0, self.db.counts()["semantic_assertions"])
        self.assertEqual(0, self.db.counts()["semantic_batches"])

    def test_model_result_binds_revisions_from_trusted_request_and_orders_answers(self):
        plan = self.plan("trusted-revision-binding")
        request = plan["requests"][0]
        raw = copy.deepcopy(self.invocations(plan)[0]["providerResult"])
        raw["answers"].reverse()
        for index, answer in enumerate(raw["answers"]):
            # Older adapters may still emit this untrusted copy. Even a drifted
            # value cannot override the validated request envelope.
            answer["cardRevisionId"] = f"untrusted-model-revision-{index}"

        normalized = normalize_card_answer_model_result(raw, request)
        self.assertEqual(
            [(card["cardId"], card["cardRevisionId"]) for card in request["cards"]],
            [(answer["cardId"], answer["cardRevisionId"]) for answer in normalized["answers"]],
        )
        validate_card_answer_provider_result(normalized, request)
        self.assertEqual(0, self.db.counts()["semantic_assertions"])
        self.assertEqual(0, self.db.counts()["semantic_batches"])

        duplicate = copy.deepcopy(raw)
        duplicate["answers"][0]["cardId"] = duplicate["answers"][1]["cardId"]
        with self.assertRaisesRegex(CardAnswerError, "every requested Card ID exactly once"):
            normalize_card_answer_model_result(duplicate, request)


if __name__ == "__main__":
    unittest.main()
