from __future__ import annotations

import copy
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.mode_orchestrator import (
    COMMAND_VERSION,
    MODE_AUTHORITY,
    ModeOrchestrationError,
    ModeOrchestrator,
    StudioModeBackend,
    build_mode_execution_result,
    prepare_mode_command,
    validate_mode_command,
)
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.writer_generation import COMMAND_VERSION as WRITER_COMMAND_VERSION


DIGEST = "a" * 64


def writer_command(suffix: str = "one") -> dict:
    anchor = "Keep this exact source anchor."
    return {
        "schemaVersion": WRITER_COMMAND_VERSION,
        "generationId": f"writer-generation-{suffix}",
        "requestId": f"writer-request-{suffix}",
        "idempotencyKey": f"writer-idempotency-{suffix}",
        "revisionTransactionId": "revision-transaction-one",
        "acceptedProposalId": "proposal-one",
        "patchPreviewProposalId": "preview-one",
        "patchPreviewRevisionId": "preview-revision-one",
        "expectedPatchPreviewRecordDigest": DIGEST,
        "expectedHeadVersionId": "manuscript-one",
        "expectedHeadDigest": DIGEST,
        "generationOperation": "modular-patch",
        "variantCount": 2,
        "intent": "Create bounded alternatives for the selected exact span.",
        "invariantBindings": [
            {
                "guardId": "guard-one",
                "statement": "Keep the exact source anchor.",
                "anchors": [
                    {
                        "startOffset": 0,
                        "endOffset": len(anchor),
                        "exactText": anchor,
                        "textDigest": digest_text(anchor),
                    }
                ],
            }
        ],
        "intentionalAmbiguities": [],
    }


def mode_input(mode: str) -> dict:
    if mode == "evaluate":
        return {
            "analysisRequest": {
                "writing": "A bounded source scene.",
                "context": "Evaluate this scene with the selected Wisdom Cards.",
                "mode": "evaluate",
            }
        }
    if mode == "recommend":
        return {"evaluationRunId": "analysis-run-one"}
    if mode == "enhance":
        return {
            "evaluationRunId": "analysis-run-one",
            "generationCommand": writer_command("enhance"),
            "allowTest": False,
        }
    if mode == "storyboard":
        return {
            "generationKey": "storyboard-one",
            "sourceUnitIds": ["scene-one"],
            "semanticCandidateRevisionIds": [],
            "cardProtocolRunIds": ["card-run-one"],
            "allowTest": False,
        }
    if mode == "generate":
        return {"generationCommand": writer_command("generate"), "allowTest": False}
    if mode == "update":
        return {
            "target": {
                "targetKind": "patch-preview-revision",
                "targetId": "preview-one",
                "targetRevisionId": "preview-revision-one",
                "targetDigest": DIGEST,
            },
            "partialMergeRequest": {
                "previewProposalId": "preview-one",
                "expectedPreviewRevisionId": "preview-revision-one",
                "expectedPreviewRecordDigest": DIGEST,
            },
        }
    raise AssertionError(mode)


class FixtureBackend:
    def __init__(self):
        self.calls: list[tuple[str, str, dict, str]] = []
        self.malicious_mode: str | None = None

    def execute(self, project_id, mode, value, *, actor_id):
        self.calls.append((project_id, mode, copy.deepcopy(value), actor_id))
        result = build_mode_execution_result(
            mode,
            primary_reference={
                "kind": f"{mode}-result",
                "id": f"{mode}-one",
                "revisionId": None,
                "recordDigest": None,
            },
            references=[],
            payload={"mode": mode, "handled": True},
        )
        if self.malicious_mode == mode:
            result["authority"]["mergeAllowed"] = True
        return result


class ModeOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.project_id = StoryStudio(self.db).create_project("Mode fixture")["id"]
        self.backend = FixtureBackend()
        self.store = ModeOrchestrator(self.db, self.backend)

    def command(self, mode: str, *, key: str | None = None, value: dict | None = None):
        key = key or f"mode-{mode}-one"
        return prepare_mode_command(
            self.project_id,
            {
                "mode": mode,
                "idempotencyKey": key,
                "input": copy.deepcopy(value if value is not None else mode_input(mode)),
            },
        )

    def test_six_modes_dispatch_distinct_closed_contracts_and_authority(self):
        for mode in ("evaluate", "recommend", "enhance", "storyboard", "generate", "update"):
            result = self.store.execute(self.command(mode), actor_id="human:test")
            run = result["modeRun"]
            self.assertFalse(result["idempotentReplay"])
            self.assertEqual(mode, run["mode"])
            self.assertEqual(MODE_AUTHORITY[mode], run["authority"])
            self.assertEqual(mode, run["executionResult"]["mode"])
            self.assertEqual(MODE_AUTHORITY[mode], run["executionResult"]["authority"])
        self.assertEqual(
            ["evaluate", "recommend", "enhance", "storyboard", "generate", "update"],
            [call[1] for call in self.backend.calls],
        )
        self.assertFalse(MODE_AUTHORITY["evaluate"]["proseRewriteAllowed"])
        self.assertFalse(MODE_AUTHORITY["recommend"]["proseRewriteAllowed"])
        self.assertFalse(MODE_AUTHORITY["generate"]["mergeAllowed"])
        self.assertTrue(MODE_AUTHORITY["update"]["exactTargetRequired"])

    def test_unresolved_mode_actor_is_denied_audited_and_never_dispatched(self):
        with self.assertRaises(ModeOrchestrationError) as raised:
            self.store.execute(
                self.command("evaluate", key="mode-authority-denied"),
                actor_id="unresolved-requester",
            )
        self.assertEqual("mode_tool_authority_denied", raised.exception.code)
        self.assertEqual([], self.backend.calls)
        audit = self.store.tool_authority.list(
            project_id=self.project_id,
            action="propose",
            decision="deny",
        )
        self.assertEqual(1, audit["count"])
        self.assertEqual("mode-run", audit["items"][0]["scope"])

    def test_evaluate_cannot_smuggle_rewrite_input_or_another_mode(self):
        for value in (
            {"analysisRequest": {"writing": "x", "generationCommand": writer_command()}},
            {"analysisRequest": {"writing": "x", "mode": "generate"}},
            {"analysisRequest": {"writing": "x"}, "generationCommand": writer_command()},
        ):
            with self.subTest(value=value), self.assertRaises(ModeOrchestrationError):
                self.command("evaluate", value=value)
        self.assertEqual([], self.backend.calls)

    def test_each_mode_rejects_another_modes_shape_before_dispatch(self):
        cases = (
            ("recommend", mode_input("generate")),
            ("enhance", mode_input("storyboard")),
            ("storyboard", mode_input("update")),
            ("generate", mode_input("update")),
            ("update", mode_input("generate")),
        )
        for mode, value in cases:
            with self.subTest(mode=mode), self.assertRaises(ModeOrchestrationError):
                self.command(mode, value=value)
        self.assertEqual([], self.backend.calls)

    def test_update_requires_an_exact_revision_and_digest(self):
        value = mode_input("update")
        del value["target"]["targetRevisionId"]
        with self.assertRaises(ModeOrchestrationError) as missing:
            self.command("update", value=value)
        self.assertEqual("mode_contract_invalid", missing.exception.code)

        value = mode_input("update")
        value["target"]["targetDigest"] = "latest"
        with self.assertRaises(ModeOrchestrationError) as digest:
            self.command("update", value=value)
        self.assertEqual("mode_contract_invalid", digest.exception.code)

        value = mode_input("update")
        value["target"]["targetKind"] = "manuscript"
        with self.assertRaises(ModeOrchestrationError) as kind:
            self.command("update", value=value)
        self.assertEqual("mode_update_target_invalid", kind.exception.code)
        self.assertEqual([], self.backend.calls)

    def test_result_authority_is_checked_even_when_backend_returns_a_document(self):
        self.backend.malicious_mode = "generate"
        with self.assertRaises(ModeOrchestrationError) as raised:
            self.store.execute(self.command("generate"), actor_id="human:test")
        self.assertEqual("mode_authority_breach", raised.exception.code)
        self.assertEqual(0, self.store.list(self.project_id)["count"])

    def test_idempotency_is_exact_and_replay_recovery_are_read_only(self):
        command = self.command("evaluate")
        first = self.store.execute(command, actor_id="human:test")
        replayed = self.store.execute(command, actor_id="human:test")
        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(first["modeRun"], replayed["modeRun"])
        self.assertEqual(1, len(self.backend.calls))

        conflicting = copy.deepcopy(command)
        conflicting["input"]["analysisRequest"]["writing"] = "Different work."
        with self.assertRaises(ModeOrchestrationError) as raised:
            self.store.execute(conflicting, actor_id="human:test")
        self.assertEqual("mode_idempotency_conflict", raised.exception.code)

        replay = self.store.replay(self.project_id, command["runId"])
        recovery = self.store.recover(self.project_id)
        self.assertTrue(replay["valid"])
        self.assertFalse(replay["mutationPerformed"])
        self.assertEqual(1, recovery["validCount"])
        self.assertEqual(0, recovery["recoverableIncompleteCount"])
        self.assertFalse(recovery["mutationPerformed"])

    def test_receipts_are_append_only(self):
        command = self.command("recommend")
        self.store.execute(command, actor_id="human:test")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.connection.execute(
                "UPDATE mode_orchestration_runs SET mode='evaluate' WHERE run_id=?",
                (command["runId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.connection.execute(
                "DELETE FROM mode_orchestration_runs WHERE run_id=?", (command["runId"],)
            )
        self.db.connection.rollback()

    def test_prepare_command_derives_stable_run_id_and_rejects_cross_project(self):
        one = self.command("recommend", key="stable-key")
        two = self.command("recommend", key="stable-key")
        self.assertEqual(one, two)
        self.assertEqual(COMMAND_VERSION, one["schemaVersion"])
        self.assertTrue(one["runId"].startswith("mode-run-"))
        with self.assertRaises(ModeOrchestrationError) as raised:
            prepare_mode_command(
                self.project_id,
                {
                    "projectId": "project-other",
                    "mode": "recommend",
                    "idempotencyKey": "wrong-project",
                    "input": mode_input("recommend"),
                },
            )
        self.assertEqual("mode_cross_project", raised.exception.code)

    def test_update_backend_cross_checks_target_before_selection_write(self):
        class PartialMergeFixture:
            def __init__(self):
                self.calls = []

            def create(self, project_id, request, *, actor_id):
                self.calls.append((project_id, request, actor_id))
                return {
                    "partialMerge": {
                        "partialMergeId": "partial-one",
                        "revisionId": "selection-one",
                    },
                    "acceptedHeadMutationPerformed": False,
                }

        fixture = PartialMergeFixture()
        backend = object.__new__(StudioModeBackend)
        backend.partial_merge = fixture
        value = mode_input("update")
        value["partialMergeRequest"]["expectedPreviewRevisionId"] = "preview-revision-other"
        with self.assertRaises(ModeOrchestrationError) as raised:
            backend.execute(self.project_id, "update", value, actor_id="human:test")
        self.assertEqual("mode_update_target_mismatch", raised.exception.code)
        self.assertEqual([], fixture.calls)

    def test_recommend_backend_projects_only_sealed_card_actions(self):
        class EngineFixture:
            def get_run(self, run_id):
                return {
                    "id": run_id,
                    "project_id": "project-one",
                    "mode": "evaluate",
                    "output": {
                        "revisionTransaction": {
                            "transactionId": "transaction-one",
                            "boundedAction": "Revise one exact beat.",
                            "protectedInvariants": ["Keep the ending choice."],
                            "validation": {"blindEvaluationRequired": True},
                        },
                        "cardRuns": [
                            {
                                "cardId": "WIS-001",
                                "cardRevisionId": "card-revision-one",
                                "protocolRunId": "protocol-one",
                                "recordDigest": DIGEST,
                                "role": "primary",
                                "diagnosis": "The pressure arrives too late.",
                                "oneBoundedAction": "Move one pressure beat earlier.",
                                "successTest": "A blind reader identifies the dilemma sooner.",
                                "truthStatus": "agent-hypothesis",
                            }
                        ],
                    },
                    "proposals": [{"id": "proposal-one"}],
                }

        backend = object.__new__(StudioModeBackend)
        backend.engine = EngineFixture()
        result = backend.execute(
            "project-one",
            "recommend",
            {"evaluationRunId": "analysis-one"},
            actor_id="human:test",
        )
        self.assertEqual("recommend", result["mode"])
        self.assertEqual(
            "Move one pressure beat earlier.",
            result["payload"]["recommendations"][0]["oneBoundedAction"],
        )
        self.assertFalse(result["authority"]["proseRewriteAllowed"])


if __name__ == "__main__":
    unittest.main()
