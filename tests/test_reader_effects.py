from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.genre_contract import (
    EXPECTATION_SCHEMA_VERSION,
    GENRE_SCHEMA_VERSION,
    SOURCE_BINDING_SCHEMA_VERSION,
    GenreContractStore,
    build_append_request as build_genre_contract_request,
)
from hapa_wisdom_studio.reader_effects import (
    ANALYSIS_AUTHORITY,
    ANALYSIS_REPLAY_SCHEMA_VERSION,
    ANALYSIS_SCHEMA_VERSION,
    EFFECT_KINDS,
    EVIDENCE_SCHEMA_VERSION,
    OBSERVATION_SCHEMA_VERSION,
    PARTICIPANT_SCHEMA_VERSION,
    PROFILE_AUTHORITY,
    PROFILE_REPLAY_SCHEMA_VERSION,
    PROVIDER_ATTESTATION_SCHEMA_VERSION,
    RECOVERY_SCHEMA_VERSION,
    TARGET_SCHEMA_VERSION,
    TRUTH_STATUS_BY_BASIS,
    UNCERTAINTY_SCHEMA_VERSION,
    ReaderEffectError,
    ReaderEffectStore,
    StaleAudienceProfileError,
    StaleReaderEffectError,
    build_analysis_request,
    build_audience_profile_request,
    seal_reader_effect_evidence,
    validate_audience_profile_request,
    validate_observation,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-07-13T12:00:00Z"


def digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def reseal_request(request: Mapping[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(dict(request))
    result.pop("requestDigest", None)
    result["requestDigest"] = hashlib.sha256(
        json_dump(result).encode("utf-8")
    ).hexdigest()
    return result


class ReaderEffectStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "reader-effects.sqlite3")
        studio = StoryStudio(self.db)
        self.project = studio.create_project("Reader Effects", actor_id="human:author")
        self.text = (
            "# Chapter One\n"
            "Mara left the lantern burning beside the sealed door.\n"
            "At dawn, she gave the key to Ivo and walked into the rain.\n"
        )
        self.version = studio.ingest_text(
            self.project["id"],
            self.text,
            actor_id="human:author",
            change_summary="Reader-effect baseline",
        )
        self.revised_text = self.text + "Ivo waited until the lantern went dark.\n"
        self.revised_version = studio.ingest_text(
            self.project["id"],
            self.revised_text,
            actor_id="human:author",
            change_summary="Later immutable version",
        )
        self.other_project = studio.create_project(
            "Other Reader Effects", actor_id="human:author"
        )
        self.other_version = studio.ingest_text(
            self.other_project["id"], self.text, actor_id="human:author"
        )

        genre_request = build_genre_contract_request(
            request_id="genre-request-1",
            idempotency_key="genre-idem-1",
            contract_id="genre-contract-1",
            revision_id="genre-contract-revision-1",
            project_id=self.project["id"],
            manuscript_version_id=self.version["manuscriptVersionId"],
            manuscript_digest=self.version["contentDigest"],
            expected_parent_revision_id=None,
            expected_parent_record_digest=None,
            label="Literary suspense reader-effect contract",
            genres={
                "primary": {
                    "schemaVersion": GENRE_SCHEMA_VERSION,
                    "genreId": "literary-suspense",
                    "label": "Literary suspense",
                },
                "secondary": [],
                "blendRationale": "The scene uses suspense while centering an ambiguous relationship change.",
            },
            reader_expectations=[
                {
                    "schemaVersion": EXPECTATION_SCHEMA_VERSION,
                    "expectationId": "expectation-1",
                    "category": "structural",
                    "statement": "The scene makes its focal change legible.",
                    "importance": "core",
                    "treatment": "unknown",
                    "rationale": "This is an explicit comparison frame, not an automatic rule.",
                    "evidenceState": "insufficient-evidence",
                    "evidenceIds": [],
                    "evidenceGap": "This fixture does not claim independent genre research.",
                }
            ],
            dangers=[],
            intentional_subversions=[],
            evidence=[],
            actor_id="human:author",
            created_at=NOW,
        )
        self.genre = GenreContractStore(self.db).append(genre_request)["contract"]
        self.store = ReaderEffectStore(self.db)
        self.profile = self.store.append_audience_profile(self.profile_request())["profile"]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def profile_request(
        self,
        *,
        suffix: str = "1",
        profile_id: str = "audience-profile-1",
        revision_id: str | None = None,
        project_id: str | None = None,
        parent_revision_id: str | None = None,
        parent_record_digest: str | None = None,
        description: str = "Readers invited to track the handoff of responsibility.",
    ) -> dict[str, Any]:
        return build_audience_profile_request(
            request_id=f"profile-request-{suffix}",
            idempotency_key=f"profile-idempotency-{suffix}",
            profile_id=profile_id,
            revision_id=revision_id or f"audience-profile-revision-{suffix}",
            project_id=project_id or self.project["id"],
            expected_parent_revision_id=parent_revision_id,
            expected_parent_record_digest=parent_record_digest,
            name="Explicit close-reading cohort",
            description=description,
            profile_basis="author-defined",
            audience_signals=["Can report their interpretation in their own words."],
            reading_contexts=["One uninterrupted scene read."],
            relevant_experience=["No assumed genre expertise."],
            access_needs=["The excerpt is available as selectable text."],
            interpretive_frames=["Responsibility and trust."],
            limitations=[
                "This profile is a proposal, not a prediction of individual preference.",
                "Membership does not establish any reader's internal state.",
            ],
            actor_id="human:author",
            created_at=NOW,
        )

    def source_binding(
        self,
        quote: str,
        *,
        source_quote: str | None = None,
        project_id: str | None = None,
        version: dict[str, Any] | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        version = version or self.version
        text = text or self.text
        source_quote = source_quote or quote
        start = text.index(source_quote)
        return {
            "schemaVersion": SOURCE_BINDING_SCHEMA_VERSION,
            "sourceType": "manuscript-version",
            "projectId": project_id or self.project["id"],
            "manuscriptVersionId": version["manuscriptVersionId"],
            "manuscriptDigest": version["contentDigest"],
            "startOffset": start,
            "endOffset": start + len(quote),
            "quote": quote,
            "quoteDigest": digest_text(quote),
        }

    def evidence(
        self,
        evidence_id: str,
        *,
        role: str,
        target_ids: list[str],
        observation_ids: list[str],
        quote: str,
        source_quote: str | None = None,
    ) -> dict[str, Any]:
        return seal_reader_effect_evidence(
            {
                "schemaVersion": EVIDENCE_SCHEMA_VERSION,
                "evidenceId": evidence_id,
                "role": role,
                "targetIds": target_ids,
                "observationIds": observation_ids,
                "sourceBinding": self.source_binding(
                    quote, source_quote=source_quote
                ),
            }
        )

    @staticmethod
    def target(
        target_id: str = "target-1",
        *,
        effect_kind: str = "inference",
        evidence_ids: list[str] | None = None,
        evidence_state: str = "supported",
        evidence_gap: str | None = None,
    ) -> dict[str, Any]:
        return {
            "schemaVersion": TARGET_SCHEMA_VERSION,
            "targetId": target_id,
            "effectKind": effect_kind,
            "authorIntentStatement": "The handoff of the key signals a transfer of responsibility.",
            "intendedReaderResponse": "The reader infers that Ivo now carries the unresolved burden.",
            "timing": "scene-end",
            "rationale": "The action changes who can open the sealed door.",
            "genreExpectationIds": ["expectation-1"],
            "evidenceState": evidence_state,
            "evidenceIds": evidence_ids if evidence_ids is not None else ["intent-evidence-1"],
            "evidenceGap": evidence_gap,
        }

    def observation(
        self,
        observation_id: str = "observation-human-1",
        *,
        target_id: str = "target-1",
        effect_kind: str = "inference",
        basis: str = "human-self-report",
        truth_status: str | None = None,
        response_statement: str = "I read the key as responsibility passing to Ivo.",
        relation: str = "aligned",
        uncertainty: str = "low",
        conflicts: list[str] | None = None,
        evidence_ids: list[str] | None = None,
        profile_revision_id: str | None = None,
    ) -> dict[str, Any]:
        provider = basis == "provider-model-prediction"
        return {
            "schemaVersion": OBSERVATION_SCHEMA_VERSION,
            "observationId": observation_id,
            "targetId": target_id,
            "effectKind": effect_kind,
            "basis": basis,
            "truthStatus": truth_status or TRUTH_STATUS_BY_BASIS[basis],
            "responseRecordId": f"response-{observation_id}",
            "responseStatement": response_statement,
            "responseDigest": digest_text(response_statement),
            "relationToTarget": relation,
            "confidence": 0.82,
            "uncertainty": {
                "schemaVersion": UNCERTAINTY_SCHEMA_VERSION,
                "level": uncertainty,
                "reasons": ["One bounded response cannot establish a population effect."],
            },
            "conflictsWithObservationIds": conflicts or [],
            "evidenceIds": evidence_ids or ["response-evidence-1"],
            "limitations": [
                "This is an attributed response, not proof of an internal state."
            ],
            "participant": {
                "schemaVersion": PARTICIPANT_SCHEMA_VERSION,
                "participantType": "provider-model" if provider else "human",
                "actorId": "provider:reader-model" if provider else "human:reader-1",
                "audienceProfileRevisionId": profile_revision_id
                or self.profile["revisionId"],
                "method": "bounded model prediction" if provider else "verbatim self-report",
                "observedAt": NOW,
                "executionProvenance": (
                    {
                        "providerId": "local-provider",
                        "providerVersion": "1.0.0",
                        "modelId": "reader-model",
                        "modelVersion": "2026.07",
                        "invocationId": f"invocation-{observation_id}",
                        "verificationStatus": "verified",
                    }
                    if provider
                    else None
                ),
            },
        }

    def default_material(
        self,
        *,
        observations: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        observations = observations or [self.observation()]
        observation_ids = [item["observationId"] for item in observations]
        targets = [self.target()]
        evidence = [
            self.evidence(
                "intent-evidence-1",
                role="intent-signal",
                target_ids=["target-1"],
                observation_ids=[],
                quote="Mara left the lantern burning beside the sealed door.",
            ),
            self.evidence(
                "response-evidence-1",
                role="response-elicitor",
                target_ids=[],
                observation_ids=observation_ids,
                quote="At dawn, she gave the key to Ivo and walked into the rain.",
            ),
        ]
        return targets, observations, evidence

    def analysis_request(
        self,
        *,
        suffix: str = "1",
        analysis_id: str = "reader-analysis-1",
        revision_id: str | None = None,
        parent_revision_id: str | None = None,
        parent_record_digest: str | None = None,
        targets: list[dict[str, Any]] | None = None,
        observations: list[dict[str, Any]] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        scope: dict[str, Any] | None = None,
        profile: dict[str, Any] | None = None,
        genre: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if targets is None or observations is None or evidence is None:
            defaults = self.default_material()
            targets = targets if targets is not None else defaults[0]
            observations = observations if observations is not None else defaults[1]
            evidence = evidence if evidence is not None else defaults[2]
        profile = profile or self.profile
        genre = genre or self.genre
        return build_analysis_request(
            request_id=f"analysis-request-{suffix}",
            idempotency_key=f"analysis-idempotency-{suffix}",
            analysis_id=analysis_id,
            revision_id=revision_id or f"reader-analysis-revision-{suffix}",
            project_id=self.project["id"],
            manuscript_version_id=self.version["manuscriptVersionId"],
            manuscript_digest=self.version["contentDigest"],
            audience_profile_id=profile["profileId"],
            audience_profile_revision_id=profile["revisionId"],
            audience_profile_record_digest=profile["recordDigest"],
            genre_contract_id=genre["contractId"],
            genre_contract_revision_id=genre["revisionId"],
            genre_contract_record_digest=genre["recordDigest"],
            expected_parent_revision_id=parent_revision_id,
            expected_parent_record_digest=parent_record_digest,
            scope=scope
            or {"label": "Chapter One", "startOffset": 0, "endOffset": len(self.text)},
            targets=targets,
            observations=observations,
            evidence=evidence,
            actor_id="human:author",
            created_at=NOW,
        )

    def exact_provider_attestation(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        observation = payload["observation"]
        participant = observation["participant"]
        execution = participant["executionProvenance"]
        evidence_by_id = {item["evidenceId"]: item for item in payload["evidence"]}
        evidence_set_digest = hashlib.sha256(
            json_dump(
                [
                    {
                        "evidenceId": evidence_id,
                        "evidenceDigest": evidence_by_id[evidence_id]["evidenceDigest"],
                    }
                    for evidence_id in observation["evidenceIds"]
                ]
            ).encode("utf-8")
        ).hexdigest()
        return {
            "schemaVersion": PROVIDER_ATTESTATION_SCHEMA_VERSION,
            "verified": True,
            "sealed": True,
            "purpose": "reader-effect-provider-prediction",
            "projectId": payload["projectId"],
            "manuscriptVersionId": payload["manuscriptVersionId"],
            "analysisId": payload["analysisId"],
            "observationId": observation["observationId"],
            "responseRecordId": observation["responseRecordId"],
            "responseDigest": observation["responseDigest"],
            "actorId": participant["actorId"],
            "audienceProfileRevisionId": participant["audienceProfileRevisionId"],
            "genreContractRevisionId": self.genre["revisionId"],
            "providerId": execution["providerId"],
            "providerVersion": execution["providerVersion"],
            "modelId": execution["modelId"],
            "modelVersion": execution["modelVersion"],
            "invocationId": execution["invocationId"],
            "evidenceSetDigest": evidence_set_digest,
        }

    def test_audience_profiles_are_project_bound_append_only_and_versioned(self) -> None:
        second_request = self.profile_request(
            suffix="2",
            parent_revision_id=self.profile["revisionId"],
            parent_record_digest=self.profile["recordDigest"],
            description="Revised scope with the same explicit non-preference boundary.",
        )
        second = self.store.append_audience_profile(second_request)["profile"]
        self.assertEqual(2, second["sequence"])
        replayed = self.store.append_audience_profile(second_request)
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(second, replayed["profile"])
        self.assertEqual(
            2,
            self.store.audience_profile_history(
                self.project["id"], self.profile["profileId"]
            )["count"],
        )
        replay = self.store.replay_audience_profile(
            self.project["id"], self.profile["profileId"]
        )
        self.assertEqual(PROFILE_REPLAY_SCHEMA_VERSION, replay["schemaVersion"])
        self.assertEqual(second["recordDigest"], replay["headRecordDigest"])
        self.assertEqual(PROFILE_AUTHORITY, replay["authority"])

        with self.assertRaises(StaleAudienceProfileError):
            self.store.append_audience_profile(
                self.profile_request(
                    suffix="stale",
                    parent_revision_id=self.profile["revisionId"],
                    parent_record_digest=self.profile["recordDigest"],
                )
            )
        with self.assertRaises(ReaderEffectError) as cross_project:
            self.store.append_audience_profile(
                self.profile_request(
                    suffix="cross",
                    project_id=self.other_project["id"],
                    parent_revision_id=second["revisionId"],
                    parent_record_digest=second["recordDigest"],
                )
            )
        self.assertEqual(
            "reader_effect_cross_project_reference", cross_project.exception.code
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE reader_effect_audience_profile_revisions SET actor_id='human:tamper' WHERE revision_id=?",
                (self.profile["revisionId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM reader_effect_audience_profiles WHERE id=?",
                (self.profile["profileId"],),
            )
        self.db.connection.rollback()

    def test_author_intent_and_observed_response_are_structurally_separate(self) -> None:
        targets = [
            self.target(
                f"target-{kind}",
                effect_kind=kind,
                evidence_ids=[],
                evidence_state="insufficient-evidence",
                evidence_gap="No source claim is made for this explicit intent fixture.",
            )
            for kind in EFFECT_KINDS
        ]
        request = self.analysis_request(
            suffix="five-effects",
            analysis_id="reader-analysis-five-effects",
            targets=targets,
            observations=[],
            evidence=[],
        )
        record = self.store.append_analysis(request)["analysis"]
        self.assertEqual(ANALYSIS_SCHEMA_VERSION, record["schemaVersion"])
        self.assertEqual(
            sorted(targets, key=lambda item: item["targetId"]),
            record["authorIntentTargets"],
        )
        self.assertEqual([], record["attributedReaderObservations"])
        self.assertNotIn("targets", record)
        self.assertNotIn("observations", record)
        self.assertEqual(set(EFFECT_KINDS), {item["effectKind"] for item in record["authorIntentTargets"]})
        self.assertTrue(
            all(
                item["assessment"] == "unobserved"
                and item["uncertaintyLevel"] == "high"
                for item in record["observedVsIntendedComparisons"]
            )
        )
        self.assertEqual(ANALYSIS_AUTHORITY, record["authority"])
        self.assertEqual("not-established", record["authority"]["avatarParticipation"])

    def test_truth_labels_and_closed_contracts_prevent_internal_state_overclaims(self) -> None:
        valid = validate_observation(self.observation())
        self.assertEqual(
            "human-attributed-self-report-not-independently-verified",
            valid["truthStatus"],
        )

        wrong_truth = self.observation(
            truth_status="provider-model-prediction-not-reader-observation"
        )
        with self.assertRaises(ReaderEffectError) as overclaim:
            validate_observation(wrong_truth)
        self.assertEqual("reader_effect_overclaim_forbidden", overclaim.exception.code)

        behavioral_emotion = self.observation(
            observation_id="behavior-emotion",
            effect_kind="emotion",
            basis="human-behavioral-observation",
        )
        with self.assertRaises(ReaderEffectError) as behavior:
            validate_observation(behavioral_emotion)
        self.assertEqual("reader_effect_overclaim_forbidden", behavior.exception.code)

        avatar_claim = self.observation(observation_id="avatar-claim")
        avatar_claim["participant"]["actorId"] = "avatar:simulated-reader"
        with self.assertRaises(ReaderEffectError) as avatar:
            validate_observation(avatar_claim)
        self.assertEqual("reader_effect_avatar_forbidden", avatar.exception.code)

        for forbidden_field in ("empathyScore", "lieProbability", "preference"):
            escaped = self.observation()
            escaped[forbidden_field] = 0.9
            with self.subTest(field=forbidden_field), self.assertRaises(
                ReaderEffectError
            ) as closed:
                validate_observation(escaped)
            self.assertIn(forbidden_field, closed.exception.details["unsupportedFields"])

        escaped_profile = self.profile_request(suffix="preference")
        escaped_profile["preference"] = "assumed ending"
        escaped_profile = reseal_request(escaped_profile)
        with self.assertRaises(ReaderEffectError) as profile_closed:
            validate_audience_profile_request(escaped_profile)
        self.assertIn(
            "preference", profile_closed.exception.details["unsupportedFields"]
        )

    def test_conflicts_uncertainty_and_provider_predictions_remain_explicit(self) -> None:
        human_aligned = self.observation(
            observation_id="human-aligned",
            conflicts=["human-divergent"],
            evidence_ids=["response-evidence-1"],
        )
        human_divergent = self.observation(
            observation_id="human-divergent",
            response_statement="I read the key as Mara keeping control from a distance.",
            relation="divergent",
            uncertainty="medium",
            conflicts=["human-aligned"],
            evidence_ids=["response-evidence-1"],
        )
        prediction = self.observation(
            observation_id="provider-prediction",
            basis="provider-model-prediction",
            response_statement="The model predicts a transfer-of-duty interpretation.",
            evidence_ids=["response-evidence-1"],
        )
        targets, observations, evidence = self.default_material(
            observations=[human_aligned, human_divergent, prediction]
        )
        trusted = ReaderEffectStore(
            self.db, provider_observation_verifier=self.exact_provider_attestation
        )
        record = trusted.append_analysis(
            self.analysis_request(
                suffix="conflicting",
                analysis_id="reader-analysis-conflicting",
                targets=targets,
                observations=observations,
                evidence=evidence,
            )
        )["analysis"]
        comparison = record["observedVsIntendedComparisons"][0]
        self.assertEqual("mixed-conflicting", comparison["assessment"])
        self.assertEqual("medium", comparison["uncertaintyLevel"])
        self.assertEqual(
            ["human-aligned", "human-divergent"], comparison["humanObservationIds"]
        )
        self.assertEqual(["provider-prediction"], comparison["providerPredictionIds"])
        self.assertNotIn("provider-prediction", comparison["conflictObservationIds"])
        self.assertEqual(2, record["diagnostics"]["humanObservationCount"])
        self.assertEqual(1, record["diagnostics"]["providerPredictionCount"])
        self.assertIn("not-internal-state-detection", comparison["truthBoundary"])

    def test_exact_source_profile_and_genre_bindings_fail_closed(self) -> None:
        fabricated_evidence = [
            self.evidence(
                "intent-evidence-1",
                role="intent-signal",
                target_ids=["target-1"],
                observation_ids=[],
                quote="Mara left a lantern burning beside the sealed door.",
                source_quote="Mara left the lantern burning beside the sealed door.",
            ),
            self.evidence(
                "response-evidence-1",
                role="response-elicitor",
                target_ids=[],
                observation_ids=["observation-human-1"],
                quote="At dawn, she gave the key to Ivo and walked into the rain.",
            ),
        ]
        with self.assertRaises(ReaderEffectError) as fabricated:
            self.store.append_analysis(
                self.analysis_request(
                    suffix="fabricated",
                    analysis_id="reader-analysis-fabricated",
                    evidence=fabricated_evidence,
                )
            )
        self.assertEqual("reader_effect_evidence_invalid", fabricated.exception.code)

        target_quote_start = self.text.index("Mara left")
        response_quote_start = self.text.index("At dawn")
        with self.assertRaises(ReaderEffectError) as outside_scope:
            self.store.append_analysis(
                self.analysis_request(
                    suffix="scope",
                    analysis_id="reader-analysis-scope",
                    scope={
                        "label": "Only the second sentence",
                        "startOffset": response_quote_start,
                        "endOffset": len(self.text),
                    },
                )
            )
        self.assertLess(target_quote_start, response_quote_start)
        self.assertEqual("reader_effect_evidence_invalid", outside_scope.exception.code)

        stale_profile = copy.deepcopy(self.profile)
        stale_profile["recordDigest"] = "0" * 64
        with self.assertRaises(ReaderEffectError) as profile_digest:
            self.store.append_analysis(
                self.analysis_request(
                    suffix="profile-digest",
                    analysis_id="reader-analysis-profile-digest",
                    profile=stale_profile,
                )
            )
        self.assertEqual("reader_effect_digest_drift", profile_digest.exception.code)

        stale_genre = copy.deepcopy(self.genre)
        stale_genre["recordDigest"] = "0" * 64
        with self.assertRaises(ReaderEffectError) as genre_digest:
            self.store.append_analysis(
                self.analysis_request(
                    suffix="genre-digest",
                    analysis_id="reader-analysis-genre-digest",
                    genre=stale_genre,
                )
            )
        self.assertEqual(
            "reader_effect_genre_contract_invalid", genre_digest.exception.code
        )

        unknown_target = self.target()
        unknown_target["genreExpectationIds"] = ["unknown-expectation"]
        targets, observations, evidence = self.default_material()
        targets[0] = unknown_target
        with self.assertRaises(ReaderEffectError) as unknown_genre:
            self.store.append_analysis(
                self.analysis_request(
                    suffix="unknown-genre",
                    analysis_id="reader-analysis-unknown-genre",
                    targets=targets,
                    observations=observations,
                    evidence=evidence,
                )
            )
        self.assertEqual(
            "reader_effect_genre_contract_invalid", unknown_genre.exception.code
        )

    def test_provider_predictions_require_exact_trusted_sealed_verification(self) -> None:
        prediction = self.observation(
            observation_id="provider-only",
            basis="provider-model-prediction",
            response_statement="The model predicts that the key reads as delegated duty.",
        )
        targets, observations, evidence = self.default_material(
            observations=[prediction]
        )
        request = self.analysis_request(
            suffix="provider",
            analysis_id="reader-analysis-provider",
            targets=targets,
            observations=observations,
            evidence=evidence,
        )
        with self.assertRaises(ReaderEffectError) as unavailable:
            self.store.append_analysis(request)
        self.assertEqual(
            "reader_effect_provider_verification_unavailable",
            unavailable.exception.code,
        )
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS n FROM reader_effect_analysis_revisions WHERE analysis_id='reader-analysis-provider'"
            )["n"],
        )

        trusted = ReaderEffectStore(
            self.db, provider_observation_verifier=self.exact_provider_attestation
        )
        record = trusted.append_analysis(request)["analysis"]
        attestation = record["observationAttestations"][0]
        self.assertEqual("provider-model", attestation["participantType"])
        self.assertEqual(
            "trusted-sealed-provider-prediction-not-reader-observation",
            attestation["status"],
        )
        self.assertTrue(attestation["attestation"]["sealed"])
        comparison = record["observedVsIntendedComparisons"][0]
        self.assertEqual([], comparison["humanObservationIds"])
        self.assertEqual(["provider-only"], comparison["providerPredictionIds"])
        self.assertEqual("unobserved", comparison["assessment"])
        self.assertTrue(
            ReaderEffectStore(self.db).replay_analysis(
                self.project["id"], record["analysisId"]
            )["healthy"]
        )

        def wrong_verifier(payload: Mapping[str, Any]) -> dict[str, Any]:
            attested = self.exact_provider_attestation(payload)
            attested["modelVersion"] = "wrong-version"
            return attested

        wrong_store = ReaderEffectStore(
            self.db, provider_observation_verifier=wrong_verifier
        )
        wrong_request = self.analysis_request(
            suffix="provider-wrong",
            analysis_id="reader-analysis-provider-wrong",
            targets=targets,
            observations=observations,
            evidence=evidence,
        )
        with self.assertRaises(ReaderEffectError) as wrong:
            wrong_store.append_analysis(wrong_request)
        self.assertEqual(
            "reader_effect_provider_verification_failed", wrong.exception.code
        )

    def test_analysis_lineage_recovery_and_reads_do_not_mutate_story_state(self) -> None:
        head_before = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        versions_before = self.db.one(
            "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
            (self.project["id"],),
        )["n"]
        first_request = self.analysis_request(suffix="lineage-1")
        first = self.store.append_analysis(first_request)["analysis"]
        second_request = self.analysis_request(
            suffix="lineage-2",
            revision_id="reader-analysis-revision-lineage-2",
            parent_revision_id=first["revisionId"],
            parent_record_digest=first["recordDigest"],
        )
        second = self.store.append_analysis(second_request)["analysis"]
        self.assertEqual(2, second["sequence"])
        self.assertTrue(self.store.append_analysis(second_request)["idempotentReplay"])
        self.assertEqual(
            2,
            self.store.analysis_history(
                self.project["id"], first["analysisId"]
            )["count"],
        )
        with self.assertRaises(StaleReaderEffectError):
            self.store.append_analysis(
                self.analysis_request(
                    suffix="lineage-stale",
                    revision_id="reader-analysis-revision-lineage-stale",
                    parent_revision_id=first["revisionId"],
                    parent_record_digest=first["recordDigest"],
                )
            )

        replay = self.store.replay_analysis(
            self.project["id"], first["analysisId"]
        )
        self.assertEqual(ANALYSIS_REPLAY_SCHEMA_VERSION, replay["schemaVersion"])
        self.assertEqual(second["recordDigest"], replay["headRecordDigest"])
        rows_before = self.db.one(
            "SELECT COUNT(*) AS n FROM reader_effect_analysis_revisions"
        )["n"]
        recovery = self.store.recover(self.project["id"])
        self.assertEqual(RECOVERY_SCHEMA_VERSION, recovery["schemaVersion"])
        self.assertTrue(recovery["healthy"])
        self.assertTrue(recovery["readOnly"])
        self.assertEqual(
            rows_before,
            self.db.one(
                "SELECT COUNT(*) AS n FROM reader_effect_analysis_revisions"
            )["n"],
        )
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='reader-effect-analysis.revision-appended' ORDER BY created_at LIMIT 1"
        )
        payload = json.loads(event["payload_json"])
        self.assertFalse(payload["canonMutationPerformed"])
        self.assertFalse(payload["manuscriptMutationPerformed"])
        self.assertFalse(payload["acceptedHeadMutationPerformed"])
        self.assertEqual("not-established", payload["avatarParticipation"])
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
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM reader_effect_analysis_revisions WHERE revision_id=?",
                (first["revisionId"],),
            )
        self.db.connection.rollback()

    def test_schemas_are_closed_and_document_truth_boundaries(self) -> None:
        schema_paths = sorted((ROOT / "schemas").glob("reader-effect-*.json"))
        self.assertEqual(7, len(schema_paths))

        def assert_closed_objects(node: Any, path: str) -> None:
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(
                        False,
                        node.get("additionalProperties"),
                        f"open object at {path}",
                    )
                for key, child in node.items():
                    assert_closed_objects(child, f"{path}/{key}")
            elif isinstance(node, list):
                for index, child in enumerate(node):
                    assert_closed_objects(child, f"{path}/{index}")

        schemas = []
        for schema_path in schema_paths:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            schemas.append(schema)
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema", schema["$schema"]
            )
            assert_closed_objects(schema, schema_path.name)
        constants = {
            value["const"]
            for schema in schemas
            for value in schema.get("properties", {}).values()
            if isinstance(value, dict) and "const" in value
        }
        self.assertIn(ANALYSIS_SCHEMA_VERSION, constants)
        self.assertIn(PROFILE_REPLAY_SCHEMA_VERSION, constants)
        self.assertIn(RECOVERY_SCHEMA_VERSION, constants)

        guide = (ROOT / "docs" / "READER_EFFECTS.md").read_text(encoding="utf-8")
        for phrase in (
            "author intent",
            "attributed human response",
            "not reader observation",
            "no empathy detection",
            "no lie detection",
            "no preference inference",
            "Avatar participation is not established",
            "exact manuscript",
            "append-only",
        ):
            self.assertIn(phrase, guide)


if __name__ == "__main__":
    unittest.main()
