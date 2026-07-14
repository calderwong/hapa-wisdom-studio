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
    AUTHORITY,
    COMPILER_PROVENANCE_SCHEMA_VERSION,
    DURATION_SCHEMA_VERSION,
    EVENT_SCHEMA_VERSION,
    FREQUENCY_SCHEMA_VERSION,
    OCCURRENCE_SCHEMA_VERSION,
    POSITION_SCHEMA_VERSION,
    RELATION_SCHEMA_VERSION,
    REVIEW_AUTHORITY,
    SOURCE_PROVENANCE_SCHEMA_VERSION,
    TRANSITION_SCHEMA_VERSION,
    StaleTemporalRevisionError,
    TemporalModelError,
    TemporalModelService,
    TemporalModelStore,
    build_append_request,
    build_ticket_review_request,
    seal_compiler_provenance,
    seal_discourse_occurrence,
    seal_discourse_transition,
    seal_duration,
    seal_frequency,
    seal_source_binding,
    seal_source_provenance,
    seal_story_event,
    seal_story_position,
    seal_story_relation,
)


ROOT = Path(__file__).resolve().parents[1]
MANUSCRIPT = """# Chapter One

At dawn, Mara opens the harbor gate.

***

At noon, the warning bell rings.

***

At dusk, the ferry reaches the outer light.
"""


class TemporalModelStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "temporal.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Temporal Fixture")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, MANUSCRIPT, "temporal.md")
        self.version_id = self.ingest["manuscriptVersionId"]
        self.manuscript_digest = self.ingest["contentDigest"]
        self.hierarchy = HierarchyStore(self.db).inspect(self.project_id, self.version_id)
        self.scenes = [item for item in self.hierarchy["units"] if item["type"] == "scene"]
        self.assertGreaterEqual(len(self.scenes), 3)
        self.now = utc_now()
        self.service = TemporalModelService(self.db)
        self.store = self.service.store
        self.sources = [
            self.store.hierarchy_source_binding(
                self.project_id, self.version_id, scene["unitId"], f"temporal-source-{index}"
            )
            for index, scene in enumerate(self.scenes[:3], start=1)
        ]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _head(self) -> tuple[str, str]:
        project = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,))
        version = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (project["current_manuscript_version_id"],))
        return project["current_manuscript_version_id"], version["content_digest"]

    def _compiler(self, suffix: str = "root") -> dict:
        return seal_compiler_provenance({
            "schemaVersion": COMPILER_PROVENANCE_SCHEMA_VERSION,
            "actorId": "system:temporal-test",
            "actorKind": "system",
            "invocationId": f"temporal-compile-{suffix}",
            "producerId": "hapa-temporal-test-compiler",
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

    @staticmethod
    def _duration(source_id: str, value: float | None, unit: str = "story-beats") -> dict:
        return seal_duration({
            "schemaVersion": DURATION_SCHEMA_VERSION,
            "kind": "unknown" if value is None else "exact",
            "minimum": value,
            "maximum": value,
            "unit": "unknown" if value is None else unit,
            "sourceBindingIds": [source_id],
        })

    @staticmethod
    def _position(source_id: str, ordinal: int | None) -> dict:
        return seal_story_position({
            "schemaVersion": POSITION_SCHEMA_VERSION,
            "storyOrdinal": ordinal,
            "calendarTime": None,
            "precision": "unknown" if ordinal is None else "exact",
            "sourceBindingIds": [source_id],
        })

    @staticmethod
    def _frequency(
        source_id: str,
        *,
        frequency: str = "singulative",
        repetition: str = "none",
        story_count: int | None = 1,
        discourse_count: int | None = 1,
    ) -> dict:
        return seal_frequency({
            "schemaVersion": FREQUENCY_SCHEMA_VERSION,
            "frequencyMode": frequency,
            "repetitionMode": repetition,
            "storyOccurrenceCount": story_count,
            "discoursePresentationCount": discourse_count,
            "sourceBindingIds": [source_id],
        })

    def _event(
        self,
        index: int,
        ordinal: int | None,
        *,
        frequency: str = "singulative",
        repetition: str = "none",
        discourse_count: int | None = 1,
        truth_status: str = "source-supported",
        source_id: str | None = None,
    ) -> dict:
        source_id = source_id or self.sources[index]["sourceBindingId"]
        return seal_story_event({
            "schemaVersion": EVENT_SCHEMA_VERSION,
            "eventId": f"temporal-event-{index + 1}",
            "stableKey": f"temporal/event-{index + 1}",
            "storyObjectIds": [],
            "storyPosition": self._position(source_id, ordinal),
            "storyDuration": self._duration(source_id, 1),
            "frequency": self._frequency(
                source_id,
                frequency=frequency,
                repetition=repetition,
                discourse_count=discourse_count,
            ),
            "sourceBindingIds": [source_id],
            "truthStatus": truth_status,
        })

    def _occurrence(
        self,
        suffix: str,
        event_index: int,
        discourse_ordinal: int,
        *,
        displacement: str = "none",
        reference: str | None = None,
        presentation: str = "scene",
        truth_status: str = "source-supported",
        source_id: str | None = None,
        scene_index: int | None = None,
    ) -> dict:
        source_index = event_index if scene_index is None else scene_index
        source_id = source_id or self.sources[source_index]["sourceBindingId"]
        return seal_discourse_occurrence({
            "schemaVersion": OCCURRENCE_SCHEMA_VERSION,
            "occurrenceId": f"temporal-occurrence-{suffix}",
            "eventId": f"temporal-event-{event_index + 1}",
            "discourseOrdinal": discourse_ordinal,
            "presentationMode": presentation,
            "displacement": displacement,
            "referenceOccurrenceId": reference,
            "hierarchyUnitIds": [self.scenes[source_index]["unitId"]],
            "discourseDuration": self._duration(source_id, 12, "words"),
            "sourceBindingIds": [source_id],
            "truthStatus": truth_status,
        })

    def _relation(self, suffix: str, left: int, right: int, relation_type: str = "before") -> dict:
        source_ids = sorted({
            self.sources[left]["sourceBindingId"], self.sources[right]["sourceBindingId"]
        })
        return seal_story_relation({
            "schemaVersion": RELATION_SCHEMA_VERSION,
            "relationId": f"temporal-relation-{suffix}",
            "stableKey": f"temporal/relation-{suffix}",
            "fromEventId": f"temporal-event-{left + 1}",
            "toEventId": f"temporal-event-{right + 1}",
            "relationType": relation_type,
            "sourceBindingIds": source_ids,
            "truthStatus": "source-supported",
        })

    def _transition(
        self,
        suffix: str,
        left: str,
        right: str,
        transition_type: str,
        source_ids: list[str],
        omitted: float | None = None,
    ) -> dict:
        return seal_discourse_transition({
            "schemaVersion": TRANSITION_SCHEMA_VERSION,
            "transitionId": f"temporal-transition-{suffix}",
            "fromOccurrenceId": f"temporal-occurrence-{left}",
            "toOccurrenceId": f"temporal-occurrence-{right}",
            "transitionType": transition_type,
            "omittedDuration": self._duration(source_ids[0], omitted),
            "sourceBindingIds": sorted(set(source_ids)),
            "truthStatus": "source-supported",
        })

    def _valid_material(self) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        events = [
            self._event(0, 1, frequency="repeating", repetition="recounted", discourse_count=2),
            self._event(1, 2),
            self._event(2, 3),
        ]
        occurrences = [
            self._occurrence("b-primary", 1, 1),
            self._occurrence(
                "a-flashback", 0, 2, displacement="flashback",
                reference="temporal-occurrence-b-primary",
            ),
            self._occurrence("c-primary", 2, 3),
            self._occurrence(
                "a-recap", 0, 4, displacement="flashback",
                reference="temporal-occurrence-c-primary", presentation="recap",
            ),
        ]
        relations = [self._relation("a-before-b", 0, 1), self._relation("b-before-c", 1, 2)]
        transitions = [
            self._transition(
                "b-to-a", "b-primary", "a-flashback", "continuous",
                [self.sources[0]["sourceBindingId"], self.sources[1]["sourceBindingId"]],
            ),
            self._transition(
                "a-to-c", "a-flashback", "c-primary", "ellipsis",
                [self.sources[0]["sourceBindingId"], self.sources[2]["sourceBindingId"]],
                omitted=1,
            ),
            self._transition(
                "c-to-a", "c-primary", "a-recap", "scene-break",
                [self.sources[0]["sourceBindingId"], self.sources[2]["sourceBindingId"]],
            ),
        ]
        return events, relations, occurrences, transitions

    def _request(
        self,
        *,
        suffix: str = "root",
        model_version: str = "1.0.0",
        change_class: str = "initial",
        parent_id: str | None = None,
        parent_digest: str | None = None,
        sources: list[dict] | None = None,
        events: list[dict] | None = None,
        relations: list[dict] | None = None,
        occurrences: list[dict] | None = None,
        transitions: list[dict] | None = None,
        authority: dict | None = None,
    ) -> dict:
        defaults = self._valid_material()
        head_id, head_digest = self._head()
        return build_append_request(
            request_id=f"temporal-request-{suffix}",
            idempotency_key=f"temporal-idempotency-{suffix}",
            model_id="temporal-model-main",
            revision_id=f"temporal-revision-{suffix}",
            model_version=model_version,
            change_class=change_class,
            project_id=self.project_id,
            manuscript_version_id=self.version_id,
            manuscript_digest=self.manuscript_digest,
            accepted_head_version_id=head_id,
            accepted_head_digest=head_digest,
            hierarchy_manifest_id=self.hierarchy["manifestId"],
            hierarchy_projection_digest=self.hierarchy["projectionDigest"],
            expected_parent_revision_id=parent_id,
            expected_parent_record_digest=parent_digest,
            source_bindings=sources if sources is not None else self.sources,
            story_events=events if events is not None else defaults[0],
            story_relations=relations if relations is not None else defaults[1],
            discourse_occurrences=occurrences if occurrences is not None else defaults[2],
            discourse_transitions=transitions if transitions is not None else defaults[3],
            compiler_provenance=self._compiler(suffix),
            actor_id="system:temporal-test",
            created_at=self.now,
            authority=authority or AUTHORITY,
        )

    def test_story_and_discourse_order_coexist_with_explicit_temporal_features(self) -> None:
        head_before = self._head()
        result = self.service.append(self._request())
        model = result["model"]
        self.assertFalse(result["idempotentReplay"])
        self.assertEqual([1, 2, 3], [item["storyOrdinal"] for item in model["temporalIndex"]["storyOrder"]])
        self.assertEqual([1, 2, 3, 4], [item["discourseOrdinal"] for item in model["temporalIndex"]["discourseOrder"]])
        features = model["temporalIndex"]["featureCounts"]
        self.assertEqual(2, features["flashbacks"])
        self.assertEqual(1, features["ellipses"])
        self.assertEqual(1, features["repetitionDeclarations"])
        self.assertEqual(3, features["knownStoryDurations"])
        self.assertEqual(4, features["knownDiscourseDurations"])
        self.assertEqual(3, features["explicitFrequencies"])
        self.assertEqual(0, model["conflicts"]["ticketCount"])
        self.assertEqual(AUTHORITY, model["authority"])
        self.assertEqual(head_before, self._head())
        self.assertFalse(model["authority"]["acceptedHeadMutationPerformed"])
        self.assertFalse(model["authority"]["canonMutationPerformed"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM temporal_model_revisions")["n"])

    def test_conflicts_become_deterministic_reviewable_tickets(self) -> None:
        events, relations, occurrences, transitions = self._valid_material()
        events[1] = self._event(1, 1, frequency="repeating", repetition="recounted", discourse_count=2)
        relations.append(self._relation("c-before-a", 2, 0))
        occurrences[1] = self._occurrence(
            "a-flashback", 0, 1, displacement="flashback",
            reference="temporal-occurrence-b-primary",
        )
        occurrences[2] = self._occurrence(
            "c-primary", 2, 3, displacement="flashback",
            reference="temporal-occurrence-b-primary",
        )
        transitions[0] = self._transition(
            "b-to-a", "c-primary", "b-primary", "ellipsis",
            [self.sources[1]["sourceBindingId"], self.sources[2]["sourceBindingId"]],
            omitted=0,
        )
        result = self.store.append(self._request(
            suffix="conflicts", events=events, relations=relations,
            occurrences=occurrences, transitions=transitions,
        ))
        tickets = result["model"]["conflicts"]["tickets"]
        kinds = {item["conflictType"] for item in tickets}
        self.assertTrue({
            "chronology-cycle", "relation-order-conflict", "story-order-collision",
            "discourse-order-collision", "flashback-direction-conflict",
            "frequency-count-conflict", "repetition-declaration-conflict",
            "ellipsis-order-conflict", "ellipsis-duration-conflict",
        }.issubset(kinds))
        self.assertEqual(len(tickets), result["model"]["conflicts"]["ticketCount"])
        self.assertEqual(len(tickets), self.db.one("SELECT COUNT(*) AS n FROM temporal_conflict_tickets")["n"])
        listed = self.store.list_tickets(self.project_id, "temporal-model-main", status="open")
        self.assertEqual(len(tickets), listed["count"])
        for item in listed["items"]:
            self.assertEqual("open", item["currentStatus"])
            self.assertTrue(item["ticket"]["reviewRequired"])
            self.assertEqual("human:creative-director", item["ticket"]["reviewRoute"])
            self.assertFalse(item["ticket"]["autoResolutionAllowed"])

    def test_ticket_reviews_are_human_append_only_and_never_mutate_model_or_head(self) -> None:
        events, relations, occurrences, transitions = self._valid_material()
        relations.append(self._relation("c-before-a", 2, 0))
        model = self.store.append(self._request(
            suffix="review", events=events, relations=relations,
            occurrences=occurrences, transitions=transitions,
        ))["model"]
        ticket = model["conflicts"]["tickets"][0]
        head_before = self._head()
        model_json_before = self.db.one(
            "SELECT record_json FROM temporal_model_revisions WHERE revision_id=?", (model["revisionId"],)
        )["record_json"]
        with self.assertRaises(TemporalModelError):
            build_ticket_review_request(
                review_id="temporal-review-bad",
                idempotency_key="temporal-review-bad-key",
                ticket_id=ticket["ticketId"], model_id=model["modelId"],
                model_revision_id=model["revisionId"], model_record_digest=model["recordDigest"],
                ticket_digest=ticket["ticketDigest"], expected_parent_review_id=None,
                expected_parent_review_digest=None, decision="acknowledge", rationale="Not human.",
                actor_id="system:reviewer", created_at=self.now,
            )
        first_request = build_ticket_review_request(
            review_id="temporal-review-1", idempotency_key="temporal-review-key-1",
            ticket_id=ticket["ticketId"], model_id=model["modelId"],
            model_revision_id=model["revisionId"], model_record_digest=model["recordDigest"],
            ticket_digest=ticket["ticketDigest"], expected_parent_review_id=None,
            expected_parent_review_digest=None, decision="acknowledge",
            rationale="The chronology conflict is acknowledged for editorial review.",
            actor_id="human:creative-director", created_at=self.now,
        )
        first = self.store.review_ticket(first_request)
        self.assertEqual("acknowledged", first["projection"]["currentStatus"])
        repeated = self.store.review_ticket(first_request)
        self.assertTrue(repeated["idempotentReplay"])
        second_request = build_ticket_review_request(
            review_id="temporal-review-2", idempotency_key="temporal-review-key-2",
            ticket_id=ticket["ticketId"], model_id=model["modelId"],
            model_revision_id=model["revisionId"], model_record_digest=model["recordDigest"],
            ticket_digest=ticket["ticketDigest"],
            expected_parent_review_id=first["review"]["reviewId"],
            expected_parent_review_digest=first["review"]["recordDigest"],
            decision="resolve", rationale="A later model revision must encode the chosen chronology.",
            actor_id="human:creative-director", created_at=self.now,
        )
        second = self.store.review_ticket(second_request)
        self.assertEqual("resolved", second["projection"]["currentStatus"])
        self.assertEqual(2, second["projection"]["reviewCount"])
        self.assertEqual(model_json_before, self.db.one(
            "SELECT record_json FROM temporal_model_revisions WHERE revision_id=?", (model["revisionId"],)
        )["record_json"])
        self.assertEqual(head_before, self._head())
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE temporal_conflict_ticket_reviews SET resulting_status='open' WHERE review_id='temporal-review-1'"
            )
        self.db.connection.rollback()

    def test_version_chain_idempotency_history_and_zero_write_replay(self) -> None:
        root_request = self._request()
        root = self.store.append(root_request)["model"]
        repeated = self.store.append(root_request)
        self.assertTrue(repeated["idempotentReplay"])
        second_request = self._request(
            suffix="minor", model_version="1.1.0", change_class="minor",
            parent_id=root["revisionId"], parent_digest=root["recordDigest"],
        )
        second = self.store.append(second_request)["model"]
        self.assertEqual(2, second["sequence"])
        self.assertEqual("1.1.0", second["modelVersion"])
        self.assertEqual(root, self.store.get(self.project_id, root["modelId"], root["revisionId"]))
        self.assertEqual(2, self.store.history(self.project_id, root["modelId"])["revisionCount"])
        replay = self.store.replay(self.project_id, root["modelId"])
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])
        self.assertEqual(2, replay["revisionCount"])
        wrong = self._request(
            suffix="wrong-version", model_version="1.1.2", change_class="patch",
            parent_id=second["revisionId"], parent_digest=second["recordDigest"],
        )
        with self.assertRaisesRegex(TemporalModelError, "must be 1.1.1"):
            self.store.append(wrong)
        stale = self._request(
            suffix="stale", model_version="1.0.1", change_class="patch",
            parent_id=root["revisionId"], parent_digest=root["recordDigest"],
        )
        with self.assertRaises(StaleTemporalRevisionError):
            self.store.append(stale)

    def test_candidate_source_binds_exact_provider_and_review_provenance(self) -> None:
        unit = self.scenes[0]
        payload = {"candidate": "chronology", "unitId": unit["unitId"]}
        payload_digest = digest_text(json_dump(payload))
        batch_payload = {"fixture": "temporal-candidate"}
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO semantic_distillation_batches(
                   id,project_id,manuscript_version_id,hierarchy_unit_id,request_id,
                   request_digest,provider_id,provider_version,model_id,model_version,
                   adapter_id,adapter_version,prompt_id,prompt_version,payload_json,
                   payload_digest,candidate_count,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "temporal-batch", self.project_id, self.version_id, unit["unitId"],
                    "temporal-provider-invocation", digest_text("request"),
                    "provider:test", "2.0.0", "model:test", "3.0.0",
                    "adapter:test", "4.0.0", "prompt:test", "5.0.0",
                    json_dump(batch_payload), digest_text(json_dump(batch_payload)), 1,
                    "provider:test", self.now,
                ),
            )
            connection.execute(
                """INSERT INTO semantic_distillation_candidates(
                   revision_id,candidate_id,batch_id,project_id,manuscript_version_id,
                   hierarchy_unit_id,candidate_key,semantic_kind,evidence_status,
                   confidence,payload_json,payload_digest,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "temporal-candidate-revision", "temporal-candidate", "temporal-batch",
                    self.project_id, self.version_id, unit["unitId"], "chronology:fixture",
                    "chronology", "supported", 0.9, json_dump(payload), payload_digest, self.now,
                ),
            )
        source = self.store.candidate_source_binding(
            "temporal-candidate-revision", "temporal-provider-source"
        )
        self.assertEqual("provider:test", source["provenance"]["producerId"])
        self.assertEqual("model:test", source["provenance"]["modelId"])
        self.assertEqual("prompt:test", source["provenance"]["promptId"])
        self.assertEqual("unreviewed-candidate-not-canon", source["reviewStatus"])

        raw_source = copy.deepcopy(source)
        raw_source.pop("bindingDigest")
        raw_provenance = copy.deepcopy(raw_source["provenance"])
        raw_provenance.pop("provenanceDigest")
        raw_provenance["producerVersion"] = "invented-version"
        raw_source["provenance"] = seal_source_provenance(raw_provenance)
        tampered_source = seal_source_binding(raw_source)
        tampered_events = [self._event(
            0, 1, source_id=tampered_source["sourceBindingId"],
            truth_status="candidate-supported",
        )]
        tampered_occurrences = [self._occurrence(
            "provider-tampered", 0, 1, source_id=tampered_source["sourceBindingId"],
            truth_status="candidate-supported", scene_index=0,
        )]
        with self.assertRaisesRegex(TemporalModelError, "producer provenance drifted"):
            self.store.append(self._request(
                suffix="provider-tampered", sources=[tampered_source],
                events=tampered_events, relations=[],
                occurrences=tampered_occurrences, transitions=[],
            ))
        self.assertEqual(
            0,
            self.db.one("SELECT COUNT(*) AS n FROM temporal_model_revisions")["n"],
        )

        events = [self._event(
            0, 1, source_id=source["sourceBindingId"], truth_status="candidate-supported"
        )]
        occurrences = [self._occurrence(
            "provider", 0, 1, source_id=source["sourceBindingId"],
            truth_status="candidate-supported", scene_index=0,
        )]
        result = self.store.append(self._request(
            suffix="provider", sources=[source], events=events, relations=[],
            occurrences=occurrences, transitions=[],
        ))
        self.assertEqual(source, result["model"]["sourceBindings"][0])

    def test_stale_source_and_authority_claims_fail_with_zero_temporal_writes(self) -> None:
        tampered = copy.deepcopy(self.sources[0])
        raw = copy.deepcopy(tampered)
        raw.pop("bindingDigest")
        raw["unitDigest"] = "f" * 64
        tampered = seal_source_binding(raw)
        events, relations, occurrences, transitions = self._valid_material()
        with self.assertRaises(TemporalModelError):
            self.store.append(self._request(
                suffix="bad-source", sources=[tampered, *self.sources[1:]],
                events=events, relations=relations, occurrences=occurrences,
                transitions=transitions,
            ))
        forbidden = copy.deepcopy(AUTHORITY)
        forbidden["canonMutationRequested"] = True
        with self.assertRaises(TemporalModelError):
            self._request(suffix="bad-authority", authority=forbidden)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM temporal_model_revisions")["n"])
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM temporal_conflict_tickets")["n"])

    def test_unknown_endpoints_or_orphan_sources_fail_closed(self) -> None:
        events, relations, occurrences, transitions = self._valid_material()
        broken_occurrence = copy.deepcopy(occurrences[0])
        raw = copy.deepcopy(broken_occurrence)
        raw.pop("occurrenceDigest")
        raw["eventId"] = "temporal-event-missing"
        broken_occurrence = seal_discourse_occurrence(raw)
        with self.assertRaisesRegex(TemporalModelError, "event is unknown"):
            self.store.append(self._request(
                suffix="missing-event", events=events, relations=relations,
                occurrences=[broken_occurrence, *occurrences[1:]], transitions=transitions,
            ))
        extra_source = self.store.hierarchy_source_binding(
            self.project_id, self.version_id, self.scenes[0]["unitId"], "unused-source"
        )
        with self.assertRaisesRegex(TemporalModelError, "unused source"):
            self.store.append(self._request(
                suffix="orphan-source", sources=[*self.sources, extra_source],
                events=events, relations=relations, occurrences=occurrences,
                transitions=transitions,
            ))
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM temporal_model_revisions")["n"])

    def test_temporal_tables_are_immutable_and_contract_schemas_are_closed(self) -> None:
        model = self.store.append(self._request())["model"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE temporal_model_revisions SET model_version='9.9.9' WHERE revision_id=?",
                (model["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM temporal_models WHERE id=?", (model["modelId"],))
        self.db.connection.rollback()
        names = [
            "temporal-model-append-request.schema.json",
            "temporal-model-revision.schema.json",
            "temporal-conflict-ticket.schema.json",
            "temporal-ticket-review-request.schema.json",
            "temporal-ticket-review.schema.json",
            "temporal-model-replay.schema.json",
        ]
        for name in names:
            schema = json.loads((ROOT / "schemas" / name).read_text())
            self.assertFalse(schema["additionalProperties"], name)
            for definition_name, definition in schema.get("$defs", {}).items():
                if isinstance(definition, dict) and definition.get("type") == "object":
                    self.assertFalse(
                        definition.get("additionalProperties", True), f"{name}:{definition_name}"
                    )


if __name__ == "__main__":
    unittest.main()
