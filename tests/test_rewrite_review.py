from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.mode_orchestrator import (
    ModeOrchestrator,
    build_mode_execution_result,
    prepare_mode_command,
)
from hapa_wisdom_studio.rewrite_review import (
    SCHEMA_VERSION,
    RewriteReviewError,
    RewriteReviewService,
    _digest,
)
from hapa_wisdom_studio.rewrite_variant_store import (
    CREATE_VERSION,
    REVISION_REQUEST_VERSION,
    RewriteVariantStore,
)
from tests import test_continuity_sentinel as sentinel_fixture


ROOT = Path(__file__).resolve().parents[1]


class _GenerationModeBackend:
    def __init__(self, generation: dict):
        self.generation = generation
        self.calls = 0

    def execute(self, project_id, mode, mode_input, *, actor_id):
        self.calls += 1
        generation_id = self.generation["run"]["generationId"]
        reference = {
            "kind": "writer-generation",
            "id": generation_id,
            "revisionId": None,
            "recordDigest": None,
        }
        return build_mode_execution_result(
            mode,
            primary_reference=reference,
            references=[reference],
            payload=self.generation,
        )


class RewriteReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sentinel_fixture = sentinel_fixture.ContinuitySentinelTests(
            "test_template_binds_exact_writer_preview_transaction_cards_and_base"
        )
        self.sentinel_fixture.setUp()
        self.fixture = self.sentinel_fixture.fixture
        self.db = self.fixture.db
        self.project_id = self.fixture.project_id
        self.variant = self.sentinel_fixture.variant
        self.writer, _ = self.fixture.store()
        self.rewrites = RewriteVariantStore(self.db, self.writer)
        self.service = RewriteReviewService(
            self.rewrites,
            self.sentinel_fixture.store,
            preview_store=self.fixture.previews,
        )

    def tearDown(self) -> None:
        self.sentinel_fixture.tearDown()

    def capture(self, suffix: str = "main", *, mode_receipt=None) -> dict:
        generation = self.db.one(
            "SELECT record_digest FROM writer_generation_runs WHERE generation_id=?",
            (self.variant["generationId"],),
        )
        return self.rewrites.capture(
            self.project_id,
            {
                "schemaVersion": CREATE_VERSION,
                "rewriteVariantId": f"rewrite-review-{suffix}",
                "sourceWriterVariantId": self.variant["variantId"],
                "expectedWriterVariantRecordDigest": self.variant["recordDigest"],
                "expectedGenerationRecordDigest": generation["record_digest"],
                "modeReceipt": mode_receipt,
                "idempotencyKey": f"rewrite-review-capture-{suffix}",
            },
            actor_id="requester:editor",
        )

    def append_passing_sentinel(self, suffix: str = "review") -> dict:
        return self.sentinel_fixture.store.append(
            self.project_id,
            self.sentinel_fixture.command(suffix),
            actor_id="agent:continuity-reviewer",
        )["revision"]

    def database_state(self) -> dict:
        tables = [
            row["name"]
            for row in self.db.all(
                """SELECT name FROM sqlite_master
                   WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"""
            )
        ]
        counts = {}
        for table in tables:
            safe = table.replace('"', '""')
            counts[table] = self.db.one(
                f'SELECT COUNT(*) AS count FROM "{safe}"'
            )["count"]
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project_id,),
        )
        current = self.db.one(
            "SELECT content_digest FROM manuscript_versions WHERE id=?",
            (project["current_manuscript_version_id"],),
        )
        return {
            "totalChanges": self.db.connection.total_changes,
            "schemaVersion": self.db.one("PRAGMA schema_version")["schema_version"],
            "head": {
                "manuscriptVersionId": project["current_manuscript_version_id"],
                "manuscriptDigest": current["content_digest"],
            },
            "counts": counts,
        }

    def read_without_writes(self, rewrite_variant_id: str, **kwargs) -> dict:
        before = self.database_state()
        result = self.service.get(
            self.project_id, rewrite_variant_id, **kwargs
        )
        self.assertEqual(before, self.database_state())
        return result

    @staticmethod
    def edit_request(parent: dict, suffix: str = "edit") -> dict:
        return {
            "schemaVersion": REVISION_REQUEST_VERSION,
            "revisionId": f"rewrite-review-revision-{suffix}",
            "parentRevisionId": parent["revisionId"],
            "expectedParentRecordDigest": parent["recordDigest"],
            "idempotencyKey": f"rewrite-review-revise-{suffix}",
            "action": "edit",
            "title": "A bounded requester alternative",
            "summary": "Change only the exact sealed Writer replacement slot.",
            "slotEdits": [
                {
                    "spanOrdinal": item["spanOrdinal"],
                    "operationId": item["operationId"],
                    "replacementText": item["replacementText"] + " beneath a colder watch",
                    "rationale": "Keep the alternative within the exact source slot.",
                }
                for item in parent["slotEdits"]
            ],
            "rollbackTarget": None,
        }

    def test_joined_review_is_deterministic_schema_backed_and_zero_write(self) -> None:
        self.append_passing_sentinel("joined")
        captured = self.capture("joined")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]

        aggregate = self.read_without_writes(rewrite_id)
        self.assertEqual(aggregate, self.read_without_writes(rewrite_id))
        material = copy.deepcopy(aggregate)
        projection_digest = material.pop("projectionDigest")
        self.assertEqual(_digest(material), projection_digest)

        self.assertEqual(SCHEMA_VERSION, aggregate["schemaVersion"])
        self.assertTrue(aggregate["eligibility"]["eligible"])
        self.assertEqual(
            "eligible-for-separate-human-merge-review",
            aggregate["eligibility"]["state"],
        )
        self.assertEqual("assessed", aggregate["continuitySentinel"]["state"])
        self.assertTrue(
            aggregate["continuitySentinel"]["appliesToSelectedCandidate"]
        )
        self.assertIn("@@", aggregate["proseDiff"]["content"])
        self.assertEqual(
            self.variant["branch"]["diffId"],
            aggregate["proseDiff"]["branchDiff"]["diffId"],
        )
        self.assertEqual(
            "not-performed", aggregate["semanticImpact"]["semanticCertification"]
        )
        self.assertIn(
            "candidate-semantic-certification-not-performed",
            aggregate["semanticImpact"]["unknowns"],
        )
        self.assertGreaterEqual(aggregate["affectedStoryObjects"]["count"], 1)
        self.assertEqual(
            self.variant["variantId"],
            aggregate["provenance"]["writer"]["variant"]["variantId"],
        )
        self.assertTrue(aggregate["provenance"]["cards"]["sourceStateVerified"])
        self.assertEqual(
            "sealed-provider-output",
            aggregate["provenance"]["provider"]["attributionState"],
        )
        self.assertEqual(
            "not-routed-through-mode-orchestrator",
            aggregate["provenance"]["mode"]["state"],
        )
        self.assertIsNone(aggregate["toolAuthority"]["modeRun"])
        self.assertEqual(
            "allow", aggregate["toolAuthority"]["branchProposal"]["decision"]
        )
        self.assertEqual(
            "allow", aggregate["toolAuthority"]["rewriteProposal"]["decision"]
        )
        self.assertEqual(
            "not-requested",
            aggregate["toolAuthority"]["acceptedHeadDecision"]["state"],
        )
        self.assertFalse(aggregate["mutationPerformed"])
        self.assertFalse(aggregate["authority"]["acceptedHeadMutationPerformed"])

        schema_path = ROOT / "schemas" / "rewrite-review-aggregate.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(SCHEMA_VERSION, schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(set(aggregate), set(schema["required"]))
        unclosed = []
        references = []

        def visit(value, path="$"):
            if isinstance(value, dict):
                if value.get("type") == "object" and value.get(
                    "additionalProperties"
                ) is not False:
                    unclosed.append(path)
                if isinstance(value.get("$ref"), str):
                    references.append(value["$ref"])
                for key, child in value.items():
                    visit(child, f"{path}/{key}")
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    visit(child, f"{path}/{index}")

        visit(schema)
        self.assertEqual([], unclosed)
        for reference in references:
            filename = reference.split("#", 1)[0]
            if filename:
                self.assertTrue((schema_path.parent / filename).is_file(), reference)

    def test_unassessed_sentinel_and_semantic_unknowns_remain_explicit(self) -> None:
        captured = self.capture("unknowns")
        aggregate = self.read_without_writes(
            captured["rewriteVariant"]["rewriteVariantId"]
        )

        sentinel = aggregate["continuitySentinel"]
        self.assertEqual("not-run", sentinel["state"])
        self.assertEqual("unknown-not-assessed", sentinel["mergeEligibility"])
        self.assertIsNone(sentinel["mergeEligible"])
        self.assertIsNone(sentinel["result"])
        self.assertFalse(aggregate["eligibility"]["eligible"])
        self.assertEqual(
            "branch_diff_continuity_sentinel_required",
            aggregate["eligibility"]["reasonCode"],
        )
        self.assertEqual(
            "not-performed",
            aggregate["semanticImpact"]["candidateContinuityValidation"],
        )
        self.assertTrue(aggregate["semanticImpact"]["unknowns"])

    def test_unknown_and_cross_project_rewrite_identity_is_not_disclosed(self) -> None:
        captured = self.capture("project-scope")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]
        before = self.database_state()
        with self.assertRaises(RewriteReviewError) as caught:
            self.service.get("project-outside-review-scope", rewrite_id)
        self.assertEqual("rewrite_review_unknown", caught.exception.code)
        self.assertEqual(404, caught.exception.status)
        self.assertEqual(before, self.database_state())

    def test_edit_then_rollback_preserves_supersession_and_attribution(self) -> None:
        self.append_passing_sentinel("supersession")
        captured = self.capture("supersession")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]
        initial = captured["currentRevision"]
        edited = self.rewrites.revise(
            self.project_id,
            rewrite_id,
            self.edit_request(initial),
            actor_id="requester:editor",
        )["currentRevision"]

        edit_review = self.read_without_writes(rewrite_id)
        self.assertEqual(edited["revisionId"], edit_review["selectedRevisionId"])
        self.assertEqual(
            "branch_diff_rewrite_revision_ineligible",
            edit_review["eligibility"]["reasonCode"],
        )
        self.assertFalse(
            edit_review["continuitySentinel"]["appliesToSelectedCandidate"]
        )
        self.assertEqual(
            "requester-editor-proposal",
            edit_review["provenance"]["provider"]["attributionState"],
        )
        self.assertEqual(
            "requester-editor",
            edit_review["provenance"]["provider"][
                "effectiveCandidateParticipant"
            ]["participantType"],
        )
        self.assertEqual(
            "edit",
            edit_review["toolAuthority"]["rewriteProposal"]["exactTarget"][
                "operation"
            ],
        )

        rolled = self.rewrites.revise(
            self.project_id,
            rewrite_id,
            {
                "schemaVersion": REVISION_REQUEST_VERSION,
                "revisionId": "rewrite-review-revision-rollback",
                "parentRevisionId": edited["revisionId"],
                "expectedParentRecordDigest": edited["recordDigest"],
                "idempotencyKey": "rewrite-review-revise-rollback",
                "action": "rollback",
                "title": "Return to the independently reviewed Writer candidate",
                "summary": "Append a pointer back to the original immutable candidate.",
                "slotEdits": [],
                "rollbackTarget": {
                    "revisionId": initial["revisionId"],
                    "recordDigest": initial["recordDigest"],
                },
            },
            actor_id="requester:editor",
        )["currentRevision"]
        rollback_review = self.read_without_writes(rewrite_id)
        self.assertEqual(rolled["revisionId"], rollback_review["selectedRevisionId"])
        self.assertTrue(rollback_review["eligibility"]["eligible"])
        self.assertTrue(
            rollback_review["continuitySentinel"]["appliesToSelectedCandidate"]
        )
        self.assertEqual(
            initial["revisionId"],
            rollback_review["supersession"][
                "currentEffectiveCandidateOriginRevisionId"
            ],
        )
        self.assertEqual(3, len(rollback_review["supersession"]["history"]))
        self.assertEqual(
            "sealed-provider-output",
            rollback_review["provenance"]["provider"]["attributionState"],
        )
        self.assertEqual(
            "provider-model",
            rollback_review["provenance"]["provider"][
                "effectiveCandidateParticipant"
            ]["participantType"],
        )
        self.assertEqual(
            "requester-editor",
            rollback_review["provenance"]["provider"]["selectedRevisionEditor"][
                "participantType"
            ],
        )
        self.assertEqual(
            "rollback",
            rollback_review["toolAuthority"]["rewriteProposal"]["exactTarget"][
                "operation"
            ],
        )

    def test_human_rejection_and_exact_authority_decision_are_joined(self) -> None:
        captured = self.capture("rejected")
        decision = self.fixture.branches.decide_head(
            self.project_id,
            "rewrite-review-human-rejection",
            "branch-diff",
            self.variant["branch"]["diffId"],
            "reject",
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            rationale="The authenticated human rejects this exact candidate.",
            actor_id="human:creative-director",
        )["decision"]
        aggregate = self.read_without_writes(
            captured["rewriteVariant"]["rewriteVariantId"]
        )

        state = aggregate["toolAuthority"]["acceptedHeadDecision"]
        self.assertEqual("rejected", aggregate["eligibility"]["state"])
        self.assertEqual("rejected", state["state"])
        self.assertEqual(decision["decisionId"], state["decisionId"])
        self.assertEqual("reject", state["auditRecord"]["exactTarget"]["operation"])
        self.assertEqual(
            self.variant["branch"]["diffId"],
            state["auditRecord"]["exactTarget"]["subjectId"],
        )
        self.assertEqual(1, len(state["attempts"]))

    def test_bound_mode_receipt_and_its_authority_are_exactly_joined(self) -> None:
        generation = self.writer.get(self.project_id, self.variant["generationId"])
        backend = _GenerationModeBackend(generation)
        mode = ModeOrchestrator(self.db, backend).execute(
            prepare_mode_command(
                self.project_id,
                {
                    "runId": "rewrite-review-mode-run",
                    "mode": "generate",
                    "idempotencyKey": "rewrite-review-mode-idempotency",
                    "input": {
                        "generationCommand": self.fixture.command(
                            "continuity-sentinel", variants=1
                        ),
                        "allowTest": True,
                    },
                },
            ),
            actor_id="requester:editor",
        )["modeRun"]
        captured = self.capture(
            "mode",
            mode_receipt={
                "runId": mode["runId"],
                "recordDigest": mode["recordDigest"],
            },
        )
        aggregate = self.read_without_writes(
            captured["rewriteVariant"]["rewriteVariantId"]
        )

        provenance = aggregate["provenance"]["mode"]
        audit = aggregate["toolAuthority"]["modeRun"]
        self.assertEqual("bound", provenance["state"])
        self.assertEqual(mode, provenance["receipt"])
        self.assertEqual(audit, provenance["auditRecord"])
        self.assertEqual("allow", audit["decision"])
        self.assertEqual("mode-run", audit["scope"])
        self.assertEqual("generate", audit["exactTarget"]["operation"])
        self.assertEqual(
            captured["rewriteVariant"]["baseBinding"]["manuscriptDigest"],
            audit["exactTarget"]["expectedStateDigest"],
        )
        self.assertEqual(1, backend.calls)

    def test_missing_rewrite_authority_fails_closed(self) -> None:
        captured = self.capture("missing-authority")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]
        authority = self.db.one(
            """SELECT record_id FROM tool_authority_audit
               WHERE target_project_id=? AND scope='rewrite-variant'
                 AND target_json LIKE ?""",
            (self.project_id, f'%"resourceId":"{rewrite_id}"%'),
        )
        self.db.connection.execute("DROP TRIGGER tool_authority_audit_no_delete")
        self.db.connection.execute(
            "DELETE FROM tool_authority_audit WHERE record_id=?",
            (authority["record_id"],),
        )
        self.db.connection.commit()

        with self.assertRaises(RewriteReviewError) as caught:
            self.service.get(self.project_id, rewrite_id)
        self.assertEqual("rewrite_review_lineage_invalid", caught.exception.code)
        self.assertEqual("rewrite-tool-authority", caught.exception.details["stage"])

    def test_tampered_tool_authority_record_fails_closed(self) -> None:
        self.append_passing_sentinel("tamper")
        captured = self.capture("tamper")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]
        diff = self.fixture.branches.get_diff(
            self.project_id, self.variant["branch"]["diffId"]
        )
        self.db.connection.execute("DROP TRIGGER tool_authority_audit_no_update")
        self.db.connection.execute(
            "UPDATE tool_authority_audit SET record_json='{}' WHERE record_id=?",
            (diff["toolAuthority"]["recordId"],),
        )
        self.db.connection.commit()

        with self.assertRaises(RewriteReviewError) as caught:
            self.service.get(self.project_id, rewrite_id)
        self.assertEqual("rewrite_review_lineage_invalid", caught.exception.code)
        self.assertEqual("tool-authority", caught.exception.details["stage"])

    def test_tampered_sentinel_record_fails_closed_before_eligibility(self) -> None:
        sentinel = self.append_passing_sentinel("sentinel-tamper")
        captured = self.capture("sentinel-tamper")
        self.db.connection.execute(
            "DROP TRIGGER continuity_sentinel_revisions_no_update"
        )
        self.db.connection.execute(
            """UPDATE continuity_sentinel_revisions SET record_json='{}'
               WHERE revision_id=?""",
            (sentinel["revisionId"],),
        )
        self.db.connection.commit()

        with self.assertRaises(RewriteReviewError) as caught:
            self.service.get(
                self.project_id, captured["rewriteVariant"]["rewriteVariantId"]
            )
        self.assertEqual("rewrite_review_lineage_invalid", caught.exception.code)
        self.assertEqual("continuity-sentinel", caught.exception.details["stage"])

    def test_ambiguous_rewrite_authority_fails_closed(self) -> None:
        captured = self.capture("ambiguous-authority")
        rewrite_id = captured["rewriteVariant"]["rewriteVariantId"]
        row = self.db.one(
            """SELECT record_json FROM tool_authority_audit
               WHERE target_project_id=? AND scope='rewrite-variant'
                 AND target_json LIKE ?""",
            (self.project_id, f'%"resourceId":"{rewrite_id}"%'),
        )
        record = json.loads(row["record_json"])
        duplicate = self.rewrites.tool_authority.authorize(
            actor_id=record["actorId"],
            action=record["action"],
            scope=record["scope"],
            target=record["exactTarget"],
            idempotency_key="rewrite-review-duplicate-authority",
        )
        self.assertEqual("allow", duplicate["decision"])

        with self.assertRaises(RewriteReviewError) as caught:
            self.service.get(self.project_id, rewrite_id)
        self.assertEqual("rewrite_review_lineage_ambiguous", caught.exception.code)
        self.assertEqual("rewrite-tool-authority", caught.exception.details["stage"])


if __name__ == "__main__":
    unittest.main()
