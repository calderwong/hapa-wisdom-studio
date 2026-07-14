from __future__ import annotations

import copy
import json
import sqlite3
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.continuity_engine import (
    ASSERTION_SCHEMA_VERSION,
    ATTESTATION_SCHEMA_VERSION,
    PROVENANCE_SCHEMA_VERSION,
    RESOLUTION_SCHEMA_VERSION,
    VALUE_SCHEMA_VERSION,
    ContinuityEngineError,
    ContinuityEngineStore,
    StaleContinuityRevisionError,
    build_append_request,
    build_ticket_review_request,
    seal_assertion,
    seal_canon_attestation,
    seal_provenance,
    seal_resolution,
    seal_state_value,
)
from hapa_wisdom_studio.db import json_dump
from hapa_wisdom_studio.world_systems import (
    ASSUMPTION_SCHEMA_VERSION,
    OBJECT_SCHEMA_VERSION,
    PROVENANCE_SCHEMA_VERSION as WORLD_PROVENANCE_SCHEMA_VERSION,
    RELEVANCE_SCHEMA_VERSION,
    WorldSystemsStore,
    build_append_request as build_world_request,
    seal_assumption,
    seal_provenance as seal_world_provenance,
    seal_relevance,
    seal_world_object,
)
from tests import test_knowledge_belief_state as knowledge_fixture


ROOT = Path(__file__).resolve().parents[1]


class ContinuityEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = knowledge_fixture.KnowledgeBeliefStateTests(methodName="runTest")
        self.base.setUp()
        self.db = self.base.db
        self.project_id = self.base.project_id
        self.version_id = self.base.version_id
        self.manuscript_digest = self.base.manuscript_digest
        self.now = self.base.now
        self.knowledge = self.base.store.append(self.base._request())["model"]
        self.world_store = WorldSystemsStore(self.db)
        self.world = self._create_world_model()
        self.semantic_revision_id = self._create_semantic_candidate()
        self.store = ContinuityEngineStore(self.db)
        self.bundle = self.store.binding_bundle(
            self.project_id,
            self.base.temporal_model["modelId"], self.base.temporal_model["revisionId"],
            self.knowledge["modelId"], self.knowledge["revisionId"],
            self.world["modelId"], self.world["revisionId"],
            [self.semantic_revision_id],
        )
        self.points = [
            self.store.temporal_point(
                self.project_id, self.base.temporal_model["modelId"], self.base.temporal_model["revisionId"],
                f"temporal-event-{index}", f"temporal-occurrence-{index}",
            )
            for index in (1, 2, 3)
        ]
        self.spans = self._source_spans()
        self.refs = self._upstream_refs()
        self.assertions, self.attestations = self._assertion_material()

    def tearDown(self) -> None:
        self.base.tearDown()

    def _head(self) -> tuple[str, str]:
        return self.base._head()

    def _world_provenance(self, suffix: str) -> dict:
        return seal_world_provenance({
            "schemaVersion": WORLD_PROVENANCE_SCHEMA_VERSION,
            "actorId": "system:continuity-world-fixture", "actorKind": "system",
            "invocationId": f"continuity-world-{suffix}", "providerId": None, "providerVersion": None,
            "modelId": None, "modelVersion": None, "adapterId": None, "adapterVersion": None,
            "promptId": None, "promptVersion": None, "methodId": "continuity-world-fixture",
            "methodVersion": "1.0.0", "createdAt": self.now,
            "truthBoundary": "world-systems-analysis-candidate-not-canon", "canonClaimed": False,
            "avatarParticipationClaimed": False,
        })

    def _create_world_model(self) -> dict:
        temporal_binding = self.world_store.temporal_model_binding(
            self.project_id, self.base.temporal_model["modelId"], self.base.temporal_model["revisionId"]
        )
        evidence = self.world_store.prose_evidence_binding(
            self.project_id, self.version_id, self.base.scenes[0]["unitId"], "continuity-world-evidence"
        )

        def relevance(role: str) -> dict:
            return seal_relevance({
                "schemaVersion": RELEVANCE_SCHEMA_VERSION, "classification": "structural",
                "structuralRole": role, "rationale": "Continuity fixture keeps this world fact structural.",
                "evidenceBindingIds": [evidence["evidenceId"]],
            })

        objects = []
        for object_id, kind, role in (
            ("world-place-signal-room", "place", "setting"),
            ("world-place-outer-light", "place", "setting"),
            ("world-rule-storm-code", "rule", "rule"),
        ):
            objects.append(seal_world_object({
                "schemaVersion": OBJECT_SCHEMA_VERSION, "objectId": object_id,
                "stableKey": object_id.replace("world-", "world/"), "objectKind": kind,
                "name": object_id.replace("world-", "").replace("-", " ").title(),
                "description": "Evidence-bound continuity fixture world object.",
                "truthStatus": "source-supported-not-canon", "evidenceStatus": "supported",
                "confidence": 0.9, "evidenceBindingIds": [evidence["evidenceId"]],
                "relevance": relevance(role), "provenance": self._world_provenance(object_id),
            }))
        assumption = seal_assumption({
            "schemaVersion": ASSUMPTION_SCHEMA_VERSION, "assumptionId": "world-assumption-code-operates",
            "stableKey": "world/assumption-code-operates",
            "statement": "The storm code operates consistently unless an author declares a change.",
            "assumptionStatus": "source-supported-not-canon", "confidence": 0.8,
            "evidenceBindingIds": [evidence["evidenceId"]], "provenance": self._world_provenance("assumption"),
        })
        head_id, head_digest = self._head()
        request = build_world_request(
            request_id="continuity-world-request", idempotency_key="continuity-world-idempotency",
            model_id="continuity-world-model", revision_id="continuity-world-revision",
            model_version="1.0.0", change_class="initial", project_id=self.project_id,
            manuscript_version_id=self.version_id, manuscript_digest=self.manuscript_digest,
            accepted_head_version_id=head_id, accepted_head_digest=head_digest,
            expected_parent_revision_id=None, expected_parent_record_digest=None,
            temporal_binding=temporal_binding, evidence_bindings=[evidence],
            world_objects=objects, assumptions=[assumption], world_claims=[], system_edges=[],
            stocks=[], flows=[], delays=[], feedback_loops=[], mental_models=[],
            compiler_provenance=self._world_provenance("compiler"),
            actor_id="system:continuity-world-fixture", created_at=self.now,
        )
        return self.world_store.append(request)["model"]

    def _create_semantic_candidate(self) -> str:
        revision_id = "continuity-semantic-revision"
        payload = {"candidate": "Mara may have lost the brass key.", "unitId": self.base.scenes[1]["unitId"]}
        batch_payload = {"fixture": "continuity"}
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO semantic_distillation_batches(
                   id,project_id,manuscript_version_id,hierarchy_unit_id,request_id,request_digest,
                   provider_id,provider_version,model_id,model_version,adapter_id,adapter_version,
                   prompt_id,prompt_version,payload_json,payload_digest,candidate_count,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "continuity-semantic-batch", self.project_id, self.version_id,
                    self.base.scenes[1]["unitId"], "continuity-semantic-request", digest_text("request"),
                    "provider:fixture", "1.0.0", "model:fixture", "1.0.0", "adapter:fixture", "1.0.0",
                    "prompt:fixture", "1.0.0", json_dump(batch_payload), digest_text(json_dump(batch_payload)),
                    1, "system:semantic-fixture", self.now,
                ),
            )
            connection.execute(
                """INSERT INTO semantic_distillation_candidates(
                   revision_id,candidate_id,batch_id,project_id,manuscript_version_id,hierarchy_unit_id,
                   candidate_key,semantic_kind,evidence_status,confidence,payload_json,payload_digest,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    revision_id, "continuity-semantic-candidate", "continuity-semantic-batch",
                    self.project_id, self.version_id, self.base.scenes[1]["unitId"],
                    "continuity/key-loss", "entity", "supported", 0.72,
                    json_dump(payload), digest_text(json_dump(payload)), self.now,
                ),
            )
        return revision_id

    def _source_spans(self) -> list[dict]:
        phrases = (
            ("span-earlier-room", "Mara Vale enters the signal room.", self.base.scenes[0], "earlier-state"),
            ("span-earlier-dial", "Captain Vale checks the brass dial.", self.base.scenes[0], "context"),
            ("span-later-gate", "At noon, Mara closes the harbor gate and keeps the storm code quiet.", self.base.scenes[1], "later-state"),
            ("span-later-ferry", "At dusk, the ferry reaches the outer light.", self.base.scenes[2], "counterevidence"),
        )
        spans = []
        for span_id, phrase, scene, role in phrases:
            start = knowledge_fixture.MANUSCRIPT.index(phrase)
            spans.append(self.store.source_span(
                self.project_id, self.version_id, scene["unitId"], start, start + len(phrase), role, span_id
            ))
        return sorted(spans, key=lambda item: item["spanId"])

    def _upstream_refs(self) -> list[dict]:
        coref = self.base.store.coreference.projection(self.project_id)
        cluster = coref["clusters"][0]
        refs = [
            self.store.upstream_ref(self.bundle, "coreference-cluster", cluster["clusterId"], "ref-character-mara"),
            self.store.upstream_ref(self.bundle, "coreference-alias", "alias:captain-vale", "ref-character-captain"),
            self.store.upstream_ref(self.bundle, "temporal-event", "temporal-event-1", "ref-event-one"),
            self.store.upstream_ref(self.bundle, "temporal-event", "temporal-event-2", "ref-event-two"),
            self.store.upstream_ref(self.bundle, "knowledge-claim", "claim:gate-code", "ref-knowledge-gate-code"),
            self.store.upstream_ref(self.bundle, "knowledge-access", "access:mara-secret-route", "ref-knowledge-secret"),
            self.store.upstream_ref(self.bundle, "world-object", "world-place-signal-room", "ref-place-room"),
            self.store.upstream_ref(self.bundle, "world-object", "world-place-outer-light", "ref-place-light"),
            self.store.upstream_ref(self.bundle, "world-object", "world-rule-storm-code", "ref-world-rule"),
            self.store.upstream_ref(self.bundle, "semantic-candidate", self.semantic_revision_id, "ref-semantic-key-loss"),
        ]
        return sorted(refs, key=lambda item: item["refId"])

    @staticmethod
    def _value(*, text: str | None = None, refs: list[str] | None = None, unknown: bool = False) -> dict:
        kind = "unknown" if unknown else ("reference" if refs and len(refs) == 1 else "reference-set" if refs else "status")
        return seal_state_value({
            "schemaVersion": VALUE_SCHEMA_VERSION, "kind": kind, "textValue": text,
            "numberValue": None, "booleanValue": None, "referenceIds": sorted(refs or []),
            "minimum": None, "maximum": None, "unit": None,
        })

    def _provenance(self, suffix: str, *, human: bool = False) -> dict:
        return seal_provenance({
            "schemaVersion": PROVENANCE_SCHEMA_VERSION,
            "actorId": "human:test-author" if human else "system:continuity-fixture",
            "actorKind": "human" if human else "system", "invocationId": f"continuity-{suffix}",
            "providerId": None, "providerVersion": None, "modelId": None, "modelVersion": None,
            "adapterId": None, "adapterVersion": None, "promptId": None, "promptVersion": None,
            "methodId": "continuity-fixture", "methodVersion": "1.0.0", "createdAt": self.now,
            "truthBoundary": "continuity-assertion-or-analysis-not-engine-canon-promotion",
            "canonPromotionClaimed": False, "upstreamMutationClaimed": False,
            "avatarParticipationClaimed": False,
        })

    def _assertion(
        self, domain: str, suffix: str, predicate: str, state_key: str, value: dict, point: int,
        span_id: str, *, mode: str = "source-observation-not-canon", certainty: str = "certain",
        intent: str = "continuity", confidence: float = 0.92, refs: list[str] | None = None,
        related: str | None = None, attestation: str | None = None,
    ) -> dict:
        ref_ids = sorted(set(["ref-character-mara", *(refs or [])]))
        return seal_assertion({
            "schemaVersion": ASSERTION_SCHEMA_VERSION, "assertionId": f"assertion-{suffix}",
            "stableKey": f"assertion/{suffix}", "domain": domain, "subjectRefId": "ref-character-mara",
            "relatedRefId": related, "predicate": predicate, "stateKey": state_key, "value": value,
            "effectiveAt": self.points[point], "endsAt": None, "assertionMode": mode,
            "certainty": certainty, "changeIntent": intent, "evidenceSpanIds": [span_id],
            "upstreamRefIds": ref_ids, "canonAttestationId": attestation, "confidence": confidence,
            "provenance": self._provenance(suffix, human=mode == "human-canon-reference"),
        })

    def _assertion_material(self) -> tuple[list[dict], list[dict]]:
        assertions = []
        pairs = (
            ("inventory", "inventory-key", "has-brass-key", "state/inventory-key", self._value(text="present"), self._value(text="absent"), {}, {}),
            ("injury", "injury-arm", "left-arm-condition", "state/injury-arm", self._value(text="uninjured"), self._value(text="broken"), {}, {}),
            ("ability", "ability-climb", "can-climb", "state/ability-climb", self._value(text="able"), self._value(text="unable"), {}, {"mode": "upstream-candidate-not-canon", "certainty": "probable", "confidence": 0.7, "refs": ["ref-semantic-key-loss"]}),
            ("relationship", "relationship-captain", "trusts", "state/relationship-captain", self._value(text="ally"), self._value(text="estranged"), {"related": "ref-character-captain", "refs": ["ref-character-captain"]}, {"related": "ref-character-captain", "refs": ["ref-character-captain"], "intent": "explicit-intentional-change"}),
            ("knowledge", "knowledge-code", "knows-storm-code", "state/knowledge-code", self._value(text="knows"), self._value(text="unaware"), {"refs": ["ref-knowledge-gate-code"]}, {"refs": ["ref-knowledge-secret"]}),
            ("timeline", "timeline-arrival", "arrival-order", "state/timeline-arrival", self._value(text="before-noon"), self._value(text="after-noon"), {"refs": ["ref-event-one"]}, {"refs": ["ref-event-two"]}),
            ("place", "place-mara", "located-at", "state/place-mara", self._value(refs=["ref-place-room"]), self._value(refs=["ref-place-light"]), {"refs": ["ref-place-room"]}, {"refs": ["ref-place-light"]}),
            ("travel", "travel-route", "route-used", "state/travel-route", self._value(text="harbor-road"), self._value(text="ferry-route"), {}, {}),
            ("world-rule", "world-code-rule", "storm-code-rule", "state/world-code-rule", self._value(text="requires-dial"), self._value(text="requires-no-dial"), {"refs": ["ref-world-rule"]}, {"refs": ["ref-world-rule"]}),
        )
        human_ids = {"assertion-inventory-key-earlier", "assertion-inventory-key-later"}
        for domain, suffix, predicate, key, left, right, left_options, right_options in pairs:
            left_id = f"{suffix}-earlier"
            right_id = f"{suffix}-later"
            if f"assertion-{left_id}" in human_ids:
                left_options = {**left_options, "mode": "human-canon-reference", "attestation": "attestation-inventory"}
                right_options = {**right_options, "mode": "human-canon-reference", "attestation": "attestation-inventory"}
            assertions.extend((
                self._assertion(domain, left_id, predicate, key, left, 0, "span-earlier-room", **left_options),
                self._assertion(domain, right_id, predicate, key, right, 1, "span-later-gate", **right_options),
            ))
        attestation = seal_canon_attestation({
            "schemaVersion": ATTESTATION_SCHEMA_VERSION, "attestationId": "attestation-inventory",
            "decisionId": "decision-inventory", "assertionIds": sorted(human_ids),
            "actorId": "human:test-author", "rationale": "The author identifies both inventory observations as canon references.",
            "createdAt": self.now, "attestationStatus": "human-declared-project-canon-reference",
            "authorityScope": "continuity-reference-only-no-promotion",
        })
        return sorted(assertions, key=lambda item: item["assertionId"]), [attestation]

    def _request(
        self, *, suffix: str = "root", model_id: str = "continuity-model-main",
        assertions: list[dict] | None = None, parent: dict | None = None,
    ) -> dict:
        return build_append_request(
            request_id=f"continuity-request-{suffix}", idempotency_key=f"continuity-idempotency-{suffix}",
            model_id=model_id, revision_id=f"continuity-revision-{suffix}",
            model_version="1.0.0" if parent is None else "1.0.1",
            change_class="initial" if parent is None else "patch", project_id=self.project_id,
            manuscript_version_id=self.version_id, manuscript_digest=self.manuscript_digest,
            expected_parent_revision_id=parent["revisionId"] if parent else None,
            expected_parent_record_digest=parent["recordDigest"] if parent else None,
            binding_bundle=self.bundle, source_spans=self.spans, upstream_refs=self.refs,
            canon_attestations=self.attestations, assertions=assertions or self.assertions,
            compiler_provenance=self._provenance(f"compiler-{suffix}"),
            actor_id="system:continuity-fixture", created_at=self.now,
        )

    def test_all_continuity_domains_classify_contradiction_uncertainty_and_intent(self) -> None:
        model = self.store.append(self._request())["model"]
        self.assertEqual(set(model["continuityIndex"]["domainCounts"]), {
            "inventory", "injury", "ability", "relationship", "knowledge", "timeline", "place", "travel", "world-rule",
        })
        self.assertEqual(9, len(model["tickets"]))
        classes = {item["domain"]: item["findingClass"] for item in model["tickets"]}
        self.assertEqual("uncertainty", classes["ability"])
        self.assertEqual("intentional-change", classes["relationship"])
        self.assertTrue(all(classes[domain] == "contradiction" for domain in set(classes) - {"ability", "relationship"}))
        for ticket in model["tickets"]:
            self.assertGreaterEqual(len(ticket["spanCitations"]), 2)
            self.assertTrue(ticket["conflictingSpanPairs"])
            self.assertTrue(ticket["impact"]["dependentStateKeys"])
            self.assertIn(ticket["severity"], {"critical", "high", "medium", "low"})

    def test_exact_bindings_preserve_source_and_upstream_records(self) -> None:
        head_before = self._head()
        upstream_before = {
            "temporal": self.db.one("SELECT record_json FROM temporal_model_revisions WHERE revision_id=?", (self.base.temporal_model["revisionId"],))["record_json"],
            "knowledge": self.db.one("SELECT record_json FROM knowledge_state_revisions WHERE revision_id=?", (self.knowledge["revisionId"],))["record_json"],
            "world": self.db.one("SELECT record_json FROM world_system_revisions WHERE revision_id=?", (self.world["revisionId"],))["record_json"],
        }
        model = self.store.append(self._request())["model"]
        self.assertEqual(self.bundle["bindingDigest"], model["bindingBundle"]["bindingDigest"])
        self.assertEqual(head_before, self._head())
        self.assertEqual(upstream_before["temporal"], self.db.one("SELECT record_json FROM temporal_model_revisions WHERE revision_id=?", (self.base.temporal_model["revisionId"],))["record_json"])
        self.assertEqual(upstream_before["knowledge"], self.db.one("SELECT record_json FROM knowledge_state_revisions WHERE revision_id=?", (self.knowledge["revisionId"],))["record_json"])
        self.assertEqual(upstream_before["world"], self.db.one("SELECT record_json FROM world_system_revisions WHERE revision_id=?", (self.world["revisionId"],))["record_json"])

    def test_human_fix_and_intentional_change_update_only_dependent_overlay(self) -> None:
        model = self.store.append(self._request())["model"]
        head_before = self._head()
        manuscript_before = self.db.one("SELECT content FROM manuscript_versions WHERE id=?", (self.version_id,))["content"]
        record_before = self.db.one("SELECT record_json FROM continuity_revisions WHERE revision_id=?", (model["revisionId"],))["record_json"]
        inventory = next(item for item in model["tickets"] if item["domain"] == "inventory")
        assertions = sorted(
            [item for item in model["assertions"] if item["assertionId"] in inventory["assertionIds"]],
            key=lambda item: item["effectiveAt"]["storyOrdinal"],
        )
        resolution = seal_resolution({
            "schemaVersion": RESOLUTION_SCHEMA_VERSION, "resolutionId": "resolution-retain-later-inventory",
            "resolutionKind": "retain-later", "sourceAssertionIds": inventory["assertionIds"],
            "targetStateKey": inventory["stateKey"], "value": assertions[1]["value"],
            "effectiveAt": assertions[1]["effectiveAt"],
            "dependentStateKeys": inventory["impact"]["dependentStateKeys"],
            "evidenceSpanIds": sorted(item["spanId"] for item in inventory["spanCitations"]),
            "rationale": "The author retains the later inventory state and explicitly refreshes dependent continuity state.",
        })
        request = build_ticket_review_request(
            request_id="continuity-review-request-inventory", idempotency_key="continuity-review-key-inventory",
            review_id="continuity-review-inventory", ticket=inventory,
            expected_parent_review_id=None, expected_parent_review_digest=None,
            decision="accept-fix", resolution=resolution, actor_id="human:test-author",
            rationale="Accept the cited later inventory state as the continuity overlay.", created_at=self.now,
        )
        reviewed = self.store.review_ticket(request)
        self.assertEqual("resolved", reviewed["projection"]["currentStatus"])
        intentional = next(item for item in model["tickets"] if item["domain"] == "relationship")
        intentional_assertions = sorted(
            [item for item in model["assertions"] if item["assertionId"] in intentional["assertionIds"]],
            key=lambda item: item["effectiveAt"]["storyOrdinal"],
        )
        intentional_resolution = seal_resolution({
            "schemaVersion": RESOLUTION_SCHEMA_VERSION, "resolutionId": "resolution-intentional-relationship",
            "resolutionKind": "intentional-change", "sourceAssertionIds": intentional["assertionIds"],
            "targetStateKey": intentional["stateKey"], "value": intentional_assertions[1]["value"],
            "effectiveAt": intentional_assertions[1]["effectiveAt"],
            "dependentStateKeys": intentional["impact"]["dependentStateKeys"],
            "evidenceSpanIds": sorted(item["spanId"] for item in intentional["spanCitations"]),
            "rationale": "The cited relationship break is an intentional authored change, not an accidental defect.",
        })
        intentional_request = build_ticket_review_request(
            request_id="continuity-review-request-relationship", idempotency_key="continuity-review-key-relationship",
            review_id="continuity-review-relationship", ticket=intentional,
            expected_parent_review_id=None, expected_parent_review_digest=None,
            decision="accept-intentional-change", resolution=intentional_resolution,
            actor_id="human:test-author", rationale="Accept the intentional relationship transition.",
            created_at=self.now,
        )
        intentional_review = self.store.review_ticket(intentional_request)
        self.assertEqual("resolved", intentional_review["projection"]["currentStatus"])
        projection = self.store.state_projection(self.project_id, model["modelId"], model["revisionId"])
        target = next(item for item in projection["entries"] if item["stateKey"] == inventory["stateKey"])
        self.assertEqual("human-resolution-overlay", target["sourceKind"])
        dependent = [item for item in projection["entries"] if item["targetStateKey"] == inventory["stateKey"] and item["dependencyKind"]]
        self.assertEqual(inventory["impact"]["dependentStateKeys"], sorted(item["dependencyKind"] for item in dependent))
        self.assertTrue(all(item["value"]["kind"] == "unknown" for item in dependent))
        self.assertEqual(2, projection["activeUpdateCount"])
        self.assertEqual(head_before, self._head())
        self.assertEqual(manuscript_before, self.db.one("SELECT content FROM manuscript_versions WHERE id=?", (self.version_id,))["content"])
        self.assertEqual(record_before, self.db.one("SELECT record_json FROM continuity_revisions WHERE revision_id=?", (model["revisionId"],))["record_json"])

    def test_place_change_with_explicit_travel_is_not_a_defect(self) -> None:
        travel = self._assertion(
            "travel", "travel-explains-place", "travels-between", "state/travel-explains-place",
            self._value(refs=["ref-place-light", "ref-place-room"]), 1, "span-later-gate",
            refs=["ref-place-light", "ref-place-room"],
        )
        assertions = [item for item in self.assertions if item["domain"] != "travel"] + [travel]
        request = self._request(suffix="travel-explained", model_id="continuity-model-travel", assertions=sorted(assertions, key=lambda item: item["assertionId"]))
        model = self.store.append(request)["model"]
        self.assertNotIn("place", {item["domain"] for item in model["tickets"]})

    def test_review_parent_chain_reopens_without_deleting_resolution_history(self) -> None:
        model = self.store.append(self._request())["model"]
        ticket = next(item for item in model["tickets"] if item["domain"] == "relationship")
        assertions = sorted(
            [item for item in model["assertions"] if item["assertionId"] in ticket["assertionIds"]],
            key=lambda item: item["effectiveAt"]["storyOrdinal"],
        )
        resolution = seal_resolution({
            "schemaVersion": RESOLUTION_SCHEMA_VERSION, "resolutionId": "resolution-chain-intentional",
            "resolutionKind": "intentional-change", "sourceAssertionIds": ticket["assertionIds"],
            "targetStateKey": ticket["stateKey"], "value": assertions[1]["value"],
            "effectiveAt": assertions[1]["effectiveAt"],
            "dependentStateKeys": ticket["impact"]["dependentStateKeys"],
            "evidenceSpanIds": sorted(item["spanId"] for item in ticket["spanCitations"]),
            "rationale": "The author intentionally changes this relationship at the cited scene.",
        })
        accepted_request = build_ticket_review_request(
            request_id="continuity-chain-accept-request", idempotency_key="continuity-chain-accept-key",
            review_id="continuity-chain-accept", ticket=ticket,
            expected_parent_review_id=None, expected_parent_review_digest=None,
            decision="accept-intentional-change", resolution=resolution,
            actor_id="human:test-author", rationale="Accept the authored relationship transition.",
            created_at=self.now,
        )
        accepted = self.store.review_ticket(accepted_request)
        self.assertTrue(self.store.review_ticket(accepted_request)["idempotentReplay"])
        reopen_request = build_ticket_review_request(
            request_id="continuity-chain-reopen-request", idempotency_key="continuity-chain-reopen-key",
            review_id="continuity-chain-reopen", ticket=ticket,
            expected_parent_review_id=accepted["review"]["reviewId"],
            expected_parent_review_digest=accepted["review"]["recordDigest"],
            decision="reopen", resolution=None, actor_id="human:test-author",
            rationale="New cited evidence requires renewed review.", created_at=self.now,
        )
        reopened = self.store.review_ticket(reopen_request)
        self.assertEqual("open", reopened["projection"]["currentStatus"])
        self.assertEqual(2, reopened["projection"]["reviewCount"])
        self.assertEqual(1, len(reopened["projection"]["historicalDependentUpdates"]))
        self.assertIsNone(reopened["projection"]["activeDependentUpdate"])
        state = self.store.state_projection(self.project_id, model["modelId"], model["revisionId"])
        self.assertEqual(0, state["activeUpdateCount"])
        self.assertEqual(1, state["historicalUpdateCount"])
        recovery = self.store.recovery(self.project_id, model["modelId"])
        self.assertFalse(recovery["repairRequired"])
        self.assertEqual(0, recovery["ledgerRowsChanged"])

    def test_stale_source_or_upstream_binding_fails_without_writes(self) -> None:
        request = self._request()
        stale = copy.deepcopy(request)
        stale["sourceSpans"][0]["quote"] = stale["sourceSpans"][0]["quote"] + " drift"
        stale["requestDigest"] = digest_text(json_dump({key: value for key, value in stale.items() if key != "requestDigest"}))
        with self.assertRaises(ContinuityEngineError):
            self.store.append(stale)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM continuity_revisions")["count"])

    def test_version_idempotency_replay_recovery_and_append_only_guards(self) -> None:
        root_request = self._request()
        root = self.store.append(root_request)["model"]
        self.assertTrue(self.store.append(root_request)["idempotentReplay"])
        child = self.store.append(self._request(suffix="patch", parent=root))["model"]
        self.assertEqual("1.0.1", child["modelVersion"])
        self.assertEqual(2, self.store.history(self.project_id, root["modelId"])["revisionCount"])
        replay = self.store.replay(self.project_id, root["modelId"])
        recovery = self.store.recovery(self.project_id, root["modelId"])
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])
        self.assertFalse(recovery["repairRequired"])
        self.assertEqual(0, recovery["ledgerRowsChanged"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE continuity_revisions SET model_version='9.9.9' WHERE revision_id=?", (root["revisionId"],))
        self.db.connection.rollback()
        with self.assertRaises(StaleContinuityRevisionError):
            self.store.append(self._request(suffix="stale", parent=root))

    def test_runtime_contracts_and_published_schemas_are_closed(self) -> None:
        extra = copy.deepcopy(self._request())
        extra["unexpected"] = True
        with self.assertRaisesRegex(ContinuityEngineError, "closed contract"):
            self.store.append(extra)
        schema_names = (
            "continuity-engine-append-request.schema.json", "continuity-engine-revision.schema.json",
            "continuity-engine-common.schema.json",
            "continuity-defect-ticket.schema.json", "continuity-ticket-review-request.schema.json",
            "continuity-ticket-review.schema.json", "continuity-dependent-state-update.schema.json",
            "continuity-state-projection.schema.json", "continuity-engine-replay.schema.json",
            "continuity-engine-recovery.schema.json",
        )

        def assert_closed_objects(node: object, location: str) -> None:
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertFalse(node.get("additionalProperties"), location)
                    if "properties" in node:
                        self.assertEqual(set(node["properties"]), set(node.get("required", [])), location)
                for key, value in node.items():
                    assert_closed_objects(value, f"{location}/{key}")
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    assert_closed_objects(value, f"{location}/{index}")

        for name in schema_names:
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            if name != "continuity-engine-common.schema.json":
                self.assertFalse(schema["additionalProperties"], name)
                self.assertEqual(set(schema["properties"]), set(schema["required"]), name)
            assert_closed_objects(schema, name)


if __name__ == "__main__":
    unittest.main()
