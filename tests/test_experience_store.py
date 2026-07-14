from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.experience_store import (
    LEDGER_VERSION,
    REQUEST_SCHEMA_VERSION,
    ExperienceIntegrityError,
    ExperienceStaleTailError,
    ExperienceStore,
    _digest,
    _event_digest,
    blank_event_data,
    empty_provenance,
)


NOW = "2026-07-13T12:00:00Z"
DIGEST = "a" * 64


def request_digest_for_event(event: dict) -> str:
    return _digest({
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "projectId": event["projectId"], "cardId": event["cardId"],
        "cardRevisionId": event["cardRevisionId"], "eventType": event["eventType"],
        "contextFingerprint": event["contextFingerprint"], "correctsEventId": event["correctsEventId"],
        "supersedesEventId": event["supersedesEventId"], "idempotencyKey": event["idempotencyKey"],
        "expectedTail": {
            "chainId": event["chainId"], "nextSequence": event["chainSequence"],
            "eventId": event["previousEventId"], "eventDigest": event["previousEventDigest"],
            "legacyBoundaryDigest": event["legacyBoundaryDigest"],
        },
        "provenance": event["provenance"], "evidenceRefs": event["evidenceRefs"],
        "eventData": event["eventData"], "occurredAt": event["occurredAt"],
    })


class ExperienceStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "studio.sqlite3"
        self.db = Database(self.path)
        self._seed("project-a", "CARD-A", "rev-a")
        self._seed("project-b", "CARD-B", "rev-b")
        self.store = ExperienceStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _seed(self, project_id: str, card_id: str, revision_id: str) -> None:
        with self.db.transaction() as cx:
            if cx.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                cx.execute(
                    """INSERT INTO projects(id,name,kind,status,constitution_json,current_manuscript_version_id,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (project_id, project_id, "novel", "active", "{}", None, NOW, NOW),
                )
            cx.execute(
                """INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (card_id, card_id, "wisdom", "Tests", "", revision_id, DIGEST, NOW, NOW),
            )
            cx.execute(
                """INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (revision_id, card_id, 1, None, "{}", "test", "test", NOW),
            )

    def _request(
        self,
        *,
        project_id: str = "project-a",
        card_id: str = "CARD-A",
        revision_id: str = "rev-a",
        key: str = "event-1",
        event_type: str = "experience-note",
        corrects: str | None = None,
        supersedes: str | None = None,
        expected_tail: dict | None = None,
    ) -> dict:
        data = blank_event_data(
            applicable=True,
            confidence=0.75,
            truthStatus="correction" if corrects or supersedes else "human-asserted",
            noteDigest=("b" * 64) if corrects or supersedes else None,
        )
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "projectId": project_id,
            "cardId": card_id,
            "cardRevisionId": revision_id,
            "eventType": event_type,
            "contextFingerprint": DIGEST,
            "correctsEventId": corrects,
            "supersedesEventId": supersedes,
            "idempotencyKey": key,
            "expectedTail": expected_tail or self.store.tail(project_id, card_id),
            "provenance": empty_provenance(actor_id="human:test", actor_type="human"),
            "evidenceRefs": [],
            "eventData": data,
            "occurredAt": NOW,
        }

    def _append_two(self) -> tuple[dict, dict]:
        first = self.store.append(self._request(key="first"))["event"]
        second = self.store.append(self._request(key="second"))["event"]
        return first, second

    def test_corrections_and_supersessions_preserve_history(self) -> None:
        original = self.store.append(self._request(key="original"))["event"]
        correction = self.store.append(self._request(
            key="correction",
            event_type="experience-corrected",
            corrects=original["experienceEventId"],
        ))["event"]
        supersession = self.store.append(self._request(
            key="supersession",
            event_type="experience-superseded",
            supersedes=correction["experienceEventId"],
        ))["event"]

        listing = self.store.list("project-a", "CARD-A")
        self.assertEqual(3, len(listing["events"]))
        self.assertEqual(original, self.store.get(original["experienceEventId"]))
        projection = self.store.rebuild("project-a", "CARD-A")
        self.assertEqual([supersession["experienceEventId"]], projection["currentEventIds"])
        self.assertEqual(3, projection["historicalEventCount"])
        self.assertEqual(1, projection["currentEventCount"])
        self.assertEqual(original["eventDigest"], correction["previousEventDigest"])
        self.assertEqual(correction["eventDigest"], supersession["previousEventDigest"])

    def test_correction_cannot_cross_project_card_or_revision_ownership(self) -> None:
        target = self.store.append(self._request(key="target"))["event"]["experienceEventId"]
        with self.assertRaisesRegex(ExperienceIntegrityError, "project or Card ownership"):
            self.store.append(self._request(
                project_id="project-b", card_id="CARD-B", revision_id="rev-b", key="cross-project",
                event_type="experience-corrected", corrects=target,
            ))
        with self.assertRaisesRegex(ExperienceIntegrityError, "project or Card ownership"):
            self.store.append(self._request(
                project_id="project-a", card_id="CARD-B", revision_id="rev-b", key="cross-card",
                event_type="experience-corrected", corrects=target,
            ))
        with self.assertRaisesRegex(ExperienceIntegrityError, "Card revision"):
            self.store.append(self._request(card_id="CARD-B", revision_id="rev-a", key="wrong-revision"))

    def test_idempotency_stale_tail_and_two_connection_race(self) -> None:
        request = self._request(key="idempotent")
        first = self.store.append(request)
        again = self.store.append(request)
        self.assertTrue(again["idempotent"])
        self.assertEqual(first["event"]["eventDigest"], again["event"]["eventDigest"])

        conflict = copy.deepcopy(request)
        conflict["eventData"]["confidence"] = 0.5
        with self.assertRaisesRegex(ExperienceIntegrityError, "idempotency key"):
            self.store.append(conflict)

        second_db = Database(self.path)
        try:
            second_store = ExperienceStore(second_db)
            captured = second_store.tail("project-a", "CARD-A")
            self.store.append(self._request(key="race-winner"))
            with self.assertRaises(ExperienceStaleTailError):
                second_store.append(self._request(key="race-loser", expected_tail=captured))
        finally:
            second_db.close()

    def test_no_update_no_delete_and_no_raw_manuscript_payload(self) -> None:
        event = self.store.append(self._request(key="immutable"))["event"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE card_experiences SET event_type='rejected' WHERE id=?", (event["experienceEventId"],))
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM card_experiences WHERE id=?", (event["experienceEventId"],))
        self.db.connection.rollback()
        row = self.db.one("SELECT record_json,evidence_json,outcome_json FROM card_experiences WHERE id=?", (event["experienceEventId"],))
        self.assertNotIn("secret manuscript prose", json_dump(row))
        invalid = self._request(key="raw")
        invalid["eventData"]["writing"] = "secret manuscript prose"
        with self.assertRaisesRegex(ExperienceIntegrityError, "forbidden"):
            self.store.append(invalid)

    def test_checkpoint_cursor_rebuild_tamper_and_untrusted_cursor(self) -> None:
        self.store.append(self._request(key="before-checkpoint"))
        cursor = self.store.checkpoint("project-a", "CARD-A")
        self.store.append(self._request(key="after-checkpoint"))
        self.assertEqual(
            self.store.rebuild("project-a", "CARD-A")["projectionDigest"],
            self.store.rebuild("project-a", "CARD-A", cursor=cursor)["projectionDigest"],
        )
        self.assertTrue(self.store.replay("project-a", "CARD-A", cursor=cursor)["deterministic"])

        tampered = copy.deepcopy(cursor)
        tampered["throughSequence"] = 99
        with self.assertRaisesRegex(ExperienceIntegrityError, "cursor digest"):
            self.store.rebuild("project-a", "CARD-A", cursor=tampered)
        untrusted = copy.deepcopy(cursor)
        untrusted["checkpointId"] = "not-persisted"
        unsigned = {key: value for key, value in untrusted.items() if key != "cursorDigest"}
        untrusted["cursorDigest"] = _digest(unsigned)
        with self.assertRaisesRegex(ExperienceIntegrityError, "not a persisted"):
            self.store.rebuild("project-a", "CARD-A", cursor=untrusted)

    def test_projection_replay_and_recovery_never_change_ledger(self) -> None:
        self._append_two()
        before = self.db.all("SELECT id,event_digest,record_digest FROM card_experiences ORDER BY chain_sequence")
        self.db.connection.execute(
            "UPDATE card_experience_projections SET projection_json='{}',projection_digest=?,health_json='{}',health_digest=?",
            ("0" * 64, "0" * 64),
        )
        self.db.connection.commit()
        report = self.store.replay("project-a", "CARD-A")
        self.assertFalse(report["projectionMatches"])
        recovered = self.store.recover("project-a", "CARD-A")
        self.assertTrue(recovered["projectionRepaired"])
        self.assertEqual(0, recovered["ledgerRowsChanged"])
        self.assertTrue(self.store.replay("project-a", "CARD-A")["deterministic"])
        self.assertEqual(before, self.db.all("SELECT id,event_digest,record_digest FROM card_experiences ORDER BY chain_sequence"))

    def test_tamper_gap_and_fork_are_detected(self) -> None:
        _, second = self._append_two()
        self.db.connection.execute("DROP TRIGGER card_experiences_no_update")
        self.db.connection.execute("UPDATE card_experiences SET record_json='{}' WHERE id=?", (second["experienceEventId"],))
        self.db.connection.commit()
        with self.assertRaisesRegex(ExperienceIntegrityError, "invalid closed shape"):
            self.store.rebuild("project-a", "CARD-A")

    def test_resealed_gap_and_fork_are_detected(self) -> None:
        _, second = self._append_two()
        self.db.connection.execute("DROP TRIGGER card_experiences_no_update")
        gap = copy.deepcopy(second)
        gap["chainSequence"] = 3
        gap["eventDigest"] = _event_digest(gap)
        request_digest = request_digest_for_event(gap)
        self.db.connection.execute(
            "UPDATE card_experiences SET chain_sequence=?,event_digest=?,request_digest=?,record_json=? WHERE id=?",
            (3, gap["eventDigest"], request_digest, json_dump(gap), gap["experienceEventId"]),
        )
        self.db.connection.commit()
        with self.assertRaisesRegex(ExperienceIntegrityError, "sequence is not contiguous"):
            self.store.rebuild("project-a", "CARD-A")

        self.db.close()
        self.db = Database(Path(self.temp.name) / "fork.sqlite3")
        self._seed("project-a", "CARD-A", "rev-a")
        self.store = ExperienceStore(self.db)
        _, second = self._append_two()
        self.db.connection.execute("DROP TRIGGER card_experiences_no_update")
        fork = copy.deepcopy(second)
        fork["previousEventId"] = "experience-unrelated"
        fork["previousEventDigest"] = "f" * 64
        fork["eventDigest"] = _event_digest(fork)
        request_digest = request_digest_for_event(fork)
        self.db.connection.execute(
            "UPDATE card_experiences SET previous_event_id=?,previous_event_digest=?,event_digest=?,request_digest=?,record_json=? WHERE id=?",
            (fork["previousEventId"], fork["previousEventDigest"], fork["eventDigest"], request_digest, json_dump(fork), fork["experienceEventId"]),
        )
        self.db.connection.commit()
        with self.assertRaisesRegex(ExperienceIntegrityError, "parent does not match"):
            self.store.rebuild("project-a", "CARD-A")


class ExperienceLegacyMigrationTests(unittest.TestCase):
    def test_legacy_rows_are_preserved_truthfully_and_sealed_as_a_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "legacy.sqlite3"
            cx = sqlite3.connect(path)
            cx.execute(
                """CREATE TABLE card_experiences(
                   id TEXT PRIMARY KEY,card_id TEXT NOT NULL,card_revision_id TEXT,project_id TEXT,run_id TEXT,
                   event_type TEXT NOT NULL,context_fingerprint TEXT,actor_id TEXT NOT NULL,avatar_role TEXT,
                   confidence REAL,evidence_json TEXT NOT NULL DEFAULT '[]',outcome_json TEXT NOT NULL DEFAULT '{}',
                   parent_event_ids_json TEXT NOT NULL DEFAULT '[]',created_at TEXT NOT NULL)"""
            )
            cx.execute(
                "INSERT INTO card_experiences VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("legacy-1", "CARD-A", "rev-a", None, None, "experience-note", DIGEST, "legacy", None, 0.4,
                 '[{"quote":"old raw prose"}]', '{"note":"old raw truth"}', "[]", NOW),
            )
            cx.commit()
            cx.close()

            db = Database(path)
            try:
                with db.transaction() as tx:
                    tx.execute("INSERT INTO cards VALUES(?,?,?,?,?,?,?,?,?)", ("CARD-A", "Card", "wisdom", "Tests", "", "rev-a", DIGEST, NOW, NOW))
                    tx.execute("INSERT INTO card_revisions VALUES(?,?,?,?,?,?,?,?)", ("rev-a", "CARD-A", 1, None, "{}", "legacy fixture", "migration", NOW))
                store = ExperienceStore(db)
                legacy = store.get("legacy-1")
                self.assertEqual("preserved-unsealed-v0", legacy["legacyStatus"])
                self.assertNotIn("old raw prose", json_dump(legacy))
                card_dossier = CardCatalog(db).get("CARD-A")
                self.assertIsNotNone(card_dossier)
                self.assertEqual("preserved-unsealed-v0", card_dossier["experience"][0]["legacyStatus"])
                self.assertNotIn("old raw prose", json_dump(card_dossier))
                self.assertNotIn("old raw truth", json_dump(card_dossier))
                event = store.append({
                    "schemaVersion": REQUEST_SCHEMA_VERSION, "projectId": None, "cardId": "CARD-A", "cardRevisionId": "rev-a",
                    "eventType": "experience-note", "contextFingerprint": DIGEST, "correctsEventId": None, "supersedesEventId": None,
                    "idempotencyKey": "post-migration", "expectedTail": store.tail(None, "CARD-A"),
                    "provenance": empty_provenance(actor_id="migration:test", actor_type="migration"), "evidenceRefs": [],
                    "eventData": blank_event_data(truthStatus="human-asserted"), "occurredAt": NOW,
                })["event"]
                self.assertEqual(LEDGER_VERSION, db.one("SELECT ledger_version FROM card_experiences WHERE id=?", (event["experienceEventId"],))["ledger_version"])
                projection = store.rebuild(None, "CARD-A")
                self.assertEqual(1, projection["legacyBoundary"]["eventCount"])
                self.assertEqual(2, projection["historicalEventCount"])
                with self.assertRaises(sqlite3.IntegrityError):
                    db.connection.execute(
                        """INSERT INTO card_experiences(id,card_id,card_revision_id,event_type,actor_id,evidence_json,outcome_json,parent_event_ids_json,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        ("legacy-late", "CARD-A", "rev-a", "experience-note", "legacy", "[]", "{}", "[]", NOW),
                    )
            finally:
                db.close()


class ExperienceSchemaTests(unittest.TestCase):
    def test_experience_contract_schemas_are_closed_json(self) -> None:
        root = Path(__file__).resolve().parents[1] / "schemas"
        names = [
            "card-experience-append-request.schema.json", "card-experience-event.schema.json",
            "card-experience-health.schema.json", "card-experience-projection.schema.json",
            "card-experience-cursor.schema.json", "card-experience-replay.schema.json",
            "card-experience-recovery.schema.json",
        ]
        for name in names:
            document = json.loads((root / name).read_text())
            self.assertFalse(document["additionalProperties"], name)
            self.assertEqual("object", document["type"], name)


if __name__ == "__main__":
    unittest.main()
