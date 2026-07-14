from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any

from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.genre_contract import (
    AUTHORITY,
    CONTRACT_SCHEMA_VERSION,
    DANGER_SCHEMA_VERSION,
    EVIDENCE_SCHEMA_VERSION,
    EXPECTATION_SCHEMA_VERSION,
    GENRE_SCHEMA_VERSION,
    PROVENANCE_BINDING_SCHEMA_VERSION,
    PROVIDER_ATTESTATION_SCHEMA_VERSION,
    RECOVERY_SCHEMA_VERSION,
    REPLAY_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
    SOURCE_BINDING_SCHEMA_VERSION,
    STORE_VERSION,
    SUBVERSION_POLICY,
    SUBVERSION_SCHEMA_VERSION,
    GenreContractError,
    GenreContractStore,
    StaleGenreContractError,
    build_append_request,
    seal_expectation_evidence,
    validate_append_request,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-07-13T12:00:00Z"


def reseal_request(request: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(request)
    result.pop("requestDigest", None)
    result["requestDigest"] = hashlib.sha256(
        json_dump(result).encode("utf-8")
    ).hexdigest()
    return result


class GenreContractStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "genre.sqlite3")
        studio = StoryStudio(self.db)
        self.project = studio.create_project("Genre Contract", actor_id="human:author")
        self.text = (
            "# Chapter One\n"
            "The locked room waited, but no detective came.\n"
            "By dawn, the neighbors opened the door together.\n"
        )
        self.version = studio.ingest_text(
            self.project["id"],
            self.text,
            actor_id="human:author",
            change_summary="Baseline mystery signal",
        )
        self.revised_text = self.text + "The empty chair remained at the table.\n"
        self.revised_version = studio.ingest_text(
            self.project["id"],
            self.revised_text,
            actor_id="human:author",
            change_summary="Later manuscript version",
        )
        self.other = studio.create_project("Other Genre", actor_id="human:author")
        self.other_version = studio.ingest_text(
            self.other["id"],
            self.text,
            actor_id="human:author",
        )
        self.store = GenreContractStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def genre() -> dict[str, Any]:
        return {
            "primary": {
                "schemaVersion": GENRE_SCHEMA_VERSION,
                "genreId": "mystery",
                "label": "Mystery",
            },
            "secondary": [
                {
                    "schemaVersion": GENRE_SCHEMA_VERSION,
                    "genreId": "community-drama",
                    "label": "Community drama",
                }
            ],
            "blendRationale": "Mystery pressure is redirected into communal responsibility.",
        }

    def evidence(
        self,
        *,
        project_id: str | None = None,
        version: dict[str, Any] | None = None,
        text: str | None = None,
        quote: str = "The locked room waited",
        source_quote: str | None = None,
        evidence_id: str = "evidence-1",
        expectation_ids: list[str] | None = None,
        danger_ids: list[str] | None = None,
        subversion_ids: list[str] | None = None,
        participant_type: str = "human",
    ) -> dict[str, Any]:
        project_id = project_id or self.project["id"]
        version = version or self.version
        text = text or self.text
        source_quote = source_quote or quote
        start = text.index(source_quote)
        execution = None
        actor_id = "human:reader"
        method = "close-reading"
        if participant_type == "provider-model":
            actor_id = "provider:reader"
            method = "provider close-reading"
            execution = {
                "providerId": "local-provider",
                "providerVersion": "1.0.0",
                "modelId": "reader-model",
                "modelVersion": "2026.07",
                "invocationId": "invocation-genre-1",
                "verificationStatus": "verified",
            }
        return seal_expectation_evidence(
            {
                "schemaVersion": EVIDENCE_SCHEMA_VERSION,
                "evidenceId": evidence_id,
                "expectationIds": expectation_ids or ["expectation-1"],
                "dangerIds": danger_ids if danger_ids is not None else ["danger-1"],
                "subversionIds": (
                    subversion_ids if subversion_ids is not None else ["subversion-1"]
                ),
                "sourceBinding": {
                    "schemaVersion": SOURCE_BINDING_SCHEMA_VERSION,
                    "sourceType": "manuscript-version",
                    "projectId": project_id,
                    "manuscriptVersionId": version["manuscriptVersionId"],
                    "manuscriptDigest": version["contentDigest"],
                    "startOffset": start,
                    "endOffset": start + len(quote),
                    "quote": quote,
                    "quoteDigest": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                },
                "provenanceBinding": {
                    "schemaVersion": PROVENANCE_BINDING_SCHEMA_VERSION,
                    "observationId": f"observation-{evidence_id}",
                    "participantType": participant_type,
                    "actorId": actor_id,
                    "method": method,
                    "observedAt": NOW,
                    "executionProvenance": execution,
                },
            }
        )

    @staticmethod
    def expectation(
        *,
        treatment: str = "subvert",
        evidence_state: str = "supported",
        evidence_ids: list[str] | None = None,
        evidence_gap: str | None = None,
    ) -> dict[str, Any]:
        return {
            "schemaVersion": EXPECTATION_SCHEMA_VERSION,
            "expectationId": "expectation-1",
            "category": "structural",
            "statement": "A detective will solve the locked-room case.",
            "importance": "core",
            "treatment": treatment,
            "rationale": "The work makes the convention legible before choosing its treatment.",
            "evidenceState": evidence_state,
            "evidenceIds": evidence_ids if evidence_ids is not None else ["evidence-1"],
            "evidenceGap": evidence_gap,
        }

    @staticmethod
    def danger(*, evidence_ids: list[str] | None = None) -> dict[str, Any]:
        return {
            "schemaVersion": DANGER_SCHEMA_VERSION,
            "dangerId": "danger-1",
            "statement": "Readers may experience the absent detective as a broken setup.",
            "severity": "high",
            "trigger": "The story withholds both a detective and an alternative center of curiosity.",
            "mitigation": "Signal communal complicity before the midpoint.",
            "evidenceState": "supported",
            "evidenceIds": evidence_ids if evidence_ids is not None else ["evidence-1"],
            "evidenceGap": None,
        }

    @staticmethod
    def subversion(*, evidence_ids: list[str] | None = None) -> dict[str, Any]:
        return {
            "schemaVersion": SUBVERSION_SCHEMA_VERSION,
            "subversionId": "subversion-1",
            "expectationId": "expectation-1",
            "intentStatement": "Intentionally refuse the detective's arrival.",
            "alternativePromise": "The locked room reveals shared community complicity.",
            "successSignals": [
                "Readers transfer curiosity from culprit identity to communal responsibility."
            ],
            "dangerIds": ["danger-1"],
            "evidenceIds": evidence_ids if evidence_ids is not None else ["evidence-1"],
        }

    def request(
        self,
        *,
        request_id: str = "request-1",
        idempotency_key: str = "idempotency-1",
        contract_id: str = "genre-contract-1",
        revision_id: str = "genre-contract-revision-1",
        project_id: str | None = None,
        version: dict[str, Any] | None = None,
        text: str | None = None,
        parent_revision_id: str | None = None,
        parent_record_digest: str | None = None,
        label: str = "Mystery transformed into communal inquiry",
        treatment: str = "subvert",
        evidence_state: str = "supported",
        evidence_gap: str | None = None,
        include_evidence: bool = True,
        include_danger: bool = True,
        include_subversion: bool = True,
        participant_type: str = "human",
        evidence_override: dict[str, Any] | None = None,
        manuscript_digest: str | None = None,
    ) -> dict[str, Any]:
        project_id = project_id or self.project["id"]
        version = version or self.version
        text = text or self.text
        evidence_ids = ["evidence-1"] if include_evidence else []
        evidence = []
        if include_evidence:
            evidence = [
                evidence_override
                or self.evidence(
                    project_id=project_id,
                    version=version,
                    text=text,
                    danger_ids=["danger-1"] if include_danger else [],
                    subversion_ids=["subversion-1"] if include_subversion else [],
                    participant_type=participant_type,
                )
            ]
        return build_append_request(
            request_id=request_id,
            idempotency_key=idempotency_key,
            contract_id=contract_id,
            revision_id=revision_id,
            project_id=project_id,
            manuscript_version_id=version["manuscriptVersionId"],
            manuscript_digest=manuscript_digest or version["contentDigest"],
            expected_parent_revision_id=parent_revision_id,
            expected_parent_record_digest=parent_record_digest,
            label=label,
            genres=self.genre(),
            reader_expectations=[
                self.expectation(
                    treatment=treatment,
                    evidence_state=evidence_state,
                    evidence_ids=evidence_ids,
                    evidence_gap=evidence_gap,
                )
            ],
            dangers=[self.danger(evidence_ids=evidence_ids)] if include_danger else [],
            intentional_subversions=(
                [self.subversion(evidence_ids=evidence_ids)] if include_subversion else []
            ),
            evidence=evidence,
            actor_id="human:author",
            created_at=NOW,
        )

    def test_project_version_identity_and_exact_evidence_fail_closed(self) -> None:
        result = self.store.append(self.request())
        record = result["contract"]
        self.assertEqual(self.project["id"], record["projectId"])
        self.assertEqual(self.version["manuscriptVersionId"], record["manuscriptVersionId"])
        self.assertEqual(self.version["contentDigest"], record["manuscriptDigest"])

        whitespace_quote = "\nThe locked room waited"
        whitespace_evidence = self.evidence(
            quote=whitespace_quote,
            source_quote=whitespace_quote,
        )
        whitespace_record = self.store.append(
            self.request(
                request_id="request-whitespace",
                idempotency_key="idempotency-whitespace",
                contract_id="genre-contract-whitespace",
                revision_id="genre-revision-whitespace",
                evidence_override=whitespace_evidence,
            )
        )["contract"]
        self.assertEqual(
            whitespace_quote,
            whitespace_record["evidence"][0]["sourceBinding"]["quote"],
        )

        with self.assertRaisesRegex(GenreContractError, "does not belong") as cross_project:
            self.store.append(
                self.request(
                    request_id="request-cross",
                    idempotency_key="idempotency-cross",
                    contract_id="genre-contract-cross",
                    revision_id="genre-revision-cross",
                    project_id=self.other["id"],
                )
            )
        self.assertEqual("genre_contract_cross_project_reference", cross_project.exception.code)

        with self.assertRaisesRegex(GenreContractError, "permanently bound"):
            self.store.append(
                self.request(
                    request_id="request-version-cross",
                    idempotency_key="idempotency-version-cross",
                    revision_id="genre-revision-version-cross",
                    version=self.revised_version,
                    text=self.revised_text,
                    parent_revision_id=record["revisionId"],
                    parent_record_digest=record["recordDigest"],
                )
            )

        stale_digest = "0" * 64
        stale_evidence = self.evidence()
        stale_evidence["sourceBinding"]["manuscriptDigest"] = stale_digest
        material = copy.deepcopy(stale_evidence)
        material.pop("evidenceDigest")
        stale_evidence = seal_expectation_evidence(material)
        with self.assertRaisesRegex(GenreContractError, "digest drifted"):
            self.store.append(
                self.request(
                    request_id="request-stale-digest",
                    idempotency_key="idempotency-stale-digest",
                    contract_id="genre-contract-stale-digest",
                    revision_id="genre-revision-stale-digest",
                    manuscript_digest=stale_digest,
                    evidence_override=stale_evidence,
                )
            )

        fabricated = self.evidence(
            quote="A locked room waited",
            source_quote="The locked room waited",
        )
        with self.assertRaisesRegex(GenreContractError, "exact source-bound"):
            self.store.append(
                self.request(
                    request_id="request-fabricated",
                    idempotency_key="idempotency-fabricated",
                    contract_id="genre-contract-fabricated",
                    revision_id="genre-revision-fabricated",
                    evidence_override=fabricated,
                )
            )

    def test_intentional_subversion_is_first_class_and_never_auto_failure(self) -> None:
        record = self.store.append(self.request())["contract"]
        self.assertEqual("subvert", record["readerExpectations"][0]["treatment"])
        self.assertEqual(1, len(record["intentionalSubversions"]))
        self.assertEqual(
            "The locked room reveals shared community complicity.",
            record["intentionalSubversions"][0]["alternativePromise"],
        )
        self.assertEqual(1, record["diagnostics"]["treatmentCounts"]["subvert"])
        self.assertEqual(SUBVERSION_POLICY, record["diagnostics"]["subversionPolicy"])
        self.assertEqual("proposed", record["decisionState"])
        self.assertEqual(AUTHORITY, record["authority"])
        self.assertNotIn("passed", record)
        self.assertNotIn("failed", record)
        self.assertNotIn("outcome", record)

        with self.assertRaisesRegex(GenreContractError, "correspond exactly"):
            self.request(
                request_id="request-missing-subversion",
                idempotency_key="idempotency-missing-subversion",
                contract_id="genre-contract-missing-subversion",
                revision_id="genre-revision-missing-subversion",
                include_subversion=False,
            )
        with self.assertRaisesRegex(GenreContractError, "correspond exactly"):
            self.request(
                request_id="request-extra-subversion",
                idempotency_key="idempotency-extra-subversion",
                contract_id="genre-contract-extra-subversion",
                revision_id="genre-revision-extra-subversion",
                treatment="fulfill",
            )

    def test_evidence_gaps_closed_requests_and_authority_are_explicit(self) -> None:
        gap_request = self.request(
            request_id="request-gap",
            idempotency_key="idempotency-gap",
            contract_id="genre-contract-gap",
            revision_id="genre-revision-gap",
            treatment="unknown",
            evidence_state="insufficient-evidence",
            evidence_gap="No source passage yet signals the intended closure experience.",
            include_evidence=False,
            include_danger=False,
            include_subversion=False,
        )
        gap_record = self.store.append(gap_request)["contract"]
        self.assertEqual(1, gap_record["diagnostics"]["explicitEvidenceGapCount"])
        self.assertEqual([], gap_record["evidence"])

        with self.assertRaisesRegex(GenreContractError, "name its evidence gap"):
            self.request(
                request_id="request-gap-missing",
                idempotency_key="idempotency-gap-missing",
                contract_id="genre-contract-gap-missing",
                revision_id="genre-revision-gap-missing",
                treatment="unknown",
                evidence_state="insufficient-evidence",
                include_evidence=False,
                include_danger=False,
                include_subversion=False,
            )
        with self.assertRaisesRegex(GenreContractError, "without exact evidence"):
            self.request(
                request_id="request-unsupported-claim",
                idempotency_key="idempotency-unsupported-claim",
                contract_id="genre-contract-unsupported-claim",
                revision_id="genre-revision-unsupported-claim",
                treatment="fulfill",
                include_evidence=False,
                include_danger=False,
                include_subversion=False,
            )

        request = self.request(
            request_id="request-closed",
            idempotency_key="idempotency-closed",
            contract_id="genre-contract-closed",
            revision_id="genre-revision-closed",
        )
        request["unsupported"] = True
        with self.assertRaises(GenreContractError) as closed:
            validate_append_request(request)
        self.assertEqual(400, closed.exception.status)
        self.assertEqual(["unsupported"], closed.exception.details["unsupportedFields"])

        authority_request = self.request(
            request_id="request-authority",
            idempotency_key="idempotency-authority",
            contract_id="genre-contract-authority",
            revision_id="genre-revision-authority",
        )
        authority_request["authority"]["acceptedHeadMutationRequested"] = True
        authority_request = reseal_request(authority_request)
        with self.assertRaises(GenreContractError) as forbidden:
            validate_append_request(authority_request)
        self.assertEqual(403, forbidden.exception.status)
        self.assertEqual("genre_contract_authority_forbidden", forbidden.exception.code)

    def test_append_versioning_idempotency_and_database_immutability(self) -> None:
        first_request = self.request()
        first = self.store.append(first_request)
        first_record = first["contract"]
        second_request = self.request(
            request_id="request-2",
            idempotency_key="idem-2",
            revision_id="genre-contract-revision-2",
            parent_revision_id=first_record["revisionId"],
            parent_record_digest=first_record["recordDigest"],
            label="Revised communal mystery contract",
        )
        second = self.store.append(second_request)
        self.assertEqual(2, second["contract"]["sequence"])
        replayed = self.store.append(second_request)
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(second["contract"], replayed["contract"])
        self.assertEqual(2, self.store.history(self.project["id"], "genre-contract-1")["count"])
        self.assertEqual(
            "genre-contract-revision-2",
            self.store.get(self.project["id"], "genre-contract-1")["revisionId"],
        )

        with self.assertRaises(StaleGenreContractError):
            self.store.append(
                self.request(
                    request_id="request-stale-parent",
                    idempotency_key="idem-stale",
                    revision_id="genre-revision-stale-parent",
                    parent_revision_id=first_record["revisionId"],
                    parent_record_digest=first_record["recordDigest"],
                )
            )
        with self.assertRaisesRegex(GenreContractError, "idempotency key"):
            self.store.append(
                self.request(
                    request_id="request-idempotency-conflict",
                    idempotency_key="idem-2",
                    revision_id="genre-revision-idempotency-conflict",
                    parent_revision_id=second["contract"]["revisionId"],
                    parent_record_digest=second["contract"]["recordDigest"],
                    label="Different material under a reused idempotency key",
                )
            )

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE genre_contract_revisions SET actor_id='human:tamper' WHERE revision_id=?",
                (first_record["revisionId"],),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM genre_contracts WHERE id='genre-contract-1'"
            )
        self.db.connection.rollback()

    def test_replay_recovery_and_reads_do_not_mutate_the_manuscript(self) -> None:
        head_before = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        versions_before = self.db.one(
            "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
            (self.project["id"],),
        )["n"]
        record = self.store.append(self.request())["contract"]
        replay = self.store.replay(self.project["id"], record["contractId"])
        self.assertEqual(REPLAY_SCHEMA_VERSION, replay["schemaVersion"])
        self.assertTrue(replay["healthy"])
        self.assertEqual(1, replay["revisionCount"])
        before_recovery_rows = self.db.one(
            "SELECT COUNT(*) AS n FROM genre_contract_revisions"
        )["n"]
        recovery = self.store.recover(self.project["id"])
        self.assertEqual(RECOVERY_SCHEMA_VERSION, recovery["schemaVersion"])
        self.assertTrue(recovery["healthy"])
        self.assertTrue(recovery["readOnly"])
        self.assertEqual(
            before_recovery_rows,
            self.db.one("SELECT COUNT(*) AS n FROM genre_contract_revisions")["n"],
        )
        listed = self.store.list(
            self.project["id"], manuscript_version_id=self.version["manuscriptVersionId"]
        )
        self.assertEqual(1, listed["count"])
        with self.assertRaises(GenreContractError) as cross_version_list:
            self.store.list(
                self.project["id"],
                manuscript_version_id=self.other_version["manuscriptVersionId"],
            )
        self.assertEqual(
            "genre_contract_cross_project_reference",
            cross_version_list.exception.code,
        )

        head_after = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project["id"],),
        )["current_manuscript_version_id"]
        versions_after = self.db.one(
            "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
            (self.project["id"],),
        )["n"]
        self.assertEqual(head_before, head_after)
        self.assertEqual(versions_before, versions_after)
        self.assertFalse(record["authority"]["acceptedHeadMutationPerformed"])
        self.assertFalse(record["authority"]["manuscriptMutationPerformed"])
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='genre-contract.revision-appended'"
        )
        payload = json.loads(event["payload_json"])
        self.assertFalse(payload["acceptedHeadMutationPerformed"])
        self.assertFalse(payload["canonMutationPerformed"])

    def test_provider_provenance_requires_exact_trusted_attestation(self) -> None:
        request = self.request(
            request_id="request-provider",
            idempotency_key="idempotency-provider",
            contract_id="genre-contract-provider",
            revision_id="genre-revision-provider",
            participant_type="provider-model",
        )
        with self.assertRaises(GenreContractError) as unavailable:
            self.store.append(request)
        self.assertEqual(
            "genre_contract_provider_verification_unavailable",
            unavailable.exception.code,
        )
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS n FROM genre_contract_revisions WHERE contract_id='genre-contract-provider'"
            )["n"],
        )

        def verifier(payload: dict[str, Any]) -> dict[str, Any]:
            self.assertEqual("genre-reader-expectation-evidence", payload["purpose"])
            evidence = payload["evidence"]
            source = evidence["sourceBinding"]
            provenance = evidence["provenanceBinding"]
            execution = provenance["executionProvenance"]
            return {
                "schemaVersion": PROVIDER_ATTESTATION_SCHEMA_VERSION,
                "verified": True,
                "sealed": True,
                "purpose": payload["purpose"],
                "projectId": payload["projectId"],
                "manuscriptVersionId": payload["manuscriptVersionId"],
                "evidenceId": evidence["evidenceId"],
                "observationId": provenance["observationId"],
                "actorId": provenance["actorId"],
                "providerId": execution["providerId"],
                "providerVersion": execution["providerVersion"],
                "modelId": execution["modelId"],
                "modelVersion": execution["modelVersion"],
                "invocationId": execution["invocationId"],
                "sourceDigest": source["manuscriptDigest"],
                "quoteDigest": source["quoteDigest"],
                "evidenceDigest": evidence["evidenceDigest"],
            }

        verified_store = GenreContractStore(
            self.db, provider_provenance_verifier=verifier
        )
        record = verified_store.append(request)["contract"]
        attestation = record["provenanceAttestations"][0]
        self.assertEqual("trusted-sealed-provider-attestation", attestation["status"])
        self.assertEqual(
            PROVIDER_ATTESTATION_SCHEMA_VERSION,
            attestation["attestation"]["schemaVersion"],
        )
        self.assertEqual(64, len(attestation["attestationDigest"]))
        self.assertTrue(
            GenreContractStore(self.db).replay(
                self.project["id"], "genre-contract-provider"
            )["healthy"]
        )

        bad_request = self.request(
            request_id="request-provider-bad",
            idempotency_key="idempotency-provider-bad",
            contract_id="genre-contract-provider-bad",
            revision_id="genre-revision-provider-bad",
            participant_type="provider-model",
        )
        bad_store = GenreContractStore(
            self.db,
            provider_provenance_verifier=lambda _: {
                "schemaVersion": PROVIDER_ATTESTATION_SCHEMA_VERSION,
                "verified": True,
            },
        )
        with self.assertRaises(GenreContractError) as failed:
            bad_store.append(bad_request)
        self.assertEqual("genre_contract_provider_verification_failed", failed.exception.code)


