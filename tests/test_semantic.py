import copy
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.semantic import SemanticContractError, SemanticStore, validate_semantic_batch
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent


class SemanticContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "semantic.sqlite3")
        self.studio = StoryStudio(self.db)
        self.store = SemanticStore(self.db)
        self.project = self.studio.create_project("Semantic Harbor")
        self.text = "# Chapter One\n\nMara crossed the harbor before dawn. Ivo watched Mara from the gate.\n"
        imported = self.studio.ingest_text(self.project["id"], self.text, "harbor.md")
        self.version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (imported["manuscriptVersionId"],))
        self.chunk = self.db.one("SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal LIMIT 1", (self.version["id"],))
        now = utc_now()
        with self.db.transaction() as cx:
            for object_id, stable_key in (("character-mara", "mara"), ("character-ivo", "ivo")):
                cx.execute(
                    "INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (object_id, self.project["id"], "character", stable_key, now, now),
                )
            cx.execute(
                "INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                ("NAR-TEST", "Test Wisdom", "wisdom", "Narrative", "", "cardrev-test", "0" * 64, now, now),
            )
            cx.execute(
                "INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ("cardrev-test", "NAR-TEST", 1, None, "{}", "test", "test", now),
            )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def provenance(self, version=None, chunk=None, invocation="invocation-semantic-1"):
        version = version or self.version
        chunk = chunk or self.chunk
        return {
            "contractVersion": "hapa.avatar-provider-contract.v1",
            "responseSchemaVersion": "hapa.avatar-provider-response.v1",
            "invocationId": invocation,
            "identity": {
                "registryAgentId": "agent:blue",
                "registryBinding": {
                    "nodeId": "hapa-agent-registry-node",
                    "eventSequence": 41,
                    "recordDigest": "1" * 64,
                    "capability": {"id": "semantic-distillation", "version": "1.0.0"},
                },
                "role": "semantic-distiller",
                "executorProfileId": "executor:local",
                "executorSessionId": "session:test-1",
            },
            "baseState": {
                "projectId": version["project_id"],
                "baseVersionId": version["id"],
                "acceptedHeadDigest": self.db.one(
                    "SELECT content_digest FROM manuscript_versions WHERE id=(SELECT current_manuscript_version_id FROM projects WHERE id=?)",
                    (version["project_id"],),
                )["content_digest"],
                "evaluationUnitDigest": chunk["content_digest"],
            },
            "executionProvenance": {
                "providerId": "fake-test-provider",
                "providerVersion": "1.0.0",
                "adapterId": "hapa-fake-adapter",
                "adapterVersion": "1.0.0",
                "modelId": "fixture-semantic-model",
                "modelVersion": "2026.07.12",
                "promptTemplate": {"id": "semantic-extract", "version": "1.0.0", "digest": "2" * 64},
                "toolPolicy": {"id": "read-only", "version": "1.0.0", "digest": "3" * 64},
                "tools": [],
                "startedAt": "2026-07-12T20:00:00Z",
                "completedAt": "2026-07-12T20:00:01Z",
            },
        }

    @staticmethod
    def anchor_for(project, version, chunk, quote):
        start = version["content"].index(quote)
        return {
            "projectId": project["id"],
            "manuscriptVersionId": version["id"],
            "manuscriptDigest": version["content_digest"],
            "chunkId": chunk["id"],
            "chunkDigest": chunk["content_digest"],
            "offsetBasis": "manuscript-content",
            "startOffset": start,
            "endOffset": start + len(quote),
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "truthStatus": "source-text",
        }

    def claim(self, semantic_id="sem:claim:mara-crosses"):
        anchor = self.anchor_for(self.project, self.version, self.chunk, "Mara crossed the harbor before dawn.")
        return {
            "semanticId": semantic_id,
            "assertionType": "claim",
            "parentRevisionId": None,
            "subject": {"kind": "manuscript-version", "id": self.version["id"]},
            "predicate": "character.action",
            "statement": "Mara crosses the harbor before dawn.",
            "details": {"kind": "claim", "claimType": "character-action"},
            "truthStatus": "provider-inference",
            "confidence": 0.97,
            "alternatives": [{"statement": "Mara may be leaving the harbor.", "confidence": 0.08, "truthStatus": "hypothesis"}],
            "evidence": [anchor],
            "counterevidence": [],
            "providerProvenance": self.provenance(),
        }

    def batch(self, *assertions, batch_id="semantic-batch-1", version=None):
        version = version or self.version
        return {
            "schemaVersion": "hapa.semantic-output-batch.v1",
            "batchId": batch_id,
            "projectId": version["project_id"],
            "manuscriptVersionId": version["id"],
            "runId": None,
            "assertions": list(assertions or (self.claim(),)),
        }

    def test_schema_is_strict_and_parseable(self):
        schema = json.loads((ROOT / "schemas" / "semantic-output-batch.schema.json").read_text())
        self.assertEqual("hapa.semantic-output-batch.v1", schema["properties"]["schemaVersion"]["const"])
        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["$defs"]["assertion"]["additionalProperties"])
        self.assertEqual({"claim", "relationship", "card-answer"}, set(schema["$defs"]["assertion"]["properties"]["assertionType"]["enum"]))

    def test_claim_relationship_and_card_answer_share_revision_and_event_contract(self):
        anchor = self.claim()["evidence"][0]
        relationship = {
            **self.claim("sem:relationship:mara-watched-by-ivo"),
            "assertionType": "relationship",
            "subject": {"kind": "story-object", "id": "character-mara"},
            "predicate": "watched-by",
            "statement": "Mara is watched by Ivo.",
            "details": {
                "kind": "relationship", "sourceObjectId": "character-mara", "relationship": "watched-by",
                "targetObjectId": "character-ivo", "direction": "directed",
            },
        }
        card_answer = {
            **self.claim("sem:card-answer:nar-test:manuscript"),
            "assertionType": "card-answer",
            "predicate": "wisdom-card.answer",
            "statement": "The opening has a source-grounded action.",
            "details": {
                "kind": "card-answer", "cardId": "NAR-TEST", "cardRevisionId": "cardrev-test",
                "status": "supported", "answer": "Mara performs a concrete opening action.",
                "evidenceGap": None, "applicabilityRationale": None,
            },
            "evidence": [anchor],
        }
        result = self.store.append_batch(self.batch(self.claim(), relationship, card_answer), actor_id="agent:blue")
        self.assertEqual(3, result["revisionCount"])
        self.assertEqual(3, self.db.counts()["semantic_assertions"])
        self.assertEqual(3, self.db.counts()["semantic_assertion_revisions"])
        events = self.db.all("SELECT * FROM events WHERE aggregate_type='semantic-assertion' ORDER BY sequence")
        self.assertEqual(3, len(events))
        self.assertEqual({"semantic-assertion.created"}, {event["event_type"] for event in events})
        self.assertEqual(3, len(self.store.list(self.project["id"])))

    def test_linear_supersession_preserves_history_and_rejects_stale_parent_atomically(self):
        first = self.store.append_batch(self.batch(self.claim()))["revisions"][0]
        revised = self.claim()
        revised["parentRevisionId"] = first["revisionId"]
        revised["statement"] = "Mara deliberately crosses the harbor before dawn."
        revised["providerProvenance"]["invocationId"] = "invocation-semantic-2"
        second = self.store.append_batch(self.batch(revised, batch_id="semantic-batch-2"))["revisions"][0]
        self.assertEqual(2, second["revisionNumber"])
        self.assertEqual(
            ["Mara crosses the harbor before dawn.", "Mara deliberately crosses the harbor before dawn."],
            [item["statement"] for item in self.store.history(revised["semanticId"])],
        )
        stale = copy.deepcopy(revised)
        stale["statement"] = "A fork must not survive."
        stale["providerProvenance"]["invocationId"] = "invocation-semantic-stale"
        with self.assertRaisesRegex(SemanticContractError, "stale"):
            self.store.append_batch(self.batch(stale, batch_id="semantic-batch-stale"))
        self.assertEqual(2, self.db.counts()["semantic_assertion_revisions"])
        self.assertEqual(2, self.db.counts()["semantic_batches"])
        self.assertEqual(2, len(self.db.all("SELECT id FROM events WHERE aggregate_type='semantic-assertion'")))

        changed_identity = copy.deepcopy(revised)
        changed_identity["parentRevisionId"] = second["revisionId"]
        changed_identity["predicate"] = "character.departure"
        changed_identity["providerProvenance"]["invocationId"] = "invocation-semantic-identity-drift"
        with self.assertRaisesRegex(SemanticContractError, "identity fields"):
            self.store.append_batch(self.batch(changed_identity, batch_id="semantic-batch-identity-drift"))
        self.assertEqual(2, self.db.counts()["semantic_assertion_revisions"])

        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute(
                "UPDATE semantic_assertion_revisions SET truth_status='canon-fact' WHERE id=?",
                (second["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute(
                "DELETE FROM semantic_assertion_revisions WHERE id=?",
                (second["revisionId"],),
            )
        self.db.connection.rollback()

    def test_fabricated_wrong_version_and_cross_project_anchors_fail_before_writes(self):
        fabricated = self.claim("sem:claim:fabricated")
        fabricated["evidence"][0]["startOffset"] += 1
        fabricated["evidence"][0]["endOffset"] += 1
        with self.assertRaisesRegex(SemanticContractError, "quote does not match"):
            self.store.append_batch(self.batch(fabricated, batch_id="semantic-batch-fabricated"))

        old_version, old_chunk = self.version, self.chunk
        imported = self.studio.ingest_text(self.project["id"], self.text + "Ivo left.\n", "harbor-v2.md")
        new_version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (imported["manuscriptVersionId"],))
        new_chunk = self.db.one("SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal LIMIT 1", (new_version["id"],))
        wrong_version = self.claim("sem:claim:wrong-version")
        wrong_version["subject"] = {"kind": "manuscript-version", "id": new_version["id"]}
        wrong_version["providerProvenance"] = self.provenance(new_version, new_chunk, "invocation-wrong-version")
        with self.assertRaisesRegex(SemanticContractError, "wrong manuscript version"):
            self.store.append_batch(self.batch(wrong_version, batch_id="semantic-batch-wrong-version", version=new_version))

        other_project = self.studio.create_project("Other Project")
        other_import = self.studio.ingest_text(other_project["id"], "# Chapter One\n\nMara crossed elsewhere.\n", "other.md")
        other_version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (other_import["manuscriptVersionId"],))
        other_chunk = self.db.one("SELECT * FROM chunks WHERE manuscript_version_id=?", (other_version["id"],))
        cross_project = self.claim("sem:claim:cross-project")
        cross_project["subject"] = {"kind": "manuscript-version", "id": new_version["id"]}
        cross_project["providerProvenance"] = self.provenance(new_version, new_chunk, "invocation-cross-project")
        cross_project["evidence"] = [self.anchor_for(other_project, other_version, other_chunk, "Mara crossed elsewhere.")]
        with self.assertRaisesRegex(SemanticContractError, "crosses project"):
            self.store.append_batch(self.batch(cross_project, batch_id="semantic-batch-cross-project", version=new_version))
        self.assertEqual(0, self.db.counts()["semantic_assertions"])
        self.assertEqual(0, self.db.counts()["semantic_batches"])
        self.assertEqual(old_version["id"], old_chunk["manuscript_version_id"])

    def test_database_bound_validate_is_read_only_and_project_scoped_reads_fail_closed(self):
        before = self.db.counts()
        validation = self.store.validate_batch(self.batch(self.claim()))
        self.assertTrue(validation["valid"])
        self.assertFalse(validation["writePerformed"])
        self.assertEqual(before, self.db.counts())

        appended = self.store.append_batch(self.batch(self.claim()))["revisions"][0]
        self.assertIsNotNone(self.store.get(appended["semanticId"], project_id=self.project["id"]))
        self.assertIsNone(self.store.get(appended["semanticId"], project_id="project-other"))
        self.assertEqual([], self.store.history(appended["semanticId"], project_id="project-other"))

    def test_card_answer_statuses_enforce_conditional_evidence(self):
        base = self.claim("sem:card-answer:status")
        base["assertionType"] = "card-answer"
        base["details"] = {
            "kind": "card-answer", "cardId": "NAR-TEST", "cardRevisionId": "cardrev-test",
            "status": "supported", "answer": "Supported.", "evidenceGap": None, "applicabilityRationale": None,
        }
        validate_semantic_batch(self.batch(base))
        conflicting = copy.deepcopy(base)
        conflicting["details"]["status"] = "conflicting"
        conflicting["counterevidence"] = copy.deepcopy(conflicting["evidence"])
        validate_semantic_batch(self.batch(conflicting))
        insufficient = copy.deepcopy(base)
        insufficient["details"].update(status="insufficient-evidence", evidenceGap="The scene never states Mara's goal.")
        insufficient["evidence"] = []
        validate_semantic_batch(self.batch(insufficient))
        not_applicable = copy.deepcopy(base)
        not_applicable["details"].update(status="not-applicable", applicabilityRationale="The Card targets a later draft stage.")
        not_applicable["evidence"] = []
        validate_semantic_batch(self.batch(not_applicable))

        for label, invalid in (
            ("supported", {"status": "supported", "evidence": [], "counterevidence": []}),
            ("conflicting", {"status": "conflicting", "evidence": base["evidence"], "counterevidence": []}),
            ("insufficient-evidence", {"status": "insufficient-evidence", "evidence": [], "counterevidence": [], "evidenceGap": None}),
            ("not-applicable", {"status": "not-applicable", "evidence": base["evidence"], "counterevidence": [], "applicabilityRationale": "No."}),
        ):
            item = copy.deepcopy(base)
            item["details"]["status"] = invalid["status"]
            item["evidence"] = invalid["evidence"]
            item["counterevidence"] = invalid["counterevidence"]
            if "evidenceGap" in invalid:
                item["details"]["evidenceGap"] = invalid["evidenceGap"]
            if "applicabilityRationale" in invalid:
                item["details"]["applicabilityRationale"] = invalid["applicabilityRationale"]
            with self.subTest(status=label), self.assertRaises(SemanticContractError):
                validate_semantic_batch(self.batch(item))


if __name__ == "__main__":
    unittest.main()
