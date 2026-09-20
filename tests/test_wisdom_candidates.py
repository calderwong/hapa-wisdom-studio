from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_governance import CASE_APPEND_SCHEMA_VERSION, CardGovernanceService
from hapa_wisdom_studio.cards import CATALOG_VERIFICATION_SCHEMA_VERSION, CardCatalog, verify_catalog_source
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.wisdom_candidates import (
    DECISION_REQUEST_SCHEMA_VERSION,
    PROPOSAL_REQUEST_SCHEMA_VERSION,
    WisdomCandidateError,
    WisdomCandidateStore,
)


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
NOW = "2026-09-20T12:00:00Z"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


class WisdomCandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        payload = {
            "schemaVersion": "hapa.wisdom-card.v1",
            "cardId": "NAR-001",
            "name": "Test Card",
            "claim": "Exact source claim.",
            "provenance": {
                "catalogVersion": "0.1",
                "catalogDigest": DIGEST_A,
                "catalogRowDigest": DIGEST_B,
            },
            "outputContract": {
                "contractVersion": "0.2",
                "contractDigest": DIGEST_A,
                "truthStatus": "studio-authored-operational-contract",
            },
            "revision": {"revisionId": "cardrev-001", "number": 1},
        }
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                ("NAR-001", "Test Card", "wisdom", "Narrative", "Test", "cardrev-001", DIGEST_A, NOW, NOW),
            )
            cx.execute(
                """INSERT INTO card_revisions(
                   id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                ("cardrev-001", "NAR-001", 1, None, json_dump(payload), "source import", "test", NOW),
            )
        governance = CardGovernanceService(self.db)
        self.supporting = governance.record_case({
            "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
            "caseId": "case-supporting",
            "cardId": "NAR-001",
            "cardRevisionId": "cardrev-001",
            "caseType": "quality-case",
            "summary": "A repeatable quality case supports a bounded definition change.",
            "sourceRefs": [{"recordType": "external-artifact", "recordId": "report-support", "recordDigest": DIGEST_A}],
            "truthStatus": "synthetic-quality-case",
            "actorId": "system:quality-harness",
            "observedAt": NOW,
        })
        self.counterexample = governance.record_case({
            "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
            "caseId": "case-counterexample",
            "cardId": "NAR-001",
            "cardRevisionId": "cardrev-001",
            "caseType": "editorial-case",
            "summary": "A preserved failure case limits the proposed generalization.",
            "sourceRefs": [{"recordType": "external-artifact", "recordId": "report-counter", "recordDigest": DIGEST_B}],
            "truthStatus": "human-observation",
            "actorId": "human:editor",
            "observedAt": NOW,
        })
        self.store = WisdomCandidateStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def _request(self, candidate_type: str = "definition-change") -> dict:
        return {
            "schemaVersion": PROPOSAL_REQUEST_SCHEMA_VERSION,
            "candidateId": "wisdom-candidate-001",
            "candidateType": candidate_type,
            "sourceCardId": "NAR-001",
            "sourceCardRevisionId": "cardrev-001",
            "title": "Tighten the trigger boundary",
            "rationale": "Supporting evidence recurs, while one counterexample limits the safe scope.",
            "proposedChange": "Require two independent scene-level observations before activation.",
            "preserve": "Preserve the source claim and the existing false-positive guardrail.",
            "successTest": "Replay both bound cases and observe the supporting case pass and counterexample remain excluded.",
            "caseRefs": [
                {"caseId": self.supporting["caseId"], "caseDigest": self.supporting["caseDigest"], "evidenceRole": "supporting"},
                {"caseId": self.counterexample["caseId"], "caseDigest": self.counterexample["caseDigest"], "evidenceRole": "counterexample"},
            ],
            "miner": {
                "actorId": "provider:local-miner",
                "actorKind": "provider-model",
                "providerId": "ollama",
                "modelId": "hf.co/mradermacher/G4-MeroMero-26B-A4B-it-uncensored-heretic-i1-GGUF:Q4_K_M",
                "invocationId": "invocation-001",
            },
            "observedAt": NOW,
        }

    def test_source_verification_is_exact_and_non_mutating(self) -> None:
        before = CATALOG.read_bytes()
        report = verify_catalog_source(CATALOG)
        self.assertEqual(CATALOG_VERIFICATION_SCHEMA_VERSION, report["schemaVersion"])
        self.assertTrue(report["verified"], report["problems"])
        self.assertEqual((160, 19), (report["shape"]["rowCount"], report["shape"]["columnCount"]))
        self.assertEqual(before, CATALOG.read_bytes())
        self.assertTrue(report["checks"]["sourceBytesUnchanged"])
        self.assertEqual("catalog-v0.1-exact-source-fields", report["layers"]["sourceClaims"])
        self.assertEqual("studio-authored-v0.2-not-source-text", report["layers"]["operationalContracts"])

    def test_proposal_binds_cases_counterexample_revision_and_provider_identity(self) -> None:
        before_card = self.db.one("SELECT current_revision_id FROM cards WHERE id='NAR-001'")
        candidate = self.store.propose(self._request())
        self.assertEqual("candidate-only", candidate["authority"]["status"])
        self.assertFalse(candidate["authority"]["canAlterCardRevision"])
        self.assertEqual("exact-immutable-card-revision", candidate["sourceCard"]["truthStatus"])
        self.assertEqual("studio-authored-operational-contract", candidate["operationalContract"]["truthStatus"])
        self.assertEqual(
            ["supporting", "counterexample"],
            [item["evidenceRole"] for item in candidate["caseBindings"]],
        )
        self.assertEqual("provider-model", candidate["miner"]["actorKind"])
        self.assertTrue(candidate["miner"]["modelId"].startswith("hf.co/"))
        self.assertEqual(before_card, self.db.one("SELECT current_revision_id FROM cards WHERE id='NAR-001'"))
        self.assertEqual(candidate, self.store.propose(self._request()))
        self.assertTrue(self.store.replay(candidate["candidateId"])["deterministic"])

    def test_card_dossier_projects_immutable_cases_roles_and_authorship_without_reclassifying_source(self) -> None:
        candidate = self.store.propose(self._request())
        dossier = CardCatalog(self.db).get("NAR-001")
        self.assertIsNotNone(dossier)
        cases = {item["case"]["caseId"]: item for item in dossier["caseHistory"]}
        self.assertEqual({"case-supporting", "case-counterexample"}, set(cases))
        self.assertEqual(["supporting"], cases["case-supporting"]["evidenceRoles"])
        self.assertEqual(["counterexample"], cases["case-counterexample"]["evidenceRoles"])
        self.assertEqual("system-authored observation", cases["case-supporting"]["authorship"]["label"])
        self.assertEqual("human-authored observation", cases["case-counterexample"]["authorship"]["label"])
        self.assertEqual(candidate["candidateId"], cases["case-counterexample"]["candidateBindings"][0]["candidateId"])
        self.assertIn("not Card source text", cases["case-counterexample"]["truthBoundary"])

    def test_counterexample_type_and_exact_case_bindings_fail_closed(self) -> None:
        request = self._request("counterexample")
        request["caseRefs"] = request["caseRefs"][:1]
        with self.assertRaisesRegex(WisdomCandidateError, "counterexample case role"):
            self.store.propose(request)
        request = self._request()
        request["caseRefs"][0]["caseDigest"] = "c" * 64
        with self.assertRaisesRegex(WisdomCandidateError, "digest differs"):
            self.store.propose(request)
        request = self._request()
        request["miner"]["modelId"] = None
        with self.assertRaisesRegex(WisdomCandidateError, "exact provider"):
            self.store.propose(request)

    def test_every_mined_proposal_requires_counterexample_evidence(self) -> None:
        request = self._request("definition-change")
        request["caseRefs"] = request["caseRefs"][:1]
        with self.assertRaisesRegex(WisdomCandidateError, "counterexample case role"):
            self.store.propose(request)

    def test_only_human_can_dispose_and_approval_still_performs_no_card_mutation(self) -> None:
        candidate = self.store.propose(self._request())
        decision = {
            "schemaVersion": DECISION_REQUEST_SCHEMA_VERSION,
            "decisionId": "wisdom-decision-001",
            "candidateId": candidate["candidateId"],
            "candidateDigest": candidate["candidateDigest"],
            "decision": "approved-for-separate-authoring",
            "statement": "The evidence supports authoring a separate revision for governance review.",
            "actorId": "system:auto-promoter",
            "decidedAt": NOW,
        }
        with self.assertRaisesRegex(WisdomCandidateError, "human"):
            self.store.decide(decision)
        decision["actorId"] = "human:card-curator"
        result = self.store.decide(decision)
        self.assertFalse(result["authority"]["changesCardRevision"])
        self.assertEqual("permission-to-author-and-govern-a-separate-revision", result["authority"]["meaning"])
        self.assertEqual("cardrev-001", self.db.one("SELECT current_revision_id FROM cards WHERE id='NAR-001'")["current_revision_id"])
        self.assertEqual(1, self.db.one("SELECT COUNT(*) AS n FROM card_revisions")["n"])
        self.assertEqual("approved-for-separate-authoring", self.store.get(candidate["candidateId"])["effectiveStatus"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE wisdom_candidate_proposals SET actor_id='tampered'")
        self.db.connection.rollback()

    def test_contract_schemas_are_closed_and_manifested(self) -> None:
        def assert_closed(schema: object, label: str) -> None:
            if isinstance(schema, dict):
                if schema.get("type") == "object" and "properties" in schema:
                    self.assertFalse(schema.get("additionalProperties", True), label)
                for key, value in schema.items():
                    assert_closed(value, f"{label}.{key}")
            elif isinstance(schema, list):
                for index, value in enumerate(schema):
                    assert_closed(value, f"{label}[{index}]")

        for name in (
            "wisdom-card-catalog-verification.schema.json",
            "wisdom-candidate-proposal-request.schema.json",
            "wisdom-candidate-proposal.schema.json",
            "wisdom-candidate-decision-request.schema.json",
            "wisdom-candidate-decision.schema.json",
            "wisdom-candidate-replay.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
            assert_closed(schema, name)
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "schemas/wisdom-candidate-proposal.schema.json",
            manifest["interfaces"]["wisdomCandidateProposalSchema"],
        )
        self.assertFalse(manifest["cardGovernancePlane"]["wisdomCandidateBoundary"]["candidateCanAlterCards"])


if __name__ == "__main__":
    unittest.main()
