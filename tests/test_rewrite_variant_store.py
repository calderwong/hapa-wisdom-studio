from __future__ import annotations

import copy
import json
import sqlite3
import threading
import unittest
import urllib.error
import urllib.request

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.branch_diff import BranchDiffError
from hapa_wisdom_studio.db import json_dump
from hapa_wisdom_studio.mode_orchestrator import (
    ModeOrchestrator,
    build_mode_execution_result,
    prepare_mode_command,
)
from hapa_wisdom_studio.rewrite_variant_store import (
    AUTHORITY,
    CREATE_VERSION,
    REVISION_REQUEST_VERSION,
    RewriteVariantError,
    RewriteVariantStore,
    _sealed,
)
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests import test_writer_generation as writer_fixture


class _ModeBackend:
    def __init__(self, generation):
        self.generation = generation
        self.calls = 0

    def execute(self, project_id, mode, mode_input, *, actor_id):
        self.calls += 1
        generation_id = self.generation["run"]["generationId"]
        return build_mode_execution_result(
            mode,
            primary_reference={
                "kind": "writer-generation",
                "id": generation_id,
                "revisionId": None,
                "recordDigest": None,
            },
            references=[{
                "kind": "writer-generation",
                "id": generation_id,
                "revisionId": None,
                "recordDigest": None,
            }],
            payload=self.generation,
        )


