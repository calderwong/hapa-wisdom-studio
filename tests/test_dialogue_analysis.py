from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, json_load, utc_now
from hapa_wisdom_studio.dialogue_analysis import (
    AUTHORITY,
    COMMAND_VERSION,
    PROJECTION_VERSION,
    REPLAY_VERSION,
    DialogueAnalysisError,
    DialogueAnalysisStore,
    validate_dialogue_batch_command,
    validate_dialogue_projection,
    validate_dialogue_replay,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
TEXT = (
    "# Chapter One\n\n"
    "Mara folded the map. \"The tide remembers,\" Mara said.\n"
    "Ivo looked away. \"Then let it forget.\"\n"
    "\"Who rang the bell?\" someone asked.\n"
)


class FakeCoreferenceStore:
    def __init__(self, alias: dict):
        self.alias = copy.deepcopy(alias)
        self.head_id = "coref:head:1"
        self.head_digest = "a" * 64
        self.projection_digest = "b" * 64

    def history(self, project_id: str) -> list[dict]:
        return [{
            "resolutionId": self.head_id,
            "recordDigest": self.head_digest,
            "aliases": [copy.deepcopy(self.alias)],
        }]

    def projection(self, project_id: str) -> dict:
        return {
            "headResolutionId": self.head_id,
            "headRecordDigest": self.head_digest,
            "projectionDigest": self.projection_digest,
            "aliases": [copy.deepcopy(self.alias)],
        }


class DialogueAnalysisStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "dialogue.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Dialogue Harbor")
        self.project_id = self.project["id"]
        imported = self.studio.ingest_text(self.project_id, TEXT, "dialogue.md")
        self.version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (imported["manuscriptVersionId"],))
        self.source = self.db.one("SELECT * FROM source_documents WHERE id=?", (self.version["source_document_id"],))
        now = utc_now()
        self.characters = {"Mara": "character-mara", "Ivo": "character-ivo"}
        with self.db.transaction() as cx:
            for name, object_id in self.characters.items():
                cx.execute(
                    "INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (object_id, self.project_id, "character", name.lower(), now, now),
                )
        self.coref_alias = {"aliasId": "alias:mara", "surfaceForm": "Mara", "characterObjectId": "character-mara"}
        self.coref = FakeCoreferenceStore(self.coref_alias)
        self.store = DialogueAnalysisStore(self.db, self.coref)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def provenance(kind: str) -> dict:
        if kind == "human":
            return {
                "actorId": "human:test-author", "actorType": "human", "executionId": None, "runId": None,
                "providerId": None, "modelId": None, "invocationId": None,
                "method": "dialogue-review", "methodVersion": "1.0.0", "truthStatus": "human-decision",
            }
        if kind == "provider-model":
            return {
                "actorId": "avatar:dialogue-reader", "actorType": "provider-model",
                "executionId": "execution:dialogue-1", "runId": "run:dialogue-1",
                "providerId": "provider:test", "modelId": "model:test-dialogue",
                "invocationId": "invocation:dialogue-1", "method": "dialogue-analysis",
                "methodVersion": "1.0.0", "truthStatus": "provider-hypothesis",
            }
        return {
            "actorId": "system:dialogue-extractor", "actorType": "deterministic-extractor",
            "executionId": "execution:detector-1", "runId": None, "providerId": None,
            "modelId": None, "invocationId": None, "method": "quote-scanner",
            "methodVersion": "1.0.0", "truthStatus": "deterministic-candidate",
        }

    def span(self, span_id: str, role: str, quote: str, occurrence: int = 0) -> dict:
        starts = []
        cursor = 0
        while True:
            found = TEXT.find(quote, cursor)
            if found < 0:
                break
            starts.append(found)
            cursor = found + 1
        start = starts[occurrence]
        end = start + len(quote)
        chunk = next(
            item for item in self.db.all(
                "SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal", (self.version["id"],)
            )
            if int(item["start_offset"]) <= start and end <= int(item["end_offset"])
        )
        item = {
            "spanId": span_id, "role": role, "projectId": self.project_id,
            "sourceDocumentId": self.source["id"], "sourceDocumentDigest": self.source["content_digest"],
            "manuscriptVersionId": self.version["id"], "manuscriptDigest": self.version["content_digest"],
            "chunkId": chunk["id"], "chunkDigest": chunk["content_digest"],
            "startOffset": start, "endOffset": end, "quote": quote,
            "quoteDigest": digest_text(quote), "truthStatus": "source-text",
        }
        item["recordDigest"] = digest_text(json_dump(item))
        return item

    @staticmethod
    def direct_identity(character_id: str) -> dict:
        item = {
            "characterObjectId": character_id, "aliasId": None, "aliasDigest": None,
            "coreferenceHeadResolutionId": None, "coreferenceHeadRecordDigest": None,
            "coreferenceProjectionDigest": None,
        }
        item["bindingDigest"] = digest_text(json_dump(item))
        return item

    def coref_identity(self) -> dict:
        item = {
            "characterObjectId": self.coref_alias["characterObjectId"],
            "aliasId": self.coref_alias["aliasId"],
            "aliasDigest": digest_text(json_dump(self.coref_alias)),
            "coreferenceHeadResolutionId": self.coref.head_id,
            "coreferenceHeadRecordDigest": self.coref.head_digest,
            "coreferenceProjectionDigest": self.coref.projection_digest,
        }
        item["bindingDigest"] = digest_text(json_dump(item))
        return item

    def candidate(
        self,
        candidate_id: str,
        label: str,
        status: str,
        evidence_ids: list[str],
        *,
        actor: str = "provider-model",
        identity: dict | None = None,
        confidence: float = 0.62,
    ) -> dict:
        provenance = self.provenance(actor)
        truth = {
            ("human", "possible"): "human-hypothesis",
            ("human", "excluded"): "human-excluded",
            ("human", "confirmed"): "human-confirmed",
            ("provider-model", "possible"): "provider-hypothesis",
            ("deterministic-extractor", "possible"): "deterministic-candidate",
        }[(actor, status)]
        item = {
            "candidateId": candidate_id, "speakerLabel": label, "status": status,
            "confidence": confidence, "basis": "human-reading" if actor == "human" else "dialogue-tag",
            "identityBinding": copy.deepcopy(identity), "evidenceSpanIds": sorted(evidence_ids),
            "truthStatus": truth, "provenance": provenance,
        }
        item["recordDigest"] = digest_text(json_dump(item))
        return item

    def subtext(self, claim_id: str, statement: str, evidence_ids: list[str], actor: str = "provider-model") -> dict:
        item = {
            "claimId": claim_id, "statement": statement, "confidence": 0.66,
            "evidenceSpanIds": sorted(evidence_ids),
            "truthStatus": {"human": "human-interpretation", "provider-model": "provider-inference", "deterministic-extractor": "deterministic-signal"}[actor],
            "provenance": self.provenance(actor),
        }
        item["recordDigest"] = digest_text(json_dump(item))
        return item

    def status_move(
        self,
        claim_id: str,
        statement: str,
        evidence_ids: list[str],
        actor_candidate: str | None,
        target_candidate: str | None,
        actor: str = "provider-model",
    ) -> dict:
        item = self.subtext(claim_id, statement, evidence_ids, actor)
        item.update({
            "actorCandidateId": actor_candidate, "targetCandidateId": target_candidate,
            "dimension": "conversational-control", "direction": "challenge",
        })
        item.pop("recordDigest")
        item["recordDigest"] = digest_text(json_dump(item))
        return item

    def entry(
        self,
        revision_id: str,
        dialogue_id: str,
        utterance: str,
        candidates: list[dict],
        *,
        operation: str = "extract",
        parent: dict | None = None,
        extra_spans: list[dict] | None = None,
        subtext: list[dict] | None = None,
        moves: list[dict] | None = None,
        actor: str = "provider-model",
    ) -> dict:
        utterance_span = self.span(f"span:{dialogue_id}:utterance", "utterance", utterance)
        spans = sorted([utterance_span, *(extra_spans or [])], key=lambda item: item["spanId"])
        return {
            "revisionId": revision_id, "dialogueId": dialogue_id,
            "expectedParentRevisionId": parent["revisionId"] if parent else None,
            "expectedParentRecordDigest": parent["recordDigest"] if parent else None,
            "operation": operation, "utteranceSpanId": utterance_span["spanId"],
            "evidenceSpans": spans,
            "speakerCandidates": sorted(copy.deepcopy(candidates), key=lambda item: item["candidateId"]),
            "subtextClaims": sorted(copy.deepcopy(subtext or []), key=lambda item: item["claimId"]),
            "statusMoves": sorted(copy.deepcopy(moves or []), key=lambda item: item["claimId"]),
            "rationale": f"Fixture dialogue {operation}.", "provenance": self.provenance(actor),
        }

    def batch(self, batch_id: str, entries: list[dict], actor: str = "provider-model") -> dict:
        projection = self.store.projection(self.project_id)
        has_head = projection["headBatchId"] is not None
        return {
            "schemaVersion": COMMAND_VERSION, "batchId": batch_id,
            "expectedParentBatchId": projection["headBatchId"] if has_head else None,
            "expectedParentRecordDigest": projection["headRecordDigest"] if has_head else None,
            "expectedParentProjectionDigest": projection["projectionDigest"] if has_head else None,
            "entries": sorted(entries, key=lambda item: item["revisionId"]),
            "rationale": "Fixture incremental dialogue batch.", "provenance": self.provenance(actor),
        }

    def test_machine_extraction_keeps_speakers_unresolved_and_claims_truth_labeled(self) -> None:
        head_before = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,))["current_manuscript_version_id"]
        objects_before = self.db.all("SELECT * FROM story_objects WHERE project_id=? ORDER BY id", (self.project_id,))
        utterance = "\"The tide remembers,\""
        attribution = self.span("span:d1:attribution", "speaker-attribution", "Mara said")
        candidates = [
            self.candidate("candidate:d1:mara", "Mara", "possible", [attribution["spanId"]], identity=self.direct_identity("character-mara"), confidence=0.92),
            self.candidate("candidate:d1:unknown", "Unknown speaker", "possible", ["span:dialogue:d1:utterance"], identity=None, confidence=0.08),
        ]
        subtext = [self.subtext("claim:d1:subtext", "The line may warn that the past persists.", ["span:dialogue:d1:utterance"])]
        moves = [self.status_move("claim:d1:status", "The speaker may claim interpretive authority.", ["span:dialogue:d1:utterance"], "candidate:d1:mara", None)]
        result = self.store.append_batch(
            self.project_id,
            self.batch(
                "dialogue-batch:machine-1",
                [self.entry("dialogue-revision:d1:1", "dialogue:d1", utterance, candidates, extra_spans=[attribution], subtext=subtext, moves=moves)],
            ),
        )
        projection = result["projection"]
        self.assertEqual(PROJECTION_VERSION, projection["schemaVersion"])
        self.assertEqual(["dialogue:d1"], projection["unresolvedSpeakerDialogueIds"])
        self.assertEqual([], projection["voiceViews"])
        revision = projection["dialogues"][0]
        self.assertEqual("provider-hypothesis", revision["speakerCandidates"][0]["truthStatus"])
        self.assertEqual("provider-inference", revision["subtextClaims"][0]["truthStatus"])
        self.assertEqual("provider-inference", revision["statusMoves"][0]["truthStatus"])
        self.assertEqual(AUTHORITY, revision["authority"])
        self.assertEqual(head_before, self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (self.project_id,))["current_manuscript_version_id"])
        self.assertEqual(objects_before, self.db.all("SELECT * FROM story_objects WHERE project_id=? ORDER BY id", (self.project_id,)))
        event = self.db.one("SELECT payload_json FROM events WHERE event_type='dialogue-analysis.batch-appended' ORDER BY created_at DESC LIMIT 1")
        payload = json_load(event["payload_json"], {})
        self.assertNotIn("quote", payload)
        self.assertNotIn("statement", payload)

    def test_human_confirmation_and_reopen_update_voice_views_incrementally(self) -> None:
        possible = [
            self.candidate("candidate:d1:mara", "Mara", "possible", ["span:dialogue:d1:utterance"], identity=self.direct_identity("character-mara")),
            self.candidate("candidate:d1:unknown", "Unknown", "possible", ["span:dialogue:d1:utterance"]),
        ]
        first = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:d1-extract", [self.entry("dialogue-revision:d1:1", "dialogue:d1", "\"The tide remembers,\"", possible)]),
        )
        prior = first["revisions"][0]
        confirmed = [
            self.candidate("candidate:d1:mara", "Mara", "confirmed", ["span:dialogue:d1:utterance"], actor="human", identity=self.direct_identity("character-mara"), confidence=1.0),
            self.candidate("candidate:d1:unknown", "Unknown", "excluded", ["span:dialogue:d1:utterance"], actor="human", confidence=1.0),
        ]
        second = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:d1-confirm", [self.entry("dialogue-revision:d1:2", "dialogue:d1", "\"The tide remembers,\"", confirmed, operation="reanalyze", parent=prior, actor="human")], actor="human"),
        )
        view = second["projection"]["voiceViews"][0]
        self.assertEqual("character:character-mara", view["voiceKey"])
        self.assertEqual(1, view["viewVersion"])
        self.assertEqual(1, view["metrics"]["utteranceCount"])
        self.assertEqual(["character:character-mara"], second["batch"]["delta"]["updatedVoiceKeys"])

        line_two = [self.candidate("candidate:d3:mara", "Mara", "confirmed", ["span:dialogue:d3:utterance"], actor="human", identity=self.direct_identity("character-mara"), confidence=1.0)]
        third = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:d3-confirmed", [self.entry("dialogue-revision:d3:1", "dialogue:d3", "\"Who rang the bell?\"", line_two, actor="human")], actor="human"),
        )
        view = third["projection"]["voiceViews"][0]
        self.assertEqual(2, view["viewVersion"])
        self.assertEqual(2, view["metrics"]["utteranceCount"])
        self.assertEqual(1, view["metrics"]["questionCount"])

        current_d1 = next(item for item in third["projection"]["dialogues"] if item["dialogueId"] == "dialogue:d1")
        reopened = [
            self.candidate("candidate:d1:mara", "Mara", "possible", ["span:dialogue:d1:utterance"], actor="human", identity=self.direct_identity("character-mara")),
            self.candidate("candidate:d1:unknown", "Unknown", "possible", ["span:dialogue:d1:utterance"], actor="human"),
        ]
        fourth = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:d1-reopen", [self.entry("dialogue-revision:d1:3", "dialogue:d1", "\"The tide remembers,\"", reopened, operation="reanalyze", parent=current_d1, actor="human")], actor="human"),
        )
        view = fourth["projection"]["voiceViews"][0]
        self.assertEqual(["dialogue:d3"], view["dialogueIds"])
        self.assertEqual(3, view["viewVersion"])
        self.assertIn("dialogue:d1", fourth["projection"]["unresolvedSpeakerDialogueIds"])
        self.assertEqual(3, len([item for item in self.store.history(self.project_id)["revisions"] if item["dialogueId"] == "dialogue:d1"]))

    def test_nonhuman_revision_cannot_guess_or_change_confirmed_identity(self) -> None:
        confirmed = [self.candidate("candidate:d2:ivo", "Ivo", "confirmed", ["span:dialogue:d2:utterance"], actor="human", identity=self.direct_identity("character-ivo"), confidence=1.0)]
        first = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:d2-human", [self.entry("dialogue-revision:d2:1", "dialogue:d2", "\"Then let it forget.\"", confirmed, actor="human")], actor="human"),
        )
        forged = [self.candidate("candidate:d2:mara", "Mara", "confirmed", ["span:dialogue:d2:utterance"], actor="human", identity=self.direct_identity("character-mara"), confidence=1.0)]
        command = self.batch(
            "dialogue-batch:d2-provider-change",
            [self.entry("dialogue-revision:d2:2", "dialogue:d2", "\"Then let it forget.\"", forged, operation="reanalyze", parent=first["revisions"][0], actor="provider-model")],
        )
        with self.assertRaises(DialogueAnalysisError) as raised:
            self.store.append_batch(self.project_id, command)
        self.assertEqual("dialogue_speaker_authority_invalid", raised.exception.code)
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM dialogue_analysis_batches")["n"])

        invalid_candidate = copy.deepcopy(forged[0])
        invalid_candidate["provenance"] = self.provenance("provider-model")
        invalid_candidate["truthStatus"] = "provider-hypothesis"
        invalid_candidate.pop("recordDigest")
        invalid_candidate["recordDigest"] = digest_text(json_dump(invalid_candidate))
        invalid_entry = self.entry("dialogue-revision:d2:bad", "dialogue:d2", "\"Then let it forget.\"", [invalid_candidate], operation="reanalyze", parent=first["revisions"][0])
        with self.assertRaises(DialogueAnalysisError) as raised:
            validate_dialogue_batch_command(self.batch("dialogue-batch:d2-invalid-candidate", [invalid_entry]))
        self.assertEqual("dialogue_speaker_authority_invalid", raised.exception.code)

    def test_exact_spans_immutable_anchor_and_coreference_digest_binding(self) -> None:
        coref_candidate = [self.candidate("candidate:d1:mara", "Mara", "confirmed", ["span:dialogue:d1:utterance"], actor="human", identity=self.coref_identity(), confidence=1.0)]
        first_command = self.batch(
            "dialogue-batch:coref",
            [self.entry("dialogue-revision:coref:1", "dialogue:d1", "\"The tide remembers,\"", coref_candidate, actor="human")],
            actor="human",
        )
        first = self.store.append_batch(self.project_id, first_command)
        binding = first["projection"]["voiceViews"][0]["coreferenceBindings"][0]
        self.assertEqual(self.coref.projection_digest, binding["projectionDigest"])

        # Later coreference evolution does not falsify the pinned historical binding.
        self.coref.projection_digest = "c" * 64
        self.assertTrue(self.store.replay(self.project_id)["healthy"])
        stale = self.entry(
            "dialogue-revision:coref:2", "dialogue:d1", "\"The tide remembers,\"", coref_candidate,
            operation="reanalyze", parent=first["revisions"][0], actor="human",
        )
        with self.assertRaises(DialogueAnalysisError) as raised:
            self.store.append_batch(self.project_id, self.batch("dialogue-batch:stale-coref", [stale], actor="human"))
        self.assertEqual("dialogue_coreference_parent_stale", raised.exception.code)

        tampered = self.entry(
            "dialogue-revision:tamper:1", "dialogue:tamper", "\"Then let it forget.\"",
            [self.candidate("candidate:tamper", "Unknown", "possible", ["span:dialogue:tamper:utterance"])],
        )
        span = tampered["evidenceSpans"][0]
        span["quote"] = "not source"
        span["quoteDigest"] = digest_text(span["quote"])
        span.pop("recordDigest")
        span["recordDigest"] = digest_text(json_dump(span))
        with self.assertRaises(DialogueAnalysisError) as raised:
            self.store.append_batch(self.project_id, self.batch("dialogue-batch:tamper", [tampered]))
        self.assertEqual("dialogue_evidence_quote_mismatch", raised.exception.code)

    def test_idempotency_stale_parent_append_only_and_replay_drift(self) -> None:
        candidates = [self.candidate("candidate:d3:unknown", "Unknown", "possible", ["span:dialogue:d3:utterance"], actor="deterministic-extractor")]
        command = self.batch(
            "dialogue-batch:idempotent",
            [self.entry("dialogue-revision:d3:det", "dialogue:d3", "\"Who rang the bell?\"", candidates, actor="deterministic-extractor")],
            actor="deterministic-extractor",
        )
        first = self.store.append_batch(self.project_id, command)
        retry = self.store.append_batch(self.project_id, command)
        self.assertFalse(first["idempotent"])
        self.assertTrue(retry["idempotent"])
        conflict = copy.deepcopy(command)
        conflict["rationale"] = "Different command under the same batch identity."
        with self.assertRaises(DialogueAnalysisError) as raised:
            self.store.append_batch(self.project_id, conflict)
        self.assertEqual("dialogue_idempotency_conflict", raised.exception.code)

        stale_candidates = [self.candidate("candidate:d2:unknown", "Unknown", "possible", ["span:dialogue:d2:utterance"])]
        stale = self.batch(
            "dialogue-batch:stale",
            [self.entry("dialogue-revision:d2:stale", "dialogue:d2", "\"Then let it forget.\"", stale_candidates)],
        )
        stale["expectedParentBatchId"] = None
        stale["expectedParentRecordDigest"] = None
        stale["expectedParentProjectionDigest"] = None
        with self.assertRaises(DialogueAnalysisError) as raised:
            self.store.append_batch(self.project_id, stale)
        self.assertEqual("dialogue_parent_conflict", raised.exception.code)

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE dialogue_analysis_revisions SET dialogue_id='tamper' WHERE id=?", (first["revisions"][0]["revisionId"],))
        self.db.connection.rollback()
        healthy = self.store.replay(self.project_id)
        self.assertEqual(REPLAY_VERSION, healthy["schemaVersion"])
        self.assertTrue(healthy["healthy"])
        self.db.connection.execute("UPDATE dialogue_analysis_streams SET head_projection_digest=? WHERE project_id=?", ("f" * 64, self.project_id))
        self.db.connection.commit()
        replay = self.store.replay(self.project_id)
        self.assertFalse(replay["healthy"])
        self.assertIn("projection-head", [item["code"] for item in replay["observations"] if not item["passed"]])

    def test_closed_schemas_and_runtime_projection_replay_validation(self) -> None:
        for name in (
            "dialogue-analysis-batch-command.schema.json", "dialogue-analysis-revision.schema.json",
            "dialogue-analysis-batch.schema.json", "dialogue-analysis-projection.schema.json",
            "dialogue-analysis-replay.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])
        candidate = [self.candidate("candidate:d3:unknown", "Unknown", "possible", ["span:dialogue:d3:utterance"])]
        result = self.store.append_batch(
            self.project_id,
            self.batch("dialogue-batch:validators", [self.entry("dialogue-revision:d3:1", "dialogue:d3", "\"Who rang the bell?\"", candidate)]),
        )
        validate_dialogue_projection(result["projection"])
        validate_dialogue_replay(self.store.replay(self.project_id))
        widened = copy.deepcopy(result["projection"])
        widened["authority"]["speakerIdentityGuessed"] = True
        widened["projectionDigest"] = digest_text(json_dump({key: val for key, val in widened.items() if key != "projectionDigest"}))
        with self.assertRaises(DialogueAnalysisError) as raised:
            validate_dialogue_projection(widened)
        self.assertEqual("dialogue_authority_invalid", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