class GenreContractContractTests(unittest.TestCase):
    def test_closed_schemas_and_dedicated_doc_publish_the_truth_boundary(self) -> None:
        expected_versions = {
            "genre-contract-append-request.schema.json": REQUEST_SCHEMA_VERSION,
            "genre-contract.schema.json": CONTRACT_SCHEMA_VERSION,
            "genre-contract-replay.schema.json": REPLAY_SCHEMA_VERSION,
            "genre-contract-recovery.schema.json": RECOVERY_SCHEMA_VERSION,
        }
        for name, version in expected_versions.items():
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
            self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])

            def assert_closed(value: Any, path: str = "schema") -> None:
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(
                            False,
                            value.get("additionalProperties"),
                            f"{name}:{path}",
                        )
                    for key, child in value.items():
                        assert_closed(child, f"{path}.{key}")
                elif isinstance(value, list):
                    for index, child in enumerate(value):
                        assert_closed(child, f"{path}[{index}]")

            assert_closed(schema)

        record_schema = json.loads(
            (ROOT / "schemas" / "genre-contract.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual("proposed", record_schema["properties"]["decisionState"]["const"])
        self.assertEqual(SUBVERSION_POLICY, record_schema["$defs"]["diagnostics"]["properties"]["subversionPolicy"]["const"])

        doc = (ROOT / "docs" / "GENRE_CONTRACTS.md").read_text(encoding="utf-8")
        for fragment in (
            "project and one manuscript version",
            "Intentional subversion is not failure",
            "Unicode offsets, exact quote",
            "evidence fails closed because",
            "proposal-only, not canon",
            "does not move the accepted manuscript head",
            "Later integration hooks",
        ):
            self.assertIn(fragment, doc)
        self.assertIn(STORE_VERSION, doc)


if __name__ == "__main__":
    unittest.main()
