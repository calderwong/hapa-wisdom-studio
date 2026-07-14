import copy
import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_BATCH_VERSION,
    DISTILLATION_PROVIDER_RESULT_VERSION,
    DISTILLATION_REQUEST_VERSION,
    EVIDENCE_STATUSES,
    SEMANTIC_KINDS,
    SemanticDistillationError,
    build_distillation_request,
    default_semantic_distillation_fixture,
    distillation_model_prompt,
    distillation_model_result_schema,
    replay_distillation_batch,
    seal_distillation_candidates,
    seal_distillation_candidates_with_quarantine,
    validate_distillation_batch,
    validate_distillation_request,
    validate_provider_distillation_result,
)


ROOT = Path(__file__).resolve().parent.parent


class SemanticDistillerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = default_semantic_distillation_fixture()
        self.source = self.fixture["sourceText"]
        self.request = self.fixture["request"]
        self.provider_result = self.fixture["providerResult"]
        self.batch = self.fixture["expectedBatch"]

    def request_for(self, source, *, invocation="invocation-adversarial-1", requested_at="2026-07-13T01:00:00Z"):
        unit = {
            "projectId": "project-adversarial",
            "manuscriptVersionId": "manuscript-adversarial-v1",
            "manuscriptDigest": digest_text(source),
            "hierarchyManifestId": "hierarchy-adversarial-v1",
            "hierarchyProjectionDigest": digest_text("hierarchy-adversarial-v1"),
            "unitId": "scene-adversarial-1",
            "unitType": "scene",
            "startOffset": 100,
            "endOffset": 100 + len(source),
            "unitDigest": digest_text(source),
            "sourceChunkIds": ["chunk-adversarial-1"],
        }
        provenance = {
            "invocationId": invocation,
            "providerId": "test-provider",
            "providerVersion": "1.2.3",
            "adapterId": "test-adapter",
            "adapterVersion": "2.0.0",
            "modelId": "test-model",
            "modelVersion": "2026.07.13",
            "promptTemplate": {
                "id": "semantic-distillation",
                "version": "1.0.0",
                "digest": digest_text("semantic distillation prompt"),
            },
            "requestedAt": requested_at,
        }
        return build_distillation_request(unit, source, provenance)

    @staticmethod
    def candidate(request, quote, **overrides):
        value = {
            "candidateKey": "entity:bell",
            "semanticKind": "entity",
            "statement": "A bell is present.",
            "status": "supported",
            "confidence": 0.9,
            "subject": {"kind": "artifact", "label": "bell"},
            "predicate": "is-present",
            "object": None,
            "scopeQuote": quote,
            "evidenceQuotes": [quote],
            "counterevidenceQuotes": [],
            "evidenceGap": None,
            "alternatives": [],
        }
        value.update(overrides)
        return {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": [value],
        }

    def test_fixture_covers_every_kind_status_and_separates_candidate_from_canon(self):
        self.assertEqual(DISTILLATION_REQUEST_VERSION, self.request["schemaVersion"])
        self.assertEqual(DISTILLATION_BATCH_VERSION, self.batch["schemaVersion"])
        candidates = self.batch["candidateLayer"]["candidates"]
        self.assertEqual(set(SEMANTIC_KINDS), {item["semanticKind"] for item in candidates})
        self.assertEqual(set(EVIDENCE_STATUSES), {item["status"] for item in candidates})
        self.assertEqual("pending-human-review", self.batch["candidateLayer"]["reviewStatus"])
        self.assertTrue(all(item["immutable"] for item in candidates))
        self.assertTrue(all(item["disposition"] == "candidate" for item in candidates))
        self.assertTrue(all(item["canonStatus"] == "not-canon" for item in candidates))
        self.assertEqual(
            {"layer": "canon", "status": "unchanged", "promotedCandidateIds": [], "mutationAllowed": False},
            self.batch["canonLayer"],
        )
        self.assertFalse(self.batch["authority"]["canonMutation"])
        self.assertFalse(self.batch["authority"]["acceptedHeadWrite"])

    def test_every_candidate_has_exact_scope_and_trusted_spans_with_full_versions(self):
        for candidate in self.batch["candidateLayer"]["candidates"]:
            scope = candidate["scopeAnchor"]
            self.assertEqual(scope["quote"], self.source[scope["unitStartOffset"]:scope["unitEndOffset"]])
            self.assertEqual(scope["quoteDigest"], digest_text(scope["quote"]))
            self.assertEqual(
                scope["unitStartOffset"] + self.request["unit"]["startOffset"],
                scope["manuscriptStartOffset"],
            )
            for anchor in candidate["evidence"] + candidate["counterevidence"]:
                self.assertEqual(anchor["quote"], self.source[anchor["unitStartOffset"]:anchor["unitEndOffset"]])
                self.assertEqual(anchor["unitDigest"], digest_text(self.source))
                self.assertEqual("source-text", anchor["truthStatus"])
            provenance = candidate["provenance"]
            for component in ("provider", "adapter", "model"):
                self.assertTrue(provenance[component]["id"])
                self.assertNotIn(provenance[component]["version"].lower(), {"unknown", "latest"})
            self.assertRegex(provenance["promptTemplate"]["digest"], r"^[a-f0-9]{64}$")
            self.assertRegex(candidate["envelopeDigest"], r"^[a-f0-9]{64}$")

    def test_replay_is_deterministic_read_only_and_source_bound(self):
        replay_one = replay_distillation_batch(self.batch, self.source)
        replay_two = replay_distillation_batch(copy.deepcopy(self.batch), self.source)
        self.assertEqual(self.fixture["expectedReplay"], replay_one)
        self.assertEqual(replay_one, replay_two)
        self.assertTrue(replay_one["valid"])
        self.assertFalse(replay_one["writePerformed"])
        self.assertRegex(replay_one["replayDigest"], r"^[a-f0-9]{64}$")
        with self.assertRaisesRegex(SemanticDistillationError, "source_text"):
            replay_distillation_batch(self.batch, self.source + "tampered")

    def test_candidate_identity_endures_while_new_invocation_creates_new_revision(self):
        second_request = self.request_for(
            self.source,
            invocation="invocation-synthetic-distillation-2",
            requested_at="2026-07-13T02:00:00Z",
        )
        # Preserve the same hierarchy identity as the fixture while changing only execution provenance.
        second_request_unit = copy.deepcopy(self.fixture["unit"])
        second_request = build_distillation_request(
            second_request_unit,
            self.source,
            {
                **self.fixture["provenance"],
                "invocationId": "invocation-synthetic-distillation-2",
                "requestedAt": "2026-07-13T02:00:00Z",
            },
        )
        second_result = copy.deepcopy(self.provider_result)
        second_result["requestId"] = second_request["requestId"]
        second_batch = seal_distillation_candidates(second_request, second_result)
        first = {item["candidateKey"]: item for item in self.batch["candidateLayer"]["candidates"]}
        second = {item["candidateKey"]: item for item in second_batch["candidateLayer"]["candidates"]}
        self.assertEqual(set(first), set(second))
        for key in first:
            self.assertEqual(first[key]["candidateId"], second[key]["candidateId"])
            self.assertNotEqual(first[key]["revisionId"], second[key]["revisionId"])
            self.assertNotEqual(first[key]["envelopeDigest"], second[key]["envelopeDigest"])

    def test_model_contract_is_minimal_closed_and_candidate_only(self):
        schema = distillation_model_result_schema(self.request)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(self.request["requestId"], schema["properties"]["requestId"]["const"])
        candidate_schema = schema["properties"]["candidates"]["items"]
        self.assertFalse(candidate_schema["additionalProperties"])
        self.assertNotIn("startOffset", candidate_schema["properties"])
        self.assertNotIn("digest", candidate_schema["properties"])
        self.assertNotIn("canon", candidate_schema["properties"])
        prompt = distillation_model_prompt(self.request)
        self.assertIn("Never invent offsets, hashes, internal IDs, canon status, Avatar identity", prompt)
        self.assertIn("one contiguous SOURCE substring with identical case", prompt)
        self.assertIn("omit the whole candidate if any quote has zero or multiple matches", prompt)
        self.assertIn(self.request["source"]["text"], prompt)

    def test_recovery_seals_valid_candidates_and_quarantines_bad_quotes_body_free(self):
        source = "The bell rang. The bell rang. A lantern flickered once."
        request = self.request_for(source)
        valid = self.candidate(
            request,
            "A lantern flickered once.",
            candidateKey="entity:lantern",
            statement="A lantern flickers once.",
        )["candidates"][0]
        fabricated_quote = "Priority = impact + urgency"
        fabricated = copy.deepcopy(valid)
        fabricated.update({
            "candidateKey": "hapa-card-catalog-priority-formula",
            "statement": "Priority is impact plus urgency.",
            "scopeQuote": fabricated_quote,
            "evidenceQuotes": [fabricated_quote],
        })
        ambiguous = self.candidate(
            request,
            "The bell rang.",
            candidateKey="event:bell",
            statement="The bell rings.",
        )["candidates"][0]
        result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": [valid, fabricated, ambiguous],
        }

        batch = seal_distillation_candidates_with_quarantine(request, result)
        self.assertEqual(["entity:lantern"], [
            item["candidateKey"] for item in batch["candidateLayer"]["candidates"]
        ])
        audit = batch["validation"]["candidateAudit"]
        self.assertEqual("partial-seal-with-quarantine", audit["disposition"])
        self.assertEqual(3, audit["providerCandidateCount"])
        self.assertEqual(1, audit["sealedCandidateCount"])
        self.assertEqual(2, audit["quarantinedCandidateCount"])
        self.assertTrue(audit["accountingValid"])
        self.assertEqual(
            {"fabricated_quote", "ambiguous_quote"},
            {
                failure["reasonCode"]
                for item in audit["quarantinedCandidates"]
                for failure in item["failures"]
            },
        )
        trusted_projection = json.dumps(
            {"candidateLayer": batch["candidateLayer"], "candidateAudit": audit},
            ensure_ascii=False,
        )
        self.assertNotIn(fabricated_quote, trusted_projection)
        self.assertIn(fabricated_quote, batch["inputs"]["providerResult"]["candidates"][1]["scopeQuote"])
        self.assertTrue(all(
            failure["rawQuotePromoted"] is False and failure["trustedAnchorCreated"] is False
            for item in audit["quarantinedCandidates"]
            for failure in item["failures"]
        ))

        replay = replay_distillation_batch(batch, source)
        self.assertEqual(1, replay["candidateCount"])
        self.assertEqual(audit, replay["candidateAudit"])
        self.assertEqual(replay, replay_distillation_batch(copy.deepcopy(batch), source))
        tampered = copy.deepcopy(batch)
        tampered["validation"]["candidateAudit"]["quarantinedCandidateCount"] = 1
        with self.assertRaisesRegex(SemanticDistillationError, "replay"):
            validate_distillation_batch(tampered, source)

    def test_recovery_persists_an_audit_only_batch_when_every_quote_is_invalid(self):
        result = copy.deepcopy(self.provider_result)
        result["candidates"] = [copy.deepcopy(result["candidates"][0])]
        invalid_quote = "A normalized formula that is absent from the source."
        result["candidates"][0]["scopeQuote"] = invalid_quote
        result["candidates"][0]["evidenceQuotes"] = [invalid_quote]
        batch = seal_distillation_candidates_with_quarantine(self.request, result)
        self.assertEqual([], batch["candidateLayer"]["candidates"])
        audit = batch["validation"]["candidateAudit"]
        self.assertEqual("quarantine-only", audit["disposition"])
        self.assertEqual(1, audit["providerCandidateCount"])
        self.assertEqual(0, audit["sealedCandidateCount"])
        self.assertEqual(1, audit["quarantinedCandidateCount"])
        self.assertEqual(0, replay_distillation_batch(batch, self.source)["candidateCount"])

    def test_honest_zero_candidate_result_is_valid_and_does_not_invent_a_claim(self):
        result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": self.request["requestId"],
            "candidates": [],
        }
        batch = seal_distillation_candidates(self.request, result)
        self.assertEqual([], batch["candidateLayer"]["candidates"])
        self.assertEqual(0, batch["validation"]["sourceSpanCount"])
        replay = replay_distillation_batch(batch, self.source)
        self.assertEqual(0, replay["candidateCount"])
        self.assertEqual("unchanged", replay["canonLayer"])

    def test_static_schemas_are_parseable_closed_and_cover_all_claim_kinds(self):
        request_schema = json.loads((ROOT / "schemas" / "semantic-distillation-request.schema.json").read_text())
        provider_schema = json.loads((ROOT / "schemas" / "semantic-distillation-provider-result.schema.json").read_text())
        batch_schema = json.loads((ROOT / "schemas" / "semantic-distillation-candidate-batch.schema.json").read_text())
        self.assertFalse(request_schema["additionalProperties"])
        self.assertFalse(provider_schema["additionalProperties"])
        self.assertFalse(provider_schema["$defs"]["candidate"]["additionalProperties"])
        self.assertFalse(batch_schema["additionalProperties"])
        self.assertFalse(batch_schema["$defs"]["candidateEnvelope"]["additionalProperties"])
        self.assertFalse(batch_schema["$defs"]["candidateAudit"]["additionalProperties"])
        self.assertEqual(
            set(SEMANTIC_KINDS),
            set(provider_schema["$defs"]["candidate"]["properties"]["semanticKind"]["enum"]),
        )

    def test_closed_contracts_reject_extra_fields_and_duplicate_candidate_keys(self):
        extra_request = copy.deepcopy(self.request)
        extra_request["authority"]["secretMutation"] = True
        with self.assertRaisesRegex(SemanticDistillationError, "closed contract"):
            validate_distillation_request(extra_request)

        extra_result = copy.deepcopy(self.provider_result)
        extra_result["candidates"][0]["fabricatedId"] = "provider-invented"
        with self.assertRaisesRegex(SemanticDistillationError, "closed contract"):
            validate_provider_distillation_result(extra_result, self.request)

        duplicate = copy.deepcopy(self.provider_result)
        duplicate["candidates"].append(copy.deepcopy(duplicate["candidates"][0]))
        with self.assertRaisesRegex(SemanticDistillationError, "repeats candidateKey"):
            validate_provider_distillation_result(duplicate, self.request)

    def test_fabricated_and_repeated_source_quotes_fail_before_sealing(self):
        fabricated = copy.deepcopy(self.provider_result)
        fabricated["candidates"][0]["evidenceQuotes"] = ["Mara ruled the moon."]
        with self.assertRaisesRegex(SemanticDistillationError, "not an exact source quote") as error:
            seal_distillation_candidates(self.request, fabricated)
        self.assertEqual("fabricated_quote", error.exception.code)

        repeated_source = "The bell rang. The bell rang."
        repeated_request = self.request_for(repeated_source)
        ambiguous = self.candidate(repeated_request, "The bell rang.")
        with self.assertRaisesRegex(SemanticDistillationError, "more than once") as error:
            seal_distillation_candidates(repeated_request, ambiguous)
        self.assertEqual("ambiguous_quote", error.exception.code)

    def test_repeated_and_cross_role_quotes_are_rejected_structurally(self):
        quote = self.provider_result["candidates"][0]["evidenceQuotes"][0]
        repeated = copy.deepcopy(self.provider_result)
        repeated["candidates"][0]["evidenceQuotes"] = [quote, quote]
        with self.assertRaisesRegex(SemanticDistillationError, "must not repeat"):
            validate_provider_distillation_result(repeated, self.request)

        cross_role = copy.deepcopy(self.provider_result)
        candidate = cross_role["candidates"][0]
        candidate["status"] = "conflicting"
        candidate["counterevidenceQuotes"] = [quote]
        with self.assertRaisesRegex(SemanticDistillationError, "same quote"):
            validate_provider_distillation_result(cross_role, self.request)

    def test_statuses_enforce_evidence_counterevidence_and_gap_semantics(self):
        base = copy.deepcopy(self.provider_result)
        cases = []
        supported = copy.deepcopy(base)
        supported["candidates"][0]["evidenceQuotes"] = []
        cases.append(("supported", supported))
        conflicting = copy.deepcopy(base)
        conflicting["candidates"][0]["status"] = "conflicting"
        cases.append(("conflicting", conflicting))
        insufficient_with_evidence = copy.deepcopy(base)
        insufficient_with_evidence["candidates"][0]["status"] = "insufficient-evidence"
        insufficient_with_evidence["candidates"][0]["evidenceGap"] = "No direct role statement."
        cases.append(("insufficient-evidence", insufficient_with_evidence))
        insufficient_without_gap = copy.deepcopy(base)
        insufficient_without_gap["candidates"][0]["status"] = "insufficient-evidence"
        insufficient_without_gap["candidates"][0]["evidenceQuotes"] = []
        cases.append(("insufficient-evidence", insufficient_without_gap))
        for label, invalid in cases:
            with self.subTest(status=label), self.assertRaises(SemanticDistillationError):
                validate_provider_distillation_result(invalid, self.request)

    def test_request_rejects_stale_source_digest_offsets_and_placeholder_versions(self):
        stale_digest = copy.deepcopy(self.request)
        stale_digest["source"]["text"] += "x"
        with self.assertRaises(SemanticDistillationError):
            validate_distillation_request(stale_digest)

        stale_offsets = copy.deepcopy(self.request)
        stale_offsets["unit"]["endOffset"] += 1
        with self.assertRaisesRegex(SemanticDistillationError, "exactly bound"):
            validate_distillation_request(stale_offsets)

        provenance = copy.deepcopy(self.fixture["provenance"])
        provenance["modelVersion"] = "unknown"
        with self.assertRaisesRegex(SemanticDistillationError, "concrete version"):
            build_distillation_request(self.fixture["unit"], self.source, provenance)

    def test_request_binding_and_batch_tampering_fail_replay(self):
        wrong_request = copy.deepcopy(self.provider_result)
        wrong_request["requestId"] = "distillreq-another"
        with self.assertRaisesRegex(SemanticDistillationError, "does not match"):
            seal_distillation_candidates(self.request, wrong_request)

        for label, mutate in (
            ("statement", lambda item: item["candidateLayer"]["candidates"][0].update(statement="Tampered.")),
            ("digest", lambda item: item["candidateLayer"]["candidates"][0].update(envelopeDigest="0" * 64)),
            ("canon", lambda item: item["canonLayer"].update(status="promoted", mutationAllowed=True)),
            ("extra", lambda item: item["candidateLayer"].update(untrusted=True)),
        ):
            changed = copy.deepcopy(self.batch)
            mutate(changed)
            with self.subTest(label=label), self.assertRaisesRegex(SemanticDistillationError, "replay"):
                validate_distillation_batch(changed, self.source)


if __name__ == "__main__":
    unittest.main()
