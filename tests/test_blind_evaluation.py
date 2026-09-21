from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.blind_evaluation import (
    BLINDING_POLICY,
    PROFILE_SCHEMA_VERSION,
    PROVIDER_PARTICIPANT_VERIFICATION_VERSION,
    BlindEvaluationError,
    BlindEvaluationStore,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.blind_evaluation_surfaces import (
    create_blind_session_from_request,
    create_reader_profile_from_request,
    seal_blind_session_from_request,
    submit_blind_result_from_request,
)
from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    BranchDiffStore,
    canonical_unified_diff,
)
from hapa_wisdom_studio.db import utc_now


class BlindEvaluationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Blind Revision", actor_id="human:author")
        self.baseline = self.studio.ingest_text(
            self.project["id"],
            "# Chapter One\nMara crossed the square. The clock struck three.\n",
            actor_id="human:author",
            change_summary="Baseline",
        )
        self.candidate = self.studio.ingest_text(
            self.project["id"],
            "# Chapter One\nMara crossed the flooded square. The clock struck three.\n",
            actor_id="provider:writer",
            branch_name="proposal-secret-branch",
            change_summary="Advocate's preferred rewrite",
        )
        self.store = BlindEvaluationStore(self.db, random_bit=lambda: 1)
        self.profile = self.store.create_profile(
            self.project["id"],
            self.profile_payload(),
            reason="Pin the intended suspense reader before evaluation.",
            actor_id="human:author",
        )

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def profile_payload() -> dict:
        return {
            "schemaVersion": PROFILE_SCHEMA_VERSION,
            "name": "Character-led suspense reader",
            "description": "Reads for momentum without sacrificing a spare narrative voice.",
            "audienceSignals": ["adult suspense", "character-led"],
            "intendedReaderExperience": ["curiosity", "mounting unease"],
            "genreExpectations": ["clear local stakes", "earned escalation"],
            "sensitivities": ["avoid flattening ambiguity"],
            "priorities": [
                {"id": "momentum", "label": "Forward momentum", "weight": 1.0},
                {"id": "voice", "label": "Voice preservation", "weight": 0.9},
            ],
        }

    def create_session(self, **overrides: object) -> dict:
        options = {
            "project_id": self.project["id"],
            "baseline_version_id": self.baseline["manuscriptVersionId"],
            "candidate_version_id": self.candidate["manuscriptVersionId"],
            "audience_profile_revision_id": self.profile["revisionId"],
            "actor_id": "human:author",
        }
        options.update(overrides)
        return self.store.create_session(**options)

    @staticmethod
    def participant(profile_revision_id: str, actor_id: str = "human:reader-1") -> dict:
        return {
            "actorId": actor_id,
            "participantType": "human",
            "audienceProfileRevisionId": profile_revision_id,
            "audienceMatchRationale": "I regularly read the named genre and am evaluating against the pinned profile.",
            "executionProvenance": None,
        }

    @staticmethod
    def assessments(packet: dict, *, a: float = 2, b: float = 3) -> list[dict]:
        result = []
        for sample, score in zip(packet["samples"], (a, b)):
            result.append(
                {
                    "slot": sample["slot"],
                    "sampleId": sample["sampleId"],
                    "scores": {dimension: score for dimension in packet["scoreDimensions"]},
                    "notes": f"Blind sample {sample['slot']} assessment.",
                }
            )
        return result

    @staticmethod
    def evidence(packet: dict, slot: str = "A") -> list[dict]:
        sample = next(item for item in packet["samples"] if item["slot"] == slot)
        quote = "Mara crossed"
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

    def submit(self, session_id: str, role: str, *, actor_id: str, preferred: str = "A") -> dict:
        packet = self.store.get_packet(session_id)
        return self.store.submit_result(
            session_id,
            role=role,
            participant=self.participant(self.profile["revisionId"], actor_id),
            preferred_sample=preferred,
            confidence=0.8,
            assessments=self.assessments(packet),
            rationale="One sample improves spatial pressure while retaining the sentence rhythm.",
            tradeoffs=["The added adjective makes the image more explicit."],
            evidence=self.evidence(packet),
        )

    def test_packet_hides_version_labels_branch_and_advocate_preference(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        encoded = json.dumps(packet, sort_keys=True)
        self.assertNotIn(self.baseline["manuscriptVersionId"], encoded)
        self.assertNotIn(self.candidate["manuscriptVersionId"], encoded)
        self.assertNotIn("proposal-secret-branch", encoded)
        self.assertNotIn("Advocate's preferred rewrite", encoded)
        self.assertNotIn("baselineVersion", encoded)
        self.assertNotIn("candidateVersion", encoded)
        self.assertEqual(packet["blinding"], BLINDING_POLICY)
        self.assertEqual([item["slot"] for item in packet["samples"]], ["A", "B"])
        self.assertNotEqual(packet["samples"][0]["contentDigest"], packet["samples"][1]["contentDigest"])

    def test_randomized_mapping_is_revealed_only_after_four_roles(self) -> None:
        session = self.create_session()
        session_id = session["sessionId"]
        for index, role in enumerate(("primary", "companion", "sentinel"), start=1):
            self.submit(session_id, role, actor_id=f"human:reader-{index}")
        with self.assertRaisesRegex(BlindEvaluationError, "holistic"):
            self.store.seal(session_id)
        self.submit(session_id, "holistic", actor_id="human:reader-4")
        seal = self.store.seal(session_id)
        self.assertEqual(seal["revealedMapping"]["A"]["versionRole"], "candidate")
        self.assertEqual(
            seal["revealedMapping"]["A"]["manuscriptVersionId"],
            self.candidate["manuscriptVersionId"],
        )
        self.assertEqual(seal["voteCounts"], {"baseline": 0, "candidate": 4, "tie": 0, "abstain": 0})
        self.assertEqual(seal["outcome"], "candidate-preferred")
        self.assertFalse(seal["authority"]["acceptedHeadMutationPerformed"])

    def test_exact_evidence_grounding_rejects_fabricated_quote(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        evidence = self.evidence(packet)
        evidence[0]["quote"] = "Mara flew"
        evidence[0]["quoteDigest"] = digest_text("Mara flew")
        with self.assertRaisesRegex(BlindEvaluationError, "exact blind-sample anchor"):
            self.store.submit_result(
                session["sessionId"],
                role="primary",
                participant=self.participant(self.profile["revisionId"]),
                preferred_sample="A",
                confidence=0.7,
                assessments=self.assessments(packet),
                rationale="The claimed image is unsupported.",
                tradeoffs=[],
                evidence=evidence,
            )
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM blind_evaluation_results")["n"], 0)

    def test_role_result_is_append_only_and_unique(self) -> None:
        session = self.create_session()
        result = self.submit(session["sessionId"], "primary", actor_id="human:reader-1")
        with self.assertRaisesRegex(BlindEvaluationError, "already has"):
            self.submit(session["sessionId"], "primary", actor_id="human:reader-2")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE blind_evaluation_results SET role='companion' WHERE id=?",
                (result["resultId"],),
            )

    def test_seal_does_not_change_accepted_head_or_create_manuscript(self) -> None:
        session = self.create_session()
        before = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        version_count = self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"]
        preferences = {"primary": "A", "companion": "B", "sentinel": "B", "holistic": "tie"}
        for index, (role, preferred) in enumerate(preferences.items(), start=1):
            self.submit(session["sessionId"], role, actor_id=f"human:reader-{index}", preferred=preferred)
        seal = self.store.seal(session["sessionId"])
        after = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        self.assertEqual(before, after)
        self.assertEqual(version_count, self.db.one("SELECT COUNT(*) AS n FROM manuscript_versions")["n"])
        self.assertIn(seal["outcome"], {"candidate-preferred", "baseline-preferred", "no-consensus", "tie"})
        self.assertIn("human must separately accept", seal["interpretation"])

    def test_abstention_is_preserved_without_forcing_a_preference(self) -> None:
        session = self.create_session()
        for index, role in enumerate(("primary", "companion", "sentinel", "holistic"), start=1):
            self.submit(
                session["sessionId"],
                role,
                actor_id=f"human:abstaining-reader-{index}",
                preferred="abstain",
            )
        seal = self.store.seal(session["sessionId"])
        self.assertEqual(4, seal["voteCounts"]["abstain"])
        self.assertEqual("insufficient-judgment", seal["outcome"])
        self.assertTrue(all(item["preferredVersionRole"] == "abstain" for item in seal["roleOutcomes"]))
        self.assertFalse(seal["authority"]["acceptedHeadMutationPerformed"])

    def test_profile_revisions_keep_history_and_reject_stale_parent(self) -> None:
        payload = self.profile_payload()
        payload["description"] = "A revised, still audience-specific description."
        revised = self.store.revise_profile(
            self.project["id"],
            self.profile["profileId"],
            self.profile["revisionId"],
            payload,
            reason="Clarify the profile without altering prior evaluations.",
        )
        self.assertEqual(revised["revisionNumber"], 2)
        self.assertIsNotNone(self.store.get_profile_revision(self.profile["revisionId"]))
        projected = self.store.get_profile(
            self.project["id"], self.profile["profileId"], include_history=True
        )
        self.assertEqual(projected["currentRevisionId"], revised["revisionId"])
        self.assertEqual(len(projected["history"]), 2)
        self.assertEqual(len(self.store.list_profiles(self.project["id"])), 1)
        with self.assertRaisesRegex(BlindEvaluationError, "no longer current"):
            self.store.revise_profile(
                self.project["id"],
                self.profile["profileId"],
                self.profile["revisionId"],
                payload,
                reason="Stale retry",
            )

    def test_reader_profile_requires_explicit_human_authority(self) -> None:
        with self.assertRaisesRegex(BlindEvaluationError, "explicit human actor"):
            self.store.create_profile(
                self.project["id"],
                self.profile_payload(),
                reason="A model cannot silently define the audience.",
                actor_id="provider:reader",
            )

    def test_audience_profile_is_pinned_for_every_participant(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        participant = self.participant("reader-profile-rev-wrong")
        with self.assertRaisesRegex(BlindEvaluationError, "pinned reader profile"):
            self.store.submit_result(
                session["sessionId"],
                role="primary",
                participant=participant,
                preferred_sample="A",
                confidence=0.5,
                assessments=self.assessments(packet),
                rationale="Mismatched profile must fail closed.",
                tradeoffs=[],
                evidence=[],
            )

    def test_provider_participant_requires_verified_provenance(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        participant = {
            "actorId": "provider:reader",
            "participantType": "provider-model",
            "audienceProfileRevisionId": self.profile["revisionId"],
            "audienceMatchRationale": "Configured as the pinned audience reader.",
            "executionProvenance": {
                "providerId": "ollama-local",
                "providerVersion": "0.24.0",
                "modelId": "qwen3.5:27b",
                "modelVersion": "27b",
                "invocationId": "invocation-reader-1",
                "verificationStatus": "unverified",
            },
        }
        with self.assertRaisesRegex(BlindEvaluationError, "verified execution"):
            self.store.submit_result(
                session["sessionId"],
                role="primary",
                participant=participant,
                preferred_sample="A",
                confidence=0.5,
                assessments=self.assessments(packet),
                rationale="Unverified execution cannot be represented as participation.",
                tradeoffs=[],
                evidence=[],
            )

    def test_typed_verified_provider_provenance_fails_without_trusted_verifier(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        participant = {
            "actorId": "provider:reader",
            "participantType": "provider-model",
            "audienceProfileRevisionId": self.profile["revisionId"],
            "audienceMatchRationale": "Configured as the pinned audience reader.",
            "executionProvenance": {
                "providerId": "ollama-local",
                "providerVersion": "0.24.0",
                "modelId": "qwen3.5:27b",
                "modelVersion": "27b",
                "invocationId": "invocation-reader-typed",
                "verificationStatus": "verified",
            },
        }
        with self.assertRaisesRegex(BlindEvaluationError, "trusted sealed blind-reader"):
            self.store.submit_result(
                session["sessionId"],
                role="primary",
                participant=participant,
                preferred_sample="A",
                confidence=0.5,
                assessments=self.assessments(packet),
                rationale="Typed provenance is not trusted execution evidence.",
                tradeoffs=[],
                evidence=self.evidence(packet),
            )
        self.assertEqual(
            self.db.one("SELECT COUNT(*) AS n FROM blind_evaluation_results")["n"],
            0,
        )

    def test_injected_verifier_requires_exact_sealed_blind_reader_binding(self) -> None:
        def verifier(context: dict) -> dict:
            provenance = context["participant"]["executionProvenance"]
            return {
                "schemaVersion": PROVIDER_PARTICIPANT_VERIFICATION_VERSION,
                "verified": True,
                "sealed": True,
                "purpose": "blind-reader-evaluation",
                "projectId": context["projectId"],
                "sessionId": context["sessionId"],
                "role": context["role"],
                "invocationId": provenance["invocationId"],
                "providerId": provenance["providerId"],
                "modelId": provenance["modelId"],
            }

        trusted = BlindEvaluationStore(
            self.db,
            random_bit=lambda: 1,
            provider_participant_verifier=verifier,
        )
        session = trusted.create_session(
            self.project["id"],
            self.baseline["manuscriptVersionId"],
            self.candidate["manuscriptVersionId"],
            self.profile["revisionId"],
            actor_id="human:author",
        )
        packet = trusted.get_packet(session["sessionId"])
        participant = {
            "actorId": "provider:reader",
            "participantType": "provider-model",
            "audienceProfileRevisionId": self.profile["revisionId"],
            "audienceMatchRationale": "The sealed invocation used the pinned audience profile.",
            "executionProvenance": {
                "providerId": "ollama-local",
                "providerVersion": "0.24.0",
                "modelId": "qwen3.5:27b",
                "modelVersion": "27b",
                "invocationId": "invocation-reader-sealed",
                "verificationStatus": "verified",
            },
        }
        result = trusted.submit_result(
            session["sessionId"],
            role="primary",
            participant=participant,
            preferred_sample="A",
            confidence=0.7,
            assessments=self.assessments(packet),
            rationale="Trusted execution binding is exact and sealed.",
            tradeoffs=[],
            evidence=self.evidence(packet),
        )
        self.assertEqual("provider-model", result["participant"]["participantType"])
        self.assertEqual(
            "invocation-reader-sealed",
            result["participant"]["executionProvenance"]["invocationId"],
        )

    def test_candidate_creator_cannot_certify_own_rewrite(self) -> None:
        session = self.create_session()
        packet = self.store.get_packet(session["sessionId"])
        with self.assertRaisesRegex(BlindEvaluationError, "cannot submit its own"):
            self.store.submit_result(
                session["sessionId"],
                role="primary",
                participant=self.participant(self.profile["revisionId"], "provider:writer"),
                preferred_sample="A",
                confidence=0.9,
                assessments=self.assessments(packet),
                rationale="Self-certification must fail closed.",
                tradeoffs=[],
                evidence=[],
            )

    def test_novel_scale_sessions_require_bounded_scope(self) -> None:
        huge = "A" * 120_001
        baseline = self.studio.ingest_text(self.project["id"], huge, actor_id="human:author")
        candidate = self.studio.ingest_text(self.project["id"], huge[:-1] + "B", actor_id="provider:writer")
        with self.assertRaisesRegex(BlindEvaluationError, "explicit bounded scope"):
            self.store.create_session(
                self.project["id"],
                baseline["manuscriptVersionId"],
                candidate["manuscriptVersionId"],
                self.profile["revisionId"],
            )
        session = self.store.create_session(
            self.project["id"],
            baseline["manuscriptVersionId"],
            candidate["manuscriptVersionId"],
            self.profile["revisionId"],
            scope={
                "label": "Changed tail",
                "baseline": {"startOffset": 119_990, "endOffset": 120_001},
                "candidate": {"startOffset": 119_990, "endOffset": 120_001},
            },
        )
        self.assertEqual(session["scopeLabel"], "Changed tail")

    def test_inert_branch_candidate_can_be_evaluated_before_human_acceptance(self) -> None:
        project = self.studio.create_project("Pre-acceptance Blind Gate", actor_id="human:author")
        base_text = "# Chapter One\nMara waits at the sealed gate.\n"
        target_text = "# Chapter One\nMara waits at the sealed gate until dawn.\n"
        base = self.studio.ingest_text(project["id"], base_text, actor_id="human:author")
        now = utc_now()
        self.db.connection.execute(
            """INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("story-preaccept-scene", project["id"], "scene", "preaccept-scene", now, now),
        )
        self.db.connection.commit()
        artifacts = ContentArtifactStore(self.db, Path(self.temp.name) / "branch-artifacts")
        branch_store = BranchDiffStore(self.db, artifacts)
        base_ref = artifacts.put_text(
            project["id"], base_text,
            artifact_kind="manuscript-snapshot", media_type="text/markdown",
            owner_type="project", owner_id=project["id"], relation="branch-baseline",
            reference_id="aref-preaccept-base",
        )["reference"]
        target_ref = artifacts.put_text(
            project["id"], target_text,
            artifact_kind="manuscript-snapshot", media_type="text/markdown",
            owner_type="project", owner_id=project["id"], relation="branch-candidate",
            reference_id="aref-preaccept-target",
        )["reference"]
        diff_text = canonical_unified_diff(
            base_text, target_text, base_ref["artifact"]["digest"], target_ref["artifact"]["digest"]
        )
        diff_ref = artifacts.put_text(
            project["id"], diff_text,
            artifact_kind="manuscript-diff", media_type="text/x-diff",
            owner_type="project", owner_id=project["id"], relation="branch-diff",
            reference_id="aref-preaccept-diff",
            attributes={
                "baseArtifactDigest": base_ref["artifact"]["digest"],
                "targetArtifactDigest": target_ref["artifact"]["digest"],
                "changeSummary": "Bounded pre-acceptance variant.",
            },
        )["reference"]
        branch_store.create_branch(
            project["id"], "branch-preaccept", "preaccept",
            baseline_snapshot_reference_id=base_ref["referenceId"],
            expected_head_version_id=base["manuscriptVersionId"],
            expected_head_digest=base["contentDigest"],
            actor_id="provider:writer",
        )
        proposal = branch_store.propose_diff(
            project["id"], "branch-preaccept", "diff-preaccept",
            target_snapshot_reference_id=target_ref["referenceId"],
            diff_reference_id=diff_ref["referenceId"],
            expected_head_version_id=base["manuscriptVersionId"],
            expected_head_digest=base["contentDigest"],
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": "scope-preaccept",
                "baseStartOffset": 0,
                "baseEndOffset": len(base_text),
                "storyObjectIds": ["story-preaccept-scene"],
            }],
            affected_story_object_ids=["story-preaccept-scene"],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Adds a deadline to the waiting beat.",
                "intent": "Test local temporal pressure without changing the outcome.",
                "narrativeEffects": ["The beat gains a visible deadline."],
                "continuityRisks": ["Later time references may need review."],
            },
            actor_id="provider:writer",
        )
        candidate_id = proposal["diff"]["target"]["manuscriptVersionId"]
        candidate = self.db.one("SELECT accepted FROM manuscript_versions WHERE id=?", (candidate_id,))
        self.assertEqual(candidate["accepted"], 0)
        self.assertEqual(
            self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project["id"],))["current_manuscript_version_id"],
            base["manuscriptVersionId"],
        )
        profile = self.store.create_profile(
            project["id"], self.profile_payload(),
            reason="Pin audience before reviewing the inert branch candidate.",
            actor_id="human:author",
        )
        session = self.store.create_session(
            project["id"], base["manuscriptVersionId"], candidate_id, profile["revisionId"],
            actor_id="human:author",
        )
        packet = self.store.get_packet(session["sessionId"])
        encoded = json.dumps(packet, sort_keys=True)
        self.assertNotIn(base["manuscriptVersionId"], encoded)
        self.assertNotIn(candidate_id, encoded)
        self.assertEqual(session["state"], "collecting")

    def test_replay_verifies_mapping_samples_results_and_seal(self) -> None:
        session = self.create_session()
        for index, role in enumerate(("primary", "companion", "sentinel", "holistic"), start=1):
            self.submit(session["sessionId"], role, actor_id=f"human:reader-{index}")
        self.store.seal(session["sessionId"])
        replay = self.store.replay(session["sessionId"])
        self.assertTrue(replay["healthy"])
        self.assertTrue(all(item["passed"] for item in replay["observations"]))
        self.assertFalse(replay["authority"]["acceptedHeadMutationPerformed"])

    def test_state_is_derived_without_updating_session(self) -> None:
        session = self.create_session()
        self.assertEqual(session["state"], "collecting")
        for index, role in enumerate(("primary", "companion", "sentinel", "holistic"), start=1):
            self.submit(session["sessionId"], role, actor_id=f"human:reader-{index}")
        ready = self.store.get_session(session["sessionId"])
        self.assertEqual(ready["state"], "ready-to-seal")
        self.assertEqual(ready["missingRoles"], [])
        self.store.seal(session["sessionId"])
        sealed = self.store.get_session(session["sessionId"])
        self.assertEqual(sealed["state"], "sealed")
        self.assertEqual(len(self.store.list_sessions(self.project["id"])), 1)

    def test_closed_surface_requests_cover_profile_session_result_and_seal(self) -> None:
        profile = create_reader_profile_from_request(
            self.store,
            self.project["id"],
            {
                "profile": self.profile_payload(),
                "reason": "Second pinned audience profile.",
                "actorId": "human:author",
            },
        )
        session = create_blind_session_from_request(
            self.store,
            self.project["id"],
            {
                "baselineVersionId": self.baseline["manuscriptVersionId"],
                "candidateVersionId": self.candidate["manuscriptVersionId"],
                "audienceProfileRevisionId": profile["revisionId"],
                "scope": None,
                "actorId": "human:author",
            },
        )
        packet = self.store.get_packet(session["sessionId"])
        for index, role in enumerate(("primary", "companion", "sentinel", "holistic"), start=1):
            participant = self.participant(profile["revisionId"], f"human:surface-reader-{index}")
            submit_blind_result_from_request(
                self.store,
                session["sessionId"],
                {
                    "role": role,
                    "participant": participant,
                    "preferredSample": "A",
                    "confidence": 0.7,
                    "assessments": self.assessments(packet),
                    "rationale": "Closed request preserves the blind role contract.",
                    "tradeoffs": [],
                    "evidence": self.evidence(packet),
                },
            )
        seal = seal_blind_session_from_request(
            self.store,
            session["sessionId"],
            {"actorId": "system:evaluation-sealer"},
        )
        self.assertEqual(seal["voteCounts"]["candidate"], 4)
        with self.assertRaisesRegex(BlindEvaluationError, "closed schema"):
            create_reader_profile_from_request(
                self.store,
                self.project["id"],
                {
                    "profile": self.profile_payload(),
                    "reason": "Unknown fields fail closed.",
                    "actorId": "human:author",
                    "unexpected": True,
                },
            )


if __name__ == "__main__":
    unittest.main()
