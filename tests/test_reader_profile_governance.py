from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from hapa_wisdom_studio.blind_evaluation import (
    PROFILE_SCHEMA_VERSION as BLIND_PROFILE_SCHEMA_VERSION,
    BlindEvaluationStore,
)
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.genre_contract import SOURCE_BINDING_SCHEMA_VERSION
from hapa_wisdom_studio.reader_effects import (
    ReaderEffectStore,
    build_audience_profile_request,
)
from hapa_wisdom_studio.reader_profile_governance import (
    BLIND_BINDING_SCHEMA_VERSION,
    CALIBRATION_AUTHORITY,
    CALIBRATION_EVIDENCE_SCHEMA_VERSION,
    CALIBRATION_PROVENANCE_SCHEMA_VERSION,
    CALIBRATION_SCHEMA_VERSION,
    CALIBRATION_TRUTH_BY_BASIS,
    EXPECTED_OUTCOME_SCHEMA_VERSION,
    NON_STEREOTYPING_CONSTRAINTS,
    OBSERVED_OUTCOME_SCHEMA_VERSION,
    PREFERENCE_SCHEMA_VERSION,
    PREFERENCE_TRUTH_BY_BASIS,
    PROFILE_AUTHORITY,
    PROFILE_SCHEMA_VERSION,
    RECOVERY_SCHEMA_VERSION,
    REPLAY_SCHEMA_VERSION,
    USE_AUTHORITY,
    USE_PROOF_SCHEMA_VERSION,
    ReaderProfileGovernanceError,
    ReaderProfileGovernanceStore,
    StaleCalibrationCaseError,
    StaleReaderProfileGovernanceError,
    build_calibration_request,
    build_profile_request,
    build_use_decision_request,
    seal_calibration_evidence,
    validate_calibration_request,
    validate_explicit_preference,
    validate_profile_request,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-07-13T12:00:00Z"


def digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def reseal_request(request: Mapping[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(dict(request))
    result.pop("requestDigest", None)
    result["requestDigest"] = digest_text(json_dump(result))
    return result


class ReaderProfileGovernanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "reader-profile-governance.sqlite3")
        studio = StoryStudio(self.db)
        self.project = studio.create_project(
            "Governed Reader Profile", actor_id="human:author"
        )
        self.text = (
            "# Chapter One\n"
            "Mara crossed the square slowly, counting each bell.\n"
            "At the third bell, she ran.\n"
        )
        self.version = studio.ingest_text(
            self.project["id"], self.text, actor_id="human:author"
        )
        self.other_project = studio.create_project(
            "Other Governed Profile", actor_id="human:author"
        )
        self.other_version = studio.ingest_text(
            self.other_project["id"], self.text, actor_id="human:author"
        )

        self.reader_effects = ReaderEffectStore(self.db)
        self.base_profile = self.reader_effects.append_audience_profile(
            build_audience_profile_request(
                request_id="base-profile-request-1",
                idempotency_key="base-profile-idempotency-1",
                profile_id="base-audience-profile-1",
                revision_id="base-audience-profile-revision-1",
                project_id=self.project["id"],
                expected_parent_revision_id=None,
                expected_parent_record_digest=None,
                name="Explicit bounded reader context",
                description="A proposal for collecting an attributed scene response.",
                profile_basis="author-defined",
                audience_signals=["Can report an interpretation in their own words."],
                reading_contexts=["One uninterrupted scene read."],
                relevant_experience=["No demographic assumptions."],
                access_needs=["Selectable text."],
                interpretive_frames=["Genre promise and sentence rhythm."],
                limitations=["Not representative audience truth."],
                actor_id="human:author",
                created_at=NOW,
            )
        )["profile"]

        blind_store = BlindEvaluationStore(self.db)
        self.blind_profile = blind_store.create_profile(
            self.project["id"],
            {
                "schemaVersion": BLIND_PROFILE_SCHEMA_VERSION,
                "name": "Pinned suspense close reader",
                "description": "Reads blind samples for pressure and voice.",
                "audienceSignals": ["explicit suspense reading context"],
                "intendedReaderExperience": ["curiosity", "mounting pressure"],
                "genreExpectations": ["legible local stakes"],
                "sensitivities": ["preserve ambiguity"],
                "priorities": [
                    {"id": "voice", "label": "Voice preservation", "weight": 1.0}
                ],
            },
            reason="Provide an optional exact blind-evaluation consumer binding.",
            actor_id="human:author",
        )
        self.blind_binding = {
            "schemaVersion": BLIND_BINDING_SCHEMA_VERSION,
            "profileId": self.blind_profile["profileId"],
            "revisionId": self.blind_profile["revisionId"],
            "payloadDigest": self.blind_profile["payloadDigest"],
        }
        self.store = ReaderProfileGovernanceStore(self.db)
        self.profile = self.store.append_profile(self.profile_request())["profile"]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def preference(
        preference_id: str,
        statement: str,
        *,
        basis: str = "human-self-described",
        source_actor: str = "human:reader-1",
    ) -> dict[str, Any]:
        source = f"Explicit source statement: {statement}"
        return {
            "schemaVersion": PREFERENCE_SCHEMA_VERSION,
            "preferenceId": preference_id,
            "statement": statement,
            "applicabilityContext": "This named project and reading task only.",
            "basis": basis,
            "truthStatus": PREFERENCE_TRUTH_BY_BASIS[basis],
            "sourceActorId": source_actor,
            "sourceStatement": source,
            "sourceStatementDigest": digest_text(source),
            "limitations": [
                "One explicit statement does not represent a demographic or audience population."
            ],
        }

    def profile_request(
        self,
        *,
        suffix: str = "1",
        profile_id: str = "governed-reader-profile-1",
        revision_id: str | None = None,
        project_id: str | None = None,
        base_profile: dict[str, Any] | None = None,
        blind_binding: dict[str, Any] | None | object = ...,
        parent_revision_id: str | None = None,
        parent_record_digest: str | None = None,
        actor_id: str = "human:author",
    ) -> dict[str, Any]:
        base_profile = base_profile or self.base_profile
        resolved_blind = self.blind_binding if blind_binding is ... else blind_binding
        return build_profile_request(
            request_id=f"governance-profile-request-{suffix}",
            idempotency_key=f"governance-profile-idempotency-{suffix}",
            profile_id=profile_id,
            revision_id=revision_id or f"governed-reader-profile-revision-{suffix}",
            project_id=project_id or self.project["id"],
            base_audience_profile_id=base_profile["profileId"],
            base_audience_profile_revision_id=base_profile["revisionId"],
            base_audience_profile_record_digest=base_profile["recordDigest"],
            blind_evaluation_profile_binding=resolved_blind,
            expected_parent_revision_id=parent_revision_id,
            expected_parent_record_digest=parent_record_digest,
            name="Explicit genre and cadence profile",
            description="Records only attributed or author-defined preferences with bounded context.",
            genre_preferences=[
                self.preference(
                    "genre-literary-suspense",
                    "Literary suspense with ambiguous motives.",
                    basis="author-defined-project-goal",
                    source_actor="human:author",
                )
            ],
            cadence_preferences=[
                self.preference(
                    "cadence-short-action",
                    "Short clauses at moments of decisive action.",
                )
            ],
            other_preferences=[
                self.preference(
                    "narrative-ambiguity",
                    "Consequences may remain partially unresolved.",
                )
            ],
            limitations=[
                "This revision is a proposal until a human grants an exact project use."
            ],
            actor_id=actor_id,
            created_at=NOW,
        )

    def use_request(
        self,
        *,
        suffix: str,
        decision_id: str,
        purpose: str = "reader-effect-analysis",
        decision_type: str = "grant",
        profile: dict[str, Any] | None = None,
        parent_decision: dict[str, Any] | None = None,
        revokes: dict[str, Any] | None = None,
        actor_id: str = "human:author",
    ) -> dict[str, Any]:
        profile = profile or self.profile
        return build_use_decision_request(
            request_id=f"use-request-{suffix}",
            idempotency_key=f"use-idempotency-{suffix}",
            decision_id=decision_id,
            project_id=self.project["id"],
            profile_id=profile["profileId"],
            profile_revision_id=profile["revisionId"],
            profile_record_digest=profile["recordDigest"],
            purpose=purpose,
            decision_type=decision_type,
            expected_parent_decision_id=(
                parent_decision["decisionId"] if parent_decision else None
            ),
            expected_parent_decision_record_digest=(
                parent_decision["recordDigest"] if parent_decision else None
            ),
            decision_statement=(
                "I explicitly revoke this exact profile use."
                if decision_type == "revoke"
                else "I explicitly approve this exact profile revision for the named purpose."
            ),
            revokes_grant_decision_id=revokes["decisionId"] if revokes else None,
            revokes_grant_decision_record_digest=(
                revokes["recordDigest"] if revokes else None
            ),
            actor_id=actor_id,
            created_at=NOW,
        )

    def calibration_evidence(
        self,
        *,
        evidence_id: str = "calibration-evidence-1",
        quote: str = "Mara crossed the square slowly",
        source_quote: str | None = None,
        project_id: str | None = None,
        version: dict[str, Any] | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        text = text or self.text
        version = version or self.version
        source_quote = source_quote or quote
        start = text.index(source_quote)
        return seal_calibration_evidence(
            {
                "schemaVersion": CALIBRATION_EVIDENCE_SCHEMA_VERSION,
                "evidenceId": evidence_id,
                "sourceBinding": {
                    "schemaVersion": SOURCE_BINDING_SCHEMA_VERSION,
                    "sourceType": "manuscript-version",
                    "projectId": project_id or self.project["id"],
                    "manuscriptVersionId": version["manuscriptVersionId"],
                    "manuscriptDigest": version["contentDigest"],
                    "startOffset": start,
                    "endOffset": start + len(quote),
                    "quote": quote,
                    "quoteDigest": digest_text(quote),
                },
            }
        )

    def calibration_request(
        self,
        *,
        suffix: str = "1",
        case_id: str | None = None,
        profile: dict[str, Any] | None = None,
        previous_case: dict[str, Any] | None = None,
        supersedes: dict[str, Any] | None = None,
        preference_ids: list[str] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        basis: str = "human-self-report",
        participant_type: str = "human",
        participant_actor: str = "human:reader-1",
        truth_status: str | None = None,
        actor_id: str = "human:researcher",
    ) -> dict[str, Any]:
        profile = profile or self.profile
        statement = "The first sentence felt measured; the short final clause accelerated."
        return build_calibration_request(
            request_id=f"calibration-request-{suffix}",
            idempotency_key=f"calibration-idempotency-{suffix}",
            case_id=case_id or f"calibration-case-{suffix}",
            project_id=self.project["id"],
            profile_id=profile["profileId"],
            profile_revision_id=profile["revisionId"],
            profile_record_digest=profile["recordDigest"],
            expected_previous_case_id=(
                previous_case["caseId"] if previous_case else None
            ),
            expected_previous_case_record_digest=(
                previous_case["recordDigest"] if previous_case else None
            ),
            supersedes_case_id=supersedes["caseId"] if supersedes else None,
            supersedes_case_record_digest=(
                supersedes["recordDigest"] if supersedes else None
            ),
            case_kind="cadence-response",
            preference_ids=preference_ids or ["cadence-short-action"],
            prompt="Describe how the sentence rhythm changes across the excerpt.",
            evidence=evidence or [self.calibration_evidence()],
            expected_outcome={
                "schemaVersion": EXPECTED_OUTCOME_SCHEMA_VERSION,
                "statement": "The reader reports measured setup followed by acceleration.",
                "truthStatus": "human-authored-calibration-expectation-not-reader-fact",
                "actorId": "human:author",
            },
            observed_outcome={
                "schemaVersion": OBSERVED_OUTCOME_SCHEMA_VERSION,
                "statement": statement,
                "statementDigest": digest_text(statement),
                "relationToExpectation": "matched",
                "confidence": 0.8,
                "uncertaintyReasons": ["One attributed response to one excerpt."],
                "limitations": ["Not representative audience truth."],
                "truthStatus": truth_status or CALIBRATION_TRUTH_BY_BASIS[basis],
            },
            provenance={
                "schemaVersion": CALIBRATION_PROVENANCE_SCHEMA_VERSION,
                "participantType": participant_type,
                "actorId": participant_actor,
                "basis": basis,
                "method": "Verbatim bounded reading response.",
                "observedAt": NOW,
                "responseRecordId": f"calibration-response-{suffix}",
            },
            actor_id=actor_id,
            created_at=NOW,
        )

    def test_profile_records_explicit_genre_cadence_and_preferences_without_stereotypes(self) -> None:
        self.assertEqual(PROFILE_SCHEMA_VERSION, self.profile["schemaVersion"])
        self.assertEqual(
            ["genre-literary-suspense"],
            [item["preferenceId"] for item in self.profile["genrePreferences"]],
        )
        self.assertEqual(
            ["cadence-short-action"],
            [item["preferenceId"] for item in self.profile["cadencePreferences"]],
        )
        self.assertEqual(NON_STEREOTYPING_CONSTRAINTS, self.profile["nonStereotypingConstraints"])
        self.assertEqual(PROFILE_AUTHORITY, self.profile["authority"])
        self.assertFalse(self.profile["authority"]["projectUseApproved"])
        self.assertIn(
            "not-representative-audience-truth",
            self.profile["cadencePreferences"][0]["truthStatus"],
        )

        wrong_truth = self.preference("wrong-truth", "A claimed preference.")
        wrong_truth["truthStatus"] = "representative-audience-truth"
        with self.assertRaises(ReaderProfileGovernanceError) as truth:
            validate_explicit_preference(wrong_truth)
        self.assertEqual(
            "reader_profile_preference_overclaim_forbidden", truth.exception.code
        )

        provider_source = self.preference(
            "provider-source", "A model-authored supposed preference.", source_actor="provider:model"
        )
        with self.assertRaises(ReaderProfileGovernanceError) as provider:
            validate_explicit_preference(provider_source)
        self.assertEqual("reader_profile_human_action_required", provider.exception.code)

        escaped = self.profile_request(suffix="escaped")
        escaped["protectedTraits"] = {"race": "inferred"}
        escaped = reseal_request(escaped)
        with self.assertRaises(ReaderProfileGovernanceError) as closed:
            validate_profile_request(escaped)
        self.assertIn("protectedTraits", closed.exception.details["unsupportedFields"])

        with self.assertRaises(ReaderProfileGovernanceError) as avatar:
            self.profile_request(suffix="avatar", actor_id="avatar:reader")
        self.assertEqual("reader_profile_human_action_required", avatar.exception.code)

    def test_exact_base_and_blind_bindings_with_append_only_profile_versions(self) -> None:
        self.assertEqual(
            self.base_profile["revisionId"], self.profile["baseAudienceProfileRevisionId"]
        )
        self.assertEqual(self.blind_binding, self.profile["blindEvaluationProfileBinding"])

        second_request = self.profile_request(
            suffix="2",
            revision_id="governed-reader-profile-revision-2",
            parent_revision_id=self.profile["revisionId"],
            parent_record_digest=self.profile["recordDigest"],
        )
        second = self.store.append_profile(second_request)["profile"]
        self.assertEqual(2, second["sequence"])
        self.assertTrue(self.store.append_profile(second_request)["idempotentReplay"])
        self.assertEqual(
            2,
            self.store.profile_history(
                self.project["id"], self.profile["profileId"]
            )["count"],
        )
        with self.assertRaises(StaleReaderProfileGovernanceError):
            self.store.append_profile(
                self.profile_request(
                    suffix="stale",
                    parent_revision_id=self.profile["revisionId"],
                    parent_record_digest=self.profile["recordDigest"],
                )
            )

        stale_base = copy.deepcopy(self.base_profile)
        stale_base["recordDigest"] = "0" * 64
        with self.assertRaises(ReaderProfileGovernanceError) as base_digest:
            self.store.append_profile(
                self.profile_request(
                    suffix="base-digest",
                    profile_id="profile-base-digest",
                    base_profile=stale_base,
                )
            )
        self.assertEqual(
            "reader_profile_governance_digest_drift", base_digest.exception.code
        )

        stale_blind = copy.deepcopy(self.blind_binding)
        stale_blind["payloadDigest"] = "0" * 64
        with self.assertRaises(ReaderProfileGovernanceError) as blind_digest:
            self.store.append_profile(
                self.profile_request(
                    suffix="blind-digest",
                    profile_id="profile-blind-digest",
                    blind_binding=stale_blind,
                )
            )
        self.assertEqual(
            "reader_profile_governance_digest_drift", blind_digest.exception.code
        )

        with self.assertRaises(ReaderProfileGovernanceError) as cross_project:
            self.store.append_profile(
                self.profile_request(
                    suffix="cross-project",
                    profile_id="profile-cross-project",
                    project_id=self.other_project["id"],
                )
            )
        self.assertEqual(
            "reader_profile_governance_base_profile_invalid",
            cross_project.exception.code,
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE reader_profile_governance_revisions SET actor_id='human:tamper' WHERE revision_id=?",
                (self.profile["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM reader_profile_governance_profiles WHERE id=?",
                (self.profile["profileId"],),
            )
        self.db.connection.rollback()

    def test_explicit_human_grants_and_revocations_control_project_use(self) -> None:
        with self.assertRaises(ReaderProfileGovernanceError) as unapproved:
            self.store.require_project_use(
                self.project["id"],
                self.profile["profileId"],
                self.profile["revisionId"],
                "reader-effect-analysis",
            )
        self.assertEqual("reader_profile_use_not_approved", unapproved.exception.code)

        with self.assertRaises(ReaderProfileGovernanceError) as provider:
            self.use_request(
                suffix="provider",
                decision_id="provider-grant",
                actor_id="provider:model",
            )
        self.assertEqual("reader_profile_human_action_required", provider.exception.code)

        grant_request = self.use_request(suffix="grant", decision_id="grant-1")
        grant = self.store.append_use_decision(grant_request)["decision"]
        self.assertTrue(self.store.append_use_decision(grant_request)["idempotentReplay"])
        proof = self.store.require_project_use(
            self.project["id"],
            self.profile["profileId"],
            self.profile["revisionId"],
            "reader-effect-analysis",
        )
        self.assertEqual(USE_PROOF_SCHEMA_VERSION, proof["schemaVersion"])
        self.assertTrue(proof["approved"])
        self.assertEqual(grant["decisionId"], proof["grantDecisionId"])
        self.assertEqual("human:author", proof["humanActorId"])
        self.assertEqual(USE_AUTHORITY, proof["authority"])

        revoke = self.store.append_use_decision(
            self.use_request(
                suffix="revoke",
                decision_id="revoke-1",
                decision_type="revoke",
                parent_decision=grant,
                revokes=grant,
            )
        )["decision"]
        self.assertEqual("revoked-for-exact-purpose", revoke["decisionState"])
        with self.assertRaises(ReaderProfileGovernanceError) as revoked:
            self.store.require_project_use(
                self.project["id"],
                self.profile["profileId"],
                self.profile["revisionId"],
                "reader-effect-analysis",
            )
        self.assertEqual("reader_profile_use_not_approved", revoked.exception.code)
        self.assertEqual(2, self.store.list_use_decisions(self.project["id"], self.profile["profileId"])["count"])

    def test_use_grants_are_exact_to_revision_purpose_and_blind_binding(self) -> None:
        grant = self.store.append_use_decision(
            self.use_request(suffix="reader-effect", decision_id="grant-reader-effect")
        )["decision"]
        with self.assertRaises(ReaderProfileGovernanceError):
            self.store.require_project_use(
                self.project["id"],
                self.profile["profileId"],
                self.profile["revisionId"],
                "rewrite-review",
            )

        unbound = self.store.append_profile(
            self.profile_request(
                suffix="unbound",
                profile_id="profile-without-blind-binding",
                blind_binding=None,
            )
        )["profile"]
        with self.assertRaises(ReaderProfileGovernanceError) as blind:
            self.store.append_use_decision(
                self.use_request(
                    suffix="blind-unbound",
                    decision_id="grant-blind-unbound",
                    purpose="blind-evaluation",
                    profile=unbound,
                )
            )
        self.assertEqual("reader_profile_blind_binding_required", blind.exception.code)

        second = self.store.append_profile(
            self.profile_request(
                suffix="purpose-revision-2",
                revision_id="profile-purpose-revision-1",
                parent_revision_id=self.profile["revisionId"],
                parent_record_digest=self.profile["recordDigest"],
            )
        )["profile"]
        self.assertNotEqual(second["revisionId"], grant["profileRevisionId"])
        with self.assertRaises(ReaderProfileGovernanceError):
            self.store.require_project_use(
                self.project["id"],
                second["profileId"],
                second["revisionId"],
                "reader-effect-analysis",
            )

    def test_calibration_requires_exact_evidence_preferences_and_human_provenance(self) -> None:
        case = self.store.append_calibration_case(self.calibration_request())["case"]
        self.assertEqual(CALIBRATION_SCHEMA_VERSION, case["schemaVersion"])
        self.assertEqual(["cadence-short-action"], case["preferenceIds"])
        self.assertIn("not-representative-audience-truth", case["observedOutcome"]["truthStatus"])
        self.assertEqual(CALIBRATION_AUTHORITY, case["authority"])
        self.assertFalse(case["authority"]["providerParticipationAllowed"])

        with self.assertRaises(ReaderProfileGovernanceError) as provider:
            self.calibration_request(
                suffix="provider",
                participant_type="provider-model",
                participant_actor="provider:model",
            )
        self.assertEqual("reader_profile_calibration_human_required", provider.exception.code)

        with self.assertRaises(ReaderProfileGovernanceError) as truth:
            self.calibration_request(
                suffix="truth",
                truth_status="representative-audience-truth",
            )
        self.assertEqual(
            "reader_profile_calibration_overclaim_forbidden", truth.exception.code
        )

        with self.assertRaises(ReaderProfileGovernanceError) as preference:
            self.store.append_calibration_case(
                self.calibration_request(
                    suffix="unknown-preference",
                    case_id="case-unknown-preference",
                    preference_ids=["unknown-preference"],
                    previous_case=case,
                )
            )
        self.assertEqual(
            "reader_profile_calibration_preference_unknown", preference.exception.code
        )

        fabricated = self.calibration_evidence(
            evidence_id="fabricated-evidence",
            quote="Mara crossed a square slowly",
            source_quote="Mara crossed the square slowly",
        )
        with self.assertRaises(ReaderProfileGovernanceError) as evidence:
            self.store.append_calibration_case(
                self.calibration_request(
                    suffix="fabricated",
                    case_id="case-fabricated",
                    evidence=[fabricated],
                    previous_case=case,
                )
            )
        self.assertEqual(
            "reader_profile_calibration_evidence_invalid", evidence.exception.code
        )

    def test_calibration_corrections_append_and_retain_prior_cases(self) -> None:
        first_request = self.calibration_request(suffix="first", case_id="case-first")
        first = self.store.append_calibration_case(first_request)["case"]
        self.assertTrue(self.store.append_calibration_case(first_request)["idempotentReplay"])
        correction = self.store.append_calibration_case(
            self.calibration_request(
                suffix="correction",
                case_id="case-correction",
                previous_case=first,
                supersedes=first,
            )
        )["case"]
        listed = self.store.list_calibration_cases(
            self.project["id"], self.profile["profileId"]
        )
        self.assertEqual(2, listed["count"])
        self.assertEqual(["case-correction"], listed["effectiveCaseIds"])
        self.assertEqual("case-first", correction["supersedesCaseId"])

        with self.assertRaises(StaleCalibrationCaseError):
            self.store.append_calibration_case(
                self.calibration_request(
                    suffix="stale",
                    case_id="case-stale",
                    previous_case=first,
                )
            )
        with self.assertRaises(ReaderProfileGovernanceError) as duplicate_correction:
            self.store.append_calibration_case(
                self.calibration_request(
                    suffix="double-correction",
                    case_id="case-double-correction",
                    previous_case=correction,
                    supersedes=first,
                )
            )
        self.assertEqual(
            "reader_profile_calibration_supersession_invalid",
            duplicate_correction.exception.code,
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE reader_profile_calibration_cases SET actor_id='human:tamper' WHERE case_id=?",
                (first["caseId"],),
            )
        self.db.connection.rollback()

    def test_replay_recovery_and_governance_never_mutate_story_authority(self) -> None:
        head_before = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        versions_before = self.db.one(
            "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
            (self.project["id"],),
        )["n"]
        grant = self.store.append_use_decision(
            self.use_request(suffix="replay-grant", decision_id="replay-grant")
        )["decision"]
        case = self.store.append_calibration_case(
            self.calibration_request(suffix="replay-case", case_id="replay-case")
        )["case"]
        replay = self.store.replay_profile(
            self.project["id"], self.profile["profileId"]
        )
        self.assertEqual(REPLAY_SCHEMA_VERSION, replay["schemaVersion"])
        self.assertTrue(replay["healthy"])
        self.assertTrue(replay["readOnly"])
        self.assertEqual(1, replay["useDecisionCount"])
        self.assertEqual(1, replay["calibrationCaseCount"])
        self.assertEqual(grant["decisionId"], replay["activeGrants"][0]["grantDecisionId"])
        self.assertEqual(case["caseId"], replay["calibrationCases"][0]["caseId"])

        recovery = self.store.recover(self.project["id"])
        self.assertEqual(RECOVERY_SCHEMA_VERSION, recovery["schemaVersion"])
        self.assertTrue(recovery["healthy"])
        self.assertTrue(recovery["readOnly"])
        self.assertEqual(1, recovery["activeGrantCount"])
        self.assertEqual(
            head_before,
            self.db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )["current_manuscript_version_id"],
        )
        self.assertEqual(
            versions_before,
            self.db.one(
                "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
                (self.project["id"],),
            )["n"],
        )
        events = self.db.all(
            "SELECT payload_json FROM events WHERE event_type LIKE 'reader-profile-governance.%'"
        )
        self.assertGreaterEqual(len(events), 3)
        for event in events:
            payload = json.loads(event["payload_json"])
            self.assertFalse(payload["canonMutationPerformed"])
            self.assertFalse(payload["manuscriptMutationPerformed"])
            self.assertFalse(payload["acceptedHeadMutationPerformed"])

    def test_closed_schemas_and_dedicated_doc_publish_governance_boundaries(self) -> None:
        schema_paths = sorted(
            list((ROOT / "schemas").glob("reader-profile-governance*.json"))
            + list((ROOT / "schemas").glob("reader-profile-use-*.json"))
            + list((ROOT / "schemas").glob("reader-profile-calibration-*.json"))
        )
        self.assertEqual(9, len(schema_paths))

        def assert_closed(node: Any, path: str) -> None:
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(False, node.get("additionalProperties"), path)
                for key, child in node.items():
                    assert_closed(child, f"{path}/{key}")
            elif isinstance(node, list):
                for index, child in enumerate(node):
                    assert_closed(child, f"{path}/{index}")

        constants: set[str] = set()
        for schema_path in schema_paths:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema", schema["$schema"]
            )
            assert_closed(schema, schema_path.name)
            constants.update(
                value["const"]
                for value in schema.get("properties", {}).values()
                if isinstance(value, dict)
                and "const" in value
                and isinstance(value["const"], str)
            )
        self.assertIn(PROFILE_SCHEMA_VERSION, constants)
        self.assertIn(USE_PROOF_SCHEMA_VERSION, constants)
        self.assertIn(RECOVERY_SCHEMA_VERSION, constants)

        guide = (ROOT / "docs" / "READER_PROFILE_GOVERNANCE.md").read_text(
            encoding="utf-8"
        )
        guide = guide.lower()
        for phrase in (
            "explicit human grant",
            "genre and cadence preferences",
            "representative audience truth",
            "protected traits",
            "append-only calibration cases",
            "provider and avatar actors are rejected",
            "exact blind-evaluation profile revision",
            "no canon",
        ):
            self.assertIn(phrase, guide)


if __name__ == "__main__":
    unittest.main()
