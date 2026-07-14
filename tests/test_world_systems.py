from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.temporal_model import (
    COMPILER_PROVENANCE_SCHEMA_VERSION,
    DURATION_SCHEMA_VERSION,
    EVENT_SCHEMA_VERSION,
    FREQUENCY_SCHEMA_VERSION,
    OCCURRENCE_SCHEMA_VERSION,
    POSITION_SCHEMA_VERSION,
    RELATION_SCHEMA_VERSION,
    TemporalModelStore,
    build_append_request as build_temporal_request,
    seal_compiler_provenance,
    seal_discourse_occurrence,
    seal_duration,
    seal_frequency,
    seal_story_event,
    seal_story_position,
    seal_story_relation,
)
from hapa_wisdom_studio.world_systems import (
    ASSUMPTION_SCHEMA_VERSION,
    AUTHORITY,
    CLAIM_SCHEMA_VERSION,
    DELAY_SCHEMA_VERSION,
    EDGE_SCHEMA_VERSION,
    FLOW_SCHEMA_VERSION,
    LOOP_SCHEMA_VERSION,
    MEASURE_SCHEMA_VERSION,
    MENTAL_MODEL_SCHEMA_VERSION,
    OBJECT_SCHEMA_VERSION,
    PROVENANCE_SCHEMA_VERSION,
    RELEVANCE_SCHEMA_VERSION,
    STOCK_SCHEMA_VERSION,
    WorldSystemsError,
    WorldSystemsStore,
    build_append_request,
    build_ticket_review_request,
    compute_conflicts,
    seal_assumption,
    seal_delay,
    seal_evidence_binding,
    seal_feedback_loop,
    seal_flow,
    seal_measure,
    seal_mental_model,
    seal_provenance,
    seal_relevance,
    seal_stock,
    seal_system_edge,
    seal_world_claim,
    seal_world_object,
)


ROOT = Path(__file__).resolve().parents[1]
MANUSCRIPT = """# Chapter One

At dawn, Lio enters the salt exchange beneath the painted harbor arch.

***

At noon, the Tide Council releases one water ration to the Lantern Guild.

***

At dusk, the exhausted cistern drives prices higher and public trust lower.
"""


class WorldSystemsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "world.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("System Harbor")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, MANUSCRIPT, "world.md")
        self.version_id = self.ingest["manuscriptVersionId"]
        self.manuscript_digest = self.ingest["contentDigest"]
        self.now = utc_now()
        self.hierarchy = HierarchyStore(self.db).inspect(self.project_id, self.version_id)
        self.scenes = [item for item in self.hierarchy["units"] if item["type"] == "scene"][:3]
        self.assertEqual(len(self.scenes), 3)
        self._create_temporal_model()
        self._create_semantic_candidate()
        self.store = WorldSystemsStore(self.db)
        self.temporal_binding = self.store.temporal_model_binding(
            self.project_id, self.temporal_record["modelId"], self.temporal_record["revisionId"]
        )
        self.points = [
            self.store.temporal_point(self.temporal_binding, f"event-{index}", f"occurrence-{index}")
            for index in (1, 2, 3)
        ]
        self.evidence = self._evidence()
        self.material = self._material()

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _head(self) -> tuple[str, str]:
        project = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,))
        version = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (project["current_manuscript_version_id"],))
        return project["current_manuscript_version_id"], version["content_digest"]

    @staticmethod
    def _duration(source_id: str, value: float, unit: str) -> dict:
        return seal_duration({
            "schemaVersion": DURATION_SCHEMA_VERSION, "kind": "exact", "minimum": value,
            "maximum": value, "unit": unit, "sourceBindingIds": [source_id],
        })

    def _create_temporal_model(self) -> None:
        temporal = TemporalModelStore(self.db)
        sources = [
            temporal.hierarchy_source_binding(
                self.project_id, self.version_id, scene["unitId"], f"temporal-source-{index}"
            )
            for index, scene in enumerate(self.scenes, start=1)
        ]
        events = []
        occurrences = []
        for index, source in enumerate(sources, start=1):
            source_id = source["sourceBindingId"]
            events.append(seal_story_event({
                "schemaVersion": EVENT_SCHEMA_VERSION, "eventId": f"event-{index}",
                "stableKey": f"world/event-{index}", "storyObjectIds": [],
                "storyPosition": seal_story_position({
                    "schemaVersion": POSITION_SCHEMA_VERSION, "storyOrdinal": index,
                    "calendarTime": None, "precision": "exact", "sourceBindingIds": [source_id],
                }),
                "storyDuration": self._duration(source_id, 1, "story-beats"),
                "frequency": seal_frequency({
                    "schemaVersion": FREQUENCY_SCHEMA_VERSION, "frequencyMode": "singulative",
                    "repetitionMode": "none", "storyOccurrenceCount": 1,
                    "discoursePresentationCount": 1, "sourceBindingIds": [source_id],
                }),
                "sourceBindingIds": [source_id], "truthStatus": "source-supported",
            }))
            occurrences.append(seal_discourse_occurrence({
                "schemaVersion": OCCURRENCE_SCHEMA_VERSION, "occurrenceId": f"occurrence-{index}",
                "eventId": f"event-{index}", "discourseOrdinal": index,
                "presentationMode": "scene", "displacement": "none", "referenceOccurrenceId": None,
                "hierarchyUnitIds": [self.scenes[index - 1]["unitId"]],
                "discourseDuration": self._duration(source_id, 15, "words"),
                "sourceBindingIds": [source_id], "truthStatus": "source-supported",
            }))
        relations = [
            seal_story_relation({
                "schemaVersion": RELATION_SCHEMA_VERSION, "relationId": f"relation-{index}-{index + 1}",
                "stableKey": f"world/relation-{index}-{index + 1}", "fromEventId": f"event-{index}",
                "toEventId": f"event-{index + 1}", "relationType": "before",
                "sourceBindingIds": sorted((sources[index - 1]["sourceBindingId"], sources[index]["sourceBindingId"])),
                "truthStatus": "source-supported",
            })
            for index in (1, 2)
        ]
        compiler = seal_compiler_provenance({
            "schemaVersion": COMPILER_PROVENANCE_SCHEMA_VERSION, "actorId": "system:world-fixture",
            "actorKind": "system", "invocationId": "temporal-world-fixture", "producerId": "world-test",
            "producerVersion": "1.0.0", "modelId": None, "modelVersion": None, "adapterId": None,
            "adapterVersion": None, "promptId": None, "promptVersion": None, "createdAt": self.now,
            "truthBoundary": "temporal-analysis-candidate-not-canon", "avatarParticipationClaimed": False,
        })
        head_id, head_digest = self._head()
        request = build_temporal_request(
            request_id="temporal-world-request", idempotency_key="temporal-world-idempotency",
            model_id="temporal-world-model", revision_id="temporal-world-revision", model_version="1.0.0",
            change_class="initial", project_id=self.project_id, manuscript_version_id=self.version_id,
            manuscript_digest=self.manuscript_digest, accepted_head_version_id=head_id,
            accepted_head_digest=head_digest, hierarchy_manifest_id=self.hierarchy["manifestId"],
            hierarchy_projection_digest=self.hierarchy["projectionDigest"], expected_parent_revision_id=None,
            expected_parent_record_digest=None, source_bindings=sources, story_events=events,
            story_relations=relations, discourse_occurrences=occurrences, discourse_transitions=[],
            compiler_provenance=compiler, actor_id="system:world-fixture", created_at=self.now,
        )
        self.temporal_record = temporal.append(request)["model"]

    def _create_semantic_candidate(self) -> None:
        candidate = {"candidate": "The exhausted cistern increases price pressure."}
        candidate_digest = digest_text(json_dump(candidate))
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO semantic_distillation_batches(
                   id,project_id,manuscript_version_id,hierarchy_unit_id,request_id,request_digest,
                   provider_id,provider_version,model_id,model_version,adapter_id,adapter_version,
                   prompt_id,prompt_version,payload_json,payload_digest,candidate_count,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "batch-world", self.project_id, self.version_id, self.scenes[2]["unitId"],
                    "semantic-world-request", "a" * 64, "fixture-provider", "1.0.0", "fixture-model",
                    "1.0.0", "fixture-adapter", "1.0.0", "fixture-prompt", "1.0.0", "{}",
                    "b" * 64, 1, "system:semantic-fixture", self.now,
                ),
            )
            connection.execute(
                """INSERT INTO semantic_distillation_candidates(
                   revision_id,candidate_id,batch_id,project_id,manuscript_version_id,hierarchy_unit_id,
                   candidate_key,semantic_kind,evidence_status,confidence,payload_json,payload_digest,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "semantic-world-revision", "semantic-world-candidate", "batch-world", self.project_id,
                    self.version_id, self.scenes[2]["unitId"], "world/cistern-pressure", "world-system",
                    "supported", 0.83, json_dump(candidate), candidate_digest, self.now,
                ),
            )

    def _evidence(self) -> list[dict]:
        prose = self.store.prose_evidence_binding(
            self.project_id, self.version_id, self.scenes[1]["unitId"], "evidence-prose"
        )
        contradicts = self.store.prose_evidence_binding(
            self.project_id, self.version_id, self.scenes[2]["unitId"], "evidence-prose-contradicts",
            role="contradicts",
        )
        semantic = self.store.semantic_evidence_binding(
            self.project_id, "semantic-world-revision", "evidence-semantic"
        )
        entry = self.store.source_registry.entry("S4")
        locator = entry["sectionLocators"][0]["locatorId"]
        research = self.store.research_evidence_binding("S4", locator, "evidence-research")
        return sorted((prose, contradicts, semantic, research), key=lambda item: item["evidenceId"])

    def _provenance(self, suffix: str, *, human: bool = False) -> dict:
        return seal_provenance({
            "schemaVersion": PROVENANCE_SCHEMA_VERSION,
            "actorId": "human:test-author" if human else "system:world-test",
            "actorKind": "human" if human else "system", "invocationId": f"world-compile-{suffix}",
            "providerId": None, "providerVersion": None, "modelId": None, "modelVersion": None,
            "adapterId": None, "adapterVersion": None, "promptId": None, "promptVersion": None,
            "methodId": "world-system-fixture", "methodVersion": "1.0.0", "createdAt": self.now,
            "truthBoundary": "world-systems-analysis-candidate-not-canon", "canonClaimed": False,
            "avatarParticipationClaimed": False,
        })

    @staticmethod
    def _relevance(classification: str, evidence_id: str, role: str) -> dict:
        return seal_relevance({
            "schemaVersion": RELEVANCE_SCHEMA_VERSION, "classification": classification,
            "structuralRole": role, "rationale": f"Fixture classifies this detail as {classification}.",
            "evidenceBindingIds": [evidence_id],
        })

    def _object(
        self, suffix: str, kind: str, *, evidence_id: str = "evidence-prose",
        truth: str = "source-supported-not-canon", classification: str = "structural",
        role: str | None = None,
    ) -> dict:
        role = role or (kind if kind in ("constraint", "resource", "rule", "institution", "pressure") else "setting")
        return seal_world_object({
            "schemaVersion": OBJECT_SCHEMA_VERSION, "objectId": f"object-{suffix}",
            "stableKey": f"world/{suffix}", "objectKind": kind, "name": suffix.replace("-", " ").title(),
            "description": f"Evidence-bound fixture {kind}.", "truthStatus": truth,
            "evidenceStatus": "supported", "confidence": 0.85, "evidenceBindingIds": [evidence_id],
            "relevance": self._relevance(classification, evidence_id, role),
            "provenance": self._provenance(f"object-{suffix}"),
        })

    def _material(self) -> dict[str, list[dict]]:
        objects = [
            self._object("harbor", "place"), self._object("lantern-guild", "faction"),
            self._object("tide-council", "institution"),
            self._object("ration-law", "rule", evidence_id="evidence-research", truth="research-supported-not-canon"),
            self._object("water", "resource"), self._object("locked-gate", "constraint"),
            self._object("price-pressure", "pressure", evidence_id="evidence-semantic", truth="candidate-supported-not-canon"),
            self._object("painted-arch", "place", classification="decorative", role="texture"),
        ]
        assumptions = [
            seal_assumption({
                "schemaVersion": ASSUMPTION_SCHEMA_VERSION, "assumptionId": "assumption-ration-scarcity",
                "stableKey": "world/assumption-ration-scarcity",
                "statement": "Water rations are scarce enough to affect institutional behavior.",
                "assumptionStatus": "source-supported-not-canon", "confidence": 0.8,
                "evidenceBindingIds": ["evidence-prose"], "provenance": self._provenance("assumption"),
            })
        ]
        claims = [
            seal_world_claim({
                "schemaVersion": CLAIM_SCHEMA_VERSION, "claimId": "claim-council-controls-rations",
                "stableKey": "world/claim-council-controls-rations", "subjectObjectId": "object-tide-council",
                "claimType": "capacity", "predicate": "controls-water-rations",
                "proposition": "The Tide Council controls water-ration releases.", "effectiveAt": self.points[1],
                "truthStatus": "source-supported-not-canon", "evidenceStatus": "supported", "confidence": 0.91,
                "evidenceBindingIds": ["evidence-prose"],
                "relevance": self._relevance("structural", "evidence-prose", "institution"),
                "provenance": self._provenance("claim"),
            })
        ]
        edges = [
            seal_system_edge({
                "schemaVersion": EDGE_SCHEMA_VERSION, "edgeId": "edge-council-supplies-guild",
                "stableKey": "world/edge-council-supplies-guild", "fromObjectId": "object-tide-council",
                "toObjectId": "object-lantern-guild", "edgeType": "supplies", "polarity": "positive",
                "assumptionIds": ["assumption-ration-scarcity"], "effectiveAt": self.points[1],
                "truthStatus": "source-supported-not-canon", "evidenceStatus": "supported", "confidence": 0.85,
                "evidenceBindingIds": ["evidence-prose"],
                "relevance": self._relevance("structural", "evidence-prose", "cause"),
                "provenance": self._provenance("edge-supply"),
            }),
            seal_system_edge({
                "schemaVersion": EDGE_SCHEMA_VERSION, "edgeId": "edge-pressure-constrains-water",
                "stableKey": "world/edge-pressure-constrains-water", "fromObjectId": "object-price-pressure",
                "toObjectId": "object-water", "edgeType": "constrains", "polarity": "negative",
                "assumptionIds": ["assumption-ration-scarcity"], "effectiveAt": self.points[2],
                "truthStatus": "candidate-supported-not-canon", "evidenceStatus": "supported", "confidence": 0.78,
                "evidenceBindingIds": ["evidence-semantic"],
                "relevance": self._relevance("structural", "evidence-semantic", "pressure"),
                "provenance": self._provenance("edge-pressure"),
            }),
        ]
        measure = seal_measure({
            "schemaVersion": MEASURE_SCHEMA_VERSION, "kind": "exact", "minimum": 1,
            "maximum": 1, "unit": "ration", "qualitativeLabel": None,
            "evidenceBindingIds": ["evidence-prose"],
        })
        stocks = [
            seal_stock({
                "schemaVersion": STOCK_SCHEMA_VERSION, "stockId": "stock-council-water",
                "stableKey": "world/stock-council-water", "resourceObjectId": "object-water",
                "holderObjectId": "object-tide-council", "level": measure, "effectiveAt": self.points[0],
                "assumptionIds": ["assumption-ration-scarcity"], "truthStatus": "source-supported-not-canon",
                "evidenceStatus": "supported", "confidence": 0.8, "evidenceBindingIds": ["evidence-prose"],
                "relevance": self._relevance("structural", "evidence-prose", "resource"),
                "provenance": self._provenance("stock-council"),
            }),
            seal_stock({
                "schemaVersion": STOCK_SCHEMA_VERSION, "stockId": "stock-guild-water",
                "stableKey": "world/stock-guild-water", "resourceObjectId": "object-water",
                "holderObjectId": "object-lantern-guild", "level": measure, "effectiveAt": self.points[1],
                "assumptionIds": ["assumption-ration-scarcity"], "truthStatus": "source-supported-not-canon",
                "evidenceStatus": "supported", "confidence": 0.8, "evidenceBindingIds": ["evidence-prose"],
                "relevance": self._relevance("structural", "evidence-prose", "resource"),
                "provenance": self._provenance("stock-guild"),
            }),
        ]
        delay = seal_delay({
            "schemaVersion": DELAY_SCHEMA_VERSION, "delayId": "delay-ration-transfer",
            "stableKey": "world/delay-ration-transfer", "causeRefType": "system-edge",
            "causeRefId": "edge-council-supplies-guild", "effectRefType": "stock",
            "effectRefId": "stock-guild-water", "duration": seal_measure({
                "schemaVersion": MEASURE_SCHEMA_VERSION, "kind": "exact", "minimum": 1,
                "maximum": 1, "unit": "story-beat", "qualitativeLabel": None,
                "evidenceBindingIds": ["evidence-prose"],
            }),
            "startsAt": self.points[0], "endsAt": self.points[1],
            "assumptionIds": ["assumption-ration-scarcity"], "truthStatus": "source-supported-not-canon",
            "evidenceStatus": "supported", "confidence": 0.75, "evidenceBindingIds": ["evidence-prose"],
            "relevance": self._relevance("structural", "evidence-prose", "cause"),
            "provenance": self._provenance("delay"),
        })
        flow = seal_flow({
            "schemaVersion": FLOW_SCHEMA_VERSION, "flowId": "flow-water-ration",
            "stableKey": "world/flow-water-ration", "sourceStockId": "stock-council-water",
            "targetStockId": "stock-guild-water", "resourceObjectId": "object-water",
            "flowType": "transfer", "rate": measure, "polarity": "positive",
            "delayId": "delay-ration-transfer", "effectiveAt": self.points[1],
            "assumptionIds": ["assumption-ration-scarcity"], "truthStatus": "source-supported-not-canon",
            "evidenceStatus": "supported", "confidence": 0.86, "evidenceBindingIds": ["evidence-prose"],
            "relevance": self._relevance("structural", "evidence-prose", "resource"),
            "provenance": self._provenance("flow"),
        })
        loop = seal_feedback_loop({
            "schemaVersion": LOOP_SCHEMA_VERSION, "loopId": "loop-scarcity-price",
            "stableKey": "world/loop-scarcity-price", "loopType": "reinforcing",
            "memberEdgeIds": ["edge-pressure-constrains-water"], "memberFlowIds": ["flow-water-ration"],
            "netPolarity": "positive", "delayIds": ["delay-ration-transfer"],
            "assumptionIds": ["assumption-ration-scarcity"], "truthStatus": "research-supported-not-canon",
            "evidenceStatus": "supported", "confidence": 0.67, "evidenceBindingIds": ["evidence-research"],
            "relevance": self._relevance("structural", "evidence-research", "cause"),
            "provenance": self._provenance("loop"),
        })
        mental = seal_mental_model({
            "schemaVersion": MENTAL_MODEL_SCHEMA_VERSION, "mentalModelId": "mental-guild-scarcity",
            "stableKey": "world/mental-guild-scarcity", "holderKind": "faction",
            "holderRef": "object-lantern-guild", "statement": "The guild attributes all price pressure to water scarcity.",
            "representedObjectIds": ["object-price-pressure", "object-water"], "representedClaimIds": [],
            "assumptionIds": ["assumption-ration-scarcity"], "effectiveAt": self.points[2],
            "mentalModelStatus": "attributed", "truthStatus": "candidate-supported-not-canon",
            "evidenceStatus": "supported", "confidence": 0.7, "evidenceBindingIds": ["evidence-semantic"],
            "relevance": self._relevance("structural", "evidence-semantic", "cause"),
            "provenance": self._provenance("mental"),
        })
        return {
            "world_objects": sorted(objects, key=lambda item: item["objectId"]),
            "assumptions": assumptions, "world_claims": claims,
            "system_edges": sorted(edges, key=lambda item: item["edgeId"]),
            "stocks": sorted(stocks, key=lambda item: item["stockId"]), "flows": [flow],
            "delays": [delay], "feedback_loops": [loop], "mental_models": [mental],
        }

    def _request(
        self, *, suffix: str = "root", material: dict | None = None,
        parent: dict | None = None, evidence: list[dict] | None = None,
    ) -> dict:
        head_id, head_digest = self._head()
        material = material or self.material
        return build_append_request(
            request_id=f"world-request-{suffix}", idempotency_key=f"world-idempotency-{suffix}",
            model_id="world-model", revision_id=f"world-revision-{suffix}",
            model_version="1.0.0" if parent is None else "1.0.1",
            change_class="initial" if parent is None else "patch", project_id=self.project_id,
            manuscript_version_id=self.version_id, manuscript_digest=self.manuscript_digest,
            accepted_head_version_id=head_id, accepted_head_digest=head_digest,
            expected_parent_revision_id=parent["revisionId"] if parent else None,
            expected_parent_record_digest=parent["recordDigest"] if parent else None,
            temporal_binding=self.temporal_binding, evidence_bindings=evidence or self.evidence,
            compiler_provenance=self._provenance(f"compiler-{suffix}"),
            actor_id="system:world-test", created_at=self.now, **material,
        )

    def _conflicting_material(self) -> dict[str, list[dict]]:
        material = copy.deepcopy(self.material)
        mixed_ids = ["evidence-prose", "evidence-prose-contradicts"]
        material["world_claims"] = sorted([
            seal_world_claim({
                "schemaVersion": CLAIM_SCHEMA_VERSION, "claimId": "claim-ration-rule-a",
                "stableKey": "world/claim-ration-rule-a", "subjectObjectId": "object-ration-law",
                "claimType": "rule", "predicate": "ration-limit",
                "proposition": "The law permits one ration per guild.", "effectiveAt": self.points[1],
                "truthStatus": "source-supported-not-canon", "evidenceStatus": "mixed", "confidence": 0.6,
                "evidenceBindingIds": mixed_ids,
                "relevance": self._relevance("structural", "evidence-prose", "rule"),
                "provenance": self._provenance("claim-conflict-a"),
            }),
            seal_world_claim({
                "schemaVersion": CLAIM_SCHEMA_VERSION, "claimId": "claim-ration-rule-b",
                "stableKey": "world/claim-ration-rule-b", "subjectObjectId": "object-ration-law",
                "claimType": "rule", "predicate": "ration-limit",
                "proposition": "The law permits two rations per guild.", "effectiveAt": self.points[1],
                "truthStatus": "source-supported-not-canon", "evidenceStatus": "supported", "confidence": 0.7,
                "evidenceBindingIds": ["evidence-prose"],
                "relevance": self._relevance("decorative", "evidence-prose", "symbol"),
                "provenance": self._provenance("claim-conflict-b"),
            }),
            *material["world_claims"],
        ], key=lambda item: item["claimId"])
        return material

    def test_exact_prose_semantic_research_and_temporal_evidence_is_preserved_without_head_mutation(self) -> None:
        head_before = self._head()
        result = self.store.append(self._request())
        model = result["model"]
        by_type = {item["evidenceType"]: item for item in model["evidenceBindings"] if item["evidenceRole"] == "supports"}
        self.assertEqual(by_type["prose-unit"]["unitDigest"], self.scenes[1]["contentDigest"])
        self.assertEqual(by_type["semantic-candidate"]["candidateRevisionId"], "semantic-world-revision")
        self.assertEqual(by_type["semantic-candidate"]["providerProvenance"]["modelId"], "fixture-model")
        self.assertEqual(by_type["semantic-candidate"]["truthStatus"], "semantic-candidate-not-canon")
        self.assertEqual(by_type["research-section"]["sourceId"], "S4")
        self.assertTrue(by_type["research-section"]["citationUri"].startswith("hapa-cite://"))
        self.assertEqual(model["temporalBinding"]["temporalRevisionId"], self.temporal_record["revisionId"])
        self.assertEqual(self._head(), head_before)
        self.assertFalse(model["authority"]["canonMutationPerformed"])

    def test_world_domains_edges_assumptions_and_relevance_projection_are_first_class(self) -> None:
        model = self.store.append(self._request())["model"]
        self.assertEqual(
            {item["objectKind"] for item in model["worldObjects"]},
            {"place", "faction", "institution", "rule", "resource", "constraint", "pressure"},
        )
        self.assertTrue(all(item["polarity"] in {"positive", "negative", "mixed", "neutral", "unknown"} for item in model["systemEdges"]))
        self.assertTrue(all(item["assumptionIds"] for item in model["systemEdges"]))
        decorative = self.store.projection(self.project_id, "world-model", relevance="decorative")
        structural = self.store.projection(self.project_id, "world-model", relevance="structural")
        self.assertEqual([item["objectId"] for item in decorative["worldObjects"]], ["object-painted-arch"])
        self.assertGreater(len(structural["worldObjects"]), len(decorative["worldObjects"]))
        self.assertEqual(model["systemIndex"]["relevanceCounts"]["decorative"], 1)

    def test_stocks_flows_delays_feedback_and_mental_models_bind_exact_story_time(self) -> None:
        model = self.store.append(self._request())["model"]
        self.assertEqual(model["stocks"][0]["level"]["unit"], "ration")
        self.assertEqual(model["flows"][0]["sourceStockId"], "stock-council-water")
        self.assertEqual(model["flows"][0]["delayId"], "delay-ration-transfer")
        self.assertLess(model["delays"][0]["startsAt"]["storyOrdinal"], model["delays"][0]["endsAt"]["storyOrdinal"])
        self.assertEqual(model["feedbackLoops"][0]["loopType"], "reinforcing")
        mental = model["mentalModels"][0]
        self.assertEqual(mental["holderKind"], "faction")
        self.assertEqual(mental["truthStatus"], "candidate-supported-not-canon")
        self.assertEqual(mental["effectiveAt"]["temporalRecordDigest"], model["temporalBinding"]["temporalRecordDigest"])

    def test_conflicts_are_deterministic_reviewable_and_reviews_do_not_rewrite_model(self) -> None:
        request = self._request(material=self._conflicting_material())
        self.assertEqual(compute_conflicts(request), compute_conflicts(request))
        model = self.store.append(request)["model"]
        conflict_types = {item["conflictType"] for item in model["conflicts"]["tickets"]}
        self.assertTrue({"claim-contradiction", "source-evidence-conflict", "relevance-classification-conflict"}.issubset(conflict_types))
        ticket = next(item for item in model["conflicts"]["tickets"] if item["conflictType"] == "claim-contradiction")
        review_request = build_ticket_review_request(
            request_id="world-review-request", idempotency_key="world-review-idempotency",
            ticket_id=ticket["ticketId"], decision="acknowledge",
            rationale="The author will reconcile the competing ration rules.",
            expected_parent_review_id=None, expected_parent_review_digest=None,
            actor_id="human:test-author", created_at=self.now,
        )
        before = self.store.get(self.project_id, "world-model")["recordDigest"]
        review = self.store.review_ticket(review_request)
        self.assertEqual(review["review"]["resultingStatus"], "acknowledged")
        self.assertFalse(review["review"]["authority"]["worldModelMutationPerformed"])
        self.assertTrue(self.store.review_ticket(review_request)["idempotentReplay"])
        self.assertEqual(self.store.get(self.project_id, "world-model")["recordDigest"], before)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE world_system_ticket_reviews SET decision='dismiss' WHERE review_id=?",
                (review["review"]["reviewId"],),
            )

    def test_fabricated_source_binding_fails_closed_without_partial_writes(self) -> None:
        stale = copy.deepcopy(next(item for item in self.evidence if item["evidenceId"] == "evidence-prose"))
        stale.pop("evidenceDigest")
        stale["unitDigest"] = "f" * 64
        stale = seal_evidence_binding(stale)
        evidence = [stale if item["evidenceId"] == "evidence-prose" else item for item in self.evidence]
        request = self._request(evidence=sorted(evidence, key=lambda item: item["evidenceId"]))
        with self.assertRaisesRegex(WorldSystemsError, "evidence binding drifted"):
            self.store.append(request)
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM world_system_revisions")["n"], 0)
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM world_system_models")["n"], 0)

    def test_semver_idempotency_replay_and_append_only_storage(self) -> None:
        root_request = self._request()
        root = self.store.append(root_request)["model"]
        replayed = self.store.append(root_request)
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(replayed["model"]["recordDigest"], root["recordDigest"])
        patch = self.store.append(self._request(suffix="patch", parent=root))["model"]
        self.assertEqual(patch["modelVersion"], "1.0.1")
        replay = self.store.replay(self.project_id, "world-model")
        self.assertTrue(replay["deterministic"])
        self.assertEqual(replay["revisionCount"], 2)
        self.assertEqual(replay["ledgerRowsChanged"], 0)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE world_system_revisions SET model_version='9.9.9' WHERE revision_id=?",
                (root["revisionId"],),
            )

    def test_closed_contracts_truth_boundaries_and_reference_rules_fail_closed(self) -> None:
        raw = copy.deepcopy(self.material["world_objects"][0])
        raw.pop("objectDigest")
        raw["surprise"] = "field"
        with self.assertRaisesRegex(WorldSystemsError, "closed contract"):
            seal_world_object(raw)
        raw = copy.deepcopy(self.material["system_edges"][0])
        raw.pop("edgeDigest")
        raw["assumptionIds"] = []
        with self.assertRaises(WorldSystemsError):
            seal_system_edge(raw)
        raw = copy.deepcopy(self._provenance("forbidden"))
        raw.pop("provenanceDigest")
        raw["canonClaimed"] = True
        with self.assertRaisesRegex(WorldSystemsError, "cannot claim canon"):
            seal_provenance(raw)

    def test_published_world_system_schemas_are_closed_and_match_runtime_versions(self) -> None:
        expected = {
            "world-systems-append-request.schema.json": "hapa.world-systems-append-request.v1",
            "world-systems-revision.schema.json": "hapa.world-systems-revision.v1",
            "world-system-conflict-ticket.schema.json": "hapa.world-system-conflict-ticket.v1",
            "world-system-ticket-review-request.schema.json": "hapa.world-system-ticket-review-request.v1",
            "world-system-ticket-review.schema.json": "hapa.world-system-ticket-review.v1",
            "world-systems-projection.schema.json": "hapa.world-systems-projection.v1",
            "world-systems-replay.schema.json": "hapa.world-systems-replay.v1",
        }
        for name, version in expected.items():
            document = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(document["additionalProperties"], name)
            self.assertEqual(document["properties"]["schemaVersion"]["const"], version, name)
            self.assertEqual(set(document["required"]), set(document["properties"]), name)
