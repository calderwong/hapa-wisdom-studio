from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_governance import (
    CASE_APPEND_SCHEMA_VERSION,
    COMMAND_SCHEMA_VERSION,
    CardGovernanceError,
    CardGovernanceService,
    CardGovernanceStaleTailError,
)
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.experience_store import (
    REQUEST_SCHEMA_VERSION,
    ExperienceStore,
    blank_event_data,
    empty_provenance,
)


NOW = "2026-07-13T12:00:00Z"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
ROOT = Path(__file__).resolve().parents[1]


class CardGovernanceStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self._seed_card("CARD-A", "rev-a1", "Card A", "source claim A")
        self._seed_card("CARD-B", "rev-b1", "Card B", "source claim B")
        self.service = CardGovernanceService(self.db)
        self.store = self.service.store

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _payload(self, card_id: str, revision_id: str, name: str, claim: str, number: int) -> dict:
        return {
            "schemaVersion": "hapa.wisdom-card.v1",
            "cardId": card_id,
            "name": name,
            "kind": "wisdom",
            "deck": "Tests",
            "subdeck": "Governance",
            "claim": claim,
            "provenance": {
                "catalogVersion": "1.0",
                "catalogDigest": DIGEST_A,
                "catalogRowDigest": DIGEST_B,
                "sourceDigest": DIGEST_A,
            },
            "revision": {
                "number": number,
                "revisionId": revision_id,
                "parentRevisionId": None if number == 1 else "rev-a1",
                "reason": "source import" if number == 1 else "candidate definition",
                "actorId": "hapa-wisdom-studio:test",
                "createdAt": NOW,
            },
        }

    def _seed_card(self, card_id: str, revision_id: str, name: str, claim: str) -> None:
        payload = self._payload(card_id, revision_id, name, claim, 1)
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (card_id, name, "wisdom", "Tests", "Governance", revision_id, DIGEST_A, NOW, NOW),
            )
            cx.execute(
                """INSERT INTO card_revisions(
                   id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (revision_id, card_id, 1, None, json_dump(payload), "source import", "test", NOW),
            )

    def _candidate(self, card_id: str = "CARD-A", revision_id: str = "rev-a2") -> str:
        prior_id = "rev-a1" if card_id == "CARD-A" else "rev-b1"
        prior = self.db.one("SELECT payload_json FROM card_revisions WHERE id=?", (prior_id,))
        payload = json.loads(prior["payload_json"])
        payload["claim"] = "governed candidate claim"
        payload["revision"] = {
            "number": 2,
            "revisionId": revision_id,
            "parentRevisionId": prior_id,
            "reason": "candidate definition",
            "actorId": "hapa-wisdom-studio:test",
            "createdAt": NOW,
        }
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO card_revisions(
                   id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    revision_id, card_id, 2, prior_id, json_dump(payload),
                    "candidate definition", "test", NOW,
                ),
            )
        return revision_id

    @staticmethod
    def _approval(suffix: str = "1", actor: str = "human:editor") -> dict:
        return {
            "approvalId": f"approval-{suffix}",
            "approverActorId": actor,
            "approverKind": "human",
            "decision": "approved",
            "statement": "I reviewed and approve this exact lifecycle action.",
            "approvedAt": NOW,
        }

    def _command(
        self,
        action: str,
        *,
        card_id: str = "CARD-A",
        prior_revision: str = "rev-a1",
        current_revision: str = "rev-a1",
        version: str = "1.0.0",
        change_class: str = "none",
        target_status: str = "active",
        evidence: list[dict] | None = None,
        replacement: tuple[str, str] | None = None,
        key: str | None = None,
        approval_actor: str = "human:editor",
    ) -> dict:
        return {
            "schemaVersion": COMMAND_SCHEMA_VERSION,
            "action": action,
            "cardId": card_id,
            "expectedTail": self.store.tail(card_id),
            "expectedCurrentCardRevisionId": prior_revision,
            "currentCardRevisionId": current_revision,
            "semanticVersion": version,
            "changeClass": change_class,
            "targetStatus": target_status,
            "evidenceRefs": evidence or [],
            "approval": self._approval(key or action, approval_actor),
            "supersession": {
                "cardId": replacement[0] if replacement else None,
                "cardRevisionId": replacement[1] if replacement else None,
            },
            "reason": f"Test {action} lifecycle action.",
            "idempotencyKey": key or f"command-{action}",
            "actorId": "hapa-wisdom-studio:test",
        }

    def _case(self, suffix: str = "1") -> dict:
        return self.service.record_case({
            "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
            "caseId": f"case-{suffix}",
            "cardId": "CARD-A",
            "cardRevisionId": "rev-a1",
            "caseType": "quality-case",
            "summary": "A sealed synthetic/public case supports the proposed definition change.",
            "sourceRefs": [{
                "recordType": "external-artifact",
                "recordId": f"quality-report-{suffix}",
                "recordDigest": DIGEST_B,
            }],
            "truthStatus": "synthetic-quality-case",
            "actorId": "system:quality-harness",
            "observedAt": NOW,
        })

    @staticmethod
    def _case_ref(case: dict) -> list[dict]:
        return [{
            "recordType": "case",
            "recordId": case["caseId"],
            "recordDigest": case["caseDigest"],
        }]

    def _register(self, *, status: str = "active") -> dict:
        return self.service.execute(self._command(
            "register", target_status=status, key=f"register-{status}"
        ))

    def test_registration_is_human_approved_and_legacy_default_is_truth_labeled(self) -> None:
        legacy = self.store.projection("CARD-A")
        self.assertEqual("legacy-source-default", legacy["governanceMode"])
        self.assertEqual("legacy-pre-governance-source-default", legacy["current"]["approvalStatus"])
        self.assertEqual("1.0.0", legacy["current"]["semanticVersion"])
        self.assertTrue(legacy["current"]["routingEligible"])

        invalid = self._command("register", approval_actor="system:agent")
        with self.assertRaisesRegex(CardGovernanceError, "human"):
            self.store.apply(invalid)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS n FROM card_governance_events")["n"])

        registered = self._register()
        self.assertEqual("governed", registered["projection"]["governanceMode"])
        self.assertEqual("active", registered["projection"]["current"]["status"])
        self.assertEqual("explicit-human-approved", registered["projection"]["current"]["approvalStatus"])
        self.assertEqual("rev-a1", registered["event"]["priorCardRevisionId"])
        self.assertEqual("rev-a1", registered["event"]["currentCardRevisionId"])
        self.assertEqual(64, len(registered["event"]["approval"]["approvalDigest"]))

    def test_definition_change_requires_evidence_exact_revision_and_semver_then_activates(self) -> None:
        self._register()
        candidate = self._candidate()
        case = self._case()
        refs = self._case_ref(case)
        before_rows = self.db.all(
            "SELECT id,payload_json FROM card_revisions WHERE card_id='CARD-A' ORDER BY revision_number"
        )

        wrong_version = self._command(
            "definition-change", current_revision=candidate, version="1.1.1",
            change_class="minor", target_status="draft", evidence=refs, key="wrong-version",
        )
        with self.assertRaisesRegex(CardGovernanceError, "must be 1.1.0"):
            self.store.apply(wrong_version)
        self.assertEqual(1, self.store.history("CARD-A")["eventCount"])

        staged_command = self._command(
            "definition-change", current_revision=candidate, version="1.0.1",
            change_class="patch", target_status="draft", evidence=refs, key="stage-a2",
        )
        staged = self.store.apply(staged_command)
        self.assertTrue(staged["event"]["definitionChanged"])
        self.assertEqual("rev-a1", staged["event"]["priorCardRevisionId"])
        self.assertEqual(candidate, staged["event"]["currentCardRevisionId"])
        self.assertEqual("immutable-sealed-record", staged["event"]["evidenceRefs"][0]["truthStatus"])
        self.assertEqual(candidate, staged["projection"]["pendingDraft"]["cardRevisionId"])
        self.assertEqual("rev-a1", staged["projection"]["current"]["cardRevisionId"])
        self.assertEqual("rev-a1", self.db.one("SELECT current_revision_id FROM cards WHERE id='CARD-A'")["current_revision_id"])

        activate_command = self._command(
            "activate", prior_revision="rev-a1", current_revision=candidate, version="1.0.1",
            target_status="active", evidence=refs, key="activate-a2",
        )
        activated = self.store.apply(activate_command)
        self.assertEqual(candidate, activated["projection"]["current"]["cardRevisionId"])
        self.assertIsNone(activated["projection"]["pendingDraft"])
        self.assertEqual(candidate, self.db.one("SELECT current_revision_id FROM cards WHERE id='CARD-A'")["current_revision_id"])
        self.assertEqual(before_rows, self.db.all(
            "SELECT id,payload_json FROM card_revisions WHERE card_id='CARD-A' ORDER BY revision_number"
        ))

        repeated = self.store.apply(activate_command)
        self.assertTrue(repeated["idempotent"])
        self.assertEqual(3, self.store.history("CARD-A")["eventCount"])

    def test_sealed_experience_is_valid_evidence_and_mismatches_fail_closed(self) -> None:
        self._register()
        candidate = self._candidate()
        experiences = ExperienceStore(self.db)
        event = experiences.append({
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "projectId": None,
            "cardId": "CARD-A",
            "cardRevisionId": "rev-a1",
            "eventType": "experience-note",
            "contextFingerprint": DIGEST_A,
            "correctsEventId": None,
            "supersedesEventId": None,
            "idempotencyKey": "governance-evidence",
            "expectedTail": experiences.tail(None, "CARD-A"),
            "provenance": empty_provenance(actor_id="human:reader", actor_type="human"),
            "evidenceRefs": [],
            "eventData": blank_event_data(applicable=True, confidence=0.8, truthStatus="human-asserted"),
            "occurredAt": NOW,
        })["event"]
        ref = [{
            "recordType": "experience",
            "recordId": event["experienceEventId"],
            "recordDigest": event["eventDigest"],
        }]
        staged = self.store.apply(self._command(
            "definition-change", current_revision=candidate, version="1.1.0",
            change_class="minor", target_status="draft", evidence=ref, key="experience-stage",
        ))
        self.assertEqual(event["experienceEventId"], staged["event"]["evidenceRefs"][0]["recordId"])

        self.db.close()
        self.db = Database(Path(self.temp.name) / "mismatch.sqlite3")
        self._seed_card("CARD-A", "rev-a1", "Card A", "source claim A")
        self._seed_card("CARD-B", "rev-b1", "Card B", "source claim B")
        self.service = CardGovernanceService(self.db)
        self.store = self.service.store
        self._register()
        candidate = self._candidate()
        bad = self._case()
        bad_ref = self._case_ref(bad)
        bad_ref[0]["recordDigest"] = DIGEST_A
        with self.assertRaisesRegex(CardGovernanceError, "exact prior Card revision"):
            self.store.apply(self._command(
                "definition-change", current_revision=candidate, version="2.0.0",
                change_class="major", target_status="draft", evidence=bad_ref, key="bad-evidence",
            ))

    def test_deprecated_routes_retired_does_not_but_history_and_revision_remain_queryable(self) -> None:
        self._register()
        case = self._case()
        refs = self._case_ref(case)
        deprecated = self.store.apply(self._command(
            "deprecate", target_status="deprecated", evidence=refs, key="deprecate-a",
        ))
        self.assertEqual("deprecated", deprecated["projection"]["current"]["status"])
        default_before = self.store.routing()
        self.assertIn("CARD-A", {item["cardId"] for item in default_before["items"]})

        retired = self.store.apply(self._command(
            "retire", target_status="retired", evidence=refs, key="retire-a",
        ))
        self.assertFalse(retired["projection"]["current"]["routingEligible"])
        default_after = self.store.routing()
        self.assertNotIn("CARD-A", {item["cardId"] for item in default_after["items"]})
        excluded = next(item for item in default_after["excluded"] if item["cardId"] == "CARD-A")
        self.assertEqual("retired", excluded["reason"])
        explicit = self.store.routing(["CARD-A"])
        self.assertEqual("explicit-noncurrent", explicit["items"][0]["routingDisposition"])
        self.assertEqual("retired", explicit["items"][0]["status"])
        self.assertEqual(3, self.store.history("CARD-A")["eventCount"])
        self.assertEqual("source claim A", self.store.revision("CARD-A", "rev-a1")["payload"]["claim"])
        dossier = self.service.lifecycle("CARD-A")
        self.assertEqual(3, dossier["history"]["eventCount"])
        self.assertEqual("retired", dossier["projection"]["current"]["status"])
        self.assertEqual(64, len(dossier["dossierDigest"]))
        with self.assertRaisesRegex(CardGovernanceError, "terminal"):
            self.store.apply(self._command(
                "reactivate", target_status="active", evidence=refs, key="illegal-reactivate",
            ))

    def test_superseded_card_is_excluded_and_replacement_remains_current(self) -> None:
        self._register()
        case = self._case()
        result = self.store.apply(self._command(
            "supersede",
            target_status="retired",
            evidence=self._case_ref(case),
            replacement=("CARD-B", "rev-b1"),
            key="supersede-a-with-b",
        ))
        self.assertEqual(
            {"cardId": "CARD-B", "cardRevisionId": "rev-b1"},
            result["projection"]["current"]["supersededBy"],
        )
        default = self.store.routing()
        self.assertEqual({"CARD-B"}, {item["cardId"] for item in default["items"]})
        self.assertEqual("superseded", default["excluded"][0]["reason"])
        explicit = self.store.routing(["CARD-A", "CARD-B"])
        self.assertEqual(["explicit-noncurrent", "current"], [item["routingDisposition"] for item in explicit["items"]])

    def test_stale_tail_immutable_tables_and_replay(self) -> None:
        stale = self._command("register", key="stale-register")
        self._register()
        with self.assertRaises(CardGovernanceStaleTailError):
            self.store.apply(stale)
        case = self._case()
        self.assertEqual(case, self._case())
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE card_governance_cases SET actor_id='tampered' WHERE id=?", (case["caseId"],)
            )
        self.db.connection.rollback()
        event_id = self.store.history("CARD-A")["events"][0]["eventId"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM card_governance_events WHERE id=?", (event_id,))
        self.db.connection.rollback()
        replay = self.store.replay("CARD-A")
        self.assertTrue(replay["deterministic"])
        self.assertEqual(0, replay["ledgerRowsChanged"])

    def test_contract_schemas_are_closed_json(self) -> None:
        names = [
            "card-governance-command.schema.json",
            "card-governance-event.schema.json",
            "card-governance-case.schema.json",
            "card-governance-projection.schema.json",
            "card-governance-routing.schema.json",
        ]
        for name in names:
            schema = json.loads((ROOT / "schemas" / name).read_text())
            self.assertFalse(schema["additionalProperties"], name)
            for definition in schema.get("$defs", {}).values():
                if isinstance(definition, dict) and definition.get("type") == "object":
                    self.assertFalse(definition.get("additionalProperties", True), f"{name}:{definition}")


if __name__ == "__main__":
    unittest.main()
