from __future__ import annotations

import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.distillation_store import (
    DistillationStoreError,
    SemanticDistillationStore,
    StaleDistillationReviewError,
)
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    default_semantic_distillation_fixture,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.story import StoryStudio


class SemanticDistillationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.studio = StoryStudio(self.db)
        self.store = SemanticDistillationStore(self.db)
        fixture = default_semantic_distillation_fixture()
        self.source = fixture["sourceText"]
        self.provenance = fixture["provenance"]
        self.raw_candidates = fixture["providerResult"]["candidates"]
        project = self.studio.create_project("Distillation store fixture")
        ingest = self.studio.ingest_text(project["id"], self.source, "fixture.md")
        self.project_id = project["id"]
        self.version_id = ingest["manuscriptVersionId"]
        hierarchy = self.studio.hierarchy_manifest(self.project_id, self.version_id)
        root = next(item for item in hierarchy["units"] if item["unitId"] == hierarchy["rootUnitId"])
        self.unit = {
            "projectId": self.project_id,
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

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def make_batch(self, candidates=None, *, provenance=None, unit=None):
        request = build_distillation_request(
            unit or self.unit,
            self.source,
            provenance or self.provenance,
        )
        result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": copy.deepcopy(self.raw_candidates if candidates is None else candidates),
        }
        return seal_distillation_candidates(request, result)

    def test_append_projects_review_queue_without_touching_canon(self):
        batch = self.make_batch()
        appended = self.store.append_batch(batch)
        self.assertFalse(appended["idempotentReplay"])
        self.assertEqual(6, appended["candidateCount"])
        self.assertEqual("unchanged", appended["canonLayer"])
        self.assertFalse(appended["canonMutationPerformed"])

        queue = self.store.queue(self.project_id, include_history=True)
        self.assertEqual(6, queue["counts"]["total"])
        self.assertEqual(6, queue["counts"]["byReviewStatus"]["pending-human-review"])
        self.assertEqual(set(queue["counts"]["bySemanticKind"]), {
            "entity", "relationship", "causal", "chronology", "reader-effect", "world-system",
        })
        for candidate in queue["items"]:
            self.assertEqual("not-canon", candidate["canonStatus"])
            self.assertEqual("not-canon", candidate["review"]["canonStatus"])
            self.assertEqual("pending-human-review", candidate["review"]["status"])
            self.assertTrue(candidate["scopeAnchor"]["quote"])
            self.assertTrue(candidate["provenance"]["provider"]["version"])
            self.assertTrue(candidate["provenance"]["model"]["version"])

        replay = self.store.replay(batch["batchId"])
        self.assertTrue(replay["valid"])
        self.assertEqual(6, replay["candidateCount"])
        self.assertFalse(replay["writePerformed"])
        second = self.store.append_batch(batch)
        self.assertTrue(second["idempotentReplay"])
        self.assertEqual(1, self.db.counts()["semantic_distillation_batches"])

    def test_review_decisions_are_linear_append_only_and_never_promote(self):
        batch = self.make_batch()
        self.store.append_batch(batch)
        revision_id = batch["candidateLayer"]["candidates"][0]["revisionId"]
        first = self.store.review(
            self.project_id,
            revision_id,
            "confirm-candidate",
            "The exact source span supports retaining this as a reviewed candidate.",
        )
        self.assertEqual("confirmed-candidate-not-canon", first["projectedStatus"])
        self.assertFalse(first["canonMutationPerformed"])
        with self.assertRaises(StaleDistillationReviewError):
            self.store.review(
                self.project_id,
                revision_id,
                "defer",
                "Reconsider after the adjacent chapter is imported.",
            )
        second = self.store.review(
            self.project_id,
            revision_id,
            "defer",
            "Reconsider after the adjacent chapter is imported.",
            expected_decision_id=first["decisionId"],
        )
        self.assertEqual(first["decisionId"], second["supersedesDecisionId"])
        candidate = self.store.get_candidate(self.project_id, revision_id)
        self.assertEqual("deferred", candidate["review"]["status"])
        self.assertEqual(2, candidate["review"]["decisionCount"])
        self.assertEqual("not-canon", candidate["review"]["canonStatus"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE semantic_distillation_candidates SET evidence_status='conflicting' WHERE revision_id=?",
                (revision_id,),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM semantic_distillation_review_decisions WHERE id=?",
                (second["decisionId"],),
            )
        self.db.connection.rollback()

    def test_zero_candidate_batch_is_honest_and_recoverable(self):
        batch = self.make_batch([])
        result = self.store.append_batch(batch)
        self.assertEqual(0, result["candidateCount"])
        queue = self.store.queue(self.project_id)
        self.assertEqual([], queue["items"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["batchCount"])
        self.assertEqual(0, recovery["candidateCount"])
        self.assertFalse(recovery["writePerformed"])

    def test_store_rejects_validly_sealed_but_non_database_hierarchy_binding(self):
        stale_unit = {**self.unit, "hierarchyManifestId": "hierarchy-not-the-stored-manifest"}
        batch = self.make_batch(unit=stale_unit)
        with self.assertRaisesRegex(DistillationStoreError, "manifest is stale"):
            self.store.append_batch(batch)

    def test_filters_and_recovery_preserve_all_evidence_statuses(self):
        batch = self.make_batch()
        self.store.append_batch(batch)
        conflicting = self.store.queue(self.project_id, semantic_kind="causal")
        self.assertEqual(1, conflicting["counts"]["total"])
        self.assertEqual("conflicting", conflicting["items"][0]["status"])
        pending = self.store.queue(self.project_id, review_status="pending-human-review")
        self.assertEqual(6, pending["counts"]["total"])
        recovery = self.store.recover(self.project_id)
        self.assertEqual(6, recovery["candidateCount"])
        self.assertEqual(0, recovery["reviewDecisionCount"])


if __name__ == "__main__":
    unittest.main()
