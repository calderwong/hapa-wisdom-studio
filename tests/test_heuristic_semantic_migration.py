from __future__ import annotations

import argparse
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.distillation_store import SemanticDistillationStore
from hapa_wisdom_studio.heuristic_semantic_migration import (
    COMMAND_VERSION,
    HeuristicSemanticMigrationError,
    HeuristicSemanticMigrationStore,
)
from hapa_wisdom_studio.heuristic_semantic_migration_cli import (
    add_heuristic_semantic_migration_parser,
    execute_heuristic_semantic_migration_command,
)
from hapa_wisdom_studio.heuristic_semantic_migration_surfaces import (
    handle_heuristic_semantic_migration_get,
    handle_heuristic_semantic_migration_post,
)
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    default_semantic_distillation_fixture,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT.parent / "boba-tea-strum-set" / "hapa_card_catalog.csv"


class HeuristicSemanticMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "migration.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "migration-test")
        self.studio = StoryStudio(self.db)
        fixture = default_semantic_distillation_fixture()
        self.source_text = fixture["sourceText"]
        self.project = self.studio.create_project("Mixed Semantic Harbor")
        imported = self.studio.ingest_text(
            self.project["id"], self.source_text, "mixed-semantic.md"
        )
        self.version_id = imported["manuscriptVersionId"]
        self.version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=?", (self.version_id,)
        )
        self.studio.distill(self.project["id"], self.version_id)
        self._append_provider_candidates(fixture)
        self.card_id = "NAR-001"
        self.card_target_id = self._append_provider_card_answer(self.card_id)
        self.store = HeuristicSemanticMigrationStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _append_provider_candidates(self, fixture: dict) -> None:
        hierarchy = self.studio.hierarchy_manifest(self.project["id"], self.version_id)
        root = next(
            item for item in hierarchy["units"] if item["unitId"] == hierarchy["rootUnitId"]
        )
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
        request = build_distillation_request(unit, self.source_text, fixture["provenance"])
        result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": copy.deepcopy(fixture["providerResult"]["candidates"]),
        }
        store = SemanticDistillationStore(self.db)
        store.append_batch(seal_distillation_candidates(request, result))
        queue = store.queue(self.project["id"], current_version_only=True, limit=100)
        self.story_targets = {}
        for candidate in queue["items"]:
            if candidate["semanticKind"] not in {"entity", "causal", "chronology"}:
                continue
            store.review(
                self.project["id"],
                candidate["revisionId"],
                "confirm-candidate",
                "Provider evidence and exact quotation support migration candidacy.",
                actor_id="human:migration-reviewer",
            )
            self.story_targets[candidate["semanticKind"]] = candidate["revisionId"]

    def _append_provider_card_answer(self, card_id: str) -> str:
        now = utc_now()
        card = self.db.one(
            "SELECT current_revision_id FROM cards WHERE id=?", (card_id,)
        )
        revision_id = "semrev-migration-card-answer"
        semantic_id = "semantic:card-answer:migration"
        batch_id = "semantic-migration-card-batch"
        invocation_id = "provider-card-answer-migration-invocation"
        provenance = {
            "contractVersion": "hapa.avatar-provider-contract.v1",
            "responseSchemaVersion": "hapa.avatar-provider-response.v1",
            "invocationId": invocation_id,
            "identity": {
                "registryAgentId": "system:hapa-wisdom-card-answer-engine",
                "registryBinding": {
                    "nodeId": "hapa-wisdom-studio",
                    "eventSequence": 0,
                    "recordDigest": "9" * 64,
                    "capability": {"id": "provider-backed-card-answers", "version": "1.0.0"},
                },
                "role": "card-answer-engine",
                "executorProfileId": "provider:test:model",
                "executorSessionId": invocation_id,
            },
            "baseState": {
                "projectId": self.project["id"],
                "baseVersionId": self.version_id,
                "acceptedHeadDigest": self.version["content_digest"],
                "evaluationUnitDigest": self.version["content_digest"],
            },
            "executionProvenance": {
                "providerId": "fixture-provider",
                "providerVersion": "1.0.0",
                "adapterId": "fixture-adapter",
                "adapterVersion": "1.0.0",
                "modelId": "fixture-card-model",
                "modelVersion": "2026.07.13",
                "promptTemplate": {
                    "id": "fixture-card-answer",
                    "version": "1.0.0",
                    "digest": "5" * 64,
                },
                "toolPolicy": {
                    "id": "fixture-no-tools",
                    "version": "1.0.0",
                    "digest": "4" * 64,
                },
                "tools": [],
                "startedAt": now,
                "completedAt": now,
            },
        }
        payload = {
            "semanticId": semantic_id,
            "assertionType": "card-answer",
            "parentRevisionId": None,
            "subject": {"kind": "project", "id": self.project["id"]},
            "predicate": "wisdom-card.answer",
            "statement": "Provider-backed bounded answer for migration.",
            "details": {
                "kind": "card-answer",
                "cardId": card_id,
                "cardRevisionId": card["current_revision_id"],
                "status": "insufficient-evidence",
                "answer": "The bounded source does not yet answer this Card reliably.",
                "evidenceGap": "More direct source evidence is required.",
                "applicabilityRationale": "The Card is evaluated only against the accepted head.",
                "answerOrigin": "provider-output",
                "evidenceValidation": {
                    "disposition": "accepted",
                    "providerAnswerDigest": "8" * 64,
                    "answerAuditDigest": "7" * 64,
                    "rejectedEvidenceCount": 0,
                    "reasonCodes": [],
                    "rejectionReasonCounts": {},
                },
            },
            "truthStatus": "provider-inference",
            "confidence": 0.63,
            "alternatives": [],
            "evidence": [],
            "counterevidence": [],
            "providerProvenance": provenance,
        }
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO semantic_batches(id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    batch_id,
                    self.project["id"],
                    self.version_id,
                    None,
                    "6" * 64,
                    "provider:fixture",
                    now,
                ),
            )
            cx.execute(
                "INSERT INTO semantic_assertions(id,project_id,assertion_type,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (
                    semantic_id,
                    self.project["id"],
                    "card-answer",
                    revision_id,
                    now,
                    now,
                ),
            )
            cx.execute(
                """INSERT INTO semantic_assertion_revisions(
                   id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,
                   payload_json,payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    revision_id,
                    semantic_id,
                    1,
                    None,
                    batch_id,
                    self.version_id,
                    json_dump(payload),
                    digest_text(json_dump(payload)),
                    "provider-inference",
                    0.63,
                    invocation_id,
                    "provider:fixture",
                    now,
                ),
            )
        return revision_id

    @staticmethod
    def _record_id(item: dict) -> str:
        return item.get("revisionId") or item.get("answerId")

    @staticmethod
    def _target_id(item: dict) -> str:
        return item.get("candidateRevisionId") or item.get("semanticRevisionId")

    def _mapping(self, source: dict, target: dict, suffix: str) -> dict:
        return {
            "mappingId": f"migration-map-{suffix}",
            "mappingKind": source["mappingKind"],
            "sourceRecordId": self._record_id(source),
            "sourceRecordDigest": source["recordDigest"],
            "targetRecordId": self._target_id(target),
            "targetRecordDigest": target["recordDigest"],
        }

    def _command(self, mappings: list[dict], suffix: str = "mixed") -> dict:
        template = self.store.template(self.project["id"])
        return {
            "schemaVersion": COMMAND_VERSION,
            "action": "apply",
            "migrationId": f"migration-{suffix}",
            "revisionId": f"migration-revision-{suffix}-1",
            "requestId": f"migration-request-{suffix}-1",
            "idempotencyKey": f"migration-idempotency-{suffix}-1",
            "expectedHead": template["expectedHead"],
            "expectedParentRevisionId": None,
            "expectedParentRevisionDigest": None,
            "mappings": mappings,
            "rationale": "Replace exact legacy projections with separately verified semantic successors while retaining history.",
        }

    def _mixed_command(self, suffix: str = "mixed") -> dict:
        template = self.store.template(self.project["id"])
        character = next(
            source
            for source in template["legacySources"]
            if source["mappingKind"] == "story-object"
            and source["storyObjectType"] == "character"
        )
        entity = next(
            target
            for target in template["semanticTargets"]
            if target["mappingKind"] == "story-object" and target["semanticKind"] == "entity"
        )
        answer = next(
            source
            for source in template["legacySources"]
            if source["mappingKind"] == "card-answer" and source["cardId"] == self.card_id
        )
        card_target = next(
            target
            for target in template["semanticTargets"]
            if target["mappingKind"] == "card-answer"
            and target["cardBinding"]["cardId"] == self.card_id
        )
        return self._command(
            [
                self._mapping(character, entity, f"{suffix}-story"),
                self._mapping(answer, card_target, f"{suffix}-card"),
            ],
            suffix,
        )

    def test_mixed_apply_is_idempotent_and_preserves_exact_legacy_records(self) -> None:
        command = self._mixed_command()
        before_story = self.db.one(
            "SELECT * FROM story_object_revisions WHERE id=?",
            (command["mappings"][0]["sourceRecordId"],),
        )
        before_answer = self.db.one(
            "SELECT * FROM wisdom_answers WHERE id=?",
            (command["mappings"][1]["sourceRecordId"],),
        )
        result = self.store.apply(
            self.project["id"], command, actor_id="human:migration-operator"
        )
        self.assertEqual("active-provider-semantic-supersession", result["revision"]["state"])
        self.assertEqual(2, result["revision"]["mappingCount"])
        self.assertFalse(result["legacyRecordMutationPerformed"])
        repeat = self.store.apply(
            self.project["id"], command, actor_id="human:migration-operator"
        )
        self.assertTrue(repeat["idempotentReplay"])
        self.assertFalse(repeat["migrationLedgerMutationPerformed"])
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM heuristic_semantic_migration_revisions WHERE migration_id=?",
                (command["migrationId"],),
            )["count"],
        )
        self.assertEqual(
            before_story,
            self.db.one(
                "SELECT * FROM story_object_revisions WHERE id=?",
                (command["mappings"][0]["sourceRecordId"],),
            ),
        )
        self.assertEqual(
            before_answer,
            self.db.one(
                "SELECT * FROM wisdom_answers WHERE id=?",
                (command["mappings"][1]["sourceRecordId"],),
            ),
        )
        projection = self.store.projection(self.project["id"])
        self.assertEqual(2, projection["counts"]["activeSemanticSuccessorCount"])
        self.assertGreater(projection["counts"]["unmigratedLegacyCount"], 0)
        self.assertTrue(all(row["legacyRecoverable"] for row in projection["rows"]))
        self.assertTrue(self.store.replay(self.project["id"], command["migrationId"])["valid"])
        self.assertTrue(self.store.recover(self.project["id"])["valid"])

    def test_rollback_appends_and_restores_legacy_projection(self) -> None:
        command = self._mixed_command("rollback")
        applied = self.store.apply(self.project["id"], command)
        rollback = {
            "schemaVersion": COMMAND_VERSION,
            "action": "rollback",
            "migrationId": command["migrationId"],
            "revisionId": "migration-revision-rollback-2",
            "requestId": "migration-request-rollback-2",
            "idempotencyKey": "migration-idempotency-rollback-2",
            "expectedHead": self.store.template(self.project["id"])["expectedHead"],
            "expectedParentRevisionId": applied["revision"]["revisionId"],
            "expectedParentRevisionDigest": applied["revision"]["recordDigest"],
            "mappings": [],
            "rationale": "Restore the legacy projection without deleting semantic history.",
        }
        result = self.store.rollback(self.project["id"], command["migrationId"], rollback)
        self.assertEqual("rolled-back-legacy-preferred", result["revision"]["state"])
        repeat = self.store.rollback(self.project["id"], command["migrationId"], rollback)
        self.assertTrue(repeat["idempotentReplay"])
        self.assertEqual(2, self.store.replay(self.project["id"], command["migrationId"])["revisionCount"])
        projection = self.store.projection(self.project["id"])
        self.assertEqual(0, projection["counts"]["activeSemanticSuccessorCount"])
        self.assertGreaterEqual(projection["counts"]["unmigratedLegacyCount"], 2)
        document = self.store.get(self.project["id"], command["migrationId"])
        self.assertEqual(2, len(document["items"]))
        self.assertTrue(document["legacyHistoryRecoverable"])
        self.assertTrue(document["semanticHistoryRecoverable"])

    def test_ambiguous_or_stale_mapping_fails_closed(self) -> None:
        command = self._mixed_command("ambiguous")
        duplicate = copy.deepcopy(command)
        duplicate["mappings"][1]["mappingKind"] = duplicate["mappings"][0]["mappingKind"]
        duplicate["mappings"][1]["sourceRecordId"] = duplicate["mappings"][0]["sourceRecordId"]
        duplicate["mappings"][1]["sourceRecordDigest"] = duplicate["mappings"][0]["sourceRecordDigest"]
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.apply(self.project["id"], duplicate)
        self.assertEqual("heuristic_semantic_migration_mapping_ambiguous", caught.exception.code)
        stale = self._mixed_command("stale")
        stale["expectedHead"]["manuscriptDigest"] = "0" * 64
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.apply(self.project["id"], stale)
        self.assertEqual("heuristic_semantic_migration_head_stale", caught.exception.code)
        self.assertEqual(
            0,
            self.db.one("SELECT COUNT(*) AS count FROM heuristic_semantic_migrations")["count"],
        )

    def test_active_source_or_target_cannot_be_claimed_by_another_migration(self) -> None:
        first = self._mixed_command("active-owner")
        self.store.apply(self.project["id"], first)
        conflicting_mapping = copy.deepcopy(first["mappings"][0])
        conflicting_mapping["mappingId"] = "migration-map-cross-active-conflict"
        conflict = self._command([conflicting_mapping], "cross-active-conflict")
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.apply(self.project["id"], conflict)
        self.assertEqual(
            "heuristic_semantic_migration_mapping_ambiguous",
            caught.exception.code,
        )
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM heuristic_semantic_migrations"
            )["count"],
        )

    def test_agent_cannot_impersonate_the_required_human_mapping_authority(self) -> None:
        command = self._mixed_command("agent-authority")
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.apply(
                self.project["id"],
                command,
                actor_id="agent:semantic-migration-decider",
            )
        self.assertEqual(
            "heuristic_semantic_migration_authority_invalid",
            caught.exception.code,
        )
        self.assertEqual(403, caught.exception.status)
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS count FROM heuristic_semantic_migrations"
            )["count"],
        )

    def test_conflicting_retry_and_stale_rollback_parent_append_nothing(self) -> None:
        command = self._mixed_command("retry-guard")
        applied = self.store.apply(self.project["id"], command)
        conflicting_retry = copy.deepcopy(command)
        conflicting_retry["rationale"] = "Different inputs cannot reuse the same idempotency identity."
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.apply(self.project["id"], conflicting_retry)
        self.assertEqual(
            "heuristic_semantic_migration_idempotency_conflict",
            caught.exception.code,
        )
        stale_rollback = {
            "schemaVersion": COMMAND_VERSION,
            "action": "rollback",
            "migrationId": command["migrationId"],
            "revisionId": "migration-revision-retry-guard-2",
            "requestId": "migration-request-retry-guard-2",
            "idempotencyKey": "migration-idempotency-retry-guard-2",
            "expectedHead": self.store.template(self.project["id"])["expectedHead"],
            "expectedParentRevisionId": applied["revision"]["revisionId"],
            "expectedParentRevisionDigest": "0" * 64,
            "mappings": [],
            "rationale": "A stale parent must not append a rollback.",
        }
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            self.store.rollback(self.project["id"], command["migrationId"], stale_rollback)
        self.assertEqual("heuristic_semantic_migration_parent_stale", caught.exception.code)
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM heuristic_semantic_migration_revisions WHERE migration_id=?",
                (command["migrationId"],),
            )["count"],
        )

    def test_replay_and_recovery_detect_out_of_band_ledger_corruption_body_free(self) -> None:
        command = self._mixed_command("corruption-audit")
        self.store.apply(self.project["id"], command)
        self.db.connection.execute(
            "DROP TRIGGER heuristic_semantic_migration_revisions_no_update"
        )
        self.db.connection.execute(
            "UPDATE heuristic_semantic_migration_revisions SET record_json='{}' WHERE migration_id=? AND revision_number=1",
            (command["migrationId"],),
        )
        self.db.connection.commit()
        replay = self.store.replay(self.project["id"], command["migrationId"])
        self.assertFalse(replay["valid"])
        self.assertTrue(any("record-digest" in failure for failure in replay["failures"]))
        recovery = self.store.recover(self.project["id"])
        self.assertFalse(recovery["valid"])
        self.assertEqual(1, recovery["invalidCount"])
        recovery_json = json.dumps(recovery, ensure_ascii=False)
        self.assertNotIn(self.source_text, recovery_json)
        self.assertNotIn("Provider-backed bounded answer for migration.", recovery_json)

    def test_accepted_head_drift_fails_closed_until_append_only_rollback(self) -> None:
        command = self._mixed_command("head-drift")
        applied = self.store.apply(self.project["id"], command)
        self.studio.ingest_text(
            self.project["id"],
            self.source_text + "\nA later accepted manuscript head adds a bounded coda.\n",
            "mixed-semantic-v2.md",
        )
        projection = self.store.projection(self.project["id"])
        self.assertEqual(2, projection["counts"]["staleActiveMappingCount"])
        self.assertTrue(
            all(
                row["preferredRecord"] == "none-pending-explicit-remigration-or-rollback"
                for row in projection["rows"]
                if row["migrationId"] == command["migrationId"]
            )
        )
        self.assertFalse(self.store.recover(self.project["id"])["valid"])
        current_template = self.store.template(self.project["id"])
        rollback = {
            "schemaVersion": COMMAND_VERSION,
            "action": "rollback",
            "migrationId": command["migrationId"],
            "revisionId": "migration-revision-head-drift-2",
            "requestId": "migration-request-head-drift-2",
            "idempotencyKey": "migration-idempotency-head-drift-2",
            "expectedHead": current_template["expectedHead"],
            "expectedParentRevisionId": applied["revision"]["revisionId"],
            "expectedParentRevisionDigest": applied["revision"]["recordDigest"],
            "mappings": [],
            "rationale": "Restore an explicit legacy preference after the accepted head changed.",
        }
        self.store.rollback(self.project["id"], command["migrationId"], rollback)
        self.assertTrue(self.store.recover(self.project["id"])["valid"])
        self.assertEqual(
            2,
            self.store.replay(self.project["id"], command["migrationId"])["revisionCount"],
        )

    def test_current_card_revision_drift_fails_closed_without_relabeling_history(self) -> None:
        command = self._mixed_command("card-drift")
        self.store.apply(self.project["id"], command)
        current = self.db.one(
            """SELECT c.current_revision_id,c.source_digest,r.revision_number,r.payload_json
               FROM cards c JOIN card_revisions r ON r.id=c.current_revision_id WHERE c.id=?""",
            (self.card_id,),
        )
        new_revision_id = "cardrev-migration-current-card-drift"
        payload = json.loads(current["payload_json"])
        payload["migrationTestRevision"] = new_revision_id
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO card_revisions(
                   id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    new_revision_id,
                    self.card_id,
                    int(current["revision_number"]) + 1,
                    current["current_revision_id"],
                    json_dump(payload),
                    "Test exact current Card drift",
                    "human:card-curator",
                    now,
                ),
            )
            cx.execute(
                "UPDATE cards SET current_revision_id=?,source_digest=?,updated_at=? WHERE id=?",
                (new_revision_id, "3" * 64, now, self.card_id),
            )
        projection = self.store.projection(self.project["id"])
        card_row = next(
            row
            for row in projection["rows"]
            if row["mappingKind"] == "card-answer"
            and row["migrationId"] == command["migrationId"]
        )
        self.assertEqual("stale-active-mapping-fail-closed", card_row["projectionState"])
        self.assertIn(
            card_row["failClosedCode"],
            {"heuristic_semantic_migration_card_stale", "heuristic_semantic_migration_source_stale"},
        )
        stored = self.store.get(self.project["id"], command["migrationId"])
        stored_card = next(item for item in stored["items"] if item["mappingKind"] == "card-answer")
        self.assertNotEqual(
            new_revision_id,
            stored_card["source"]["migrationCardBinding"]["cardRevisionId"],
        )
        self.assertEqual(
            "legacy-tag-match-heuristic-preserved",
            stored_card["source"]["truthLabel"],
        )
        recovery_json = json.dumps(self.store.recover(self.project["id"]), ensure_ascii=False)
        self.assertNotIn(self.source_text, recovery_json)
        self.assertNotIn(stored_card["source"]["answerText"], recovery_json)

    def test_later_semantic_revision_makes_active_mapping_fail_closed(self) -> None:
        command = self._mixed_command("later-target")
        applied = self.store.apply(self.project["id"], command)
        current = self.db.one(
            """SELECT r.*,a.id AS assertion_id FROM semantic_assertion_revisions r
               JOIN semantic_assertions a ON a.id=r.semantic_id WHERE r.id=?""",
            (self.card_target_id,),
        )
        payload = copy.deepcopy(json.loads(current["payload_json"]))
        payload["statement"] = "A later provider-backed answer revision."
        newer_id = "semrev-migration-card-answer-2"
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO semantic_assertion_revisions(
                   id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,
                   payload_json,payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    newer_id,
                    current["semantic_id"],
                    2,
                    current["id"],
                    current["batch_id"],
                    current["manuscript_version_id"],
                    json_dump(payload),
                    digest_text(json_dump(payload)),
                    current["truth_status"],
                    current["confidence"],
                    current["provider_invocation_id"],
                    current["actor_id"],
                    now,
                ),
            )
            cx.execute(
                "UPDATE semantic_assertions SET current_revision_id=?,updated_at=? WHERE id=?",
                (newer_id, now, current["semantic_id"]),
            )
        projection = self.store.projection(self.project["id"])
        self.assertEqual(1, projection["counts"]["staleActiveMappingCount"])
        stale_row = next(
            row for row in projection["rows"] if row["projectionState"] == "stale-active-mapping-fail-closed"
        )
        self.assertEqual("none-pending-explicit-remigration-or-rollback", stale_row["preferredRecord"])
        recovery = self.store.recover(self.project["id"])
        self.assertFalse(recovery["valid"])
        self.assertEqual(1, recovery["staleActiveMappingCount"])
        rollback = {
            "schemaVersion": COMMAND_VERSION,
            "action": "rollback",
            "migrationId": command["migrationId"],
            "revisionId": "migration-revision-later-target-2",
            "requestId": "migration-request-later-target-2",
            "idempotencyKey": "migration-idempotency-later-target-2",
            "expectedHead": self.store.template(self.project["id"])["expectedHead"],
            "expectedParentRevisionId": applied["revision"]["revisionId"],
            "expectedParentRevisionDigest": applied["revision"]["recordDigest"],
            "mappings": [],
            "rationale": "Roll back after the semantic target advanced.",
        }
        self.store.rollback(self.project["id"], command["migrationId"], rollback)
        self.assertTrue(self.store.recover(self.project["id"])["valid"])

    def test_legacy_tables_are_immutable_after_migration_store_initialization(self) -> None:
        template = self.store.template(self.project["id"])
        story = next(item for item in template["legacySources"] if item["mappingKind"] == "story-object")
        answer = next(item for item in template["legacySources"] if item["mappingKind"] == "card-answer")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE story_object_revisions SET truth_status='provider-inference' WHERE id=?",
                (story["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM wisdom_answers WHERE id=?", (answer["answerId"],)
            )
        self.db.connection.rollback()

    def test_fake_provider_or_nonhuman_confirmation_is_never_migration_eligible(self) -> None:
        card_row = self.db.one(
            "SELECT * FROM semantic_assertion_revisions WHERE id=?",
            (self.card_target_id,),
        )
        card_payload = json.loads(card_row["payload_json"])
        fake_target_id = "semrev-migration-card-answer-fake-provider"
        fake_semantic_id = "semantic:card-answer:fake-provider"
        card_payload["semanticId"] = fake_semantic_id
        card_payload["providerProvenance"]["contractVersion"] = "fabricated-provider-contract"
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO semantic_assertions(id,project_id,assertion_type,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (
                    fake_semantic_id,
                    self.project["id"],
                    "card-answer",
                    fake_target_id,
                    utc_now(),
                    utc_now(),
                ),
            )
            cx.execute(
                """INSERT INTO semantic_assertion_revisions(
                   id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,
                   payload_json,payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    fake_target_id,
                    fake_semantic_id,
                    1,
                    None,
                    card_row["batch_id"],
                    card_row["manuscript_version_id"],
                    json_dump(card_payload),
                    digest_text(json_dump(card_payload)),
                    card_row["truth_status"],
                    card_row["confidence"],
                    card_row["provider_invocation_id"],
                    card_row["actor_id"],
                    utc_now(),
                ),
            )
        entity_revision = self.story_targets["entity"]
        current_review = self.db.one(
            "SELECT id FROM semantic_distillation_review_decisions WHERE candidate_revision_id=? ORDER BY rowid DESC LIMIT 1",
            (entity_revision,),
        )
        SemanticDistillationStore(self.db).review(
            self.project["id"],
            entity_revision,
            "confirm-candidate",
            "An agent cannot satisfy the human confirmation boundary.",
            expected_decision_id=current_review["id"],
            actor_id="agent:pretending-to-review",
        )
        template = self.store.template(self.project["id"])
        target_ids = {
            self._target_id(target) for target in template["semanticTargets"]
        }
        self.assertNotIn(fake_target_id, target_ids)
        self.assertNotIn(entity_revision, target_ids)
        diagnostics = {
            item["targetRecordId"]: item["code"]
            for item in template["diagnostics"]["semanticTargets"]
        }
        self.assertTrue(
            all(
                set(item) == {"mappingKind", "targetRecordId", "code"}
                for item in template["diagnostics"]["semanticTargets"]
            )
        )
        diagnostic_json = json.dumps(template["diagnostics"], ensure_ascii=False)
        self.assertNotIn(self.source_text, diagnostic_json)
        self.assertNotIn("Provider-backed bounded answer for migration.", diagnostic_json)
        self.assertEqual(
            "heuristic_semantic_migration_target_invalid",
            diagnostics[fake_target_id],
        )
        self.assertEqual(
            "heuristic_semantic_migration_target_unreviewed",
            diagnostics[entity_revision],
        )

    def test_closed_contract_schemas_and_standalone_cli_surface(self) -> None:
        expected = {
            "heuristic-semantic-migration-command.schema.json": COMMAND_VERSION,
            "heuristic-semantic-migration-revision.schema.json": "hapa.heuristic-semantic-migration-revision.v1",
            "heuristic-semantic-migration-put-result.schema.json": None,
            "heuristic-semantic-migration-template.schema.json": "hapa.heuristic-semantic-migration-template.v1",
            "heuristic-semantic-migration-projection.schema.json": "hapa.heuristic-semantic-migration-projection.v1",
            "heuristic-semantic-migration.schema.json": "hapa.heuristic-semantic-migration.v1",
            "heuristic-semantic-migration-list.schema.json": "hapa.heuristic-semantic-migration-list.v1",
            "heuristic-semantic-migration-replay.schema.json": "hapa.heuristic-semantic-migration-replay.v1",
            "heuristic-semantic-migration-recovery.schema.json": "hapa.heuristic-semantic-migration-recovery.v1",
        }
        for name, version in expected.items():
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
            if version is not None:
                self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])
        common = json.loads(
            (ROOT / "schemas" / "heuristic-semantic-migration-common.schema.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertFalse(common["$defs"]["mappingRequest"]["additionalProperties"])
        self.assertFalse(common["$defs"]["headBinding"]["additionalProperties"])
        self.assertFalse(common["$defs"]["authority"]["additionalProperties"])

        parser = argparse.ArgumentParser()
        commands = parser.add_subparsers(dest="command", required=True)
        add_heuristic_semantic_migration_parser(commands)
        args = parser.parse_args(
            ["semantic-migration", "template", self.project["id"]]
        )
        handled, result = execute_heuristic_semantic_migration_command(self.db, args)
        self.assertTrue(handled)
        self.assertEqual(
            "hapa.heuristic-semantic-migration-template.v1",
            result["schemaVersion"],
        )

    def test_closed_api_surface_matches_store_apply_projection_replay_and_rollback(self) -> None:
        project_id = self.project["id"]
        handled, template = handle_heuristic_semantic_migration_get(
            self.db,
            ["v1", "projects", project_id, "heuristic-semantic-migration-template"],
            {},
        )
        self.assertTrue(handled)
        self.assertEqual(self.store.template(project_id)["expectedHead"], template["expectedHead"])
        command = self._mixed_command("api-surface")
        handled, applied = handle_heuristic_semantic_migration_post(
            self.db,
            ["v1", "projects", project_id, "heuristic-semantic-migrations"],
            {},
            command,
            actor_id="human:api-migration-operator",
        )
        self.assertTrue(handled)
        self.assertEqual("human:api-migration-operator", applied["revision"]["actorId"])
        for tail, version in (
            (["heuristic-semantic-projection"], "hapa.heuristic-semantic-migration-projection.v1"),
            (["heuristic-semantic-migrations"], "hapa.heuristic-semantic-migration-list.v1"),
            (["heuristic-semantic-migrations", command["migrationId"]], "hapa.heuristic-semantic-migration.v1"),
            (["heuristic-semantic-migrations", command["migrationId"], "replay"], "hapa.heuristic-semantic-migration-replay.v1"),
            (["heuristic-semantic-migrations", "recover"], "hapa.heuristic-semantic-migration-recovery.v1"),
        ):
            handled, document = handle_heuristic_semantic_migration_get(
                self.db,
                ["v1", "projects", project_id, *tail],
                {},
            )
            self.assertTrue(handled)
            self.assertEqual(version, document["schemaVersion"])
        rollback = {
            "schemaVersion": COMMAND_VERSION,
            "action": "rollback",
            "migrationId": command["migrationId"],
            "revisionId": "migration-revision-api-surface-2",
            "requestId": "migration-request-api-surface-2",
            "idempotencyKey": "migration-idempotency-api-surface-2",
            "expectedHead": template["expectedHead"],
            "expectedParentRevisionId": applied["revision"]["revisionId"],
            "expectedParentRevisionDigest": applied["revision"]["recordDigest"],
            "mappings": [],
            "rationale": "Exercise the same closed rollback through the API surface.",
        }
        handled, rolled_back = handle_heuristic_semantic_migration_post(
            self.db,
            [
                "v1", "projects", project_id, "heuristic-semantic-migrations",
                command["migrationId"], "rollback",
            ],
            {},
            rollback,
            actor_id="human:api-migration-operator",
        )
        self.assertTrue(handled)
        self.assertEqual("rolled-back-legacy-preferred", rolled_back["revision"]["state"])
        with self.assertRaises(HeuristicSemanticMigrationError) as caught:
            handle_heuristic_semantic_migration_get(
                self.db,
                ["v1", "projects", project_id, "heuristic-semantic-projection"],
                {"unexpected": ["1"]},
            )
        self.assertEqual(
            "heuristic_semantic_migration_contract_invalid",
            caught.exception.code,
        )


if __name__ == "__main__":
    unittest.main()
