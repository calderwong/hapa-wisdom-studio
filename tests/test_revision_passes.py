from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from hapa_wisdom_studio.revision_passes import (
    CANONICAL_PASSES,
    DECISION_SCHEMA_VERSION,
    EXCEPTION_SCHEMA_VERSION,
    POLICY_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
    RESULT_SCHEMA_VERSION,
    RevisionPassPolicyError,
    build_revision_pass_policy,
    evaluate_revision_pass_gate,
    replay_revision_pass_result,
    validate_revision_pass_history,
    validate_revision_pass_policy,
    validate_revision_pass_result,
)


ROOT = Path(__file__).resolve().parent.parent
BASE_DIGEST = "a" * 64


class RevisionPassPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = build_revision_pass_policy(
            policy_id="revision-policy-1",
            project_id="project-1",
            base_version_id="version-1",
            base_version_digest=BASE_DIGEST,
        )
        self.head = {"projectId": "project-1", "versionId": "version-1", "digest": BASE_DIGEST}

    @staticmethod
    def target(target_type: str, target_id: str, digest_character: str = "b") -> dict[str, str]:
        return {"targetType": target_type, "targetId": target_id, "targetDigest": digest_character * 64}

    def suggestion(
        self,
        action_id: str,
        target_type: str,
        operation: str,
        *,
        exception: dict | None = None,
        digest_character: str = "b",
    ) -> dict:
        return {
            "actionId": action_id,
            "target": self.target(target_type, f"target-{action_id}", digest_character),
            "operation": operation,
            "summary": f"Bounded {operation} for {target_type}.",
            "exception": exception,
        }

    def request(
        self,
        suggestions: list[dict],
        *,
        current_pass: str = "macro-architecture",
        operations: list[str] | None = None,
        evaluation_id: str = "evaluation-1",
        previous_digest: str | None = None,
    ) -> dict:
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "evaluationId": evaluation_id,
            "transactionId": f"transaction-{evaluation_id}",
            "projectId": "project-1",
            "baseVersionId": "version-1",
            "baseVersionDigest": BASE_DIGEST,
            "policyDigest": self.policy["policyDigest"],
            "currentPassId": current_pass,
            "boundedAction": "Test exactly one bounded revision hypothesis without changing the accepted head.",
            "allowedOperations": operations or ["propose", "architecture-proposal", "modular-patch"],
            "protectedInvariants": ["Mara's clipped first-person voice", "The harbor chronology"],
            "rollbackReference": "version-1",
            "owner": "human:calder",
            "status": "proposed",
            "evaluatedAt": "2026-07-13T12:00:00Z",
            "previousDecisionDigest": previous_digest,
            "suggestions": suggestions,
        }

    def exception_for(self, suggestion: dict, **overrides) -> dict:
        value = {
            "schemaVersion": EXCEPTION_SCHEMA_VERSION,
            "exceptionId": f"exception-{suggestion['actionId']}",
            "experimentId": f"experiment-{suggestion['actionId']}",
            "hypothesis": "The bounded cross-pass trial will reveal whether this dependency must be resolved now.",
            "boundedTarget": copy.deepcopy(suggestion["target"]),
            "operation": suggestion["operation"],
            "expiresAt": "2026-07-14T12:00:00Z",
            "stopRule": "Stop after one proposal or immediately on voice, canon, or continuity regression.",
            "authorizedBy": {"actorId": "calder-wong", "actorType": "human"},
            "authorizedAt": "2026-07-13T11:55:00Z",
        }
        value.update(overrides)
        return value

    def evaluate(self, request: dict, *, history=()):
        return evaluate_revision_pass_gate(
            self.policy,
            request,
            current_accepted_head=self.head,
            previous_decisions=history,
        )

    def test_policy_freezes_six_ordered_macro_to_micro_passes_and_digest(self):
        self.assertEqual(POLICY_SCHEMA_VERSION, self.policy["schemaVersion"])
        self.assertEqual(
            [
                "macro-architecture", "story-sequence", "scene-design",
                "beat-dynamics", "prose-shaping", "line-proof",
            ],
            [item["passId"] for item in self.policy["passOrder"]],
        )
        self.assertEqual([1, 2, 3, 4, 5, 6], [item["ordinal"] for item in self.policy["passOrder"]])
        target_types = [target for item in self.policy["passOrder"] for target in item["allowedTargetTypes"]]
        self.assertEqual(len(target_types), len(set(target_types)))
        self.assertEqual(list(CANONICAL_PASSES), self.policy["passOrder"])
        self.assertTrue(self.policy["deferralPolicy"]["neverSilentlyDiscard"])
        self.assertFalse(self.policy["exceptionPolicy"]["acceptanceAuthorityGranted"])

        changed = copy.deepcopy(self.policy)
        changed["passOrder"][0]["allowedOperations"].append("apply")
        with self.assertRaisesRegex(RevisionPassPolicyError, "drifted"):
            validate_revision_pass_policy(changed)

    def test_current_pass_is_eligible_finer_work_is_deferred_and_dangerous_work_is_blocked(self):
        suggestions = [
            self.suggestion("architecture", "Book", "architecture-proposal"),
            self.suggestion("line", "Sentence", "modular-patch", digest_character="c"),
            self.suggestion("overwrite", "Sentence", "overwrite", digest_character="d"),
        ]
        request = self.request(
            suggestions,
            operations=["architecture-proposal", "modular-patch", "overwrite"],
        )
        result = self.evaluate(request)

        self.assertEqual(
            ["eligible-proposal", "deferred", "blocked"],
            [item["status"] for item in result["decisions"]],
        )
        deferred = result["decisions"][1]
        self.assertEqual("line-proof", deferred["scheduledPassId"])
        self.assertEqual(suggestions[1], deferred["preservedSuggestion"])
        self.assertIn("suggestion-preserved", deferred["reasonCodes"])
        blocked = result["decisions"][2]
        self.assertEqual(["operation-never-authorized"], blocked["reasonCodes"])
        self.assertEqual(
            {"eligible-proposal": 1, "deferred": 1, "blocked": 1, "exception-proposal": 0},
            result["counts"],
        )
        for decision in result["decisions"]:
            authority = decision["authority"]
            self.assertTrue(authority["proposalOnly"])
            self.assertFalse(authority["acceptanceImplied"])
            self.assertFalse(authority["acceptedHeadMutationPerformed"])
            self.assertFalse(authority["manuscriptMutationPerformed"])
            self.assertEqual("not-invoked", authority["avatarParticipation"])

    def test_coarser_and_operation_cross_pass_requests_fail_closed(self):
        suggestions = [
            self.suggestion("book", "Book", "propose"),
            self.suggestion("wrong-operation", "Sentence", "architecture-proposal", digest_character="c"),
        ]
        result = self.evaluate(
            self.request(
                suggestions,
                current_pass="line-proof",
                operations=["propose", "architecture-proposal"],
            )
        )
        self.assertEqual(["blocked", "blocked"], [item["status"] for item in result["decisions"]])
        self.assertIn("coarser-pass-closed", result["decisions"][0]["reasonCodes"])
        self.assertIn("operation-outside-current-pass", result["decisions"][1]["reasonCodes"])

    def test_human_bounded_exception_allows_only_an_experiment_proposal(self):
        scene = self.suggestion("scene-trial", "Scene", "scene-proposal")
        scene["exception"] = self.exception_for(scene)
        dangerous = self.suggestion("dangerous-trial", "Scene", "apply", digest_character="c")
        dangerous["exception"] = self.exception_for(dangerous)
        result = self.evaluate(
            self.request(
                [scene, dangerous],
                operations=["scene-proposal", "apply"],
            )
        )

        trial, blocked = result["decisions"]
        self.assertEqual("exception-proposal", trial["status"])
        self.assertEqual("exception-scene-trial", trial["exceptionId"])
        self.assertIn("cross-pass-experiment", trial["reasonCodes"])
        self.assertEqual("bounded-experiment-proposal-record", trial["authority"]["disposition"])
        self.assertFalse(trial["authority"]["acceptanceImplied"])
        self.assertEqual("blocked", blocked["status"])
        self.assertEqual(["operation-never-authorized"], blocked["reasonCodes"])

        not_in_transaction = copy.deepcopy(scene)
        result = self.evaluate(self.request([not_in_transaction], operations=["propose"]))
        self.assertEqual("deferred", result["decisions"][0]["status"])
        self.assertIn("requires-future-transaction-authorization", result["decisions"][0]["reasonCodes"])

    def test_invalid_or_expired_exception_is_rejected_atomically(self):
        base = self.suggestion("scene-trial", "Scene", "scene-proposal")
        valid = self.exception_for(base)
        cases: list[tuple[str, dict]] = []

        missing_stop = copy.deepcopy(valid)
        missing_stop.pop("stopRule")
        cases.append(("closed", missing_stop))

        empty_hypothesis = copy.deepcopy(valid)
        empty_hypothesis["hypothesis"] = ""
        cases.append(("non-empty", empty_hypothesis))

        expired = copy.deepcopy(valid)
        expired["expiresAt"] = "2026-07-13T11:59:59Z"
        cases.append(("expired", expired))

        agent_actor = copy.deepcopy(valid)
        agent_actor["authorizedBy"] = {"actorId": "agent:architect", "actorType": "human"}
        cases.append(("human actor", agent_actor))

        wrong_target = copy.deepcopy(valid)
        wrong_target["boundedTarget"]["targetId"] = "another-scene"
        cases.append(("bounded", wrong_target))

        wrong_operation = copy.deepcopy(valid)
        wrong_operation["operation"] = "propose"
        cases.append(("authorize", wrong_operation))

        future_authorization = copy.deepcopy(valid)
        future_authorization["authorizedAt"] = "2026-07-13T12:01:00Z"
        cases.append(("after", future_authorization))

        for expected, exception in cases:
            with self.subTest(expected=expected):
                suggestion = copy.deepcopy(base)
                suggestion["exception"] = exception
                with self.assertRaisesRegex(RevisionPassPolicyError, expected):
                    self.evaluate(self.request([suggestion], operations=["scene-proposal"]))

    def test_stale_head_policy_and_append_tail_are_rejected(self):
        request = self.request([self.suggestion("book", "Book", "propose")], operations=["propose"])

        stale_head = {**self.head, "versionId": "version-2", "digest": "f" * 64}
        with self.assertRaisesRegex(RevisionPassPolicyError, "current accepted head"):
            evaluate_revision_pass_gate(self.policy, request, current_accepted_head=stale_head)

        stale_policy_request = copy.deepcopy(request)
        stale_policy_request["policyDigest"] = "e" * 64
        with self.assertRaisesRegex(RevisionPassPolicyError, "current pass policy"):
            self.evaluate(stale_policy_request)

        first = self.evaluate(request)
        history = first["decisions"]
        second_request = self.request(
            [self.suggestion("scene", "Scene", "propose", digest_character="c")],
            operations=["propose"],
            evaluation_id="evaluation-2",
            previous_digest=first["terminalDecisionDigest"],
        )
        second = self.evaluate(second_request, history=history)
        self.assertEqual(first["terminalDecisionDigest"], second["decisions"][0]["previousDecisionDigest"])

        stale_tail = copy.deepcopy(second_request)
        stale_tail["previousDecisionDigest"] = None
        with self.assertRaisesRegex(RevisionPassPolicyError, "current decision tail"):
            self.evaluate(stale_tail, history=history)

        changed_history = copy.deepcopy(history)
        changed_history[0]["summary"] = "Mutated prior decision"
        with self.assertRaisesRegex(RevisionPassPolicyError, "does not preserve|digest"):
            self.evaluate(second_request, history=changed_history)

    def test_result_replays_exactly_and_tampering_or_invalid_inputs_fail(self):
        suggestions = [
            self.suggestion("book", "Book", "propose"),
            self.suggestion("beat", "Beat", "modular-patch", digest_character="c"),
        ]
        request = self.request(suggestions, operations=["propose", "modular-patch"])
        first = self.evaluate(request)
        second = self.evaluate(copy.deepcopy(request))
        self.assertEqual(first, second)
        replay = replay_revision_pass_result(
            self.policy,
            request,
            first,
            current_accepted_head=self.head,
        )
        self.assertTrue(replay["ok"])
        self.assertFalse(replay["acceptedHeadMutationPerformed"])
        self.assertEqual("not-invoked", replay["avatarParticipation"])
        self.assertEqual(first["terminalDecisionDigest"], validate_revision_pass_history(first["decisions"]))

        tampered = copy.deepcopy(first)
        tampered["decisions"][1]["preservedSuggestion"]["summary"] = "Silently replaced"
        with self.assertRaises(RevisionPassPolicyError):
            validate_revision_pass_result(tampered)

        changed_request = copy.deepcopy(request)
        changed_request["suggestions"][0]["summary"] = "A different bounded proposal"
        with self.assertRaisesRegex(RevisionPassPolicyError, "exactly replay"):
            replay_revision_pass_result(
                self.policy,
                changed_request,
                first,
                current_accepted_head=self.head,
            )

        accepted = copy.deepcopy(request)
        accepted["status"] = "accepted"
        with self.assertRaisesRegex(RevisionPassPolicyError, "proposal-state"):
            self.evaluate(accepted)

        unknown = copy.deepcopy(request)
        unknown["suggestions"][0]["operation"] = "rewrite-everything"
        with self.assertRaisesRegex(RevisionPassPolicyError, "unsupported"):
            self.evaluate(unknown)

        duplicate = copy.deepcopy(request)
        duplicate["suggestions"][1]["actionId"] = duplicate["suggestions"][0]["actionId"]
        with self.assertRaisesRegex(RevisionPassPolicyError, "unique"):
            self.evaluate(duplicate)

    def test_portable_schemas_pin_closed_policy_request_decision_and_result_contracts(self):
        schemas = {
            "revision-pass-policy.schema.json": POLICY_SCHEMA_VERSION,
            "revision-pass-gate-request.schema.json": REQUEST_SCHEMA_VERSION,
            "revision-pass-decision.schema.json": DECISION_SCHEMA_VERSION,
            "revision-pass-gate-result.schema.json": RESULT_SCHEMA_VERSION,
        }
        for filename, version in schemas.items():
            with self.subTest(filename=filename):
                schema = json.loads((ROOT / "schemas" / filename).read_text())
                self.assertFalse(schema["additionalProperties"])
                self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])
        policy_schema = json.loads((ROOT / "schemas" / "revision-pass-policy.schema.json").read_text())
        self.assertEqual(6, policy_schema["properties"]["passOrder"]["minItems"])
        request_schema = json.loads((ROOT / "schemas" / "revision-pass-gate-request.schema.json").read_text())
        self.assertEqual("human", request_schema["$defs"]["exception"]["properties"]["authorizedBy"]["properties"]["actorType"]["const"])
        decision_schema = json.loads((ROOT / "schemas" / "revision-pass-decision.schema.json").read_text())
        self.assertFalse(decision_schema["properties"]["authority"]["properties"]["acceptanceImplied"]["const"])
        self.assertEqual("not-invoked", decision_schema["properties"]["authority"]["properties"]["avatarParticipation"]["const"])


if __name__ == "__main__":
    unittest.main()
