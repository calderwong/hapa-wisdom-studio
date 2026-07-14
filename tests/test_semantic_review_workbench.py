from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.distillation_store import SemanticDistillationStore
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    default_semantic_distillation_fixture,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.semantic_review_workbench import (
    COMMAND_VERSION,
    SemanticReviewError,
    SemanticReviewWorkbench,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent


class SemanticReviewWorkbenchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "semantic-review.sqlite3")
        self.studio = StoryStudio(self.db)
        fixture = default_semantic_distillation_fixture()
        self.text = fixture["sourceText"]
        self.project = self.studio.create_project("Semantic Review Harbor")
        imported = self.studio.ingest_text(self.project["id"], self.text, "semantic-review.md")
        self.version_id = imported["manuscriptVersionId"]
        self.version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (self.version_id,))
        self.studio.distill(self.project["id"], self.version_id)

        hierarchy = self.studio.hierarchy_manifest(self.project["id"], self.version_id)
        root = next(item for item in hierarchy["units"] if item["unitId"] == hierarchy["rootUnitId"])
        unit = {
            "projectId": self.project["id"],
            "manuscriptVersionId": self.version_id,
            "manuscriptDigest": hierarchy["manuscriptDigest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "unitId": root["unitId"],
            "unitType": root["type"],
            "startOffset": root["startOffset"],
            "endOffset": root["endOffset"],
            "unitDigest": root["contentDigest"],
            "sourceChunkIds": root["sourceChunkIds"],
        }
        request = build_distillation_request(unit, self.text, fixture["provenance"])
        result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": copy.deepcopy(fixture["providerResult"]["candidates"]),
        }
        SemanticDistillationStore(self.db).append_batch(seal_distillation_candidates(request, result))
        self._append_card_answer()
        self.store = SemanticReviewWorkbench(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _append_card_answer(self) -> None:
        now = utc_now()
        card_id = "NAR-REVIEW"
        card_revision_id = "cardrev-semantic-review"
        quote = "Mara, the observatory keeper, unlocked the western door at dawn."
        start = self.text.index(quote)
        chunk = self.db.one(
            "SELECT * FROM chunks WHERE manuscript_version_id=? AND start_offset<=? AND end_offset>=?",
            (self.version_id, start, start + len(quote)),
        )
        anchor = {
            "projectId": self.project["id"],
            "manuscriptVersionId": self.version_id,
            "manuscriptDigest": self.version["content_digest"],
            "chunkId": chunk["id"],
            "chunkDigest": chunk["content_digest"],
            "offsetBasis": "manuscript-content",
            "startOffset": start,
            "endOffset": start + len(quote),
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "truthStatus": "source-text",
        }
        payload = {
            "semanticId": "semantic:card-answer:review",
            "assertionType": "card-answer",
            "parentRevisionId": None,
            "subject": {"kind": "manuscript-version", "id": self.version_id},
            "predicate": "wisdom-card.answer",
            "statement": "The opening establishes a concrete custodial action.",
            "details": {
                "kind": "card-answer",
                "cardId": card_id,
                "cardRevisionId": card_revision_id,
                "status": "supported",
                "answer": "Mara acts as the observatory keeper.",
                "evidenceGap": None,
                "applicabilityRationale": None,
            },
            "truthStatus": "provider-inference",
            "confidence": 0.92,
            "alternatives": [],
            "evidence": [anchor],
            "counterevidence": [],
            "providerProvenance": {},
        }
        payload_digest = digest_text(json_dump(payload))
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (card_id, "Semantic Review Card", "wisdom", "Narrative", "Review", card_revision_id, "1" * 64, now, now),
            )
            cx.execute(
                "INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (card_revision_id, card_id, 1, None, "{}", "fixture", "system:test", now),
            )
            cx.execute(
                "INSERT INTO semantic_batches(id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?)",
                ("semantic-review-card-batch", self.project["id"], self.version_id, None, "2" * 64, "provider:test", now),
            )
            cx.execute(
                "INSERT INTO semantic_assertions(id,project_id,assertion_type,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (payload["semanticId"], self.project["id"], "card-answer", "semrev-card-review", now, now),
            )
            cx.execute(
                """INSERT INTO semantic_assertion_revisions(
                   id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,
                   payload_json,payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "semrev-card-review", payload["semanticId"], 1, None, "semantic-review-card-batch",
                    self.version_id, json_dump(payload), payload_digest, "provider-inference", 0.92,
                    "invocation:semantic-review-card", "provider:test", now,
                ),
            )

    @staticmethod
    def _ref(candidate: dict) -> dict:
        return {
            "sourceKind": candidate["sourceKind"],
            "revisionId": candidate["revisionId"],
            "revisionDigest": candidate["revisionDigest"],
        }

    @staticmethod
    def _output(candidate_id: str, revision_id: str, source: dict, *, details=None, statement=None) -> dict:
        return {
            "candidateId": candidate_id,
            "revisionId": revision_id,
            "details": copy.deepcopy(details or source["details"]),
            "statement": statement or f"Human-corrected: {source['statement']}",
            "confidence": 0.88,
            "sourceAnchorDigests": list(source["sourceAnchorDigests"]),
        }

    def _candidate(self, projection: dict, *, candidate_class=None, story_type=None,
                   relationship_type=None, source_kind=None, exclude=()) -> dict:
        for candidate in projection["items"]:
            if candidate["revisionId"] in set(exclude):
                continue
            if candidate_class and candidate["candidateClass"] != candidate_class:
                continue
            if story_type and candidate["details"].get("storyObjectType") != story_type:
                continue
            if relationship_type and candidate["details"].get("relationshipType") != relationship_type:
                continue
            if source_kind and candidate["sourceKind"] != source_kind:
                continue
            return candidate
        self.fail(
            f"candidate missing class={candidate_class} story={story_type} relationship={relationship_type} source={source_kind}"
        )

    def _cross_object_command(self, projection: dict) -> dict:
        characters = [
            item for item in projection["items"]
            if item["candidateClass"] == "story-object" and item["details"].get("storyObjectType") == "character"
        ]
        self.assertGreaterEqual(len(characters), 2)
        plot = self._candidate(projection, story_type="plot_point", source_kind="story-object-revision")
        scene = self._candidate(projection, story_type="scene", source_kind="story-object-revision")
        world = self._candidate(projection, story_type="world-system")
        relationship = self._candidate(projection, relationship_type="relationship")
        card = self._candidate(projection, candidate_class="card-answer")
        operations = [
            {
                "operationId": "operation-accept-relationship",
                "operation": "accept",
                "sourceCandidates": [self._ref(relationship)],
                "outputs": [],
                "rationale": "The exact relationship quotation supports retaining this as a non-canon candidate.",
            },
            {
                "operationId": "operation-correct-plot",
                "operation": "correct",
                "sourceCandidates": [self._ref(plot)],
                "outputs": [self._output("candidate-corrected-plot", "reviewrev-corrected-plot", plot)],
                "rationale": "The candidate needs a human-authored clarification while retaining its source revision.",
            },
            {
                "operationId": "operation-merge-characters",
                "operation": "merge",
                "sourceCandidates": sorted((self._ref(characters[0]), self._ref(characters[1])), key=lambda item: (item["sourceKind"], item["revisionId"])),
                "outputs": [
                    {
                        "candidateId": "candidate-merged-character",
                        "revisionId": "reviewrev-merged-character",
                        "details": {"kind": "story-object", "storyObjectType": "character", "label": "Mara / Ivo identity review"},
                        "statement": "The two source candidates are grouped for an explicit identity review, not canonized.",
                        "confidence": 0.6,
                        "sourceAnchorDigests": sorted(set(characters[0]["sourceAnchorDigests"] + characters[1]["sourceAnchorDigests"])),
                    }
                ],
                "rationale": "The human reviewer wants one recoverable merged identity candidate.",
            },
            {
                "operationId": "operation-reject-scene",
                "operation": "reject",
                "sourceCandidates": [self._ref(scene)],
                "outputs": [],
                "rationale": "The deterministic scene candidate is not useful in this review context.",
            },
            {
                "operationId": "operation-split-world",
                "operation": "split",
                "sourceCandidates": [self._ref(world)],
                "outputs": [
                    self._output(
                        "candidate-world-rule",
                        "reviewrev-world-rule",
                        world,
                        statement="Doors require two witnesses to agree.",
                    ),
                    self._output(
                        "candidate-world-door-system",
                        "reviewrev-world-system",
                        world,
                        statement="The door is governed by a witness-validation system.",
                    ),
                ],
                "rationale": "The source supports two separately reviewable world-model candidates.",
            },
            {
                "operationId": "operation-supersede-card-answer",
                "operation": "supersede",
                "sourceCandidates": [self._ref(card)],
                "outputs": [
                    self._output(
                        "candidate-superseding-card-answer",
                        "reviewrev-superseding-card-answer",
                        card,
                        statement="The Card answer remains source-grounded but is narrowed to the opening action.",
                    )
                ],
                "rationale": "A narrower answer supersedes this candidate without replacing its semantic assertion.",
            },
        ]
        operations.sort(key=lambda item: item["operationId"])
        return {
            "schemaVersion": COMMAND_VERSION,
            "reviewId": "semantic-review-cross-object-1",
            "expectedParentReviewId": None,
            "expectedParentRecordDigest": None,
            "operations": operations,
            "rationale": "Explicit human review across Story Objects, relationships, and a Card answer.",
        }

    def test_cross_object_review_preserves_every_operation_and_never_mutates_truth_layers(self):
        before = self.store.projection(self.project["id"])
        self.assertTrue({"character", "scene", "plot_point", "timeline_event", "world-system"}.issubset(before["coverage"]["storyObjectTypes"]))
        self.assertTrue({"relationship", "causal", "chronology", "reader-effect"}.issubset(before["coverage"]["relationshipTypes"]))
        self.assertGreaterEqual(before["coverage"]["cardAnswerCandidateCount"], 1)
        head_before = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],))
        source_counts = {
            "objects": self.db.counts()["story_object_revisions"],
            "semantic": self.db.counts()["semantic_assertion_revisions"],
            "distillation": self.db.counts()["semantic_distillation_candidates"],
        }

        record = self.store.append_review(self.project["id"], self._cross_object_command(before))
        self.assertFalse(record["idempotentReplay"])
        self.assertFalse(record["authority"]["canonMutationPerformed"])
        self.assertFalse(record["authority"]["acceptedHeadMutationPerformed"])
        after = self.store.projection(self.project["id"])
        statuses = {item["revisionId"]: item["review"]["status"] for item in after["items"]}
        for operation in record["command"]["operations"]:
            expected = {
                "accept": "accepted-non-canon",
                "reject": "rejected",
                "correct": "corrected",
                "merge": "merged",
                "split": "split",
                "supersede": "superseded",
            }[operation["operation"]]
            for source in operation["sourceCandidates"]:
                self.assertEqual(expected, statuses[source["revisionId"]])
        for candidate in record["derivedCandidates"]:
            projected = next(item for item in after["items"] if item["revisionId"] == candidate["revisionId"])
            self.assertEqual("pending-human-review", projected["review"]["status"])
            self.assertEqual("not-canon", projected["review"]["canonStatus"])
            self.assertTrue(set(projected["sourceAnchorDigests"]).issubset({digest for source in record["resolvedSourceCandidates"] for digest in source["sourceAnchorDigests"]}))

        self.assertEqual(head_before, self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project["id"],)))
        self.assertEqual(source_counts["objects"], self.db.counts()["story_object_revisions"])
        self.assertEqual(source_counts["semantic"], self.db.counts()["semantic_assertion_revisions"])
        self.assertEqual(source_counts["distillation"], self.db.counts()["semantic_distillation_candidates"])

        replay = self.store.replay(self.project["id"], record["command"]["reviewId"])
        self.assertTrue(replay["valid"])
        self.assertFalse(replay["writePerformed"])
        recovered = self.store.recover(self.project["id"])
        self.assertTrue(recovered["valid"])
        self.assertEqual(after["projectionDigest"], recovered["projectionDigest"])

    def test_re_review_appends_lineage_and_keeps_rejected_history_recoverable(self):
        initial = self.store.projection(self.project["id"])
        first = self.store.append_review(self.project["id"], self._cross_object_command(initial))
        rejected_ref = next(
            source
            for operation in first["command"]["operations"]
            if operation["operation"] == "reject"
            for source in operation["sourceCandidates"]
        )
        second_command = {
            "schemaVersion": COMMAND_VERSION,
            "reviewId": "semantic-review-cross-object-2",
            "expectedParentReviewId": first["command"]["reviewId"],
            "expectedParentRecordDigest": first["recordDigest"],
            "operations": [{
                "operationId": "operation-accept-after-reject",
                "operation": "accept",
                "sourceCandidates": [rejected_ref],
                "outputs": [],
                "rationale": "The human reviewer reconsidered after inspecting the exact source binding.",
            }],
            "rationale": "Append a new decision; do not erase the earlier rejection.",
        }
        self.store.append_review(self.project["id"], second_command)
        projected = next(
            item for item in self.store.projection(self.project["id"])["items"]
            if item["revisionId"] == rejected_ref["revisionId"]
        )
        self.assertEqual("accepted-non-canon", projected["review"]["status"])
        self.assertEqual(["rejected", "accepted-non-canon"], [item["disposition"] for item in projected["review"]["history"]])
        self.assertEqual(2, projected["review"]["decisionCount"])

        restored = SemanticReviewWorkbench(self.db).projection(self.project["id"])
        self.assertEqual(self.store.projection(self.project["id"])["projectionDigest"], restored["projectionDigest"])

    def test_digest_authority_evidence_and_parent_fail_closed_before_writes(self):
        projection = self.store.projection(self.project["id"])
        command = self._cross_object_command(projection)
        forged = copy.deepcopy(command)
        forged["reviewId"] = "semantic-review-forged-digest"
        forged["operations"][0]["sourceCandidates"][0]["revisionDigest"] = "0" * 64
        with self.assertRaisesRegex(SemanticReviewError, "digest is stale"):
            self.store.append_review(self.project["id"], forged)
        self.assertEqual(0, len(self.db.all("SELECT id FROM semantic_review_records")))

        with self.assertRaises(SemanticReviewError) as raised:
            self.store.append_review(self.project["id"], command, actor_id="provider:model")
        self.assertEqual(403, raised.exception.status)

        evidence = copy.deepcopy(command)
        evidence["reviewId"] = "semantic-review-forged-anchor"
        correction = next(item for item in evidence["operations"] if item["operation"] == "correct")
        correction["outputs"][0]["sourceAnchorDigests"] = ["f" * 64]
        with self.assertRaisesRegex(SemanticReviewError, "must be inherited"):
            self.store.append_review(self.project["id"], evidence)

        first = self.store.append_review(self.project["id"], command)
        stale = copy.deepcopy(command)
        stale["reviewId"] = "semantic-review-stale-parent"
        with self.assertRaisesRegex(SemanticReviewError, "parent is stale"):
            self.store.append_review(self.project["id"], stale)
        self.assertEqual(1, len(self.db.all("SELECT id FROM semantic_review_records")))
        self.assertTrue(self.store.append_review(self.project["id"], command)["idempotentReplay"])
        self.assertEqual(first["recordDigest"], self.store.replay(self.project["id"], command["reviewId"])["recordDigest"])

    def test_projection_filters_and_append_only_storage(self):
        projection = self.store.projection(self.project["id"])
        relationship = self.store.queue(self.project["id"], candidate_class="relationship")
        self.assertEqual(relationship["counts"]["total"], relationship["counts"]["byCandidateClass"]["relationship"])
        world = self.store.queue(self.project["id"], story_object_type="world-system")
        self.assertGreaterEqual(world["counts"]["total"], 1)
        current = self.store.queue(self.project["id"], current_version_only=True)
        self.assertTrue(all(item["currentVersionBound"] for item in current["items"]))

        self.store.append_review(self.project["id"], self._cross_object_command(projection))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE semantic_review_records SET actor_id='human:tamper'")
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM semantic_review_records")
        self.db.connection.rollback()

    def test_closed_schemas_parse(self):
        for name in (
            "semantic-review-command.schema.json",
            "semantic-review-record.schema.json",
            "semantic-review-projection.schema.json",
            "semantic-review-recovery.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text())
            self.assertFalse(schema["additionalProperties"], name)


if __name__ == "__main__":
    unittest.main()
