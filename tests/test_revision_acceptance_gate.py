from __future__ import annotations

import copy
import json
import re
import sqlite3
import unittest
from pathlib import Path
from typing import Any, Mapping

from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.blind_evaluation import BlindEvaluationStore
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    BranchDiffStore,
    canonical_unified_diff,
)
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.paired_card_measurement import (
    PairedCardMeasurementExecutor,
    validate_paired_card_measurement,
)
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.revision_acceptance_gate import (
    ACCEPT_OUTCOMES,
    CONTINUITY_TICKET_SCHEMA_VERSION,
    EVALUATION_AUTHORITY,
    POLICY_MEMORY_AUTHORITY,
    RevisionAcceptanceGateError,
    RevisionAcceptanceGateStore,
    StaleAcceptanceDecisionError,
    build_decision_request,
    seal_continuity_ticket,
    validate_evaluation_request,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
NOW = "2026-07-13T12:00:00Z"


def assert_schema_instance(
    testcase: unittest.TestCase,
    schema_path: Path,
    instance: Any,
) -> None:
    """Small dependency-free Draft 2020-12 subset used by these closed contracts."""

    cache: dict[Path, dict[str, Any]] = {}

    def load(path: Path) -> dict[str, Any]:
        resolved = path.resolve()
        if resolved not in cache:
            cache[resolved] = json.loads(resolved.read_text(encoding="utf-8"))
        return cache[resolved]

    def resolve(reference: str, current: Path) -> tuple[Any, Path]:
        target_name, _, fragment = reference.partition("#")
        target_path = (current.parent / target_name).resolve() if target_name else current
        node: Any = load(target_path)
        if fragment:
            for token in fragment.lstrip("/").split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                node = node[token]
        return node, target_path

    def check(value: Any, schema: Any, current: Path, pointer: str) -> None:
        if schema is False:
            raise AssertionError(f"{pointer}: schema forbids this value")
        if schema is True:
            return
        if "$ref" in schema:
            target, target_path = resolve(schema["$ref"], current)
            check(value, target, target_path, pointer)
            return
        if "oneOf" in schema:
            matches = 0
            failures = []
            for option in schema["oneOf"]:
                try:
                    check(value, option, current, pointer)
                    matches += 1
                except AssertionError as error:
                    failures.append(str(error))
            testcase.assertEqual(
                1,
                matches,
                f"{pointer}: expected exactly one oneOf match; failures={failures}",
            )
            return
        if "const" in schema:
            testcase.assertEqual(schema["const"], value, f"{pointer}: const mismatch")
        if "enum" in schema:
            testcase.assertIn(value, schema["enum"], f"{pointer}: enum mismatch")
        declared = schema.get("type")
        allowed = declared if isinstance(declared, list) else [declared] if declared else []
        if allowed:
            type_matches = {
                "object": lambda item: isinstance(item, dict),
                "array": lambda item: isinstance(item, list),
                "string": lambda item: isinstance(item, str),
                "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
                "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
                "boolean": lambda item: isinstance(item, bool),
                "null": lambda item: item is None,
            }
            testcase.assertTrue(
                any(type_matches[kind](value) for kind in allowed),
                f"{pointer}: expected type {allowed}, got {type(value).__name__}",
            )
        if isinstance(value, dict) and (declared == "object" or "properties" in schema):
            required = set(schema.get("required", []))
            testcase.assertFalse(required - set(value), f"{pointer}: missing {required-set(value)}")
            properties = schema.get("properties", {})
            if schema.get("additionalProperties") is False:
                testcase.assertFalse(
                    set(value) - set(properties),
                    f"{pointer}: unknown {set(value)-set(properties)}",
                )
            for key, child in value.items():
                if key in properties:
                    check(child, properties[key], current, f"{pointer}/{key}")
        if isinstance(value, list) and (declared == "array" or "items" in schema):
            if "minItems" in schema:
                testcase.assertGreaterEqual(len(value), schema["minItems"], pointer)
            if "maxItems" in schema:
                testcase.assertLessEqual(len(value), schema["maxItems"], pointer)
            if schema.get("uniqueItems"):
                encoded = [json.dumps(item, sort_keys=True) for item in value]
                testcase.assertEqual(len(encoded), len(set(encoded)), f"{pointer}: duplicates")
            prefix = schema.get("prefixItems", [])
            for index, child_schema in enumerate(prefix):
                if index < len(value):
                    check(value[index], child_schema, current, f"{pointer}/{index}")
            items = schema.get("items")
            start = len(prefix) if prefix else 0
            if items is False:
                testcase.assertLessEqual(len(value), len(prefix), pointer)
            elif isinstance(items, dict):
                for index in range(start, len(value)):
                    check(value[index], items, current, f"{pointer}/{index}")
        if isinstance(value, str):
            if "minLength" in schema:
                testcase.assertGreaterEqual(len(value), schema["minLength"], pointer)
            if "maxLength" in schema:
                testcase.assertLessEqual(len(value), schema["maxLength"], pointer)
            if "pattern" in schema:
                testcase.assertIsNotNone(re.search(schema["pattern"], value), pointer)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema:
                testcase.assertGreaterEqual(value, schema["minimum"], pointer)
            if "maximum" in schema:
                testcase.assertLessEqual(value, schema["maximum"], pointer)

    root = schema_path.resolve()
    check(instance, load(root), root, "$")


class RevisionAcceptanceGateTests(unittest.TestCase):
    def setUp(self) -> None:
        # Reuse the real governed-profile fixture so this domain test crosses
        # the actual profile, use-grant, and blind-profile ledgers.
        from tests.test_reader_profile_governance import ReaderProfileGovernanceTests

        self.fixture = ReaderProfileGovernanceTests(methodName="runTest")
        self.fixture.setUp()
        self.db = self.fixture.db
        self.project_id = self.fixture.project["id"]
        self.studio = StoryStudio(self.db)
        self.studio.update_constitution(
            self.project_id,
            {
                "finalAuthority": {"type": "human", "id": "human:author"},
                "voiceAndStyleInvariants": [
                    "Preserve the spare close-third voice and legible local stakes."
                ],
            },
            actor_id="human:author",
        )
        self.grant = self.fixture.store.append_use_decision(
            self.fixture.use_request(
                suffix="nrv-blind",
                decision_id="nrv-blind-grant",
                purpose="blind-evaluation",
            )
        )["decision"]
        self.candidate_text = (
            "# Chapter One\n"
            "Mara crossed the flooded square, counting each bell.\n"
            "At the third bell, she ran toward the locked observatory.\n"
        )
        self.db.connection.execute(
            """INSERT INTO story_objects(
               id,project_id,object_type,stable_key,created_at,updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (
                "story-nrv-scene-1",
                self.project_id,
                "scene",
                "nrv-chapter-one-scene",
                NOW,
                NOW,
            ),
        )
        self.db.connection.commit()
        self.artifacts = ContentArtifactStore(
            self.db, Path(self.fixture.temp.name) / "nrv-branch-artifacts"
        )
        self.branch_diffs = BranchDiffStore(self.db, self.artifacts)
        base_reference = self.artifacts.put_text(
            self.project_id,
            self.fixture.text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-baseline",
            reference_id="aref-nrv-base",
        )["reference"]
        target_reference = self.artifacts.put_text(
            self.project_id,
            self.candidate_text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-candidate",
            reference_id="aref-nrv-target",
        )["reference"]
        diff_text = canonical_unified_diff(
            self.fixture.text,
            self.candidate_text,
            base_reference["artifact"]["digest"],
            target_reference["artifact"]["digest"],
        )
        diff_reference = self.artifacts.put_text(
            self.project_id,
            diff_text,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-nrv-diff",
            attributes={
                "baseArtifactDigest": base_reference["artifact"]["digest"],
                "targetArtifactDigest": target_reference["artifact"]["digest"],
                "changeSummary": "Bounded pressure and destination revision",
            },
        )["reference"]
        self.branch_diffs.create_branch(
            self.project_id,
            "branch-nrv",
            "candidate-nrv",
            baseline_snapshot_reference_id=base_reference["referenceId"],
            expected_head_version_id=self.fixture.version["manuscriptVersionId"],
            expected_head_digest=self.fixture.version["contentDigest"],
            actor_id="human:author",
        )
        proposal = self.branch_diffs.propose_diff(
            self.project_id,
            "branch-nrv",
            "diff-nrv",
            target_snapshot_reference_id=target_reference["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=self.fixture.version["manuscriptVersionId"],
            expected_head_digest=self.fixture.version["contentDigest"],
            expected_parent_diff_id=None,
            scope=[
                {
                    "scopeId": "scope-nrv-scene",
                    "baseStartOffset": 0,
                    "baseEndOffset": len(self.fixture.text),
                    "storyObjectIds": ["story-nrv-scene-1"],
                }
            ],
            affected_story_object_ids=["story-nrv-scene-1"],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Adds bounded pressure and a destination.",
                "intent": "Test scene pressure without changing project authority.",
                "narrativeEffects": ["The beat gains a clearer destination."],
                "continuityRisks": ["The observatory must remain compatible with later facts."],
            },
            actor_id="human:author",
        )
        self.diff = proposal["diff"]
        self.candidate = {
            "manuscriptVersionId": self.diff["target"]["manuscriptVersionId"],
            "contentDigest": self.diff["target"]["manuscriptDigest"],
        }
        CardCatalog(self.db).import_csv(CATALOG, "test:revision-acceptance-gate")
        self.provider_registry = ProviderRegistry(
            config_path=Path(self.fixture.temp.name) / "nrv-providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        self.provider_registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        self.provider_registry.probe(
            "fake-test", depth="canary", model_id="fake-structured-v1"
        )
        self.card_score_plan = {
            ("primary", "baseline"): 2,
            ("primary", "candidate"): 4,
            ("sentinel", "baseline"): 2,
            ("sentinel", "candidate"): 2,
        }
        self.card_confidence = 0.9
        self.card_guardrail_risk: tuple[str, str] | None = None
        adapter = self.provider_registry.adapters["fake-test"]
        original_generate = adapter.generate_result

        def paired_card_result(request: Mapping[str, Any], model_id: str):
            result, runtime = original_generate(request, model_id)
            version_role = (
                "candidate"
                if request["baseState"]["baseVersionId"]
                == self.candidate["manuscriptVersionId"]
                else "baseline"
            )
            role = request["card"]["role"]
            score = self.card_score_plan[(role, version_role)]
            result["score"]["value"] = score
            result["score"]["anchorText"] = request["card"]["scoreAnchors"][str(score)]
            result["confidence"] = self.card_confidence
            if self.card_guardrail_risk == (role, version_role) and result["guardrailChecks"]:
                result["guardrailChecks"][0]["status"] = "risk"
                result["guardrailChecks"][0]["rationale"] = (
                    "Synthetic adversarial risk for the closed paired-Card test."
                )
            return result, runtime

        adapter.generate_result = paired_card_result
        self.paired_cards = PairedCardMeasurementExecutor(
            self.db, self.provider_registry, allow_test=True
        )
        self.blind = BlindEvaluationStore(self.db, random_bit=lambda: 0)
        self.gate = RevisionAcceptanceGateStore(
            self.db,
            branch_diffs=self.branch_diffs,
            paired_cards=self.paired_cards,
        )
        self.primary_card_id = "NAR-009"
        self.sentinel_card_id = "NAR-006"

    def tearDown(self) -> None:
        self.fixture.tearDown()

    @staticmethod
    def _participant(profile_revision_id: str, role: str) -> dict[str, Any]:
        return {
            "actorId": f"human:reader-{role}",
            "participantType": "human",
            "audienceProfileRevisionId": profile_revision_id,
            "audienceMatchRationale": (
                "I am explicitly participating in this bounded blind reading against the pinned profile."
            ),
            "executionProvenance": None,
        }

    @staticmethod
    def _evidence(packet: Mapping[str, Any], slot: str = "B") -> list[dict[str, Any]]:
        sample = next(item for item in packet["samples"] if item["slot"] == slot)
        quote = "Mara"
        start = sample["content"].index(quote)
        return [
            {
                "slot": slot,
                "quote": quote,
                "startOffset": start,
                "endOffset": start + len(quote),
                "quoteDigest": digest_text(quote),
                "sampleDigest": sample["contentDigest"],
            }
        ]

    def _sealed_session(
        self,
        role_specs: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        scope: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        session = self.blind.create_session(
            project_id=self.project_id,
            baseline_version_id=self.fixture.version["manuscriptVersionId"],
            candidate_version_id=self.candidate["manuscriptVersionId"],
            audience_profile_revision_id=self.fixture.blind_profile["revisionId"],
            scope=scope,
            actor_id="human:author",
        )
        packet = self.blind.get_packet(session["sessionId"])
        defaults: dict[str, dict[str, Any]] = {
            "primary": {
                "baseline": 2.0,
                "candidate": 3.0,
                "preferred": "candidate",
                "confidence": 0.9,
            },
            "companion": {
                "baseline": 2.0,
                "candidate": 3.0,
                "preferred": "candidate",
                "confidence": 0.9,
            },
            "sentinel": {
                "baseline": 2.0,
                "candidate": 2.5,
                "preferred": "candidate",
                "confidence": 0.9,
            },
            "holistic": {
                "baseline": 2.0,
                "candidate": 3.0,
                "preferred": "candidate",
                "confidence": 0.9,
            },
        }
        for role, patch in (role_specs or {}).items():
            defaults[role].update(patch)
        slot_for_preference = {"baseline": "A", "candidate": "B", "tie": "tie"}
        for role in ("primary", "companion", "sentinel", "holistic"):
            spec = defaults[role]
            assessments = []
            for sample in packet["samples"]:
                value = spec["baseline"] if sample["slot"] == "A" else spec["candidate"]
                assessments.append(
                    {
                        "slot": sample["slot"],
                        "sampleId": sample["sampleId"],
                        "scores": {
                            dimension: value for dimension in packet["scoreDimensions"]
                        },
                        "notes": f"Explicit blind assessment for the {role} role.",
                    }
                )
            self.blind.submit_result(
                session["sessionId"],
                role=role,
                participant=self._participant(self.fixture.blind_profile["revisionId"], role),
                preferred_sample=slot_for_preference[spec["preferred"]],
                confidence=spec["confidence"],
                assessments=assessments,
                rationale="The candidate changes pressure while the comparison remains bounded.",
                tradeoffs=["This is one attributed blind response, not audience-population truth."],
                evidence=self._evidence(packet),
            )
        self.blind.seal(session["sessionId"], actor_id="system:evaluation-sealer")
        return session

    @staticmethod
    def _ticket(
        ticket_id: str = "candidate-continuity-critical-1",
        *,
        severity: str = "critical",
        status: str = "open",
    ) -> dict[str, Any]:
        return seal_continuity_ticket(
            {
                "schemaVersion": CONTINUITY_TICKET_SCHEMA_VERSION,
                "ticketId": ticket_id,
                "sourceKind": "human-candidate-scope-finding",
                "sourceTicketId": None,
                "sourceTicketDigest": None,
                "sourceProjectionDigest": None,
                "findingClass": "contradiction",
                "severity": severity,
                "currentStatus": status,
                "summary": "The candidate contradicts an established bounded fact.",
                "truthStatus": "human-scoped-candidate-continuity-finding-not-canon",
            }
        )

    def _request(
        self,
        *,
        role_specs: Mapping[str, Mapping[str, Any]] | None = None,
        tickets: tuple[Mapping[str, Any], ...] = (),
        fail_constitution: bool = False,
        blind_scope: Mapping[str, Any] | None = None,
        change_scale: str = "local",
        actor_id: str = "system:revision-acceptance-gate",
        check_actor_id: str = "human:author",
        suffix: str = "1",
    ) -> dict[str, Any]:
        session = self._sealed_session(role_specs, scope=blind_scope)
        review = self.gate.build_human_continuity_review(
            self.project_id,
            session["sessionId"],
            review_id=f"candidate-continuity-review-{suffix}",
            tickets=tickets,
            coverage_status="complete-for-blind-candidate-scope",
            rationale="A human reviewed the entire exact blind candidate scope for continuity.",
            reviewer_actor_id="human:author",
            reviewed_at=NOW,
        )
        snapshot = self.gate.constitution_snapshot(self.project_id, captured_at=NOW)
        statuses = {
            item["constraintId"]: "pass" for item in snapshot["constraints"]
        }
        if fail_constitution:
            statuses[snapshot["constraints"][0]["constraintId"]] = "fail"
        checks = self.gate.build_constitution_checks(
            snapshot,
            statuses=statuses,
            actor_id=check_actor_id,
            checked_at=NOW,
        )
        return self.gate.prepare_evaluation_request(
            self.project_id,
            self.diff["diffId"],
            session["sessionId"],
            self.fixture.profile["profileId"],
            self.fixture.profile["revisionId"],
            review,
            checks,
            self.primary_card_id,
            self.sentinel_card_id,
            request_id=f"nrv-request-{suffix}",
            idempotency_key=f"nrv-idempotency-{suffix}",
            evaluation_id=f"nrv-evaluation-{suffix}",
            change_scale=change_scale,
            actor_id=actor_id,
            created_at=NOW,
        )

    def _append_accepting_evaluation(self, suffix: str = "1") -> dict[str, Any]:
        return self.gate.append_evaluation(self._request(suffix=suffix))["evaluation"]

    @staticmethod
    def _decision_request(
        evaluation: Mapping[str, Any],
        *,
        suffix: str,
        action: str | None = None,
        outcome: str | None = None,
        overridden_gate_ids: tuple[str, ...] = (),
        parent: Mapping[str, Any] | None = None,
        actor_id: str = "human:author",
        rationale: str = "I reviewed the exact recommendation and evidence before deciding.",
    ) -> dict[str, Any]:
        recommendation = evaluation["computedRecommendation"]
        return build_decision_request(
            request_id=f"nrv-decision-request-{suffix}",
            idempotency_key=f"nrv-decision-idempotency-{suffix}",
            decision_id=f"nrv-decision-{suffix}",
            evaluation=evaluation,
            action=action or recommendation["action"],
            outcome=outcome or recommendation["outcome"],
            rationale=rationale,
            overridden_gate_ids=overridden_gate_ids,
            expected_parent_decision_id=parent["decisionId"] if parent else None,
            expected_parent_decision_record_digest=parent["recordDigest"] if parent else None,
            actor_id=actor_id,
            created_at=NOW,
        )

    def test_primary_improvement_and_every_hard_gate_are_required_for_accept(self) -> None:
        head_before = self.studio.get_project(self.project_id)["current_manuscript_version_id"]
        version_count_before = self.db.one(
            "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
            (self.project_id,),
        )["n"]
        request = self._request()
        first = self.gate.append_evaluation(request)
        replay = self.gate.append_evaluation(request)
        evaluation = first["evaluation"]

        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(replay["idempotentReplay"])
        self.assertEqual(evaluation, replay["evaluation"])
        self.assertEqual("accept", evaluation["computedRecommendation"]["action"])
        self.assertEqual("accept", evaluation["computedRecommendation"]["outcome"])
        self.assertEqual([], evaluation["computedRecommendation"]["failedHardGateIds"])
        self.assertTrue(all(gate["hard"] and gate["status"] == "pass" for gate in evaluation["gates"]))
        primary = next(item for item in evaluation["roleMetrics"] if item["role"] == "primary")
        self.assertGreater(primary["meanDelta"], 0)
        self.assertGreater(evaluation["netRevisionValue"]["lowerBound"], 0)
        self.assertFalse(evaluation["netRevisionValue"]["cardEvidenceIncludedInScore"])
        self.assertTrue(
            evaluation["netRevisionValue"]["pairedCardMeasurementIncludedInScore"]
        )
        self.assertEqual([], evaluation["cardEvidence"])
        paired = validate_paired_card_measurement(
            evaluation["pairedCardMeasurement"]
        )
        self.assertEqual(4, paired["authority"]["providerInvocationCount"])
        self.assertTrue(paired["executor"]["candidateCapable"])
        self.assertFalse(paired["executor"]["acceptedHeadOnly"])
        self.assertEqual(
            {"primary", "sentinel"}, set(paired["cardPairs"])
        )
        for role in ("primary", "sentinel"):
            pair = paired["cardPairs"][role]
            self.assertEqual("0.2", pair["cardBinding"]["outputContractVersion"])
            self.assertEqual(
                self.candidate["manuscriptVersionId"],
                pair["candidateRun"]["manuscriptVersionId"],
            )
            self.assertEqual(
                paired["sources"]["candidate"]["excerptDigest"],
                pair["candidateRun"]["sourceValidation"]["evaluationUnitDigest"],
            )
            self.assertEqual("provider-model", pair["candidateRun"]["participantType"])
            self.assertEqual("not-invoked", pair["candidateRun"]["avatarParticipation"])
        self.assertEqual(
            "quality-band-improved",
            paired["cardPairs"]["primary"]["comparison"]["policyOutcome"],
        )
        self.assertEqual(
            "within-tolerance",
            paired["cardPairs"]["sentinel"]["comparison"]["policyOutcome"],
        )
        self.assertEqual(self.diff["diffId"], evaluation["revisionProposalBinding"]["diffId"])
        self.assertEqual(
            self.fixture.version["manuscriptVersionId"],
            evaluation["revisionProposalBinding"]["acceptedHeadVersionId"],
        )
        self.assertTrue(evaluation["versions"]["baseline"]["acceptedAtCapture"])
        self.assertFalse(evaluation["versions"]["candidate"]["acceptedAtCapture"])
        self.assertEqual(EVALUATION_AUTHORITY, evaluation["authority"])
        self.assertFalse(evaluation["computedRecommendation"]["computedRecommendationIsAcceptance"])
        self.assertEqual(
            "bounded-blind-candidate-scope-only",
            evaluation["computedRecommendation"]["recommendationScope"],
        )
        self.assertFalse(
            evaluation["computedRecommendation"]["wholeCandidateVersionAcceptanceClaimed"]
        )
        self.assertEqual(
            head_before,
            self.studio.get_project(self.project_id)["current_manuscript_version_id"],
        )
        self.assertEqual(
            version_count_before,
            self.db.one(
                "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
                (self.project_id,),
            )["n"],
        )

    def test_primary_preference_failure_never_produces_accept_recommendation(self) -> None:
        evaluation = self.gate.append_evaluation(
            self._request(
                role_specs={"primary": {"preferred": "baseline"}},
                suffix="primary-fail",
            )
        )["evaluation"]
        recommendation = evaluation["computedRecommendation"]
        self.assertIn("primary-reader-outcome", recommendation["failedHardGateIds"])
        self.assertNotEqual("accept", recommendation["action"])
        self.assertNotIn(recommendation["outcome"], ACCEPT_OUTCOMES)
        self.assertFalse(evaluation["authority"]["providerInvocationPerformed"])
        self.assertFalse(evaluation["authority"]["avatarParticipationClaimed"])

    def test_primary_and_sentinel_card_output_contract_failures_are_hard_gates(self) -> None:
        self.card_score_plan[("primary", "candidate")] = 2
        primary_evaluation = self.gate.append_evaluation(
            self._request(suffix="primary-card-repair")
        )["evaluation"]
        primary_pair = primary_evaluation["pairedCardMeasurement"]["cardPairs"]["primary"]
        self.assertFalse(primary_pair["comparison"]["passed"])
        self.assertEqual(
            "prioritized-repair", primary_pair["comparison"]["policyOutcome"]
        )
        self.assertTrue(primary_pair["comparison"]["repair"]["required"])
        self.assertIn(
            "primary-card-improvement",
            primary_evaluation["computedRecommendation"]["failedHardGateIds"],
        )
        self.assertNotEqual("accept", primary_evaluation["computedRecommendation"]["action"])

        self.card_score_plan[("primary", "candidate")] = 4
        self.card_score_plan[("sentinel", "candidate")] = 0
        sentinel_evaluation = self.gate.append_evaluation(
            self._request(suffix="sentinel-card-regression")
        )["evaluation"]
        sentinel_pair = sentinel_evaluation["pairedCardMeasurement"]["cardPairs"]["sentinel"]
        self.assertFalse(sentinel_pair["comparison"]["passed"])
        self.assertEqual(-2, sentinel_pair["comparison"]["scoreDelta"])
        self.assertEqual(
            0.5,
            sentinel_evaluation["pairedCardMeasurement"]["policy"][
                "maximumUnapprovedSentinelRegression"
            ],
        )
        self.assertIn(
            "sentinel-card-regression",
            sentinel_evaluation["computedRecommendation"]["failedHardGateIds"],
        )
        self.assertGreater(
            sentinel_evaluation["netRevisionValue"]["components"][
                "sentinelCardRegressionPenalties"
            ],
            0,
        )

    def test_candidate_capable_executor_and_current_verification_fail_closed(self) -> None:
        configured = self.gate.paired_cards
        self.gate.paired_cards = None
        with self.assertRaises(RevisionAcceptanceGateError) as unavailable:
            self._request(suffix="paired-card-executor-unavailable")
        self.assertEqual(
            "revision_acceptance_paired_card_unavailable", unavailable.exception.code
        )
        self.gate.paired_cards = configured

        request = self._request(suffix="paired-card-verification-drift")
        self.provider_registry.probes.clear()
        with self.assertRaises(RevisionAcceptanceGateError) as drifted:
            self.gate.append_evaluation(request)
        self.assertEqual(
            "revision_acceptance_paired_card_invalid", drifted.exception.code
        )
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS n FROM net_revision_value_evaluations WHERE evaluation_id=?",
                (request["evaluationId"],),
            )["n"],
        )

    def test_paired_card_tampering_fails_before_append(self) -> None:
        request = self._request(suffix="paired-card-tamper")
        tampered = copy.deepcopy(request)
        tampered["pairedCardMeasurement"]["cardPairs"]["primary"]["candidateRun"][
            "evidence"
        ][0]["quote"] = "fabricated Card evidence"
        with self.assertRaises(RevisionAcceptanceGateError) as invalid:
            validate_evaluation_request(tampered)
        self.assertEqual("revision_acceptance_paired_card_invalid", invalid.exception.code)

    def test_sentinel_continuity_and_constitution_failures_are_hard_gates(self) -> None:
        evaluation = self.gate.append_evaluation(
            self._request(
                role_specs={
                    "sentinel": {
                        "baseline": 3.0,
                        "candidate": 1.0,
                        "preferred": "baseline",
                    }
                },
                tickets=(self._ticket(),),
                fail_constitution=True,
                suffix="three-hard-fails",
            )
        )["evaluation"]
        failed = set(evaluation["computedRecommendation"]["failedHardGateIds"])
        self.assertTrue(
            {"sentinel-regression", "continuity", "project-constitution"}.issubset(failed)
        )
        self.assertNotEqual("accept", evaluation["computedRecommendation"]["action"])
        self.assertEqual("escalate-scope", evaluation["computedRecommendation"]["outcome"])
        self.assertGreater(
            evaluation["netRevisionValue"]["components"]["continuityPenalties"], 0
        )

    def test_unsealed_stale_open_and_fabricated_participation_inputs_fail_closed(self) -> None:
        unsealed = self.blind.create_session(
            project_id=self.project_id,
            baseline_version_id=self.fixture.version["manuscriptVersionId"],
            candidate_version_id=self.candidate["manuscriptVersionId"],
            audience_profile_revision_id=self.fixture.blind_profile["revisionId"],
            actor_id="human:author",
        )
        with self.assertRaises(RevisionAcceptanceGateError) as missing_seal:
            self.gate.build_human_continuity_review(
                self.project_id,
                unsealed["sessionId"],
                coverage_status="complete-for-blind-candidate-scope",
                rationale="This cannot establish a sealed comparison.",
            )
        self.assertEqual("revision_acceptance_blind_session_unsealed", missing_seal.exception.code)

        request = self._request(suffix="stale-constitution")
        opened = copy.deepcopy(request)
        opened["unexpected"] = True
        with self.assertRaises(RevisionAcceptanceGateError) as open_surface:
            validate_evaluation_request(opened)
        self.assertEqual("revision_acceptance_input_invalid", open_surface.exception.code)

        self.studio.update_constitution(
            self.project_id,
            {"newInvariant": "Do not erase the third bell."},
            actor_id="human:author",
        )
        with self.assertRaises(RevisionAcceptanceGateError) as stale:
            self.gate.append_evaluation(request)
        self.assertEqual("revision_acceptance_constitution_stale", stale.exception.code)

        with self.assertRaises(RevisionAcceptanceGateError) as avatar:
            self._request(actor_id="avatar:invented-reviewer", suffix="avatar")
        self.assertEqual("revision_acceptance_participation_claim_forbidden", avatar.exception.code)

    def test_proposal_scope_head_and_explicit_final_authority_fail_closed(self) -> None:
        snapshot = self.gate.constitution_snapshot(self.project_id, captured_at=NOW)
        with self.assertRaises(RevisionAcceptanceGateError) as implicit_pass:
            self.gate.build_constitution_checks(
                snapshot,
                statuses={},
                actor_id="human:author",
                checked_at=NOW,
            )
        self.assertEqual(
            "revision_acceptance_constitution_coverage_incomplete",
            implicit_pass.exception.code,
        )
        sealed = self._sealed_session()
        with self.assertRaises(RevisionAcceptanceGateError) as implicit_continuity:
            self.gate.build_human_continuity_review(
                self.project_id,
                sealed["sessionId"],
                rationale="Coverage cannot be inferred from this rationale.",
            )
        self.assertEqual(
            "revision_acceptance_continuity_coverage_required",
            implicit_continuity.exception.code,
        )

        self.studio.update_constitution(
            self.project_id,
            {"finalAuthority": {"type": "human", "id": "system:not-a-human"}},
            actor_id="human:author",
        )
        with self.assertRaises(RevisionAcceptanceGateError) as false_human:
            self._request(suffix="false-human-authority")
        self.assertEqual(
            "revision_acceptance_final_authority_required", false_human.exception.code
        )
        self.studio.update_constitution(
            self.project_id,
            {"finalAuthority": {"type": "human", "id": "human:author"}},
            actor_id="human:author",
        )

        with self.assertRaises(RevisionAcceptanceGateError) as delegated:
            self._request(
                check_actor_id="human:delegate",
                suffix="unauthorized-constitution-checks",
            )
        self.assertEqual("revision_acceptance_final_authority_required", delegated.exception.code)

        baseline_end = self.fixture.text.index("At the third bell")
        candidate_end = self.candidate_text.index("At the third bell")
        with self.assertRaises(RevisionAcceptanceGateError) as incomplete_scope:
            self._request(
                blind_scope={
                    "label": "Only the first changed sentence",
                    "baseline": {"startOffset": 0, "endOffset": baseline_end},
                    "candidate": {"startOffset": 0, "endOffset": candidate_end},
                },
                suffix="incomplete-changed-span-scope",
            )
        self.assertEqual("revision_acceptance_scope_incomplete", incomplete_scope.exception.code)

        request = self._request(suffix="accepted-head-drift")
        self.studio.ingest_text(
            self.project_id,
            self.fixture.text + "A new accepted-head line.\n",
            actor_id="human:author",
            change_summary="Advance accepted head before NRV append",
        )
        with self.assertRaises(RevisionAcceptanceGateError) as stale_head:
            self.gate.append_evaluation(request)
        self.assertEqual("revision_acceptance_accepted_head_stale", stale_head.exception.code)

    def test_human_decision_is_separate_and_override_appends_exact_policy_memory(self) -> None:
        evaluation = self._append_accepting_evaluation()
        with self.assertRaises(RevisionAcceptanceGateError) as mismatch:
            self.gate.append_decision(
                self._decision_request(
                    evaluation,
                    suffix="mismatch",
                    action="reject",
                    outcome="reject-and-roll-back",
                )
            )
        self.assertEqual("revision_acceptance_override_required", mismatch.exception.code)
        with self.assertRaises(RevisionAcceptanceGateError) as provider:
            self._decision_request(
                evaluation,
                suffix="provider",
                actor_id="provider:writer",
            )
        self.assertEqual("revision_acceptance_human_authority_required", provider.exception.code)
        with self.assertRaises(RevisionAcceptanceGateError) as delegate:
            self.gate.append_decision(
                self._decision_request(
                    evaluation,
                    suffix="human-delegate",
                    actor_id="human:delegate",
                )
            )
        self.assertEqual("revision_acceptance_final_authority_required", delegate.exception.code)

        with self.assertRaises(RevisionAcceptanceGateError) as passed_gate_override:
            self.gate.append_decision(
                self._decision_request(
                    evaluation,
                    suffix="passed-gate-override",
                    action="override",
                    outcome="accept",
                    overridden_gate_ids=("primary-reader-outcome",),
                )
            )
        self.assertEqual(
            "revision_acceptance_override_scope_invalid",
            passed_gate_override.exception.code,
        )

        normal_request = self._decision_request(evaluation, suffix="normal")
        normal = self.gate.append_decision(normal_request)["decision"]
        self.assertTrue(self.gate.append_decision(normal_request)["idempotentReplay"])
        rationale = (
            "Reject this otherwise positive candidate because the named release window requires "
            "a shorter chapter; retain this bounded exception for later policy review."
        )
        result = self.gate.append_decision(
            self._decision_request(
                evaluation,
                suffix="override-reject",
                action="override",
                outcome="reject-and-roll-back",
                parent=normal,
                rationale=rationale,
            )
        )
        memory = result["policyMemoryCandidate"]
        self.assertEqual(rationale, memory["rationale"])
        self.assertEqual("human-decision-not-general-policy", memory["truthStatus"])
        self.assertEqual("candidate-unreviewed", memory["promotionStatus"])
        self.assertEqual(POLICY_MEMORY_AUTHORITY, memory["authority"])
        self.assertFalse(memory["authority"]["candidateIsActivePolicy"])
        projection = self.gate.list_policy_memory(self.project_id)
        self.assertEqual(1, projection["count"])
        self.assertEqual(0, projection["activePolicyChanges"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE acceptance_policy_memory_candidates SET created_at=created_at"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM acceptance_policy_memory_candidates")

    def test_accepting_override_must_name_every_failed_hard_gate(self) -> None:
        evaluation = self.gate.append_evaluation(
            self._request(
                role_specs={"primary": {"preferred": "baseline"}},
                tickets=(self._ticket(),),
                suffix="override-failed-gates",
            )
        )["evaluation"]
        failed = tuple(evaluation["computedRecommendation"]["failedHardGateIds"])
        self.assertGreaterEqual(len(failed), 2)
        with self.assertRaises(RevisionAcceptanceGateError) as incomplete:
            self.gate.append_decision(
                self._decision_request(
                    evaluation,
                    suffix="override-incomplete",
                    action="override",
                    outcome="accept",
                    overridden_gate_ids=(failed[0],),
                )
            )
        self.assertEqual("revision_acceptance_override_scope_invalid", incomplete.exception.code)
        result = self.gate.append_decision(
            self._decision_request(
                evaluation,
                suffix="override-complete",
                action="override",
                outcome="accept",
                overridden_gate_ids=failed,
                rationale=(
                    "I knowingly bypass every named failed gate for this exact candidate only; "
                    "this is not permission to weaken the general acceptance policy."
                ),
            )
        )
        self.assertEqual(list(failed), result["decision"]["overriddenGateIds"])
        self.assertIsNotNone(result["policyMemoryCandidate"])

    def test_append_only_parent_concurrency_and_replay_survive_later_use_revocation(self) -> None:
        evaluation = self._append_accepting_evaluation()
        decision = self.gate.append_decision(
            self._decision_request(evaluation, suffix="concurrency-first")
        )["decision"]
        with self.assertRaises(StaleAcceptanceDecisionError):
            self.gate.append_decision(
                self._decision_request(evaluation, suffix="concurrency-stale")
            )

        self.fixture.store.append_use_decision(
            self.fixture.use_request(
                suffix="nrv-blind-revoke",
                decision_id="nrv-blind-revoke",
                purpose="blind-evaluation",
                decision_type="revoke",
                parent_decision=self.grant,
                revokes=self.grant,
            )
        )
        self.studio.ingest_text(
            self.project_id,
            self.fixture.text + "The accepted manuscript later advances.\n",
            actor_id="human:author",
            change_summary="Advance head after the historical NRV decision",
        )
        self.provider_registry.probes.clear()
        replay = self.gate.replay(self.project_id, evaluation["evaluationId"])
        recovery = self.gate.recover(self.project_id)
        self.assertTrue(replay["deterministic"])
        self.assertEqual(decision["decisionId"], replay["effectiveDecisionId"])
        self.assertEqual(1, recovery["evaluationCount"])
        self.assertFalse(recovery["repairRequired"])
        self.assertEqual(0, replay["ledgerRowsChanged"])
        self.assertFalse(replay["acceptedHeadMutationPerformed"])

        for table in ("net_revision_value_evaluations", "net_revision_value_decisions"):
            with self.subTest(table=table, operation="update"):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.db.connection.execute(f"UPDATE {table} SET created_at=created_at")
            with self.subTest(table=table, operation="delete"):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.db.connection.execute(f"DELETE FROM {table}")

    def test_all_acceptance_schemas_parse_resolve_and_close_every_object(self) -> None:
        schemas = sorted((ROOT / "schemas").glob("net-revision-value*.schema.json"))
        schemas.append(ROOT / "schemas" / "paired-card-measurement.schema.json")
        self.assertEqual(9, len(schemas))
        for path in schemas:
            document = json.loads(path.read_text(encoding="utf-8"))
            stack: list[tuple[Any, str]] = [(document, "$")]
            while stack:
                value, pointer = stack.pop()
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(
                            False,
                            value.get("additionalProperties"),
                            f"open object at {path.name}:{pointer}",
                        )
                    reference = value.get("$ref")
                    if isinstance(reference, str) and not reference.startswith(
                        ("#", "http://", "https://")
                    ):
                        target = path.parent / reference.split("#", 1)[0]
                        self.assertTrue(target.exists(), f"missing {reference} from {path.name}")
                    stack.extend((child, f"{pointer}/{key}") for key, child in value.items())
                elif isinstance(value, list):
                    stack.extend((child, f"{pointer}/{index}") for index, child in enumerate(value))

        evaluation_request = self._request(suffix="schema-instances")
        evaluation = self.gate.append_evaluation(evaluation_request)["evaluation"]
        decision_request = self._decision_request(
            evaluation,
            suffix="schema-instances",
            action="override",
            outcome="reject-and-roll-back",
            rationale="Preserve an exact bounded exception as unreviewed policy memory.",
        )
        decision_result = self.gate.append_decision(decision_request)
        instances = {
            "paired-card-measurement.schema.json": evaluation[
                "pairedCardMeasurement"
            ],
            "net-revision-value-evaluation-request.schema.json": evaluation_request,
            "net-revision-value-evaluation.schema.json": evaluation,
            "net-revision-value-decision-request.schema.json": decision_request,
            "net-revision-value-decision.schema.json": decision_result["decision"],
            "net-revision-value-policy-memory-candidate.schema.json": decision_result[
                "policyMemoryCandidate"
            ],
            "net-revision-value-replay.schema.json": self.gate.replay(
                self.project_id, evaluation["evaluationId"]
            ),
            "net-revision-value-recovery.schema.json": self.gate.recover(self.project_id),
        }
        for filename, instance in instances.items():
            with self.subTest(schema_instance=filename):
                assert_schema_instance(testcase=self, schema_path=ROOT / "schemas" / filename, instance=instance)


if __name__ == "__main__":
    unittest.main()
