from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.character_coreference import COMMAND_VERSION, CharacterCoreferenceStore
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.knowledge_belief_state import (
    ACCESS_SCHEMA_VERSION,
    AUTHORITY,
    CLAIM_SCHEMA_VERSION,
    PERSPECTIVE_SCHEMA_VERSION,
    PROVENANCE_SCHEMA_VERSION,
    REVIEW_AUTHORITY,
    KnowledgeBeliefStateService,
    KnowledgeBeliefStateStore,
    KnowledgeStateError,
    StaleKnowledgeRevisionError,
    build_append_request,
    build_ticket_review_request,
    seal_access_state,
    seal_claim,
    seal_identity_binding,
    seal_perspective,
    seal_provenance,
    seal_temporal_point,
)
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


ROOT = Path(__file__).resolve().parents[1]
MANUSCRIPT = """# Chapter One

Mara Vale enters the signal room. Captain Vale checks the brass dial.

***

At noon, Mara closes the harbor gate and keeps the storm code quiet.

***

At dusk, the ferry reaches the outer light.
"""


class KnowledgeBeliefStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "knowledge.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Knowledge Harbor")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, MANUSCRIPT, "knowledge.md")
        self.version_id = self.ingest["manuscriptVersionId"]
        self.manuscript_digest = self.ingest["contentDigest"]
        self.now = utc_now()
        self._create_character_identity()
        self._create_temporal_model()
        self.service = KnowledgeBeliefStateService(self.db)
        self.store = self.service.store
        self.identity = self.store.character_identity_binding(
            self.project_id, "identity:mara-vale", "alias:mara-vale"
        )
        self.temporal_binding = self.store.temporal_model_binding(
            self.project_id, self.temporal_model["modelId"], self.temporal_model["revisionId"]
        )
        self.points = [
            self.store.temporal_point(
                self.temporal_binding,
                f"temporal-event-{index}",
                f"temporal-occurrence-{index}",
            )
            for index in (1, 2, 3)
        ]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _head(self) -> tuple[str, str]:
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,)
        )
        version = self.db.one(
            "SELECT content_digest FROM manuscript_versions WHERE id=?",
            (project["current_manuscript_version_id"],),
        )
        return project["current_manuscript_version_id"], version["content_digest"]

    def _create_character_identity(self) -> None:
        with self.db.transaction() as connection:
            for index, object_id in enumerate(("character:mara", "character:captain"), start=1):
                connection.execute(
                    "INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (object_id, self.project_id, "character", f"character-{index}", self.now, self.now),
                )
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (self.version_id,))
        source = self.db.one("SELECT * FROM source_documents WHERE id=?", (version["source_document_id"],))
        aliases = [
            {"aliasId": "alias:captain-vale", "surfaceForm": "Captain Vale", "characterObjectId": "character:captain"},
            {"aliasId": "alias:mara-vale", "surfaceForm": "Mara Vale", "characterObjectId": "character:mara"},
        ]
        chunks = self.db.all(
            "SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal", (self.version_id,)
        )
        evidence = []
        for alias in aliases:
            start = MANUSCRIPT.index(alias["surfaceForm"])
            end = start + len(alias["surfaceForm"])
            chunk = next(
                item for item in chunks
                if int(item["start_offset"]) <= start and end <= int(item["end_offset"])
            )
            item = {
                "evidenceId": f"evidence:identity:{alias['aliasId'].split(':')[-1]}",
                "aliasId": alias["aliasId"],
                "sourceType": "manuscript-span",
                "projectId": self.project_id,
                "sourceDocumentId": source["id"],
                "sourceDocumentDigest": source["content_digest"],
                "manuscriptVersionId": self.version_id,
                "manuscriptDigest": self.manuscript_digest,
                "chunkId": chunk["id"],
                "chunkDigest": chunk["content_digest"],
                "spanStartOffset": start,
                "spanEndOffset": end,
                "quote": MANUSCRIPT[start:end],
                "quoteDigest": digest_text(MANUSCRIPT[start:end]),
                "mentionStartOffset": start,
                "mentionEndOffset": end,
                "mentionText": alias["surfaceForm"],
                "mentionDigest": digest_text(alias["surfaceForm"]),
                "evidenceRole": "supports-same-character",
                "truthStatus": "source-text",
            }
            item["recordDigest"] = digest_text(json_dump(item))
            evidence.append(item)
        coreference = CharacterCoreferenceStore(self.db)
        coreference.append(self.project_id, {
            "schemaVersion": COMMAND_VERSION,
            "resolutionId": "coreference:mara-merge",
            "expectedParentResolutionId": None,
            "expectedParentRecordDigest": None,
            "operation": "merge",
            "aliases": aliases,
            "canonicalAliasId": "alias:mara-vale",
            "certainty": "confirmed",
            "confidence": 0.98,
            "collisionKey": None,
            "supersedesResolutionIds": [],
            "reversesResolutionId": None,
            "evidence": evidence,
            "rationale": "The author explicitly models these mentions as one narrative identity.",
            "provenance": {
                "actorId": "human:test-author",
                "actorType": "human",
                "executionId": None,
                "runId": None,
                "providerId": None,
                "modelId": None,
                "invocationId": None,
                "method": "author-coreference-review",
                "methodVersion": "1.0.0",
                "truthStatus": "human-decision",
            },
        })

    @staticmethod
    def _duration(source_id: str, amount: float, unit: str) -> dict:
        return seal_duration({
            "schemaVersion": DURATION_SCHEMA_VERSION,
            "kind": "exact",
            "minimum": amount,
            "maximum": amount,
            "unit": unit,
            "sourceBindingIds": [source_id],
        })

    def _create_temporal_model(self) -> None:
        hierarchy = HierarchyStore(self.db).inspect(self.project_id, self.version_id)
        scenes = [item for item in hierarchy["units"] if item["type"] == "scene"][:3]
        self.scenes = scenes
        temporal = TemporalModelStore(self.db)
        sources = [
            temporal.hierarchy_source_binding(
                self.project_id, self.version_id, scene["unitId"], f"temporal-source-{index}"
            )
            for index, scene in enumerate(scenes, start=1)
        ]
        self.sources = sources
        events = []
        occurrences = []
        for index, source in enumerate(sources, start=1):
            source_id = source["sourceBindingId"]
            position = seal_story_position({
                "schemaVersion": POSITION_SCHEMA_VERSION,
                "storyOrdinal": index,
                "calendarTime": None,
                "precision": "exact",
                "sourceBindingIds": [source_id],
            })
            frequency = seal_frequency({
                "schemaVersion": FREQUENCY_SCHEMA_VERSION,
                "frequencyMode": "singulative",
                "repetitionMode": "none",
                "storyOccurrenceCount": 1,
                "discoursePresentationCount": 1,
                "sourceBindingIds": [source_id],
            })
            events.append(seal_story_event({
                "schemaVersion": EVENT_SCHEMA_VERSION,
                "eventId": f"temporal-event-{index}",
                "stableKey": f"temporal/event-{index}",
                "storyObjectIds": [],
                "storyPosition": position,
                "storyDuration": self._duration(source_id, 1, "story-beats"),
                "frequency": frequency,
                "sourceBindingIds": [source_id],
                "truthStatus": "source-supported",
            }))
            occurrences.append(seal_discourse_occurrence({
                "schemaVersion": OCCURRENCE_SCHEMA_VERSION,
                "occurrenceId": f"temporal-occurrence-{index}",
                "eventId": f"temporal-event-{index}",
                "discourseOrdinal": index,
                "presentationMode": "scene",
                "displacement": "none",
                "referenceOccurrenceId": None,
                "hierarchyUnitIds": [scenes[index - 1]["unitId"]],
                "discourseDuration": self._duration(source_id, 12, "words"),
                "sourceBindingIds": [source_id],
                "truthStatus": "source-supported",
            }))
        relations = []
        for index in (1, 2):
            source_ids = sorted({sources[index - 1]["sourceBindingId"], sources[index]["sourceBindingId"]})
            relations.append(seal_story_relation({
                "schemaVersion": RELATION_SCHEMA_VERSION,
                "relationId": f"temporal-relation-{index}-{index + 1}",
                "stableKey": f"temporal/relation-{index}-{index + 1}",
                "fromEventId": f"temporal-event-{index}",
                "toEventId": f"temporal-event-{index + 1}",
                "relationType": "before",
                "sourceBindingIds": source_ids,
                "truthStatus": "source-supported",
            }))
        compiler = seal_compiler_provenance({
            "schemaVersion": COMPILER_PROVENANCE_SCHEMA_VERSION,
            "actorId": "system:temporal-fixture",
            "actorKind": "system",
            "invocationId": "temporal-fixture-invocation",
            "producerId": "temporal-fixture",
            "producerVersion": "1.0.0",
            "modelId": None,
            "modelVersion": None,
            "adapterId": None,
            "adapterVersion": None,
            "promptId": None,
            "promptVersion": None,
            "createdAt": self.now,
            "truthBoundary": "temporal-analysis-candidate-not-canon",
            "avatarParticipationClaimed": False,
        })
        head_id, head_digest = self._head()
        request = build_temporal_request(
            request_id="temporal-request-knowledge",
            idempotency_key="temporal-idempotency-knowledge",
            model_id="temporal-model-knowledge",
            revision_id="temporal-revision-knowledge",
            model_version="1.0.0",
            change_class="initial",
            project_id=self.project_id,
            manuscript_version_id=self.version_id,
            manuscript_digest=self.manuscript_digest,
            accepted_head_version_id=head_id,
            accepted_head_digest=head_digest,
            hierarchy_manifest_id=hierarchy["manifestId"],
            hierarchy_projection_digest=hierarchy["projectionDigest"],
            expected_parent_revision_id=None,
            expected_parent_record_digest=None,
            source_bindings=sources,
            story_events=events,
            story_relations=relations,
            discourse_occurrences=occurrences,
            discourse_transitions=[],
            compiler_provenance=compiler,
            actor_id="system:temporal-fixture",
            created_at=self.now,
        )
        self.temporal_model = temporal.append(request)["model"]

    def _provenance(self, suffix: str, *, actor_kind: str = "system") -> dict:
        actor_id = "human:test-author" if actor_kind == "human" else f"system:{suffix}"
        return seal_provenance({
            "schemaVersion": PROVENANCE_SCHEMA_VERSION,
            "actorId": actor_id,
            "actorKind": actor_kind,
            "invocationId": None,
            "providerId": None,
            "providerVersion": None,
            "modelId": None,
            "modelVersion": None,
            "adapterId": None,
            "adapterVersion": None,
            "promptId": None,
            "promptVersion": None,
            "methodId": f"method:{suffix}",
            "methodVersion": "1.0.0",
            "createdAt": self.now,
            "truthBoundary": "narrative-epistemic-claim-not-canon",
            "empathyInferenceClaimed": False,
            "lieDetectionClaimed": False,
        })

    def _claim(
        self,
        suffix: str,
        source_index: int,
        *,
        truth: str = "source-supported",
        evidence: str = "supported",
    ) -> dict:
        return seal_claim({
            "schemaVersion": CLAIM_SCHEMA_VERSION,
            "claimId": f"claim:{suffix}",
            "stableKey": f"claim/{suffix}",
            "claimType": "fact",
            "proposition": f"Bounded narrative proposition {suffix}.",
            "truthStatus": truth,
            "evidenceStatus": evidence,
            "confidence": 0.9,
            "sourceBindingIds": [self.sources[source_index]["sourceBindingId"]],
            "provenance": self._provenance(f"claim-{suffix}"),
        })

    def _access(
        self,
        suffix: str,
        claim_suffix: str,
        perspective_kind: str,
        perspective_id: str,
        state_kind: str,
        status: str,
        point_index: int,
        *,
        actor_kind: str = "system",
    ) -> dict:
        perspective = seal_perspective({
            "schemaVersion": PERSPECTIVE_SCHEMA_VERSION,
            "perspectiveId": perspective_id,
            "perspectiveKind": perspective_kind,
            "identityBindingId": self.identity["identityBindingId"]
            if perspective_kind in ("character", "focalizer") else None,
        })
        point = self.points[point_index]
        return seal_access_state({
            "schemaVersion": ACCESS_SCHEMA_VERSION,
            "accessId": f"access:{suffix}",
            "claimId": f"claim:{claim_suffix}",
            "perspective": perspective,
            "stateKind": state_kind,
            "epistemicStatus": status,
            "effectiveAt": point,
            "assertionStatus": "human-stipulated-not-canon" if actor_kind == "human" else "source-supported",
            "confidence": 0.9,
            "sourceBindingIds": [self.sources[point_index]["sourceBindingId"]],
            "intentAttestation": "explicit-human-authored-deception-not-detection"
            if state_kind == "lie" else None,
            "provenance": self._provenance(f"access-{suffix}", actor_kind=actor_kind),
        })

    def _valid_material(self) -> tuple[list[dict], list[dict]]:
        claims = [self._claim("gate-code", 0), self._claim("storm-route", 0)]
        access = [
            self._access("reader-knows-code", "gate-code", "reader", "reader:implied", "knowledge", "knows", 0),
            self._access("focalizer-unaware-code", "gate-code", "focalizer", "focalizer:mara", "knowledge", "unaware", 0),
            self._access("narrator-knows-route", "storm-route", "narrator", "narrator:primary", "knowledge", "knows", 0),
            self._access("mara-believes-route", "storm-route", "character", "character:mara", "belief", "believes", 0),
            self._access("mara-knows-route", "storm-route", "character", "character:mara", "knowledge", "knows", 0),
            self._access("mara-remembers-route", "storm-route", "character", "character:mara", "memory", "remembers", 0),
            self._access("mara-secret-route", "storm-route", "character", "character:mara", "secret", "withholds", 1),
            self._access("mara-lies-code", "gate-code", "character", "character:mara", "lie", "communicates-as-true", 1, actor_kind="human"),
        ]
        return claims, access

    def _request(
        self,
        *,
        suffix: str = "root",
        model_version: str = "1.0.0",
        change_class: str = "initial",
        parent_id: str | None = None,
        parent_digest: str | None = None,
        identity: dict | None = None,
        temporal_binding: dict | None = None,
        claims: list[dict] | None = None,
        access: list[dict] | None = None,
        authority: dict | None = None,
    ) -> dict:
        default_claims, default_access = self._valid_material()
        head_id, head_digest = self._head()
        compiler = self._provenance(f"compiler-{suffix}")
        return build_append_request(
            request_id=f"knowledge-request-{suffix}",
            idempotency_key=f"knowledge-idempotency-{suffix}",
            model_id="knowledge-model-main",
            revision_id=f"knowledge-revision-{suffix}",
            model_version=model_version,
            change_class=change_class,
            project_id=self.project_id,
            manuscript_version_id=self.version_id,
            manuscript_digest=self.manuscript_digest,
            accepted_head_version_id=head_id,
            accepted_head_digest=head_digest,
            expected_parent_revision_id=parent_id,
            expected_parent_record_digest=parent_digest,
            temporal_binding=temporal_binding or self.temporal_binding,
            identity_bindings=[identity or self.identity],
            claims=claims if claims is not None else default_claims,
            access_states=access if access is not None else default_access,
            compiler_provenance=compiler,
            actor_id=compiler["actorId"],
            created_at=self.now,
            authority=authority or AUTHORITY,
        )

    def test_versioned_character_states_are_queryable_at_event_and_scene_without_mutation(self) -> None:
        head_before = self._head()
        objects_before = self.db.all("SELECT * FROM story_objects WHERE project_id=? ORDER BY id", (self.project_id,))
        result = self.service.append(self._request())
        model = result["model"]
        self.assertEqual({"knowledge": 4, "belief": 1, "secrets": 1, "lies": 1, "memories": 1}, model["knowledgeIndex"]["stateCounts"])
        self.assertEqual(self.identity["coreferenceProjectionDigest"], model["identityBindings"][0]["coreferenceProjectionDigest"])
        self.assertEqual(self.temporal_model["recordDigest"], model["temporalBinding"]["temporalRecordDigest"])
        character = self.store.state_at(
            self.project_id, model["modelId"], model["revisionId"],
            event_id="temporal-event-3", perspective_kind="character",
            identity_binding_id=self.identity["identityBindingId"],
        )
        self.assertEqual({"belief", "knowledge", "memory", "secret", "lie"}, {item["access"]["stateKind"] for item in character["entries"]})
        reader = self.store.state_at(
            self.project_id, model["modelId"], model["revisionId"],
            hierarchy_unit_id=self.scenes[0]["unitId"], perspective_kind="reader",
        )
        self.assertEqual(["reader"], sorted({item["access"]["perspective"]["perspectiveKind"] for item in reader["entries"]}))
        self.assertEqual(head_before, self._head())
        self.assertEqual(objects_before, self.db.all("SELECT * FROM story_objects WHERE project_id=? ORDER BY id", (self.project_id,)))
        self.assertEqual(AUTHORITY, model["authority"])

    def test_narrator_focalizer_character_reader_and_dramatic_irony_are_separate(self) -> None:
        model = self.store.append(self._request())["model"]
        irony = self.store.dramatic_irony(
            self.project_id, model["modelId"], model["revisionId"],
            reader_perspective_id="reader:implied",
            focalizer_perspective_id="focalizer:mara",
            occurrence_id="temporal-occurrence-1",
        )
        self.assertEqual(1, irony["candidateCount"])
        self.assertEqual("claim:gate-code", irony["candidates"][0]["claimId"])
        self.assertFalse(irony["literaryEffectAsserted"])
        self.assertFalse(irony["empathyInferred"])
        self.assertFalse(irony["lieDetectionPerformed"])
        perspectives = {
            item["perspective"]["perspectiveKind"] for item in model["accessStates"]
        }
        self.assertEqual({"narrator", "focalizer", "character", "reader"}, perspectives)

    def test_contradictions_create_deterministic_reviewable_tickets(self) -> None:
        claims = [
            self._claim("gate-code", 0, truth="conflicting", evidence="mixed"),
            self._claim("storm-route", 0),
        ]
        access = [
            self._access("mara-knows-code", "gate-code", "character", "character:mara", "knowledge", "knows", 0),
            self._access("mara-unaware-code-same", "gate-code", "character", "character:mara", "knowledge", "unaware", 0),
            self._access("mara-forgot-route", "storm-route", "character", "character:mara", "memory", "forgotten", 0),
            self._access("mara-secret-code", "gate-code", "character", "character:mara", "secret", "withholds", 0),
        ]
        request = self._request(suffix="conflicts", claims=claims, access=access)
        first = self.store.append(request)["model"]
        second = self.store.append(request)["model"]
        self.assertEqual(first, second)
        kinds = {item["conflictType"] for item in first["conflicts"]["tickets"]}
        self.assertTrue({
            "simultaneous-state-contradiction", "knowledge-truth-conflict",
            "memory-continuity-conflict", "secret-access-conflict",
        }.issubset(kinds))
        for ticket in first["conflicts"]["tickets"]:
            self.assertTrue(ticket["reviewRequired"])
            self.assertFalse(ticket["autoResolutionAllowed"])
            self.assertEqual(REVIEW_AUTHORITY, ticket["authority"])

    def test_ticket_reviews_are_human_append_only_and_do_not_mutate_state_or_head(self) -> None:
        claims = [self._claim("gate-code", 0, truth="conflicting", evidence="mixed")]
        access = [self._access("mara-knows-code", "gate-code", "character", "character:mara", "knowledge", "knows", 0)]
        model = self.store.append(self._request(suffix="review", claims=claims, access=access))["model"]
        ticket = model["conflicts"]["tickets"][0]
        head_before = self._head()
        request = build_ticket_review_request(
            review_id="knowledge-review-1",
            idempotency_key="knowledge-review-idempotency-1",
            ticket_id=ticket["ticketId"],
            model_id=model["modelId"],
            model_revision_id=model["revisionId"],
            model_record_digest=model["recordDigest"],
            ticket_digest=ticket["ticketDigest"],
            expected_parent_review_id=None,
            expected_parent_review_digest=None,
            decision="acknowledge",
            rationale="The author will resolve this in a later state revision.",
            actor_id="human:test-author",
            created_at=self.now,
        )
        reviewed = self.store.review_ticket(request)
        self.assertEqual("acknowledged", reviewed["projection"]["currentStatus"])
        self.assertEqual(model, self.store.get(self.project_id, model["modelId"], model["revisionId"]))
        self.assertEqual(head_before, self._head())
        self.assertFalse(reviewed["review"]["authority"]["stateMutationPerformed"])
        self.assertTrue(self.store.review_ticket(request)["idempotentReplay"])

    def test_stale_coreference_temporal_and_provider_provenance_fail_closed(self) -> None:
        tampered_identity = copy.deepcopy(self.identity)
        raw_identity = copy.deepcopy(tampered_identity)
        raw_identity.pop("bindingDigest")
        raw_identity["coreferenceProjectionDigest"] = "f" * 64
        tampered_identity = seal_identity_binding(raw_identity)
        with self.assertRaisesRegex(KnowledgeStateError, "coreference projection"):
            self.store.append(self._request(suffix="bad-identity", identity=tampered_identity))

        claims, access = self._valid_material()
        raw_point = copy.deepcopy(access[0]["effectiveAt"])
        raw_point.pop("pointDigest")
        raw_point["eventDigest"] = "e" * 64
        bad_point = seal_temporal_point(raw_point)
        raw_access = copy.deepcopy(access[0])
        raw_access.pop("accessDigest")
        raw_access["effectiveAt"] = bad_point
        access[0] = seal_access_state(raw_access)
        with self.assertRaisesRegex(KnowledgeStateError, "event, occurrence, order"):
            self.store.append(self._request(suffix="bad-time", claims=claims, access=access))

        with self.assertRaisesRegex(KnowledgeStateError, "provider provenance requires"):
            seal_provenance({
                "schemaVersion": PROVENANCE_SCHEMA_VERSION,
                "actorId": "provider:test",
                "actorKind": "provider-model",
                "invocationId": "invocation:test",
                "providerId": "provider:test",
                "providerVersion": None,
                "modelId": "model:test",
                "modelVersion": "1.0.0",
                "adapterId": None,
                "adapterVersion": None,
                "promptId": None,
                "promptVersion": None,
                "methodId": "method:provider",
                "methodVersion": "1.0.0",
                "createdAt": self.now,
                "truthBoundary": "narrative-epistemic-claim-not-canon",
                "empathyInferenceClaimed": False,
                "lieDetectionClaimed": False,
            })
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM knowledge_state_revisions")["n"])

    def test_empathy_and_automated_lie_detection_overclaims_are_rejected(self) -> None:
        raw = {
            "schemaVersion": PROVENANCE_SCHEMA_VERSION,
            "actorId": "system:overclaim",
            "actorKind": "system",
            "invocationId": None,
            "providerId": None,
            "providerVersion": None,
            "modelId": None,
            "modelVersion": None,
            "adapterId": None,
            "adapterVersion": None,
            "promptId": None,
            "promptVersion": None,
            "methodId": "method:overclaim",
            "methodVersion": "1.0.0",
            "createdAt": self.now,
            "truthBoundary": "narrative-epistemic-claim-not-canon",
            "empathyInferenceClaimed": True,
            "lieDetectionClaimed": False,
        }
        with self.assertRaisesRegex(KnowledgeStateError, "empathy inference"):
            seal_provenance(raw)
        perspective = seal_perspective({
            "schemaVersion": PERSPECTIVE_SCHEMA_VERSION,
            "perspectiveId": "character:mara",
            "perspectiveKind": "character",
            "identityBindingId": self.identity["identityBindingId"],
        })
        with self.assertRaisesRegex(KnowledgeStateError, "explicit human-authored"):
            seal_access_state({
                "schemaVersion": ACCESS_SCHEMA_VERSION,
                "accessId": "access:detected-lie",
                "claimId": "claim:gate-code",
                "perspective": perspective,
                "stateKind": "lie",
                "epistemicStatus": "communicates-as-true",
                "effectiveAt": self.points[0],
                "assertionStatus": "provider-hypothesis-not-canon",
                "confidence": 0.9,
                "sourceBindingIds": [self.sources[0]["sourceBindingId"]],
                "intentAttestation": "explicit-human-authored-deception-not-detection",
                "provenance": self._provenance("detected-lie"),
            })
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM knowledge_state_revisions")["n"])

    def test_version_chain_idempotency_history_and_zero_write_replay(self) -> None:
        root = self.store.append(self._request())["model"]
        self.assertTrue(self.store.append(self._request())["idempotentReplay"])
        second = self.store.append(self._request(
            suffix="minor", model_version="1.1.0", change_class="minor",
            parent_id=root["revisionId"], parent_digest=root["recordDigest"],
        ))["model"]
        self.assertEqual(2, self.store.history(self.project_id, root["modelId"])["revisionCount"])
        replay = self.store.replay(self.project_id, root["modelId"])
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])
        self.assertEqual(second["recordDigest"], replay["headRecordDigest"])
        with self.assertRaises(StaleKnowledgeRevisionError):
            self.store.append(self._request(
                suffix="stale", model_version="1.0.1", change_class="patch",
                parent_id=root["revisionId"], parent_digest=root["recordDigest"],
            ))

    def test_tables_are_immutable_and_all_public_schemas_are_closed(self) -> None:
        model = self.store.append(self._request())["model"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE knowledge_state_revisions SET model_version='9.9.9' WHERE revision_id=?",
                (model["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM knowledge_state_models WHERE id=?", (model["modelId"],))
        self.db.connection.rollback()
        names = [
            "knowledge-belief-state-append-request.schema.json",
            "knowledge-belief-state-revision.schema.json",
            "knowledge-state-conflict-ticket.schema.json",
            "knowledge-state-ticket-review-request.schema.json",
            "knowledge-state-ticket-review.schema.json",
            "knowledge-state-projection.schema.json",
            "dramatic-irony-query.schema.json",
            "knowledge-belief-state-replay.schema.json",
        ]
        for name in names:
            schema = json.loads((ROOT / "schemas" / name).read_text())
            self.assertFalse(schema["additionalProperties"], name)
            for key, definition in schema.get("$defs", {}).items():
                if isinstance(definition, dict) and definition.get("type") == "object":
                    self.assertFalse(definition.get("additionalProperties", True), f"{name}:{key}")


if __name__ == "__main__":
    unittest.main()