class RewriteVariantStoreTests(unittest.TestCase):
    def setUp(self):
        self.fixture = writer_fixture.WriterGenerationTests(
            methodName="test_verified_generation_creates_distinct_inert_branches_and_replays"
        )
        self.fixture.setUp()
        self.db = self.fixture.db
        self.project_id = self.fixture.project_id
        self.story = self.fixture.story
        self.writer, self.provider = self.fixture.store()
        self.generated = self.writer.generate(
            self.project_id,
            self.fixture.command("rewrite-store", variants=1),
            actor_id="requester:test",
            allow_test=True,
        )
        self.source = self.generated["variants"][0]
        self.store = RewriteVariantStore(self.db, self.writer)

    def tearDown(self):
        self.fixture.tearDown()

    def capture_request(self, suffix="one", *, mode_receipt=None):
        return {
            "schemaVersion": CREATE_VERSION,
            "rewriteVariantId": f"rewrite-variant-{suffix}",
            "sourceWriterVariantId": self.source["variantId"],
            "expectedWriterVariantRecordDigest": self.source["recordDigest"],
            "expectedGenerationRecordDigest": self.generated["run"]["recordDigest"],
            "modeReceipt": mode_receipt,
            "idempotencyKey": f"capture-rewrite-{suffix}",
        }

    def capture(self, suffix="one", *, mode_receipt=None):
        return self.store.capture(
            self.project_id,
            self.capture_request(suffix, mode_receipt=mode_receipt),
            actor_id="requester:test",
        )

    def acceptance_state(self):
        return {
            "head": self.story.get_project(self.project_id)[
                "current_manuscript_version_id"
            ],
            "manuscriptVersions": self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "headDecisions": self.db.one(
                "SELECT COUNT(*) AS count FROM revision_head_decisions WHERE project_id=?",
                (self.project_id,),
            )["count"],
            "headEvents": self.db.one(
                """SELECT COUNT(*) AS count FROM revision_branch_lineage_events
                   WHERE project_id=? AND event_type='head-decision'""",
                (self.project_id,),
            )["count"],
            "events": self.db.one("SELECT COUNT(*) AS count FROM events")["count"],
            "toolAuthority": self.db.one(
                "SELECT COUNT(*) AS count FROM tool_authority_audit"
            )["count"],
        }

    def assert_accept_blocked_without_writes(self, diff_id, decision_id, code):
        before = self.acceptance_state()
        with self.assertRaises(BranchDiffError) as caught:
            self.fixture.branches.decide_head(
                self.project_id,
                decision_id,
                "branch-diff",
                diff_id,
                "accept",
                expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
                expected_head_digest=self.fixture.ingest["contentDigest"],
                rationale="Generated editorial lineage must fail closed.",
                actor_id="human:creative-director",
            )
        self.assertEqual(code, caught.exception.code)
        self.assertEqual(before, self.acceptance_state())
        return caught.exception

    @staticmethod
    def edit_request(parent, suffix="two", replacement=" under a colder dawn"):
        return {
            "schemaVersion": REVISION_REQUEST_VERSION,
            "revisionId": f"rewrite-revision-{suffix}",
            "parentRevisionId": parent["revisionId"],
            "expectedParentRecordDigest": parent["recordDigest"],
            "idempotencyKey": f"rewrite-edit-{suffix}",
            "action": "edit",
            "title": "Human-shaped pressure",
            "summary": "Refines only the exact bounded waiting-pressure slot.",
            "slotEdits": [{
                "spanOrdinal": item["spanOrdinal"],
                "operationId": item["operationId"],
                "replacementText": replacement,
                "rationale": "Keep the change within the already authorized slot.",
            } for item in parent["slotEdits"]],
            "rollbackTarget": None,
        }

    def test_capture_preserves_writer_card_semantic_provider_and_exact_target_lineage(self):
        head_before = self.story.get_project(self.project_id)["current_manuscript_version_id"]
        result = self.capture()
        root = result["rewriteVariant"]
        initial = result["currentRevision"]

        self.assertEqual(self.source["variantId"], root["sourceBinding"]["writerVariantId"])
        self.assertEqual(self.source["recordDigest"], root["sourceBinding"]["writerVariantRecordDigest"])
        self.assertEqual(self.generated["run"]["recordDigest"], root["sourceBinding"]["writerGenerationRecordDigest"])
        self.assertEqual(self.fixture.ingest["contentDigest"], root["baseBinding"]["manuscriptDigest"])
        self.assertEqual(self.fixture.preview["revision"]["recordDigest"], root["stableTarget"]["patchPreviewRevisionDigest"])
        self.assertTrue(root["cardProvenance"])
        self.assertTrue(root["protocolProvenance"])
        self.assertTrue(root["semanticProvenance"]["evidenceBindings"])
        self.assertEqual("fake-test", root["providerProvenance"]["providerId"])
        self.assertEqual("not-routed-through-mode-orchestrator", root["modeReceipt"]["state"])
        self.assertEqual(AUTHORITY, result["authority"])
        self.assertFalse(initial["sentinelEligibility"]["rewriteRevisionEligible"])
        self.assertEqual(head_before, self.story.get_project(self.project_id)["current_manuscript_version_id"])
        self.assertEqual(result["rewriteVariant"], self.store.get(self.project_id, root["rewriteVariantId"])["rewriteVariant"])
        self.assertEqual(1, self.store.list(self.project_id)["count"])
        authority = [
            item
            for item in self.store.tool_authority.list(
                project_id=self.project_id, action="propose"
            )["items"]
            if item["scope"] == "rewrite-variant"
        ]
        self.assertEqual(1, len(authority))
        self.assertEqual("capture", authority[0]["exactTarget"]["operation"])
        self.assertFalse(authority[0]["bodyPersisted"])

    def test_edit_appends_peer_branch_and_cannot_change_outside_exact_source_slots(self):
        captured = self.capture()
        parent = captured["currentRevision"]
        head_before = self.story.get_project(self.project_id)["current_manuscript_version_id"]
        result = self.store.revise(
            self.project_id,
            captured["rewriteVariant"]["rewriteVariantId"],
            self.edit_request(parent),
            actor_id="requester:editor",
        )
        revised = result["currentRevision"]
        candidate = self.store.artifacts.read_text(
            self.project_id, revised["candidate"]["targetSnapshotReferenceId"]
        )

        self.assertEqual(2, result["revisionCount"])
        self.assertNotEqual(parent["candidate"]["branchId"], revised["candidate"]["branchId"])
        self.assertIn(" under a colder dawn", candidate)
        self.assertIn("Mara wears a red scarf.", candidate)
        self.assertIn("Mara listens without answering.", candidate)
        self.assertTrue(revised["scopeValidation"]["outsideSourceSpansUnchanged"])
        self.assertEqual(
            parent["scopeValidation"]["sourceSpanSetDigest"],
            revised["scopeValidation"]["sourceSpanSetDigest"],
        )
        self.assertEqual("requester-editor", revised["editor"]["participantType"])
        self.assertIsNone(revised["editor"]["providerId"])
        self.assertFalse(revised["authority"]["mergeAllowed"])
        self.assertFalse(revised["authority"]["applyAllowed"])
        self.assertEqual(head_before, self.story.get_project(self.project_id)["current_manuscript_version_id"])
        replay = self.store.replay(self.project_id, captured["rewriteVariant"]["rewriteVariantId"])
        self.assertTrue(replay["valid"], replay["failures"])
        rewrite_authority = [
            item
            for item in self.store.tool_authority.list(
                project_id=self.project_id, action="propose"
            )["items"]
            if item["scope"] == "rewrite-variant"
        ]
        self.assertEqual({"capture", "edit"}, {
            item["exactTarget"]["operation"] for item in rewrite_authority
        })

    def test_edit_and_rollback_to_edit_cannot_bypass_reviewed_writer_lineage(self):
        captured = self.capture("acceptance-guard")
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        first = captured["currentRevision"]
        edited_once = self.store.revise(
            self.project_id,
            root_id,
            self.edit_request(
                first,
                "acceptance-edit-one",
                replacement=" under a colder dawn",
            ),
            actor_id="requester:editor",
        )["currentRevision"]
        self.assert_accept_blocked_without_writes(
            edited_once["candidate"]["diffId"],
            "decision-rewrite-edit-ineligible",
            "branch_diff_rewrite_revision_ineligible",
        )

        edited_twice = self.store.revise(
            self.project_id,
            root_id,
            self.edit_request(
                edited_once,
                "acceptance-edit-two",
                replacement=" beneath a whitening dawn",
            ),
            actor_id="requester:editor",
        )["currentRevision"]
        rollback = self.store.revise(
            self.project_id,
            root_id,
            {
                "schemaVersion": REVISION_REQUEST_VERSION,
                "revisionId": "rewrite-revision-rollback-to-edit",
                "parentRevisionId": edited_twice["revisionId"],
                "expectedParentRecordDigest": edited_twice["recordDigest"],
                "idempotencyKey": "rewrite-rollback-to-edit",
                "action": "rollback",
                "title": "Return to the first requester edit",
                "summary": "Retain the earlier edit as an inert proposal only.",
                "slotEdits": [],
                "rollbackTarget": {
                    "revisionId": edited_once["revisionId"],
                    "recordDigest": edited_once["recordDigest"],
                },
            },
            actor_id="requester:editor",
        )["currentRevision"]
        self.assertEqual(edited_once["candidate"], rollback["candidate"])
        self.assert_accept_blocked_without_writes(
            rollback["candidate"]["diffId"],
            "decision-rewrite-rollback-edit-ineligible",
            "branch_diff_rewrite_revision_ineligible",
        )
        before_sql = self.acceptance_state()
        with self.assertRaises(sqlite3.IntegrityError) as direct_sql:
            self.db.connection.execute(
                """INSERT INTO revision_head_decisions(
                   id,project_id,sequence,previous_decision_id,previous_decision_digest,
                   proposal_type,proposal_id,decision,expected_head_version_id,
                   expected_head_digest,resulting_head_version_id,resulting_head_digest,
                   created_version_id,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "decision-direct-sql-rewrite-edit",
                    self.project_id,
                    1,
                    None,
                    None,
                    "branch-diff",
                    rollback["candidate"]["diffId"],
                    "accept",
                    self.fixture.ingest["manuscriptVersionId"],
                    self.fixture.ingest["contentDigest"],
                    self.fixture.ingest["manuscriptVersionId"],
                    self.fixture.ingest["contentDigest"],
                    None,
                    "{}",
                    "0" * 64,
                    "human:creative-director",
                    "2026-07-13T00:00:00Z",
                ),
            )
        self.db.connection.rollback()
        self.assertIn(
            "rewrite_edit_requires_reviewed_writer_lineage",
            str(direct_sql.exception),
        )
        self.assertEqual(before_sql, self.acceptance_state())

    def test_resealed_eligibility_flag_cannot_forge_writer_review(self):
        captured = self.capture("forged-eligibility")
        edited = self.store.revise(
            self.project_id,
            captured["rewriteVariant"]["rewriteVariantId"],
            self.edit_request(captured["currentRevision"], "forged-eligibility-edit"),
            actor_id="requester:editor",
        )["currentRevision"]
        forged = copy.deepcopy(edited)
        forged["sentinelEligibility"]["rewriteRevisionEligible"] = True
        forged["recordDigest"] = _sealed(forged)
        self.db.connection.execute("DROP TRIGGER rewrite_variant_revisions_no_update")
        self.db.connection.execute(
            """UPDATE rewrite_variant_revisions
               SET record_json=?,record_digest=? WHERE revision_id=?""",
            (json_dump(forged), forged["recordDigest"], forged["revisionId"]),
        )
        self.db.connection.commit()
        self.assert_accept_blocked_without_writes(
            edited["candidate"]["diffId"],
            "decision-forged-rewrite-eligibility",
            "branch_diff_generated_lineage_invalid",
        )

    def test_edit_acceptance_guard_has_direct_api_and_cli_parity(self):
        captured = self.capture("surface-acceptance-guard")
        edited = self.store.revise(
            self.project_id,
            captured["rewriteVariant"]["rewriteVariantId"],
            self.edit_request(captured["currentRevision"], "surface-acceptance-edit"),
            actor_id="requester:editor",
        )["currentRevision"]
        token = "rewrite-acceptance-guard-token"
        server = WisdomHTTPServer(
            ("127.0.0.1", 0), db_path=self.db.path, token=token
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        before_api = self.acceptance_state()
        body = {
            "decisionId": "decision-api-rewrite-edit-ineligible",
            "proposalType": "branch-diff",
            "proposalId": edited["candidate"]["diffId"],
            "decision": "accept",
            "expectedHeadVersionId": self.fixture.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.fixture.ingest["contentDigest"],
            "expectedDecisionId": None,
            "expectedDecisionDigest": None,
            "rationale": "The API must enforce the same reviewed-lineage gate.",
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}"
            f"/v1/projects/{self.project_id}/revision-head/decisions",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with self.assertRaises(urllib.error.HTTPError) as api_error:
                urllib.request.urlopen(request, timeout=10)
            self.assertEqual(409, api_error.exception.code)
            payload = json.loads(api_error.exception.read())
            self.assertEqual(
                "branch_diff_rewrite_revision_ineligible", payload["code"]
            )
            self.assertEqual(before_api, self.acceptance_state())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

        before_cli = self.acceptance_state()
        with self.assertRaises(BranchDiffError) as cli_error:
            cli.main([
                "--db",
                str(self.db.path),
                "revision-control",
                "decide",
                self.project_id,
                "decision-cli-rewrite-edit-ineligible",
                "branch-diff",
                edited["candidate"]["diffId"],
                "accept",
                "--expected-head-version",
                self.fixture.ingest["manuscriptVersionId"],
                "--expected-head-digest",
                self.fixture.ingest["contentDigest"],
                "--rationale",
                "The CLI must enforce the same reviewed-lineage gate.",
            ])
        self.assertEqual(
            "branch_diff_rewrite_revision_ineligible", cli_error.exception.code
        )
        self.assertEqual(before_cli, self.acceptance_state())

    def test_nonhuman_capture_denial_is_audited_before_any_rewrite_append(self):
        request = self.capture_request("authority-denied")
        with self.assertRaises(RewriteVariantError) as caught:
            self.store.capture(
                self.project_id,
                request,
                actor_id="agent:unresolved-rewrite",
            )
        self.assertEqual(
            "rewrite_variant_tool_authority_denied", caught.exception.code
        )
        self.assertIsNone(
            self.store.get(self.project_id, request["rewriteVariantId"])
        )
        denied = [
            item
            for item in self.store.tool_authority.list(
                project_id=self.project_id, action="propose", decision="deny"
            )["items"]
            if item["scope"] == "rewrite-variant"
        ]
        self.assertEqual(1, len(denied))
        self.assertEqual(
            request["rewriteVariantId"], denied[0]["exactTarget"]["resourceId"]
        )
        self.assertFalse(denied[0]["bodyPersisted"])

    def test_out_of_scope_cross_contract_and_noop_edits_fail_before_revision_append(self):
        captured = self.capture()
        parent = captured["currentRevision"]
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        cases = []
        missing = self.edit_request(parent, "missing")
        missing["slotEdits"] = []
        cases.append((missing, "rewrite_variant_contract_invalid"))
        wrong = self.edit_request(parent, "wrong")
        wrong["slotEdits"][0]["operationId"] = "operation-outside-exact-scope"
        cases.append((wrong, "rewrite_variant_scope_invalid"))
        extra = self.edit_request(parent, "extra")
        extra["slotEdits"].append(copy.deepcopy(extra["slotEdits"][0]))
        extra["slotEdits"][-1]["spanOrdinal"] = 99
        cases.append((extra, "rewrite_variant_scope_invalid"))
        noop = self.edit_request(
            parent, "noop", replacement=parent["slotEdits"][0]["replacementText"]
        )
        cases.append((noop, "rewrite_variant_no_change"))
        smuggled = self.edit_request(parent, "smuggled")
        smuggled["apply"] = True
        cases.append((smuggled, "rewrite_variant_contract_invalid"))

        for request, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(RewriteVariantError) as caught:
                    self.store.revise(
                        self.project_id, root_id, request, actor_id="requester:editor"
                    )
                self.assertEqual(code, caught.exception.code)
        self.assertEqual(1, self.store.get(self.project_id, root_id)["revisionCount"])

    def test_explicit_rollback_and_idempotent_retries_preserve_history(self):
        captured = self.capture()
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        first = captured["currentRevision"]
        edited = self.store.revise(
            self.project_id,
            root_id,
            self.edit_request(first, "edited"),
            actor_id="requester:editor",
        )
        second = edited["currentRevision"]
        rollback_request = {
            "schemaVersion": REVISION_REQUEST_VERSION,
            "revisionId": "rewrite-revision-rollback",
            "parentRevisionId": second["revisionId"],
            "expectedParentRecordDigest": second["recordDigest"],
            "idempotencyKey": "rewrite-rollback-one",
            "action": "rollback",
            "title": "Return to provider alternative",
            "summary": "Append an explicit pointer back to the original inert proposal.",
            "slotEdits": [],
            "rollbackTarget": {
                "revisionId": first["revisionId"],
                "recordDigest": first["recordDigest"],
            },
        }
        rolled = self.store.revise(
            self.project_id, root_id, rollback_request, actor_id="requester:editor"
        )
        current = rolled["currentRevision"]
        self.assertEqual("rollback", current["action"])
        self.assertEqual(first["candidate"], current["candidate"])
        repeated = self.store.revise(
            self.project_id, root_id, rollback_request, actor_id="requester:editor"
        )
        self.assertTrue(repeated["idempotentReplay"])
        self.assertEqual(3, repeated["revisionCount"])
        captured_again = self.store.capture(
            self.project_id, self.capture_request(), actor_id="requester:test"
        )
        self.assertTrue(captured_again["idempotentReplay"])
        recovery = self.store.recover(self.project_id)
        self.assertEqual(1, recovery["validCount"])
        self.assertEqual([], recovery["orphanedMaterializationBranchIds"])

    def test_mode_receipt_is_required_and_preserved_when_generation_was_orchestrated(self):
        backend = _ModeBackend(self.generated)
        orchestrator = ModeOrchestrator(self.db, backend)
        mode = orchestrator.execute(
            prepare_mode_command(
                self.project_id,
                {
                    "runId": "mode-run-rewrite-source",
                    "mode": "generate",
                    "idempotencyKey": "mode-rewrite-source",
                    "input": {
                        "generationCommand": self.fixture.command("rewrite-store", variants=1),
                        "allowTest": True,
                    },
                },
            ),
            actor_id="requester:test",
        )["modeRun"]
        with self.assertRaises(RewriteVariantError) as caught:
            self.capture()
        self.assertEqual("rewrite_variant_mode_receipt_required", caught.exception.code)
        result = self.capture(
            mode_receipt={"runId": mode["runId"], "recordDigest": mode["recordDigest"]}
        )
        binding = result["rewriteVariant"]["modeReceipt"]
        self.assertEqual("bound", binding["state"])
        self.assertEqual(mode["runId"], binding["runId"])
        self.assertEqual(mode["recordDigest"], binding["recordDigest"])
        self.assertEqual("generate", binding["mode"])
        self.assertTrue(self.store.replay(self.project_id, result["rewriteVariant"]["rewriteVariantId"])["valid"])

    def test_append_only_rows_and_body_free_events(self):
        captured = self.capture()
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE rewrite_variants SET actor_id='tampered' WHERE rewrite_variant_id=?",
                (root_id,),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM rewrite_variant_revisions WHERE rewrite_variant_id=?",
                (root_id,),
            )
        self.db.connection.rollback()
        events = self.db.all(
            "SELECT payload_json FROM events WHERE correlation_id=?", (root_id,)
        )
        self.assertTrue(events)
        for event in events:
            self.assertNotIn("hard dawn", event["payload_json"])
            self.assertNotIn("red scarf", event["payload_json"])
            self.assertNotIn("without answering", event["payload_json"])

    def test_replay_rejects_resealed_revision_that_diverges_from_its_command(self):
        captured = self.capture()
        root_id = captured["rewriteVariant"]["rewriteVariantId"]
        edited = self.store.revise(
            self.project_id,
            root_id,
            self.edit_request(captured["currentRevision"], "resealed-tamper"),
            actor_id="requester:editor",
        )["currentRevision"]
        tampered = copy.deepcopy(edited)
        tampered["title"] = "Re-sealed title not present in the authenticated command"
        tampered["slotEdits"][0]["replacementText"] = " unauthorized prose"
        tampered["recordDigest"] = _sealed(tampered)

        self.db.connection.execute(
            "DROP TRIGGER rewrite_variant_revisions_no_update"
        )
        self.db.connection.execute(
            """UPDATE rewrite_variant_revisions
               SET record_json=?,record_digest=? WHERE revision_id=?""",
            (json_dump(tampered), tampered["recordDigest"], tampered["revisionId"]),
        )
        self.db.connection.commit()

        replay = self.store.replay(self.project_id, root_id)
        self.assertFalse(replay["valid"])
        self.assertIn(
            f"revision-command-binding-mismatch:{tampered['revisionId']}",
            replay["failures"],
        )
        self.assertIn(
            f"slot-replay-mismatch:{tampered['revisionId']}", replay["failures"]
        )

    def test_stale_accepted_head_blocks_capture_and_future_edits(self):
        captured = self.capture()
        parent = captured["currentRevision"]
        self.story.ingest_text(
            self.project_id,
            writer_fixture.BASE + "A later accepted coda.\n",
            "later.md",
        )
        with self.assertRaises(RewriteVariantError) as caught:
            self.store.revise(
                self.project_id,
                captured["rewriteVariant"]["rewriteVariantId"],
                self.edit_request(parent, "stale"),
                actor_id="requester:editor",
            )
        self.assertEqual("rewrite_variant_accepted_head_stale", caught.exception.code)
        replay = self.store.replay(
            self.project_id, captured["rewriteVariant"]["rewriteVariantId"]
        )
        self.assertTrue(replay["valid"], replay["failures"])
        self.assertFalse(replay["currentHeadMatchesBase"])

    def test_recovery_reports_interrupted_peer_branch_materialization_without_repair(self):
        captured = self.capture()
        root = captured["rewriteVariant"]
        base = self.store.artifacts.read_text(
            self.project_id, root["baseBinding"]["snapshotReferenceId"]
        )
        candidate, _ = self.store._reconstruct(
            base,
            root["sourceSpans"],
            self.edit_request(captured["currentRevision"], "interrupted")["slotEdits"],
        )
        head_before = self.story.get_project(self.project_id)[
            "current_manuscript_version_id"
        ]
        materialized = self.store._materialize_edit(
            self.project_id,
            root,
            "rewrite-revision-interrupted",
            candidate,
            "Interrupted proposal",
            "Materialize a peer branch before simulating an interrupted ledger append.",
            "requester:test",
        )
        recovery = self.store.recover(self.project_id)
        self.assertEqual(
            [materialized["branchId"]], recovery["orphanedMaterializationBranchIds"]
        )
        self.assertFalse(recovery["repairPerformed"])
        self.assertEqual(1, recovery["validCount"])
        self.assertEqual(
            head_before,
            self.story.get_project(self.project_id)["current_manuscript_version_id"],
        )


if __name__ == "__main__":
    unittest.main()
