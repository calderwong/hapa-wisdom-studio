from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import ArtifactStoreError
from .branch_diff import (
    BranchDiffError,
    BranchDiffStore,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from .cards import digest_text
from .continuity_sentinel import (
    COMMAND_VERSION as CONTINUITY_SENTINEL_COMMAND_VERSION,
    DOMAINS as CONTINUITY_SENTINEL_DOMAINS,
    THRESHOLDS as CONTINUITY_SENTINEL_THRESHOLDS,
    ContinuitySentinelError,
    ContinuitySentinelStore,
    validate_continuity_sentinel_command,
)
from .db import Database, json_dump, json_load, utc_now
from .partial_merge import PartialMergeError, PartialMergeStore
from .rewrite_review import RewriteReviewError, RewriteReviewService
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore
from .tool_authority import ToolAuthorityError


STORE_VERSION = "hapa-partial-merge-acceptance/1.0.0"
REQUEST_VERSION = "hapa.partial-merge-acceptance-request.v1"
MATERIALIZATION_VERSION = "hapa.partial-merge-materialization.v1"
ACCEPTANCE_VERSION = "hapa.partial-merge-acceptance.v1"
LEGACY_ACCEPTANCE_VERSION = ACCEPTANCE_VERSION
ACCEPTANCE_VERSION = "hapa.partial-merge-acceptance.v2"
VIEW_VERSION = "hapa.partial-merge-acceptance-view.v2"
REPLAY_VERSION = "hapa.partial-merge-acceptance-replay.v2"
RECOVERY_VERSION = "hapa.partial-merge-acceptance-recovery.v2"
DERIVED_SENTINEL_COMMAND_VERSION = "hapa.partial-merge-derived-sentinel-command.v1"
DERIVED_SENTINEL_REVISION_VERSION = "hapa.partial-merge-derived-sentinel-revision.v1"
DERIVED_SENTINEL_TEMPLATE_VERSION = "hapa.partial-merge-derived-sentinel-template.v1"
DERIVED_SENTINEL_REPLAY_VERSION = "hapa.partial-merge-derived-sentinel-replay.v1"
ORPHAN_SCAN_VERSION = "hapa.partial-merge-acceptance-orphan-scan.v1"
ORPHAN_DISPOSITION_REQUEST_VERSION = (
    "hapa.partial-merge-acceptance-orphan-disposition-request.v1"
)
ORPHAN_DISPOSITION_VERSION = "hapa.partial-merge-acceptance-orphan-disposition.v1"

MATERIALIZATION_AUTHORITY = {
    "state": "sealed-partial-derived-candidate",
    "proposalOnly": True,
    "humanPartialSelectionVerified": True,
    "sourceWriterSentinelVerified": True,
    "derivedCandidateSentinelClaimed": False,
    "separateAcceptedHeadDecisionRequired": True,
    "acceptedHeadMutationPerformed": False,
    "manuscriptVersionCreated": False,
    "storyStateMutationPerformed": False,
    "canonMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInvocationPerformed": False,
    "avatarParticipation": "not-invoked",
}

LEGACY_ACCEPTANCE_AUTHORITY = {
    "state": "explicit-human-accepted-head-decision",
    "proposalOnly": False,
    "humanPartialSelectionVerified": True,
    "humanAcceptedHeadDecisionVerified": True,
    "acceptedHeadMutationPerformed": True,
    "manuscriptVersionCreated": True,
    "storyStateMutationPerformed": False,
    "canonMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInvocationPerformed": False,
    "avatarParticipation": "not-invoked",
}

ACCEPTANCE_AUTHORITY = {
    **LEGACY_ACCEPTANCE_AUTHORITY,
    "derivedCandidateSentinelVerified": True,
}

DERIVED_SENTINEL_AUTHORITY = {
    "outputDisposition": "partial-derived-continuity-eligibility-gate",
    "proposalOnly": True,
    "independentDerivedCandidateAssessment": True,
    "sourceWriterSentinelPreservedAsProvenance": True,
    "mergePerformed": False,
    "applyPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanMergeDecisionRequired": True,
    "producerSelfCertificationAllowed": False,
    "providerInvocationPerformed": False,
    "avatarParticipation": "not-invoked",
}

ORPHAN_DISPOSITION_AUTHORITY = {
    "state": "durably-disposed-as-inert-preserved",
    "cleanupPerformed": False,
    "artifactDeletionPerformed": False,
    "branchDeletionPerformed": False,
    "manuscriptVersionDeletionPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
}

LEGACY_TRUTH_BOUNDARY = (
    "This adapter materializes only the exact prose operations accepted by one current, "
    "sealed human partial-merge revision over one current Rewrite Variant candidate. It "
    "preserves the source Writer and its current passing Continuity Sentinel as provenance, "
    "but does not claim that the derived subset received an independent Sentinel assessment. "
    "Only the separately recorded authenticated accepted-head decision may move the manuscript "
    "head. Story state, canon, Card Experience, external systems, providers, and Avatars are not mutated."
)

MATERIALIZATION_TRUTH_BOUNDARY = LEGACY_TRUTH_BOUNDARY

DERIVED_SENTINEL_TRUTH_BOUNDARY = (
    "This is a new evidence-anchored Continuity Sentinel assessment of the exact "
    "post-materialization partial-derived candidate, not an inherited pass from its source "
    "Writer variant. Trusted host code replays every accepted operation, exact manuscript "
    "anchor, current constitution constraint, source Writer Sentinel binding, and threshold. "
    "A pass only enables the already sealed separate authenticated human accepted-head "
    "decision; it is not continuity proof and mutates no prose, Story state, canon, Card "
    "Experience, provider, external system, or Avatar state."
)

ACCEPTANCE_TRUTH_BOUNDARY = (
    "The exact human-selected prose subset moved the accepted manuscript head only after a "
    "separate append-only Continuity Sentinel reassessment of that materialized derived "
    "candidate replayed as current and passing inside the accepted-head decision boundary. "
    "Story state, canon, Card Experience, external systems, providers, and Avatars were not mutated."
)

ORPHAN_TRUTH_BOUNDARY = (
    "A pre-materialization artifact, branch, diff, or candidate version has no trusted "
    "partial-merge acceptance record and therefore remains inert. Disposition preserves the "
    "append-only evidence in place; it performs no cleanup, deletion, acceptance, Story-state "
    "mutation, canon mutation, provider invocation, external write, or Avatar participation."
)

# Kept as an import-compatible name for older callers and stored v1 records.
TRUTH_BOUNDARY = LEGACY_TRUTH_BOUNDARY

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class PartialMergeAcceptanceError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any]) -> str:
    return _digest_document({key: _copy(item) for key, item in value.items() if key != "recordDigest"})


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            f"{path} must be a stable identifier",
            status=400,
        )
    return value


def _digest(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            f"{path} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            f"{path} must be non-empty bounded text",
            status=400,
        )
    result = value.strip()
    if any(ord(character) < 32 and character not in "\t\n\r" for character in result):
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            f"{path} contains unsupported control characters",
            status=400,
        )
    return result


def _human_actor(value: Any) -> str:
    actor = _identifier(value, "actorId")
    if not (
        actor == "human"
        or actor.startswith("human:")
        or actor.startswith("requester:")
    ):
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_human_authority_required",
            "partial acceptance requires an authenticated human requester",
            status=403,
        )
    return actor


def validate_acceptance_request(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion",
        "acceptanceId",
        "partialMergeRevisionId",
        "expectedPartialMergeRecordDigest",
        "rewriteVariantId",
        "rewriteRevisionId",
        "expectedRewriteRevisionRecordDigest",
        "expectedWriterVariantId",
        "expectedWriterVariantRecordDigest",
        "expectedSentinelRevisionId",
        "expectedSentinelRecordDigest",
        "derivedBranchId",
        "derivedDiffId",
        "decisionId",
        "decision",
        "expectedHeadVersionId",
        "expectedHeadDigest",
        "idempotencyKey",
        "rationale",
    }
    if not isinstance(value, Mapping):
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            "partial acceptance request must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            "partial acceptance request must match its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    request = _copy(dict(value))
    if request["schemaVersion"] != REQUEST_VERSION or request["decision"] != "accept":
        raise PartialMergeAcceptanceError(
            "partial_merge_acceptance_contract_invalid",
            "schemaVersion is unsupported or decision is not explicit accept",
            status=400,
        )
    for field in (
        "acceptanceId",
        "partialMergeRevisionId",
        "rewriteVariantId",
        "rewriteRevisionId",
        "expectedWriterVariantId",
        "expectedSentinelRevisionId",
        "derivedBranchId",
        "derivedDiffId",
        "decisionId",
        "expectedHeadVersionId",
        "idempotencyKey",
    ):
        request[field] = _identifier(request[field], field)
    for field in (
        "expectedPartialMergeRecordDigest",
        "expectedRewriteRevisionRecordDigest",
        "expectedWriterVariantRecordDigest",
        "expectedSentinelRecordDigest",
        "expectedHeadDigest",
    ):
        request[field] = _digest(request[field], field)
    request["rationale"] = _text(request["rationale"], "rationale")
    return request


def validate_derived_sentinel_command(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion",
        "acceptanceId",
        "revisionId",
        "requestId",
        "idempotencyKey",
        "expectedMaterializationRecordDigest",
        "expectedDerivedDiffId",
        "expectedDerivedDiffRecordDigest",
        "expectedDerivedTargetDigest",
        "expectedSourceSentinelRevisionId",
        "expectedSourceSentinelRecordDigest",
        "expectedConstitutionDigest",
        "expectedParentRevisionId",
        "expectedParentRevisionDigest",
        "analysis",
    }
    if not isinstance(value, Mapping):
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel command must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel command must match its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    command = _copy(dict(value))
    if command["schemaVersion"] != DERIVED_SENTINEL_COMMAND_VERSION:
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel command schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "acceptanceId",
        "revisionId",
        "requestId",
        "idempotencyKey",
        "expectedDerivedDiffId",
        "expectedSourceSentinelRevisionId",
    ):
        command[field] = _identifier(command[field], field)
    for field in (
        "expectedMaterializationRecordDigest",
        "expectedDerivedDiffRecordDigest",
        "expectedDerivedTargetDigest",
        "expectedSourceSentinelRecordDigest",
        "expectedConstitutionDigest",
    ):
        command[field] = _digest(command[field], field)
    for field in ("expectedParentRevisionId", "expectedParentRevisionDigest"):
        if command[field] is not None:
            command[field] = (
                _identifier(command[field], field)
                if field.endswith("Id")
                else _digest(command[field], field)
            )
    if (command["expectedParentRevisionId"] is None) != (
        command["expectedParentRevisionDigest"] is None
    ):
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel parent revision ID and digest must both be null or both be set",
            status=400,
        )
    if not isinstance(command["analysis"], Mapping):
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel analysis must be an object",
            status=400,
        )
    normalized_analysis = _copy(dict(command["analysis"]))
    anchors = normalized_analysis.get("evidenceAnchors")
    if not isinstance(anchors, list):
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            "derived Sentinel analysis.evidenceAnchors must be an array",
            status=400,
        )
    for index, anchor in enumerate(anchors):
        if not isinstance(anchor, Mapping) or anchor.get("sourceKind") not in {
            "accepted-base",
            "derived-candidate",
        }:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_contract_invalid",
                "derived Sentinel evidence must identify accepted-base or derived-candidate",
                status=400,
                details={"evidenceIndex": index},
            )
        if anchor.get("sourceKind") == "derived-candidate":
            anchor["sourceKind"] = "writer-variant"
    synthetic = {
        "schemaVersion": CONTINUITY_SENTINEL_COMMAND_VERSION,
        "sentinelId": command["acceptanceId"],
        "revisionId": command["revisionId"],
        "requestId": command["requestId"],
        "idempotencyKey": command["idempotencyKey"],
        "writerVariantId": command["acceptanceId"],
        "expectedWriterVariantRecordDigest": command[
            "expectedMaterializationRecordDigest"
        ],
        "expectedConstitutionDigest": command["expectedConstitutionDigest"],
        "expectedParentRevisionId": command["expectedParentRevisionId"],
        "expectedParentRevisionDigest": command["expectedParentRevisionDigest"],
        "analysis": normalized_analysis,
    }
    try:
        validated = validate_continuity_sentinel_command(synthetic)["analysis"]
    except ContinuitySentinelError as error:
        raise PartialMergeAcceptanceError(
            "partial_merge_derived_sentinel_contract_invalid",
            str(error),
            status=error.status,
            details={"causeCode": error.code, **error.details},
        ) from error
    for anchor in validated["evidenceAnchors"]:
        if anchor["sourceKind"] == "writer-variant":
            anchor["sourceKind"] = "derived-candidate"
    command["analysis"] = validated
    return command


def validate_orphan_disposition_request(value: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion",
        "dispositionId",
        "orphanKey",
        "expectedDiscoveryDigest",
        "action",
        "reason",
        "idempotencyKey",
    }
    if not isinstance(value, Mapping):
        raise PartialMergeAcceptanceError(
            "partial_merge_orphan_disposition_contract_invalid",
            "orphan disposition request must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise PartialMergeAcceptanceError(
            "partial_merge_orphan_disposition_contract_invalid",
            "orphan disposition request must match its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    request = _copy(dict(value))
    if (
        request["schemaVersion"] != ORPHAN_DISPOSITION_REQUEST_VERSION
        or request["action"] != "preserve-inert"
    ):
        raise PartialMergeAcceptanceError(
            "partial_merge_orphan_disposition_contract_invalid",
            "only the preserve-inert orphan disposition is supported",
            status=400,
        )
    for field in ("dispositionId", "orphanKey", "idempotencyKey"):
        request[field] = _identifier(request[field], field)
    request["expectedDiscoveryDigest"] = _digest(
        request["expectedDiscoveryDigest"], "expectedDiscoveryDigest"
    )
    request["reason"] = _text(request["reason"], "reason", maximum=4_000)
    return request


class PartialMergeAcceptanceStore:
    def __init__(
        self,
        db: Database,
        partial_merges: PartialMergeStore,
        rewrites: RewriteVariantStore,
        sentinels: ContinuitySentinelStore,
        review: RewriteReviewService | None = None,
    ):
        self.db = db
        self.partial_merges = partial_merges
        self.rewrites = rewrites
        self.sentinels = sentinels
        self.branches: BranchDiffStore = partial_merges.branches
        self.artifacts = self.branches.artifacts
        self.tool_authority = self.branches.tool_authority
        self.review = review or RewriteReviewService(
            rewrites,
            sentinels,
            preview_store=partial_merges.previews,
            branch_store=self.branches,
            writer_store=rewrites.writer,
            authority_store=self.tool_authority,
        )
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS partial_merge_acceptance_materializations (
              acceptance_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              partial_merge_id TEXT NOT NULL REFERENCES partial_merge_transactions(id),
              partial_merge_revision_id TEXT NOT NULL REFERENCES partial_merge_revisions(revision_id),
              partial_merge_record_digest TEXT NOT NULL CHECK(length(partial_merge_record_digest)=64),
              rewrite_variant_id TEXT NOT NULL REFERENCES rewrite_variants(rewrite_variant_id),
              rewrite_revision_id TEXT NOT NULL REFERENCES rewrite_variant_revisions(revision_id),
              rewrite_revision_record_digest TEXT NOT NULL CHECK(length(rewrite_revision_record_digest)=64),
              writer_variant_id TEXT NOT NULL REFERENCES writer_generation_variants(variant_id),
              writer_variant_record_digest TEXT NOT NULL CHECK(length(writer_variant_record_digest)=64),
              sentinel_id TEXT NOT NULL REFERENCES continuity_sentinel_runs(sentinel_id),
              sentinel_revision_id TEXT NOT NULL REFERENCES continuity_sentinel_revisions(revision_id),
              sentinel_record_digest TEXT NOT NULL CHECK(length(sentinel_record_digest)=64),
              expected_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              expected_head_digest TEXT NOT NULL CHECK(length(expected_head_digest)=64),
              branch_id TEXT NOT NULL UNIQUE REFERENCES revision_branches(id),
              branch_record_digest TEXT NOT NULL CHECK(length(branch_record_digest)=64),
              diff_id TEXT NOT NULL UNIQUE REFERENCES revision_branch_diffs(id),
              diff_record_digest TEXT NOT NULL CHECK(length(diff_record_digest)=64),
              decision_id TEXT NOT NULL UNIQUE,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key),
              UNIQUE(project_id,partial_merge_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_partial_merge_acceptance_project
              ON partial_merge_acceptance_materializations(project_id,created_at,acceptance_id);

            CREATE TABLE IF NOT EXISTS partial_merge_acceptance_results (
              acceptance_id TEXT PRIMARY KEY REFERENCES partial_merge_acceptance_materializations(acceptance_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              decision_id TEXT NOT NULL UNIQUE REFERENCES revision_head_decisions(id),
              decision_record_digest TEXT NOT NULL CHECK(length(decision_record_digest)=64),
              resulting_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              resulting_head_digest TEXT NOT NULL CHECK(length(resulting_head_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS partial_merge_derived_sentinel_revisions (
              revision_id TEXT PRIMARY KEY,
              acceptance_id TEXT NOT NULL REFERENCES partial_merge_acceptance_materializations(acceptance_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES partial_merge_derived_sentinel_revisions(revision_id),
              parent_revision_digest TEXT,
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              materialization_record_digest TEXT NOT NULL CHECK(length(materialization_record_digest)=64),
              derived_diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              derived_diff_record_digest TEXT NOT NULL CHECK(length(derived_diff_record_digest)=64),
              derived_target_digest TEXT NOT NULL CHECK(length(derived_target_digest)=64),
              source_sentinel_revision_id TEXT NOT NULL REFERENCES continuity_sentinel_revisions(revision_id),
              source_sentinel_record_digest TEXT NOT NULL CHECK(length(source_sentinel_record_digest)=64),
              constitution_digest TEXT NOT NULL CHECK(length(constitution_digest)=64),
              constitution_snapshot_json TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              merge_eligible INTEGER NOT NULL CHECK(merge_eligible IN (0,1)),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(acceptance_id,revision_number),
              UNIQUE(project_id,request_id),
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_partial_merge_derived_sentinel_acceptance
              ON partial_merge_derived_sentinel_revisions(acceptance_id,revision_number);

            CREATE TABLE IF NOT EXISTS partial_merge_acceptance_orphan_dispositions (
              disposition_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              orphan_key TEXT NOT NULL,
              discovery_digest TEXT NOT NULL CHECK(length(discovery_digest)=64),
              idempotency_key TEXT NOT NULL,
              action TEXT NOT NULL CHECK(action='preserve-inert'),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,orphan_key),
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_partial_merge_orphan_disposition_project
              ON partial_merge_acceptance_orphan_dispositions(project_id,created_at,disposition_id);

            CREATE TRIGGER IF NOT EXISTS partial_merge_acceptance_materializations_no_update
            BEFORE UPDATE ON partial_merge_acceptance_materializations
            BEGIN SELECT RAISE(ABORT,'partial merge acceptance materializations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_acceptance_materializations_no_delete
            BEFORE DELETE ON partial_merge_acceptance_materializations
            BEGIN SELECT RAISE(ABORT,'partial merge acceptance materializations are durable'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_acceptance_results_no_update
            BEFORE UPDATE ON partial_merge_acceptance_results
            BEGIN SELECT RAISE(ABORT,'partial merge acceptance results are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_acceptance_results_no_delete
            BEFORE DELETE ON partial_merge_acceptance_results
            BEGIN SELECT RAISE(ABORT,'partial merge acceptance results are durable'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_derived_sentinel_revisions_no_update
            BEFORE UPDATE ON partial_merge_derived_sentinel_revisions
            BEGIN SELECT RAISE(ABORT,'partial-derived Sentinel revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_derived_sentinel_revisions_no_delete
            BEFORE DELETE ON partial_merge_derived_sentinel_revisions
            BEGIN SELECT RAISE(ABORT,'partial-derived Sentinel revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_orphan_dispositions_no_update
            BEFORE UPDATE ON partial_merge_acceptance_orphan_dispositions
            BEGIN SELECT RAISE(ABORT,'partial merge orphan dispositions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS partial_merge_orphan_dispositions_no_delete
            BEFORE DELETE ON partial_merge_acceptance_orphan_dispositions
            BEGIN SELECT RAISE(ABORT,'partial merge orphan dispositions are durable'); END;
            DROP TRIGGER IF EXISTS partial_merge_disposed_orphan_blocks_materialization;
            CREATE TRIGGER partial_merge_disposed_orphan_blocks_materialization
            BEFORE INSERT ON partial_merge_acceptance_materializations
            WHEN EXISTS(
              SELECT 1 FROM partial_merge_acceptance_orphan_dispositions disposition
              WHERE disposition.project_id=NEW.project_id
                AND disposition.orphan_key=(
                  'pma-' || substr(
                    json_extract(NEW.record_json,'$.derivedCandidate.targetSnapshotReferenceId'),
                    length('aref-pma-') + 1,
                    24
                  )
                )
            )
            BEGIN SELECT RAISE(ABORT,'disposed partial merge orphan cannot be rematerialized'); END;
            DROP TRIGGER IF EXISTS partial_merge_disposed_orphan_blocks_branch;
            CREATE TRIGGER partial_merge_disposed_orphan_blocks_branch
            BEFORE INSERT ON revision_branches
            WHEN length(NEW.branch_key)=length('partial-derived-')+24
             AND substr(NEW.branch_key,1,length('partial-derived-'))='partial-derived-'
             AND EXISTS(
               SELECT 1 FROM partial_merge_acceptance_orphan_dispositions disposition
               WHERE disposition.project_id=NEW.project_id
                 AND disposition.orphan_key=(
                   'pma-' || substr(NEW.branch_key,length('partial-derived-')+1,24)
                 )
             )
            BEGIN SELECT RAISE(ABORT,'disposed partial merge orphan cannot create a branch'); END;
            DROP TRIGGER IF EXISTS partial_merge_disposed_orphan_blocks_diff;
            CREATE TRIGGER partial_merge_disposed_orphan_blocks_diff
            BEFORE INSERT ON revision_branch_diffs
            WHEN EXISTS(
              SELECT 1
              FROM revision_branches branch
              JOIN partial_merge_acceptance_orphan_dispositions disposition
                ON disposition.project_id=branch.project_id
               AND disposition.orphan_key=(
                 'pma-' || substr(branch.branch_key,length('partial-derived-')+1,24)
               )
              WHERE branch.id=NEW.branch_id
                AND length(branch.branch_key)=length('partial-derived-')+24
                AND substr(branch.branch_key,1,length('partial-derived-'))='partial-derived-'
            )
            BEGIN SELECT RAISE(ABORT,'disposed partial merge orphan cannot create a diff'); END;

            DROP TRIGGER IF EXISTS partial_merge_projection_blocks_direct_head_accept;
            CREATE TRIGGER partial_merge_projection_blocks_direct_head_accept
            BEFORE INSERT ON revision_head_decisions
            WHEN NEW.proposal_type='branch-diff'
             AND NEW.decision='accept'
             AND EXISTS(
               SELECT 1
               FROM revision_branch_diffs candidate
               JOIN partial_merge_transactions selection
                 ON selection.project_id=candidate.project_id
               JOIN partial_merge_revisions revision
                 ON revision.partial_merge_id=selection.id
               WHERE candidate.project_id=NEW.project_id
                 AND candidate.id=NEW.proposal_id
                 AND json_extract(revision.record_json,'$.transactionProjection.projectedTargetDigest')
                     =candidate.target_artifact_digest
                 AND json_extract(revision.record_json,'$.transactionProjection.projectedUnifiedDiffDigest')
                     =candidate.diff_artifact_digest
             )
             AND NOT EXISTS(
               SELECT 1
               FROM partial_merge_acceptance_materializations trusted
               JOIN revision_branch_diffs candidate ON candidate.id=trusted.diff_id
               JOIN partial_merge_revisions revision
                 ON revision.revision_id=trusted.partial_merge_revision_id
               JOIN rewrite_variant_revisions rewrite
                 ON rewrite.revision_id=trusted.rewrite_revision_id
                AND rewrite.rewrite_variant_id=trusted.rewrite_variant_id
                AND rewrite.project_id=trusted.project_id
               JOIN writer_generation_variants writer
                 ON writer.variant_id=trusted.writer_variant_id
                AND writer.project_id=trusted.project_id
               JOIN continuity_sentinel_runs sentinel
                 ON sentinel.writer_variant_id=writer.variant_id
                AND sentinel.sentinel_id=trusted.sentinel_id
               JOIN continuity_sentinel_revisions assessment
                 ON assessment.sentinel_id=sentinel.sentinel_id
                AND assessment.revision_id=trusted.sentinel_revision_id
               JOIN partial_merge_derived_sentinel_revisions derived_assessment
                 ON derived_assessment.acceptance_id=trusted.acceptance_id
                AND derived_assessment.project_id=trusted.project_id
               JOIN projects current_project
                 ON current_project.id=trusted.project_id
               JOIN manuscript_versions accepted_version
                 ON accepted_version.id=NEW.created_version_id
                AND accepted_version.project_id=NEW.project_id
               JOIN tool_authority_audit decision_authority
                 ON decision_authority.record_id=json_extract(
                   NEW.record_json,'$.toolAuthority.recordId'
                 )
               WHERE trusted.project_id=NEW.project_id
                 AND trusted.diff_id=NEW.proposal_id
                 AND trusted.decision_id=NEW.id
                 AND json_extract(trusted.record_json,'$.decision.proposalType')=NEW.proposal_type
                 AND json_extract(trusted.record_json,'$.decision.proposalId')=NEW.proposal_id
                 AND json_extract(trusted.record_json,'$.decision.decision')=NEW.decision
                 AND json_extract(trusted.record_json,'$.decision.actorId')=NEW.actor_id
                 AND json_extract(trusted.record_json,'$.decision.rationale')
                     =json_extract(NEW.record_json,'$.rationale')
                 AND json_extract(trusted.record_json,'$.decision.expectedHead.manuscriptVersionId')
                     =NEW.expected_head_version_id
                 AND json_extract(trusted.record_json,'$.decision.expectedHead.manuscriptDigest')
                     =NEW.expected_head_digest
                 AND json_valid(NEW.record_json)=1
                 AND json_extract(NEW.record_json,'$.schemaVersion')
                     ='hapa.revision-head-decision.v1'
                 AND json_extract(NEW.record_json,'$.decisionId')=NEW.id
                 AND json_extract(NEW.record_json,'$.projectId')=NEW.project_id
                 AND json_extract(NEW.record_json,'$.sequence')=NEW.sequence
                 AND json_extract(NEW.record_json,'$.previousDecisionId')
                     IS NEW.previous_decision_id
                 AND json_extract(NEW.record_json,'$.previousDecisionDigest')
                     IS NEW.previous_decision_digest
                 AND json_extract(NEW.record_json,'$.proposalType')=NEW.proposal_type
                 AND json_extract(NEW.record_json,'$.proposalId')=NEW.proposal_id
                 AND json_extract(NEW.record_json,'$.decision')=NEW.decision
                 AND json_extract(NEW.record_json,'$.expectedHead.manuscriptVersionId')
                     =NEW.expected_head_version_id
                 AND json_extract(NEW.record_json,'$.expectedHead.manuscriptDigest')
                     =NEW.expected_head_digest
                 AND json_extract(NEW.record_json,'$.resultingHead.manuscriptVersionId')
                     =NEW.resulting_head_version_id
                 AND json_extract(NEW.record_json,'$.resultingHead.manuscriptDigest')
                     =NEW.resulting_head_digest
                 AND json_extract(NEW.record_json,'$.createdManuscriptVersionId')
                     =NEW.created_version_id
                 AND json_extract(NEW.record_json,'$.actorId')=NEW.actor_id
                 AND json_extract(NEW.record_json,'$.createdAt')=NEW.created_at
                 AND json_extract(NEW.record_json,'$.recordDigest')=NEW.record_digest
                 AND NEW.record_digest !=
                     '0000000000000000000000000000000000000000000000000000000000000000'
                 AND json_extract(NEW.record_json,'$.authority.proposalOnly')=0
                 AND json_extract(NEW.record_json,'$.authority.humanDecisionRequired')=1
                 AND json_extract(NEW.record_json,'$.authority.humanDecisionVerified')=1
                 AND json_extract(NEW.record_json,'$.authority.acceptedHeadMutationPerformed')=1
                 AND json_extract(NEW.record_json,'$.authority.manuscriptVersionCreated')=1
                 AND json_extract(NEW.record_json,'$.authority.rollbackPerformed')=0
                 AND json_extract(NEW.record_json,'$.authority.providerInference')='not-invoked'
                 AND json_extract(NEW.record_json,'$.authority.avatarParticipation')='not-invoked'
                 AND NEW.created_version_id IS NOT NULL
                 AND NEW.resulting_head_version_id=NEW.created_version_id
                 AND NEW.resulting_head_digest=candidate.target_artifact_digest
                 AND accepted_version.parent_version_id=NEW.expected_head_version_id
                 AND accepted_version.content_digest=NEW.resulting_head_digest
                 AND accepted_version.accepted=1
                 AND decision_authority.target_project_id=NEW.project_id
                 AND decision_authority.actor_id=NEW.actor_id
                 AND decision_authority.scope='accepted-head'
                 AND decision_authority.action='merge'
                 AND decision_authority.decision='allow'
                 AND decision_authority.policy_version=json_extract(
                   NEW.record_json,'$.toolAuthority.policyVersion'
                 )
                 AND decision_authority.target_digest=json_extract(
                   NEW.record_json,'$.toolAuthority.targetDigest'
                 )
                 AND decision_authority.record_digest=json_extract(
                   NEW.record_json,'$.toolAuthority.recordDigest'
                 )
                 AND json_extract(decision_authority.target_json,'$.resourceType')
                     ='accepted-head'
                 AND json_extract(decision_authority.target_json,'$.resourceId')=NEW.id
                 AND json_extract(decision_authority.target_json,'$.subjectId')=NEW.proposal_id
                 AND json_extract(decision_authority.target_json,'$.operation')='accept'
                 AND json_extract(decision_authority.target_json,'$.expectedStateDigest')
                     =NEW.expected_head_digest
                 AND trusted.expected_head_version_id=NEW.expected_head_version_id
                 AND trusted.expected_head_digest=NEW.expected_head_digest
                 AND revision.record_digest=trusted.partial_merge_record_digest
                 AND revision.revision_number=(
                   SELECT MAX(latest.revision_number)
                   FROM partial_merge_revisions latest
                   WHERE latest.partial_merge_id=revision.partial_merge_id
                 )
                 AND rewrite.record_digest=trusted.rewrite_revision_record_digest
                 AND rewrite.revision_number=(
                   SELECT MAX(latest.revision_number)
                   FROM rewrite_variant_revisions latest
                   WHERE latest.rewrite_variant_id=rewrite.rewrite_variant_id
                     AND latest.project_id=rewrite.project_id
                 )
                 AND writer.record_digest=trusted.writer_variant_record_digest
                 AND candidate.target_artifact_digest=json_extract(
                   revision.record_json,'$.transactionProjection.projectedTargetDigest'
                 )
                 AND candidate.diff_artifact_digest=json_extract(
                   revision.record_json,'$.transactionProjection.projectedUnifiedDiffDigest'
                 )
                 AND assessment.merge_eligible=1
                 AND assessment.record_digest=trusted.sentinel_record_digest
                 AND assessment.revision_number=(
                   SELECT MAX(latest.revision_number)
                   FROM continuity_sentinel_revisions latest
                   WHERE latest.sentinel_id=sentinel.sentinel_id
                 )
                 AND derived_assessment.revision_number=(
                   SELECT MAX(latest.revision_number)
                   FROM partial_merge_derived_sentinel_revisions latest
                   WHERE latest.acceptance_id=trusted.acceptance_id
                 )
                 AND derived_assessment.merge_eligible=1
                 AND derived_assessment.materialization_record_digest=trusted.record_digest
                 AND derived_assessment.derived_diff_id=candidate.id
                 AND derived_assessment.derived_diff_record_digest=candidate.record_digest
                 AND derived_assessment.derived_target_digest=candidate.target_artifact_digest
                 AND derived_assessment.source_sentinel_revision_id=trusted.sentinel_revision_id
                 AND derived_assessment.source_sentinel_record_digest=trusted.sentinel_record_digest
                 AND derived_assessment.constitution_snapshot_json=current_project.constitution_json
                 AND json_valid(derived_assessment.command_json)=1
                 AND json_valid(derived_assessment.record_json)=1
                 AND json_extract(derived_assessment.command_json,'$.schemaVersion')
                     ='hapa.partial-merge-derived-sentinel-command.v1'
                 AND json_extract(derived_assessment.command_json,'$.acceptanceId')
                     =trusted.acceptance_id
                 AND json_extract(derived_assessment.command_json,'$.revisionId')
                     =derived_assessment.revision_id
                 AND json_extract(derived_assessment.command_json,'$.expectedMaterializationRecordDigest')
                     =trusted.record_digest
                 AND json_extract(derived_assessment.command_json,'$.expectedDerivedDiffId')
                     =candidate.id
                 AND json_extract(derived_assessment.command_json,'$.expectedDerivedDiffRecordDigest')
                     =candidate.record_digest
                 AND json_extract(derived_assessment.command_json,'$.expectedDerivedTargetDigest')
                     =candidate.target_artifact_digest
                 AND json_extract(derived_assessment.command_json,'$.expectedSourceSentinelRevisionId')
                     =trusted.sentinel_revision_id
                 AND json_extract(derived_assessment.command_json,'$.expectedSourceSentinelRecordDigest')
                     =trusted.sentinel_record_digest
                 AND json_extract(derived_assessment.command_json,'$.expectedConstitutionDigest')
                     =derived_assessment.constitution_digest
                 AND json_extract(derived_assessment.record_json,'$.schemaVersion')
                     ='hapa.partial-merge-derived-sentinel-revision.v1'
                 AND json_extract(derived_assessment.record_json,'$.acceptanceId')
                     =trusted.acceptance_id
                 AND json_extract(derived_assessment.record_json,'$.projectId')=NEW.project_id
                 AND json_extract(derived_assessment.record_json,'$.revisionId')
                     =derived_assessment.revision_id
                 AND json_extract(derived_assessment.record_json,'$.revisionNumber')
                     =derived_assessment.revision_number
                 AND json_extract(derived_assessment.record_json,'$.parentRevisionId')
                     IS derived_assessment.parent_revision_id
                 AND json_extract(derived_assessment.record_json,'$.parentRevisionDigest')
                     IS derived_assessment.parent_revision_digest
                 AND json_extract(derived_assessment.record_json,'$.commandDigest')
                     =derived_assessment.command_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.materialization.recordDigest')
                     =trusted.record_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.derivedCandidate.diffId')
                     =candidate.id
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.derivedCandidate.diffRecordDigest')
                     =candidate.record_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.derivedCandidate.targetDigest')
                     =candidate.target_artifact_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.sourceWriterSentinel.revisionId')
                     =trusted.sentinel_revision_id
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.sourceWriterSentinel.recordDigest')
                     =trusted.sentinel_record_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.constitution.recordDigest')
                     =derived_assessment.constitution_digest
                 AND json_extract(derived_assessment.record_json,'$.sourceBinding.constitution.snapshotJson')
                     =derived_assessment.constitution_snapshot_json
                 AND json_extract(derived_assessment.record_json,'$.verdict.mergeEligible')=1
                 AND json_extract(derived_assessment.record_json,'$.authority.independentDerivedCandidateAssessment')=1
                 AND json_extract(derived_assessment.record_json,'$.authority.acceptedHeadMutationPerformed')=0
                 AND json_extract(derived_assessment.record_json,'$.authority.storyStateMutationPerformed')=0
                 AND json_extract(derived_assessment.record_json,'$.authority.canonMutationPerformed')=0
                 AND json_extract(derived_assessment.record_json,'$.authority.avatarParticipation')='not-invoked'
                 AND json_extract(derived_assessment.record_json,'$.recordDigest')
                     =derived_assessment.record_digest
                 AND hapa_partial_merge_acceptance_permit(
                   trusted.acceptance_id,
                   trusted.record_digest,
                   trusted.request_digest,
                   NEW.id,
                   NEW.proposal_id,
                   NEW.actor_id,
                   NEW.expected_head_version_id,
                   NEW.expected_head_digest,
                   json_extract(NEW.record_json,'$.rationale'),
                   derived_assessment.revision_id,
                   derived_assessment.record_digest
                 )=1
             )
            BEGIN SELECT RAISE(ABORT,'partial_merge_projection_requires_reviewed_writer_lineage'); END;
            """
        )
        self.db.connection.commit()

    def _head(self, project_id: str) -> dict[str, str]:
        row = self.db.one(
            """SELECT p.current_manuscript_version_id AS version_id,m.content_digest
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id AND m.project_id=p.id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown", "project was not found", status=404
            )
        if not row.get("version_id") or not row.get("content_digest"):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_head_missing",
                "project has no accepted manuscript head",
            )
        return {
            "manuscriptVersionId": str(row["version_id"]),
            "manuscriptDigest": str(row["content_digest"]),
        }

    @staticmethod
    def _authority_binding(value: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "recordId": value["recordId"],
            "recordDigest": value["recordDigest"],
            "decision": value["decision"],
            "policyVersion": value["policyVersion"],
            "targetDigest": value["targetDigest"],
        }

    def _authority_replay(
        self,
        project_id: str,
        binding: Mapping[str, Any],
        *,
        scope: str,
        action: str,
        resource_type: str,
        resource_id: str,
        subject_id: str | None,
        operation: str,
        expected_state_digest: str,
    ) -> dict[str, Any]:
        try:
            replay = self.tool_authority.replay(
                str(binding.get("recordId")), project_id=project_id
            )
        except ToolAuthorityError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_lineage_invalid",
                "Tool Authority audit linkage failed replay",
                details={"stage": "tool-authority"},
            ) from error
        record = replay.get("record", {})
        target = record.get("exactTarget", {}) if isinstance(record, Mapping) else {}
        if (
            replay.get("valid") is not True
            or record.get("recordDigest") != binding.get("recordDigest")
            or record.get("decision") != "allow"
            or record.get("scope") != scope
            or record.get("action") != action
            or record.get("policyVersion") != binding.get("policyVersion")
            or record.get("targetDigest") != binding.get("targetDigest")
            or target.get("resourceType") != resource_type
            or target.get("resourceId") != resource_id
            or target.get("subjectId") != subject_id
            or target.get("operation") != operation
            or target.get("expectedStateDigest") != expected_state_digest
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_lineage_invalid",
                "Tool Authority audit linkage does not match the exact operation",
                details={"stage": "tool-authority"},
            )
        return record

    def _source(
        self,
        project_id: str,
        partial_merge_id: str,
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        try:
            partial = self.partial_merges.get(
                project_id,
                partial_merge_id,
                revision_id=request["partialMergeRevisionId"],
            )
            self.partial_merges.replay(project_id, partial_merge_id)
            self.rewrites.replay(project_id, request["rewriteVariantId"])
            rewrite = self.rewrites.get(project_id, request["rewriteVariantId"])
            review = self.review.get(
                project_id,
                request["rewriteVariantId"],
                revision_id=request["rewriteRevisionId"],
            )
        except (PartialMergeError, RewriteVariantError, RewriteReviewError) as error:
            if getattr(error, "status", None) == 404:
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_unknown",
                    "partial merge or rewrite does not belong to the project",
                    status=404,
                ) from error
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_lineage_invalid",
                "partial merge or rewrite lineage failed exact replay",
                details={"stage": type(error).__name__},
            ) from error
        if rewrite is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown",
                "rewrite does not belong to the project",
                status=404,
            )
        revision = partial["revision"]
        current_partial = self.db.one(
            """SELECT revision_id FROM partial_merge_revisions
               WHERE partial_merge_id=? ORDER BY revision_number DESC LIMIT 1""",
            (partial_merge_id,),
        )
        rewrite_revision = next(
            (
                item
                for item in rewrite["revisions"]
                if item["revisionId"] == request["rewriteRevisionId"]
            ),
            None,
        )
        if (
            revision["revisionId"] != request["partialMergeRevisionId"]
            or revision["recordDigest"] != request["expectedPartialMergeRecordDigest"]
            or current_partial is None
            or current_partial["revision_id"] != revision["revisionId"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_source_stale",
                "partial acceptance must bind the exact current partial-merge revision",
            )
        if (
            rewrite_revision is None
            or rewrite_revision["recordDigest"]
            != request["expectedRewriteRevisionRecordDigest"]
            or rewrite["currentRevision"]["revisionId"] != rewrite_revision["revisionId"]
            or review["selectedRevisionIsCurrent"] is not True
            or rewrite_revision["action"] not in {"import-provider-variant", "rollback"}
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_rewrite_stale",
                "partial acceptance requires the current original Writer candidate or a current rollback to it",
            )
        source_diff = revision["sourceBindings"]["diff"]
        candidate = rewrite_revision["candidate"]
        root = rewrite["rewriteVariant"]
        if (
            source_diff["diffId"] != candidate["diffId"]
            or source_diff["diffRecordDigest"] != candidate["diffRecordDigest"]
            or root["sourceBinding"]["writerVariantId"]
            != request["expectedWriterVariantId"]
            or root["sourceBinding"]["writerVariantRecordDigest"]
            != request["expectedWriterVariantRecordDigest"]
            or review["provenance"]["writer"]["variant"]["variantId"]
            != request["expectedWriterVariantId"]
            or review["provenance"]["writer"]["variant"]["recordDigest"]
            != request["expectedWriterVariantRecordDigest"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_lineage_mismatch",
                "partial selection, Rewrite revision, and Writer variant do not bind the same candidate",
            )
        head = self._head(project_id)
        expected_head = {
            "manuscriptVersionId": request["expectedHeadVersionId"],
            "manuscriptDigest": request["expectedHeadDigest"],
        }
        if (
            head != expected_head
            or revision["sourceBindings"]["acceptedHead"] != expected_head
            or {
                "manuscriptVersionId": root["baseBinding"].get("manuscriptVersionId"),
                "manuscriptDigest": root["baseBinding"].get("manuscriptDigest"),
            }
            != expected_head
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_head_stale",
                "accepted-head compare-and-swap binding is stale",
            )
        if partial["sourceStatus"]["current"] is not True:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_source_stale",
                "partial merge source branch, preview, or Story binding moved",
            )
        sentinel = review["continuitySentinel"]
        if (
            review["eligibility"]["eligible"] is not True
            or sentinel["state"] != "assessed"
            or sentinel["appliesToSelectedCandidate"] is not True
            or sentinel["replayValid"] is not True
            or sentinel["mergeEligible"] is not True
            or sentinel["revisionId"] != request["expectedSentinelRevisionId"]
            or sentinel["recordDigest"] != request["expectedSentinelRecordDigest"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_sentinel_required",
                "the exact source Writer candidate requires its current passing Continuity Sentinel",
            )
        selections = revision["decision"]["selections"]
        accepted_prose = [
            item
            for item in selections
            if item["kind"] == "prose-span" and item["disposition"] == "accept"
        ]
        discarded_prose = [
            item
            for item in selections
            if item["kind"] == "prose-span" and item["disposition"] == "discard"
        ]
        accepted_state = [
            item
            for item in selections
            if item["kind"] == "story-state" and item["disposition"] == "accept"
        ]
        if not accepted_prose or not discarded_prose or accepted_state:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_selection_invalid",
                "materialization requires a genuine prose subset and cannot silently accept Story state",
            )
        sentinel_result = sentinel["result"]
        return {
            "partial": partial,
            "rewrite": rewrite,
            "rewriteRevision": rewrite_revision,
            "review": review,
            "sentinel": sentinel_result,
            "sentinelProjection": sentinel,
            "head": expected_head,
        }

    def _record_row(self, acceptance_id: str) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM partial_merge_acceptance_materializations WHERE acceptance_id=?",
            (acceptance_id,),
        )

    def _materialization_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        if (
            not isinstance(record, Mapping)
            or record.get("schemaVersion") != MATERIALIZATION_VERSION
            or record.get("storeVersion") != STORE_VERSION
            or record.get("acceptanceId") != row.get("acceptance_id")
            or record.get("projectId") != row.get("project_id")
            or record.get("partialMerge", {}).get("partialMergeId")
            != row.get("partial_merge_id")
            or record.get("partialMerge", {}).get("revisionId")
            != row.get("partial_merge_revision_id")
            or record.get("partialMerge", {}).get("recordDigest")
            != row.get("partial_merge_record_digest")
            or record.get("rewrite", {}).get("rewriteVariantId")
            != row.get("rewrite_variant_id")
            or record.get("rewrite", {}).get("revisionId")
            != row.get("rewrite_revision_id")
            or record.get("rewrite", {}).get("recordDigest")
            != row.get("rewrite_revision_record_digest")
            or record.get("writer", {}).get("variantId") != row.get("writer_variant_id")
            or record.get("writer", {}).get("recordDigest")
            != row.get("writer_variant_record_digest")
            or record.get("sentinel", {}).get("revisionId")
            != row.get("sentinel_revision_id")
            or record.get("sentinel", {}).get("recordDigest")
            != row.get("sentinel_record_digest")
            or record.get("expectedHead")
            != {
                "manuscriptVersionId": row.get("expected_head_version_id"),
                "manuscriptDigest": row.get("expected_head_digest"),
            }
            or record.get("derivedCandidate", {}).get("branchId") != row.get("branch_id")
            or record.get("derivedCandidate", {}).get("branchRecordDigest")
            != row.get("branch_record_digest")
            or record.get("derivedCandidate", {}).get("diffId") != row.get("diff_id")
            or record.get("derivedCandidate", {}).get("diffRecordDigest")
            != row.get("diff_record_digest")
            or record.get("decision", {}).get("decisionId") != row.get("decision_id")
            or record.get("decision", {}).get("proposalType") != "branch-diff"
            or record.get("decision", {}).get("proposalId") != row.get("diff_id")
            or record.get("decision", {}).get("decision") != "accept"
            or record.get("decision", {}).get("expectedHead")
            != record.get("expectedHead")
            or record.get("decision", {}).get("actorId") != row.get("actor_id")
            or record.get("decision", {}).get("requestDigest")
            != row.get("request_digest")
            or record.get("request", {}).get("idempotencyKey")
            != row.get("idempotency_key")
            or record.get("request", {}).get("requestDigest") != row.get("request_digest")
            or record.get("actorId") != row.get("actor_id")
            or record.get("createdAt") != row.get("created_at")
            or record.get("authority") != MATERIALIZATION_AUTHORITY
            or record.get("truthBoundary") != TRUTH_BOUNDARY
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed(record)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_store_tampered",
                "partial-derived materialization failed immutable replay",
            )
        return _copy(dict(record))

    def _result_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        version = record.get("schemaVersion") if isinstance(record, Mapping) else None
        legacy = version == LEGACY_ACCEPTANCE_VERSION
        derived = record.get("derivedSentinel") if isinstance(record, Mapping) else None
        if (
            not isinstance(record, Mapping)
            or version not in {LEGACY_ACCEPTANCE_VERSION, ACCEPTANCE_VERSION}
            or record.get("storeVersion") != STORE_VERSION
            or record.get("acceptanceId") != row.get("acceptance_id")
            or record.get("projectId") != row.get("project_id")
            or record.get("decision", {}).get("decisionId") != row.get("decision_id")
            or record.get("decision", {}).get("recordDigest")
            != row.get("decision_record_digest")
            or record.get("resultingHead")
            != {
                "manuscriptVersionId": row.get("resulting_head_version_id"),
                "manuscriptDigest": row.get("resulting_head_digest"),
            }
            or record.get("actorId") != row.get("actor_id")
            or record.get("createdAt") != row.get("created_at")
            or record.get("authority")
            != (LEGACY_ACCEPTANCE_AUTHORITY if legacy else ACCEPTANCE_AUTHORITY)
            or record.get("truthBoundary")
            != (LEGACY_TRUTH_BOUNDARY if legacy else ACCEPTANCE_TRUTH_BOUNDARY)
            or (
                not legacy
                and (
                    not isinstance(derived, Mapping)
                    or not _IDENTIFIER_RE.fullmatch(str(derived.get("revisionId", "")))
                    or not _DIGEST_RE.fullmatch(str(derived.get("recordDigest", "")))
                    or derived.get("mergeEligible") is not True
                    or derived.get("mergeEligibility")
                    != "eligible-for-separate-human-merge-review"
                )
            )
            or (legacy and "derivedSentinel" in record)
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed(record)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_store_tampered",
                "partial acceptance result failed immutable replay",
            )
        return _copy(dict(record))

    @staticmethod
    def _derived_operation_state(
        partial: Mapping[str, Any],
    ) -> dict[str, dict[str, Any]]:
        accepted = sorted(
            (
                item
                for item in partial["proseComparisons"]
                if item["disposition"] == "accept"
            ),
            key=lambda item: (
                item["baseStartOffset"],
                item["baseEndOffset"],
                item["operationId"],
            ),
        )
        delta = 0
        result: dict[str, dict[str, Any]] = {}
        for item in accepted:
            target_start = int(item["baseStartOffset"]) + delta
            target_end = target_start + len(item["afterText"])
            result[item["operationId"]] = {
                "operationId": item["operationId"],
                "permission": {
                    "baseStartOffset": item["baseStartOffset"],
                    "baseEndOffset": item["baseEndOffset"],
                    "beforeDigest": item["beforeDigest"],
                },
                "result": {
                    "targetStartOffset": target_start,
                    "targetEndOffset": target_end,
                    "afterDigest": item["afterDigest"],
                },
            }
            delta += len(item["afterText"]) - (
                int(item["baseEndOffset"]) - int(item["baseStartOffset"])
            )
        return result

    def _derived_source_state(
        self,
        materialization: Mapping[str, Any],
        *,
        require_current: bool,
        constitution_snapshot_json: str | None = None,
    ) -> dict[str, Any]:
        project_id = str(materialization["projectId"])
        try:
            partial = self.partial_merges.get(
                project_id,
                materialization["partialMerge"]["partialMergeId"],
                revision_id=materialization["partialMerge"]["revisionId"],
            )
            self.partial_merges.replay(
                project_id, materialization["partialMerge"]["partialMergeId"]
            )
            diff = self.branches.get_diff(
                project_id, materialization["derivedCandidate"]["diffId"]
            )
            diff_replay = self.branches.replay_diff(
                project_id, materialization["derivedCandidate"]["diffId"]
            )
            sentinel_replay = self.sentinels.replay(
                project_id, materialization["sentinel"]["sentinelId"]
            )
            sentinel_detail = self.sentinels.get(
                project_id,
                materialization["sentinel"]["sentinelId"],
                revision_id=materialization["sentinel"]["revisionId"],
            )
        except (
            PartialMergeError,
            BranchDiffError,
            ContinuitySentinelError,
            ArtifactStoreError,
        ) as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived Sentinel source lineage failed replay",
                details={"stage": type(error).__name__},
            ) from error
        if diff is None or sentinel_detail is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived candidate or source Writer Sentinel is missing",
            )
        sentinel_record = sentinel_detail["revision"]
        if (
            partial["revision"]["recordDigest"]
            != materialization["partialMerge"]["recordDigest"]
            or partial["projectedCandidate"]["projectionDigest"]
            != materialization["partialMerge"]["projectionDigest"]
            or diff_replay.get("valid") is not True
            or diff["recordDigest"]
            != materialization["derivedCandidate"]["diffRecordDigest"]
            or diff["target"]["snapshotDigest"]
            != materialization["derivedCandidate"]["targetDigest"]
            or diff["diffArtifact"]["digest"]
            != materialization["derivedCandidate"]["diffArtifactDigest"]
            or sentinel_replay.get("valid") is not True
            or sentinel_record.get("revisionId")
            != materialization["sentinel"]["revisionId"]
            or sentinel_record.get("recordDigest")
            != materialization["sentinel"]["recordDigest"]
            or sentinel_record.get("verdict", {}).get("mergeEligible") is not True
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived Sentinel source bindings drifted or no longer replay",
            )
        base_row = self.db.one(
            "SELECT content,content_digest,accepted FROM manuscript_versions WHERE id=? AND project_id=?",
            (
                materialization["expectedHead"]["manuscriptVersionId"],
                project_id,
            ),
        )
        project = self.db.one(
            "SELECT current_manuscript_version_id,constitution_json FROM projects WHERE id=?",
            (project_id,),
        )
        if (
            base_row is None
            or project is None
            or not bool(base_row["accepted"])
            or base_row["content_digest"]
            != materialization["expectedHead"]["manuscriptDigest"]
            or digest_text(base_row["content"]) != base_row["content_digest"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "accepted base failed exact replay",
            )
        try:
            self.artifacts.replay_reference(
                project_id,
                materialization["derivedCandidate"]["targetSnapshotReferenceId"],
            )
            candidate_text = self.artifacts.read_text(
                project_id,
                materialization["derivedCandidate"]["targetSnapshotReferenceId"],
            )
        except ArtifactStoreError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived candidate artifact failed replay",
            ) from error
        if digest_text(candidate_text) != materialization["derivedCandidate"]["targetDigest"]:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived candidate text digest does not match materialization",
            )
        current_partial = self.db.one(
            """SELECT revision_id FROM partial_merge_revisions
               WHERE partial_merge_id=? ORDER BY revision_number DESC LIMIT 1""",
            (materialization["partialMerge"]["partialMergeId"],),
        )
        current_rewrite = self.db.one(
            """SELECT revision_id FROM rewrite_variant_revisions
               WHERE rewrite_variant_id=? AND project_id=?
               ORDER BY revision_number DESC LIMIT 1""",
            (materialization["rewrite"]["rewriteVariantId"], project_id),
        )
        current_sentinel = self.db.one(
            """SELECT revision_id FROM continuity_sentinel_revisions
               WHERE sentinel_id=? ORDER BY revision_number DESC LIMIT 1""",
            (materialization["sentinel"]["sentinelId"],),
        )
        if require_current and (
            project["current_manuscript_version_id"]
            != materialization["expectedHead"]["manuscriptVersionId"]
            or current_partial is None
            or current_partial["revision_id"]
            != materialization["partialMerge"]["revisionId"]
            or current_rewrite is None
            or current_rewrite["revision_id"] != materialization["rewrite"]["revisionId"]
            or current_sentinel is None
            or current_sentinel["revision_id"] != materialization["sentinel"]["revisionId"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_stale",
                "derived Sentinel requires current partial, Rewrite, source Sentinel, and accepted head bindings",
            )
        snapshot_json = (
            project["constitution_json"]
            if constitution_snapshot_json is None
            else constitution_snapshot_json
        )
        constitution = json_load(snapshot_json, None)
        if not isinstance(constitution, Mapping):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "bound constitution snapshot is invalid",
            )
        constitution_digest = _digest_document(constitution)
        source_constitution = sentinel_record.get("sourceBinding", {}).get(
            "constitution", {}
        )
        if (
            source_constitution.get("recordDigest") != constitution_digest
            or json_load(source_constitution.get("snapshotJson"), None)
            != constitution
            or (require_current and project["constitution_json"] != snapshot_json)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_constitution_stale",
                "derived Sentinel must reassess against the exact current source-bound constitution",
            )
        operations = self._derived_operation_state(partial)
        expected_operation_ids = set(
            materialization["partialMerge"]["acceptedOperationIds"]
        )
        if set(operations) != expected_operation_ids:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_source_invalid",
                "derived operation projection does not match the materialized accepted subset",
            )
        for operation in operations.values():
            permission = operation["permission"]
            result = operation["result"]
            if (
                digest_text(
                    base_row["content"][
                        permission["baseStartOffset"] : permission["baseEndOffset"]
                    ]
                )
                != permission["beforeDigest"]
                or digest_text(
                    candidate_text[
                        result["targetStartOffset"] : result["targetEndOffset"]
                    ]
                )
                != result["afterDigest"]
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_derived_sentinel_source_invalid",
                    "derived operation offsets do not replay against exact base and candidate text",
                )
        constraints = [
            {
                "constraintId": item["constraintId"],
                "statement": item["statement"],
                "criticality": item["criticality"],
                "authority": _copy(item["authority"]),
            }
            for item in sentinel_record["analysis"]["canonConstraints"]
        ]
        return {
            "partial": partial,
            "diff": diff,
            "sourceSentinel": sentinel_record,
            "baseText": base_row["content"],
            "candidateText": candidate_text,
            "constitution": _copy(dict(constitution)),
            "constitutionDigest": constitution_digest,
            "constitutionSnapshotJson": snapshot_json,
            "constraints": constraints,
            "sourceOperations": operations,
            "sourceOperationIds": set(operations),
        }

    @staticmethod
    def _derived_source_binding(
        materialization: Mapping[str, Any], state: Mapping[str, Any]
    ) -> dict[str, Any]:
        return {
            "materialization": {
                "acceptanceId": materialization["acceptanceId"],
                "recordDigest": materialization["recordDigest"],
                "partialMergeRevisionId": materialization["partialMerge"]["revisionId"],
            },
            "derivedCandidate": {
                "branchId": materialization["derivedCandidate"]["branchId"],
                "branchRecordDigest": materialization["derivedCandidate"]["branchRecordDigest"],
                "diffId": materialization["derivedCandidate"]["diffId"],
                "diffRecordDigest": materialization["derivedCandidate"]["diffRecordDigest"],
                "targetSnapshotReferenceId": materialization["derivedCandidate"][
                    "targetSnapshotReferenceId"
                ],
                "targetDigest": materialization["derivedCandidate"]["targetDigest"],
                "diffArtifactReferenceId": materialization["derivedCandidate"][
                    "diffArtifactReferenceId"
                ],
                "diffArtifactDigest": materialization["derivedCandidate"][
                    "diffArtifactDigest"
                ],
            },
            "acceptedBase": _copy(materialization["expectedHead"]),
            "sourceWriterSentinel": {
                "sentinelId": materialization["sentinel"]["sentinelId"],
                "revisionId": materialization["sentinel"]["revisionId"],
                "recordDigest": materialization["sentinel"]["recordDigest"],
            },
            "constitution": {
                "projectId": materialization["projectId"],
                "recordDigest": state["constitutionDigest"],
                "snapshotJson": state["constitutionSnapshotJson"],
            },
            "acceptedOperationIds": sorted(state["sourceOperationIds"]),
        }

    def _derived_sentinel_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        source = record.get("sourceBinding", {}) if isinstance(record, Mapping) else {}
        if (
            not isinstance(record, Mapping)
            or record.get("schemaVersion") != DERIVED_SENTINEL_REVISION_VERSION
            or record.get("storeVersion") != STORE_VERSION
            or record.get("revisionId") != row.get("revision_id")
            or record.get("acceptanceId") != row.get("acceptance_id")
            or record.get("projectId") != row.get("project_id")
            or record.get("revisionNumber") != row.get("revision_number")
            or record.get("parentRevisionId") != row.get("parent_revision_id")
            or record.get("parentRevisionDigest") != row.get("parent_revision_digest")
            or record.get("requestId") != row.get("request_id")
            or record.get("commandDigest") != row.get("command_digest")
            or source.get("materialization", {}).get("recordDigest")
            != row.get("materialization_record_digest")
            or source.get("derivedCandidate", {}).get("diffId")
            != row.get("derived_diff_id")
            or source.get("derivedCandidate", {}).get("diffRecordDigest")
            != row.get("derived_diff_record_digest")
            or source.get("derivedCandidate", {}).get("targetDigest")
            != row.get("derived_target_digest")
            or source.get("sourceWriterSentinel", {}).get("revisionId")
            != row.get("source_sentinel_revision_id")
            or source.get("sourceWriterSentinel", {}).get("recordDigest")
            != row.get("source_sentinel_record_digest")
            or source.get("constitution", {}).get("recordDigest")
            != row.get("constitution_digest")
            or source.get("constitution", {}).get("snapshotJson")
            != row.get("constitution_snapshot_json")
            or record.get("verdict", {}).get("mergeEligible")
            != bool(row.get("merge_eligible"))
            or record.get("authority") != DERIVED_SENTINEL_AUTHORITY
            or record.get("truthBoundary") != DERIVED_SENTINEL_TRUTH_BOUNDARY
            or record.get("actorId") != row.get("actor_id")
            or record.get("createdAt") != row.get("created_at")
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed(record)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_store_tampered",
                "partial-derived Sentinel revision failed immutable replay",
            )
        return _copy(dict(record))

    def _latest_derived_sentinel(
        self, project_id: str, acceptance_id: str
    ) -> dict[str, Any] | None:
        row = self.db.one(
            """SELECT * FROM partial_merge_derived_sentinel_revisions
               WHERE project_id=? AND acceptance_id=?
               ORDER BY revision_number DESC LIMIT 1""",
            (project_id, acceptance_id),
        )
        return self._derived_sentinel_document(row) if row is not None else None

    def derived_sentinel_template(
        self, project_id: str, acceptance_id: str
    ) -> dict[str, Any]:
        materialization = self.get(project_id, acceptance_id)["materialization"]
        state = self._derived_source_state(materialization, require_current=True)
        latest = self._latest_derived_sentinel(project_id, acceptance_id)
        return {
            "schemaVersion": DERIVED_SENTINEL_TEMPLATE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "acceptanceId": acceptance_id,
            "sourceBinding": self._derived_source_binding(materialization, state),
            "expectedMaterializationRecordDigest": materialization["recordDigest"],
            "expectedDerivedDiffId": materialization["derivedCandidate"]["diffId"],
            "expectedDerivedDiffRecordDigest": materialization["derivedCandidate"][
                "diffRecordDigest"
            ],
            "expectedDerivedTargetDigest": materialization["derivedCandidate"][
                "targetDigest"
            ],
            "expectedSourceSentinelRevisionId": materialization["sentinel"]["revisionId"],
            "expectedSourceSentinelRecordDigest": materialization["sentinel"][
                "recordDigest"
            ],
            "expectedConstitutionDigest": state["constitutionDigest"],
            "sourceOperationIds": sorted(state["sourceOperationIds"]),
            "requiredDomains": list(CONTINUITY_SENTINEL_DOMAINS),
            "requiredCanonConstraints": _copy(state["constraints"]),
            "latestRevision": (
                {
                    "revisionId": latest["revisionId"],
                    "recordDigest": latest["recordDigest"],
                    "mergeEligible": latest["verdict"]["mergeEligible"],
                }
                if latest is not None
                else None
            ),
            "thresholdPolicy": _copy(CONTINUITY_SENTINEL_THRESHOLDS),
            "instructions": {
                "domainCoverage": "Assess every Sentinel domain explicitly in canonical order.",
                "evidence": "Anchor every assessment to exact accepted-base or derived-candidate offsets.",
                "operationCoverage": "Cover every accepted partial-derived operation; discarded operations are not candidate changes.",
                "authority": "A passing reassessment enables only the separately sealed human accepted-head decision.",
            },
            "authority": _copy(DERIVED_SENTINEL_AUTHORITY),
            "truthBoundary": DERIVED_SENTINEL_TRUTH_BOUNDARY,
        }

    def append_derived_sentinel(
        self,
        project_id: str,
        acceptance_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        acceptance_id = _identifier(acceptance_id, "acceptanceId")
        actor_id = _identifier(actor_id, "actorId")
        command = validate_derived_sentinel_command(value)
        if command["acceptanceId"] != acceptance_id:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_contract_invalid",
                "command acceptanceId must match the route",
                status=400,
            )
        materialization_row = self.db.one(
            """SELECT * FROM partial_merge_acceptance_materializations
               WHERE project_id=? AND acceptance_id=?""",
            (project_id, acceptance_id),
        )
        if materialization_row is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown",
                "partial acceptance does not belong to the project",
                status=404,
            )
        materialization = self._materialization_document(materialization_row)
        existing = self.db.one(
            """SELECT * FROM partial_merge_derived_sentinel_revisions
               WHERE revision_id=? OR (project_id=? AND request_id=?)
                  OR (project_id=? AND idempotency_key=?)""",
            (
                command["revisionId"],
                project_id,
                command["requestId"],
                project_id,
                command["idempotencyKey"],
            ),
        )
        if existing is not None:
            if (
                existing["project_id"] != project_id
                or existing["acceptance_id"] != acceptance_id
                or existing["command_digest"] != _digest_document(command)
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_derived_sentinel_idempotency_conflict",
                    "derived Sentinel revision identity is bound to different immutable inputs",
                )
            record = self._derived_sentinel_document(existing)
            return {
                "revision": record,
                "idempotentReplay": True,
                "mutationPerformed": False,
            }
        if (
            command["expectedMaterializationRecordDigest"]
            != materialization["recordDigest"]
            or command["expectedDerivedDiffId"]
            != materialization["derivedCandidate"]["diffId"]
            or command["expectedDerivedDiffRecordDigest"]
            != materialization["derivedCandidate"]["diffRecordDigest"]
            or command["expectedDerivedTargetDigest"]
            != materialization["derivedCandidate"]["targetDigest"]
            or command["expectedSourceSentinelRevisionId"]
            != materialization["sentinel"]["revisionId"]
            or command["expectedSourceSentinelRecordDigest"]
            != materialization["sentinel"]["recordDigest"]
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_binding_stale",
                "derived Sentinel command does not bind the exact materialized candidate",
            )
        state = self._derived_source_state(materialization, require_current=True)
        if command["expectedConstitutionDigest"] != state["constitutionDigest"]:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_constitution_stale",
                "derived Sentinel command constitution binding is stale",
            )
        try:
            checked = self.sentinels._validate_analysis_against_source(
                command["analysis"], state, candidate_source_kind="derived-candidate"
            )
            verdict = self.sentinels._evaluate(
                command["analysis"], checked["orphanStateKeys"]
            )
        except ContinuitySentinelError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_analysis_invalid",
                str(error),
                status=error.status,
                details={"causeCode": error.code, **error.details},
            ) from error
        parent_row = self.db.one(
            """SELECT * FROM partial_merge_derived_sentinel_revisions
               WHERE acceptance_id=? ORDER BY revision_number DESC LIMIT 1""",
            (acceptance_id,),
        )
        if parent_row is None:
            if command["expectedParentRevisionId"] is not None:
                raise PartialMergeAcceptanceError(
                    "partial_merge_derived_sentinel_parent_invalid",
                    "first derived Sentinel revision cannot declare a parent",
                )
            revision_number = 1
            parent = None
        else:
            parent = self._derived_sentinel_document(parent_row)
            if (
                command["expectedParentRevisionId"] != parent["revisionId"]
                or command["expectedParentRevisionDigest"] != parent["recordDigest"]
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_derived_sentinel_parent_stale",
                    "latest derived Sentinel revision changed",
                )
            revision_number = int(parent["revisionNumber"]) + 1
        created_at = utc_now()
        record = {
            "schemaVersion": DERIVED_SENTINEL_REVISION_VERSION,
            "storeVersion": STORE_VERSION,
            "acceptanceId": acceptance_id,
            "revisionId": command["revisionId"],
            "projectId": project_id,
            "revisionNumber": revision_number,
            "parentRevisionId": parent["revisionId"] if parent else None,
            "parentRevisionDigest": parent["recordDigest"] if parent else None,
            "requestId": command["requestId"],
            "commandDigest": _digest_document(command),
            "sourceBinding": self._derived_source_binding(materialization, state),
            "analysis": _copy(command["analysis"]),
            "verdict": verdict,
            "reasoningParticipant": {
                "actorId": actor_id,
                "participantType": (
                    "human"
                    if actor_id == "human"
                    or actor_id.startswith("human:")
                    or actor_id.startswith("requester:")
                    else "agent-requester"
                ),
                "providerInference": "not-asserted",
                "avatarParticipation": "not-invoked",
            },
            "authority": _copy(DERIVED_SENTINEL_AUTHORITY),
            "truthBoundary": DERIVED_SENTINEL_TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": created_at,
        }
        record["recordDigest"] = _sealed(record)
        try:
            with self.db.transaction() as connection:
                current_parent = connection.execute(
                    """SELECT revision_id,record_digest,revision_number
                       FROM partial_merge_derived_sentinel_revisions
                       WHERE acceptance_id=? ORDER BY revision_number DESC LIMIT 1""",
                    (acceptance_id,),
                ).fetchone()
                if (
                    (parent is None and current_parent is not None)
                    or (
                        parent is not None
                        and (
                            current_parent is None
                            or current_parent["revision_id"] != parent["revisionId"]
                            or current_parent["record_digest"] != parent["recordDigest"]
                        )
                    )
                ):
                    raise PartialMergeAcceptanceError(
                        "partial_merge_derived_sentinel_parent_stale",
                        "latest derived Sentinel revision changed during append",
                    )
                current_project = connection.execute(
                    "SELECT current_manuscript_version_id,constitution_json FROM projects WHERE id=?",
                    (project_id,),
                ).fetchone()
                if (
                    current_project is None
                    or current_project["current_manuscript_version_id"]
                    != materialization["expectedHead"]["manuscriptVersionId"]
                    or current_project["constitution_json"]
                    != state["constitutionSnapshotJson"]
                ):
                    raise PartialMergeAcceptanceError(
                        "partial_merge_derived_sentinel_source_stale",
                        "accepted head or constitution changed during derived Sentinel append",
                    )
                connection.execute(
                    """INSERT INTO partial_merge_derived_sentinel_revisions(
                       revision_id,acceptance_id,project_id,revision_number,parent_revision_id,
                       parent_revision_digest,request_id,idempotency_key,command_json,command_digest,
                       materialization_record_digest,derived_diff_id,derived_diff_record_digest,
                       derived_target_digest,source_sentinel_revision_id,source_sentinel_record_digest,
                       constitution_digest,constitution_snapshot_json,record_json,record_digest,
                       merge_eligible,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        command["revisionId"],
                        acceptance_id,
                        project_id,
                        revision_number,
                        record["parentRevisionId"],
                        record["parentRevisionDigest"],
                        command["requestId"],
                        command["idempotencyKey"],
                        json_dump(command),
                        record["commandDigest"],
                        materialization["recordDigest"],
                        materialization["derivedCandidate"]["diffId"],
                        materialization["derivedCandidate"]["diffRecordDigest"],
                        materialization["derivedCandidate"]["targetDigest"],
                        materialization["sentinel"]["revisionId"],
                        materialization["sentinel"]["recordDigest"],
                        state["constitutionDigest"],
                        state["constitutionSnapshotJson"],
                        json_dump(record),
                        record["recordDigest"],
                        1 if verdict["mergeEligible"] else 0,
                        actor_id,
                        created_at,
                    ),
                )
                self.db.append_event(
                    "partial-merge.derived-sentinel-reassessed",
                    "partial-merge-acceptance",
                    acceptance_id,
                    {
                        "projectId": project_id,
                        "revisionId": command["revisionId"],
                        "revisionNumber": revision_number,
                        "materializationRecordDigest": materialization["recordDigest"],
                        "derivedDiffId": materialization["derivedCandidate"]["diffId"],
                        "derivedTargetDigest": materialization["derivedCandidate"]["targetDigest"],
                        "sourceSentinelRevisionId": materialization["sentinel"]["revisionId"],
                        "mergeEligibility": verdict["mergeEligibility"],
                        "recordDigest": record["recordDigest"],
                        "bodyPersisted": False,
                        "acceptedHeadMutationPerformed": False,
                        "avatarParticipation": "not-invoked",
                    },
                    actor_id=actor_id,
                    correlation_id=acceptance_id,
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_write_conflict",
                "derived Sentinel append lost an append-only concurrency race",
            ) from error
        return {
            "revision": record,
            "idempotentReplay": False,
            "mutationPerformed": False,
        }

    def replay_derived_sentinel(
        self, project_id: str, acceptance_id: str
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        acceptance_id = _identifier(acceptance_id, "acceptanceId")
        materialization_row = self.db.one(
            """SELECT * FROM partial_merge_acceptance_materializations
               WHERE project_id=? AND acceptance_id=?""",
            (project_id, acceptance_id),
        )
        if materialization_row is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown",
                "partial acceptance does not belong to the project",
                status=404,
            )
        materialization = self._materialization_document(materialization_row)
        rows = self.db.all(
            """SELECT * FROM partial_merge_derived_sentinel_revisions
               WHERE project_id=? AND acceptance_id=? ORDER BY revision_number""",
            (project_id, acceptance_id),
        )
        if not rows:
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_unknown",
                "partial-derived Sentinel reassessment has not been recorded",
                status=404,
            )
        failures: list[str] = []
        previous_id = None
        previous_digest = None
        latest: dict[str, Any] | None = None
        for expected_number, row in enumerate(rows, start=1):
            revision_id = row["revision_id"]
            try:
                command = validate_derived_sentinel_command(
                    json_load(row["command_json"], {})
                )
                record = self._derived_sentinel_document(row)
                state = self._derived_source_state(
                    materialization,
                    require_current=False,
                    constitution_snapshot_json=record["sourceBinding"]["constitution"][
                        "snapshotJson"
                    ],
                )
                checked = self.sentinels._validate_analysis_against_source(
                    command["analysis"],
                    state,
                    candidate_source_kind="derived-candidate",
                )
                verdict = self.sentinels._evaluate(
                    command["analysis"], checked["orphanStateKeys"]
                )
                if row["revision_number"] != expected_number:
                    failures.append(f"{revision_id}:revision-sequence")
                if (
                    record["parentRevisionId"] != previous_id
                    or record["parentRevisionDigest"] != previous_digest
                ):
                    failures.append(f"{revision_id}:parent-chain")
                if row["command_digest"] != _digest_document(command):
                    failures.append(f"{revision_id}:command-digest")
                if command["expectedMaterializationRecordDigest"] != materialization["recordDigest"]:
                    failures.append(f"{revision_id}:materialization-binding")
                if command["expectedDerivedDiffId"] != materialization["derivedCandidate"]["diffId"]:
                    failures.append(f"{revision_id}:derived-diff-binding")
                if command["expectedDerivedDiffRecordDigest"] != materialization["derivedCandidate"]["diffRecordDigest"]:
                    failures.append(f"{revision_id}:derived-diff-digest")
                if command["expectedDerivedTargetDigest"] != materialization["derivedCandidate"]["targetDigest"]:
                    failures.append(f"{revision_id}:derived-target-binding")
                if command["expectedSourceSentinelRevisionId"] != materialization["sentinel"]["revisionId"]:
                    failures.append(f"{revision_id}:source-sentinel-binding")
                if command["expectedSourceSentinelRecordDigest"] != materialization["sentinel"]["recordDigest"]:
                    failures.append(f"{revision_id}:source-sentinel-digest")
                if command["expectedConstitutionDigest"] != state["constitutionDigest"]:
                    failures.append(f"{revision_id}:constitution-binding")
                if record["sourceBinding"] != self._derived_source_binding(materialization, state):
                    failures.append(f"{revision_id}:source-binding")
                if record["analysis"] != command["analysis"] or record["verdict"] != verdict:
                    failures.append(f"{revision_id}:derived-content")
                if bool(row["merge_eligible"]) != verdict["mergeEligible"]:
                    failures.append(f"{revision_id}:eligibility-column")
                latest = record
            except (
                PartialMergeAcceptanceError,
                ContinuitySentinelError,
                BranchDiffError,
                PartialMergeError,
                ArtifactStoreError,
            ) as error:
                failures.append(
                    f"{revision_id}:source-replay:{getattr(error, 'code', type(error).__name__)}"
                )
            previous_id = row["revision_id"]
            previous_digest = row["record_digest"]
        return {
            "schemaVersion": DERIVED_SENTINEL_REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "acceptanceId": acceptance_id,
            "valid": not failures,
            "failures": failures,
            "revisionCount": len(rows),
            "latestRevisionId": rows[-1]["revision_id"],
            "latestRecordDigest": rows[-1]["record_digest"],
            "latestMergeEligible": bool(rows[-1]["merge_eligible"]),
            "latestMergeEligibility": (
                latest["verdict"]["mergeEligibility"] if latest is not None else None
            ),
            "mutationPerformed": False,
            "authority": _copy(DERIVED_SENTINEL_AUTHORITY),
        }

    def _materialize(
        self,
        project_id: str,
        partial_merge_id: str,
        request: Mapping[str, Any],
        source: Mapping[str, Any],
        actor_id: str,
        request_digest: str,
    ) -> dict[str, Any]:
        partial = source["partial"]
        projection = partial["projectedCandidate"]
        base_text = projection["baselineText"]
        target_text = projection["projectedTargetText"]
        if (
            digest_text(target_text) != projection["projectedTargetDigest"]
            or digest_text(projection["projectedUnifiedDiff"])
            != projection["projectedUnifiedDiffDigest"]
            or projection["projectedUnifiedDiff"]
            != canonical_unified_diff(
                base_text,
                target_text,
                request["expectedHeadDigest"],
                projection["projectedTargetDigest"],
            )
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_projection_invalid",
                "partial projection no longer replays to its sealed target and diff",
            )
        stable = hashlib.sha256(
            f"{project_id}\0{request['acceptanceId']}".encode("utf-8")
        ).hexdigest()[:24]
        target_ref_id = f"aref-pma-{stable}-target"
        diff_ref_id = f"aref-pma-{stable}-diff"
        target_reference = self.artifacts.put_text(
            project_id,
            target_text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=project_id,
            relation="branch-candidate",
            reference_id=target_ref_id,
            expected_digest=projection["projectedTargetDigest"],
            actor_id=actor_id,
        )["reference"]
        diff_reference = self.artifacts.put_text(
            project_id,
            projection["projectedUnifiedDiff"],
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=project_id,
            relation="branch-diff",
            reference_id=diff_ref_id,
            expected_digest=projection["projectedUnifiedDiffDigest"],
            attributes={
                "baseArtifactDigest": request["expectedHeadDigest"],
                "targetArtifactDigest": projection["projectedTargetDigest"],
                "changeSummary": "Materialize the exact human-selected Writer subset.",
            },
            actor_id=actor_id,
        )["reference"]
        source_diff = source["review"]["proseDiff"]["branchDiff"]
        branch = self.branches.create_branch(
            project_id,
            request["derivedBranchId"],
            f"partial-derived-{stable}",
            baseline_snapshot_reference_id=source_diff["baseline"]["snapshotReferenceId"],
            expected_head_version_id=request["expectedHeadVersionId"],
            expected_head_digest=request["expectedHeadDigest"],
            actor_id=actor_id,
        )["branch"]
        derived = self.branches.propose_diff(
            project_id,
            request["derivedBranchId"],
            request["derivedDiffId"],
            target_snapshot_reference_id=target_reference["referenceId"],
            diff_reference_id=diff_reference["referenceId"],
            expected_head_version_id=request["expectedHeadVersionId"],
            expected_head_digest=request["expectedHeadDigest"],
            expected_parent_diff_id=None,
            scope=source_diff["scope"],
            affected_story_object_ids=source_diff["affectedStoryObjectIds"],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Materialize one exact human-selected subset of a sealed Writer candidate.",
                "intent": "Carry accepted prose spans forward while retaining every discarded operation in partial-merge lineage.",
                "narrativeEffects": [
                    "Only explicitly accepted exact prose spans are present in this derived candidate."
                ],
                "continuityRisks": [
                    "The source Writer Sentinel passed; the derived subset is not mislabeled as independently assessed."
                ],
            },
            actor_id=actor_id,
        )["diff"]
        sentinel = source["sentinelProjection"]
        materialization = {
            "schemaVersion": MATERIALIZATION_VERSION,
            "storeVersion": STORE_VERSION,
            "acceptanceId": request["acceptanceId"],
            "projectId": project_id,
            "partialMerge": {
                "partialMergeId": partial_merge_id,
                "revisionId": partial["revision"]["revisionId"],
                "recordDigest": partial["revision"]["recordDigest"],
                "projectionDigest": projection["projectionDigest"],
                "projectedTargetDigest": projection["projectedTargetDigest"],
                "projectedUnifiedDiffDigest": projection["projectedUnifiedDiffDigest"],
                "acceptedOperationIds": partial["revision"]["transactionProjection"]["acceptedOperationIds"],
                "discardedOperationIds": partial["revision"]["transactionProjection"]["discardedOperationIds"],
            },
            "rewrite": {
                "rewriteVariantId": request["rewriteVariantId"],
                "revisionId": request["rewriteRevisionId"],
                "recordDigest": request["expectedRewriteRevisionRecordDigest"],
                "action": source["rewriteRevision"]["action"],
                "reviewProjectionDigest": source["review"]["projectionDigest"],
            },
            "writer": {
                "variantId": request["expectedWriterVariantId"],
                "recordDigest": request["expectedWriterVariantRecordDigest"],
            },
            "sentinel": {
                "sentinelId": sentinel["sentinelId"],
                "revisionId": sentinel["revisionId"],
                "recordDigest": sentinel["recordDigest"],
                "sourceWriterMergeEligible": True,
                "derivedCandidateIndependentlyAssessed": False,
            },
            "expectedHead": _copy(source["head"]),
            "derivedCandidate": {
                "branchId": branch["branchId"],
                "branchRecordDigest": branch["recordDigest"],
                "diffId": derived["diffId"],
                "diffRecordDigest": derived["recordDigest"],
                "candidateManuscriptVersionId": derived["target"]["manuscriptVersionId"],
                "targetSnapshotReferenceId": derived["target"]["snapshotReferenceId"],
                "targetDigest": derived["target"]["snapshotDigest"],
                "diffArtifactReferenceId": derived["diffArtifact"]["referenceId"],
                "diffArtifactDigest": derived["diffArtifact"]["digest"],
            },
            "decision": {
                "decisionId": request["decisionId"],
                "proposalType": "branch-diff",
                "proposalId": derived["diffId"],
                "decision": "accept",
                "expectedHead": _copy(source["head"]),
                "actorId": actor_id,
                "rationale": request["rationale"],
                "requestDigest": request_digest,
                "state": "explicit-decision-requested-not-yet-recorded",
            },
            "toolAuthority": {
                "branch": self._authority_binding(
                    self.tool_authority.replay(
                        branch["toolAuthority"]["recordId"], project_id=project_id
                    )["record"]
                ),
                "diff": self._authority_binding(
                    self.tool_authority.replay(
                        derived["toolAuthority"]["recordId"], project_id=project_id
                    )["record"]
                ),
            },
            "request": {
                "idempotencyKey": request["idempotencyKey"],
                "requestDigest": request_digest,
            },
            "authority": _copy(MATERIALIZATION_AUTHORITY),
            "truthBoundary": MATERIALIZATION_TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": utc_now(),
        }
        materialization["recordDigest"] = _sealed(materialization)
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    """INSERT INTO partial_merge_acceptance_materializations(
                       acceptance_id,project_id,partial_merge_id,partial_merge_revision_id,
                       partial_merge_record_digest,rewrite_variant_id,rewrite_revision_id,
                       rewrite_revision_record_digest,writer_variant_id,writer_variant_record_digest,
                       sentinel_id,sentinel_revision_id,sentinel_record_digest,
                       expected_head_version_id,expected_head_digest,branch_id,branch_record_digest,
                       diff_id,diff_record_digest,decision_id,idempotency_key,request_digest,
                       record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        request["acceptanceId"], project_id, partial_merge_id,
                        request["partialMergeRevisionId"], request["expectedPartialMergeRecordDigest"],
                        request["rewriteVariantId"], request["rewriteRevisionId"],
                        request["expectedRewriteRevisionRecordDigest"],
                        request["expectedWriterVariantId"], request["expectedWriterVariantRecordDigest"],
                        sentinel["sentinelId"], sentinel["revisionId"], sentinel["recordDigest"],
                        request["expectedHeadVersionId"], request["expectedHeadDigest"],
                        branch["branchId"], branch["recordDigest"], derived["diffId"],
                        derived["recordDigest"], request["decisionId"], request["idempotencyKey"],
                        request_digest, json_dump(materialization), materialization["recordDigest"],
                        actor_id, materialization["createdAt"],
                    ),
                )
                self.db.append_event(
                    "partial-merge.acceptance-materialized",
                    "partial-merge-acceptance",
                    request["acceptanceId"],
                    {
                        "projectId": project_id,
                        "partialMergeId": partial_merge_id,
                        "partialMergeRevisionId": request["partialMergeRevisionId"],
                        "rewriteVariantId": request["rewriteVariantId"],
                        "rewriteRevisionId": request["rewriteRevisionId"],
                        "writerVariantId": request["expectedWriterVariantId"],
                        "sentinelRevisionId": sentinel["revisionId"],
                        "branchId": branch["branchId"],
                        "diffId": derived["diffId"],
                        "decisionId": request["decisionId"],
                        "recordDigest": materialization["recordDigest"],
                        "bodyPersisted": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=actor_id,
                    correlation_id=request["acceptanceId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_append_conflict",
                "partial-derived materialization lost an append-only concurrency race",
            ) from error
        return materialization

    def _append_result(
        self,
        materialization: Mapping[str, Any],
        decision: Mapping[str, Any],
        derived_sentinel: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = materialization["projectId"]
        authority_replay = self.tool_authority.replay(
            decision["toolAuthority"]["recordId"], project_id=project_id
        )
        authority = self._authority_binding(authority_replay["record"])
        result = {
            "schemaVersion": ACCEPTANCE_VERSION,
            "storeVersion": STORE_VERSION,
            "acceptanceId": materialization["acceptanceId"],
            "projectId": project_id,
            "materializationRecordDigest": materialization["recordDigest"],
            "derivedSentinel": {
                "revisionId": derived_sentinel["revisionId"],
                "recordDigest": derived_sentinel["recordDigest"],
                "mergeEligibility": derived_sentinel["verdict"]["mergeEligibility"],
                "mergeEligible": derived_sentinel["verdict"]["mergeEligible"],
            },
            "decision": {
                "decisionId": decision["decisionId"],
                "recordDigest": decision["recordDigest"],
                "decision": decision["decision"],
                "toolAuthority": authority,
            },
            "previousAcceptedHead": _copy(materialization["expectedHead"]),
            "resultingHead": _copy(decision["resultingHead"]),
            "rollbackLineage": {
                "previousAcceptedVersionId": materialization["expectedHead"]["manuscriptVersionId"],
                "createdAcceptedVersionId": decision["createdManuscriptVersionId"],
                "futureRollbackUsesAppendOnlyProposal": True,
            },
            "authority": _copy(ACCEPTANCE_AUTHORITY),
            "truthBoundary": ACCEPTANCE_TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": utc_now(),
        }
        result["recordDigest"] = _sealed(result)
        try:
            with self.db.transaction() as connection:
                existing = connection.execute(
                    "SELECT * FROM partial_merge_acceptance_results WHERE acceptance_id=?",
                    (materialization["acceptanceId"],),
                ).fetchone()
                if existing is not None:
                    stored = self._result_document(dict(existing))
                    immutable_expected = {
                        key: value
                        for key, value in result.items()
                        if key not in {"createdAt", "recordDigest"}
                    }
                    immutable_stored = {
                        key: value
                        for key, value in stored.items()
                        if key not in {"createdAt", "recordDigest"}
                    }
                    if immutable_stored != immutable_expected:
                        raise PartialMergeAcceptanceError(
                            "partial_merge_acceptance_append_conflict",
                            "accepted result already exists with different immutable lineage",
                        )
                    return stored
                connection.execute(
                    """INSERT INTO partial_merge_acceptance_results(
                       acceptance_id,project_id,decision_id,decision_record_digest,
                       resulting_head_version_id,resulting_head_digest,record_json,
                       record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        materialization["acceptanceId"], project_id,
                        decision["decisionId"], decision["recordDigest"],
                        decision["resultingHead"]["manuscriptVersionId"],
                        decision["resultingHead"]["manuscriptDigest"],
                        json_dump(result), result["recordDigest"], actor_id, result["createdAt"],
                    ),
                )
                self.db.append_event(
                    "partial-merge.acceptance-recorded",
                    "partial-merge-acceptance",
                    materialization["acceptanceId"],
                    {
                        "projectId": project_id,
                        "decisionId": decision["decisionId"],
                        "decisionRecordDigest": decision["recordDigest"],
                        "resultingHeadVersionId": decision["resultingHead"]["manuscriptVersionId"],
                        "resultingHeadDigest": decision["resultingHead"]["manuscriptDigest"],
                        "recordDigest": result["recordDigest"],
                        "bodyPersisted": False,
                        "acceptedHeadMutationPerformed": True,
                    },
                    actor_id=actor_id,
                    correlation_id=materialization["acceptanceId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_append_conflict",
                "accepted result lost an append-only concurrency race",
            ) from error
        return result

    def accept(
        self,
        project_id: str,
        partial_merge_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        partial_merge_id = _identifier(partial_merge_id, "partialMergeId")
        actor_id = _human_actor(actor_id)
        request = validate_acceptance_request(request_value)
        request_digest = _digest_document(request)
        existing = self._record_row(request["acceptanceId"])
        if existing is not None:
            materialization = self._materialization_document(existing)
            if (
                materialization["projectId"] != project_id
                or materialization["partialMerge"]["partialMergeId"] != partial_merge_id
                or materialization["request"]["requestDigest"] != request_digest
                or materialization["actorId"] != actor_id
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_idempotency_conflict",
                    "acceptanceId already exists with different immutable inputs",
                )
        else:
            collision = self.db.one(
                """SELECT acceptance_id,request_digest FROM partial_merge_acceptance_materializations
                   WHERE project_id=? AND idempotency_key=?""",
                (project_id, request["idempotencyKey"]),
            )
            if collision is not None:
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_idempotency_conflict",
                    "idempotencyKey already binds another acceptance",
                )
            source = self._source(project_id, partial_merge_id, request)
            materialization = self._materialize(
                project_id,
                partial_merge_id,
                request,
                source,
                actor_id,
                request_digest,
            )
        result_row = self.db.one(
            "SELECT * FROM partial_merge_acceptance_results WHERE acceptance_id=?",
            (request["acceptanceId"],),
        )
        if result_row is not None:
            self.replay(project_id, request["acceptanceId"])
            view = self.get(project_id, request["acceptanceId"])
            view["idempotentReplay"] = True
            return view
        derived_sentinel = self._latest_derived_sentinel(
            project_id, request["acceptanceId"]
        )
        if derived_sentinel is None or derived_sentinel["verdict"]["mergeEligible"] is not True:
            view = self.get(project_id, request["acceptanceId"])
            view["idempotentReplay"] = existing is not None
            return view
        derived_replay = self.replay_derived_sentinel(
            project_id, request["acceptanceId"]
        )
        recorded_decision = self._validated_decision_for_materialization(
            materialization
        )
        if recorded_decision is not None:
            accepted = self._append_result(
                materialization, recorded_decision, derived_sentinel, actor_id
            )
            self.replay(project_id, request["acceptanceId"])
            view = self.get(project_id, request["acceptanceId"])
            view["acceptance"] = accepted
            view["idempotentReplay"] = True
            return view
        current_derived_state = self._derived_source_state(
            materialization, require_current=True
        )
        if (
            derived_replay.get("valid") is not True
            or derived_replay.get("latestRevisionId") != derived_sentinel["revisionId"]
            or derived_replay.get("latestRecordDigest") != derived_sentinel["recordDigest"]
            or derived_sentinel["sourceBinding"]
            != self._derived_source_binding(materialization, current_derived_state)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_derived_sentinel_replay_invalid",
                "latest derived-candidate Sentinel reassessment is stale or failed replay",
            )
        permit_binding = (
            materialization["acceptanceId"],
            materialization["recordDigest"],
            materialization["request"]["requestDigest"],
            materialization["decision"]["decisionId"],
            materialization["decision"]["proposalId"],
            materialization["decision"]["actorId"],
            materialization["expectedHead"]["manuscriptVersionId"],
            materialization["expectedHead"]["manuscriptDigest"],
            materialization["decision"]["rationale"],
            derived_sentinel["revisionId"],
            derived_sentinel["recordDigest"],
        )
        try:
            with self.db.partial_merge_acceptance_decision_permit(permit_binding):
                decision = self.branches.decide_head(
                    project_id,
                    request["decisionId"],
                    "branch-diff",
                    request["derivedDiffId"],
                    "accept",
                    expected_head_version_id=request["expectedHeadVersionId"],
                    expected_head_digest=request["expectedHeadDigest"],
                    rationale=request["rationale"],
                    actor_id=actor_id,
                )["decision"]
        except BranchDiffError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_decision_failed",
                "explicit accepted-head decision failed closed",
                status=error.status,
                details={"causeCode": error.code},
            ) from error
        except RuntimeError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_decision_permit_conflict",
                "the exact partial-derived decision capability is already active",
            ) from error
        accepted = self._append_result(
            materialization, decision, derived_sentinel, actor_id
        )
        self.replay(project_id, request["acceptanceId"])
        return {
            "schemaVersion": VIEW_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "acceptanceId": request["acceptanceId"],
            "state": "accepted",
            "materialization": materialization,
            "derivedSentinel": derived_sentinel,
            "acceptance": accepted,
            "idempotentReplay": existing is not None,
        }

    def _validated_decision_for_materialization(
        self,
        materialization: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        project_id = str(materialization["projectId"])
        decision_id = str(materialization["decision"]["decisionId"])
        row = self.db.one(
            "SELECT record_json FROM revision_head_decisions WHERE id=? AND project_id=?",
            (decision_id, project_id),
        )
        if row is None:
            return None
        try:
            replay = self.branches.replay_decision(project_id, decision_id)
        except BranchDiffError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "accepted-head decision failed replay",
                details={"stage": "accepted-head-decision"},
            ) from error
        decision = json_load(row["record_json"], {})
        if (
            replay.get("valid") is not True
            or not isinstance(decision, Mapping)
            or decision.get("decisionId") != decision_id
            or decision.get("projectId") != project_id
            or decision.get("proposalType") != "branch-diff"
            or decision.get("proposalId") != materialization["decision"]["proposalId"]
            or decision.get("proposalId") != materialization["derivedCandidate"]["diffId"]
            or decision.get("decision") != "accept"
            or decision.get("expectedHead") != materialization["expectedHead"]
            or decision.get("actorId") != materialization["decision"]["actorId"]
            or decision.get("rationale") != materialization["decision"]["rationale"]
            or decision.get("resultingHead", {}).get("manuscriptDigest")
            != materialization["derivedCandidate"]["targetDigest"]
            or decision.get("createdManuscriptVersionId")
            != decision.get("resultingHead", {}).get("manuscriptVersionId")
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "accepted-head decision does not match the exact materialization",
                details={"stage": "accepted-head-decision"},
            )
        return _copy(dict(decision))

    def get(self, project_id: str, acceptance_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        acceptance_id = _identifier(acceptance_id, "acceptanceId")
        row = self.db.one(
            """SELECT * FROM partial_merge_acceptance_materializations
               WHERE acceptance_id=? AND project_id=?""",
            (acceptance_id, project_id),
        )
        if row is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown",
                "partial acceptance does not belong to the project",
                status=404,
            )
        materialization = self._materialization_document(row)
        result_row = self.db.one(
            """SELECT * FROM partial_merge_acceptance_results
               WHERE acceptance_id=? AND project_id=?""",
            (acceptance_id, project_id),
        )
        decision = self._validated_decision_for_materialization(materialization)
        if result_row is not None and decision is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "accepted result exists without its exact accepted-head decision",
            )
        derived_sentinel = self._latest_derived_sentinel(project_id, acceptance_id)
        acceptance = self._result_document(result_row) if result_row is not None else None
        if acceptance is not None and acceptance["schemaVersion"] == ACCEPTANCE_VERSION:
            binding = acceptance["derivedSentinel"]
            if (
                derived_sentinel is None
                or binding["revisionId"] != derived_sentinel["revisionId"]
                or binding["recordDigest"] != derived_sentinel["recordDigest"]
                or derived_sentinel["verdict"]["mergeEligible"] is not True
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_replay_invalid",
                    "accepted result lost its exact passing derived Sentinel reassessment",
                )
        state = (
            "accepted"
            if result_row is not None
            else "accepted-head-recorded-awaiting-result"
            if decision is not None
            else "derived-sentinel-recorded-awaiting-decision"
            if derived_sentinel is not None
            and derived_sentinel["verdict"]["mergeEligible"] is True
            else "derived-sentinel-blocked"
            if derived_sentinel is not None
            else "materialized-awaiting-derived-sentinel"
        )
        return {
            "schemaVersion": VIEW_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "acceptanceId": acceptance_id,
            "state": state,
            "materialization": materialization,
            "derivedSentinel": derived_sentinel,
            "acceptance": acceptance,
        }

    def replay(self, project_id: str, acceptance_id: str) -> dict[str, Any]:
        view = self.get(project_id, acceptance_id)
        materialization = view["materialization"]
        try:
            partial = self.partial_merges.get(
                project_id,
                materialization["partialMerge"]["partialMergeId"],
                revision_id=materialization["partialMerge"]["revisionId"],
            )
            self.partial_merges.replay(
                project_id, materialization["partialMerge"]["partialMergeId"]
            )
            self.rewrites.replay(project_id, materialization["rewrite"]["rewriteVariantId"])
            sentinel = self.sentinels.replay(
                project_id, materialization["sentinel"]["sentinelId"]
            )
            diff = self.branches.get_diff(
                project_id, materialization["derivedCandidate"]["diffId"]
            )
            diff_replay = self.branches.replay_diff(
                project_id, materialization["derivedCandidate"]["diffId"]
            )
        except (
            PartialMergeError,
            RewriteVariantError,
            ContinuitySentinelError,
            BranchDiffError,
            ArtifactStoreError,
        ) as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "partial acceptance source lineage failed replay",
                details={"stage": type(error).__name__},
            ) from error
        rewrite = self.rewrites.get(project_id, materialization["rewrite"]["rewriteVariantId"])
        rewrite_revision = next(
            (
                item
                for item in (rewrite or {}).get("revisions", [])
                if item.get("revisionId") == materialization["rewrite"]["revisionId"]
            ),
            None,
        )
        sentinel_row = self.db.one(
            """SELECT r.*,s.writer_variant_id FROM continuity_sentinel_revisions r
               JOIN continuity_sentinel_runs s ON s.sentinel_id=r.sentinel_id
               WHERE r.revision_id=? AND r.project_id=?""",
            (materialization["sentinel"]["revisionId"], project_id),
        )
        if (
            partial["revision"]["recordDigest"]
            != materialization["partialMerge"]["recordDigest"]
            or partial["projectedCandidate"]["projectionDigest"]
            != materialization["partialMerge"]["projectionDigest"]
            or partial["projectedCandidate"]["projectedTargetDigest"]
            != materialization["partialMerge"]["projectedTargetDigest"]
            or partial["projectedCandidate"]["projectedUnifiedDiffDigest"]
            != materialization["partialMerge"]["projectedUnifiedDiffDigest"]
            or rewrite_revision is None
            or rewrite_revision["recordDigest"] != materialization["rewrite"]["recordDigest"]
            or sentinel_row is None
            or sentinel_row["record_digest"] != materialization["sentinel"]["recordDigest"]
            or sentinel_row["writer_variant_id"] != materialization["writer"]["variantId"]
            or sentinel.get("valid") is not True
            or diff is None
            or diff["recordDigest"] != materialization["derivedCandidate"]["diffRecordDigest"]
            or diff["target"]["snapshotDigest"]
            != materialization["partialMerge"]["projectedTargetDigest"]
            or diff["diffArtifact"]["digest"]
            != materialization["partialMerge"]["projectedUnifiedDiffDigest"]
            or diff_replay.get("valid") is not True
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "partial acceptance exact source or derived candidate binding drifted",
            )
        self._authority_replay(
            project_id,
            materialization["toolAuthority"]["branch"],
            scope="revision-branch",
            action="branch",
            resource_type="revision-branch",
            resource_id=materialization["derivedCandidate"]["branchId"],
            subject_id=None,
            operation="create",
            expected_state_digest=materialization["expectedHead"]["manuscriptDigest"],
        )
        self._authority_replay(
            project_id,
            materialization["toolAuthority"]["diff"],
            scope="revision-branch",
            action="propose",
            resource_type="branch-diff",
            resource_id=materialization["derivedCandidate"]["diffId"],
            subject_id=materialization["derivedCandidate"]["branchId"],
            operation="create",
            expected_state_digest=materialization["expectedHead"]["manuscriptDigest"],
        )
        derived_sentinel = view["derivedSentinel"]
        derived_sentinel_replay = None
        if derived_sentinel is not None:
            derived_sentinel_replay = self.replay_derived_sentinel(
                project_id, acceptance_id
            )
            if (
                derived_sentinel_replay.get("valid") is not True
                or derived_sentinel_replay.get("latestRevisionId")
                != derived_sentinel["revisionId"]
                or derived_sentinel_replay.get("latestRecordDigest")
                != derived_sentinel["recordDigest"]
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_replay_invalid",
                    "partial-derived Sentinel reassessment failed exact replay",
                )
        decision_id = None
        resulting_head = None
        decision = self._validated_decision_for_materialization(materialization)
        if decision is not None:
            decision_id = materialization["decision"]["decisionId"]
            resulting_head = decision["resultingHead"]
            acceptance = view["acceptance"]
            if acceptance is not None and (
                decision.get("recordDigest") != acceptance["decision"]["recordDigest"]
                or decision.get("resultingHead") != acceptance["resultingHead"]
                or acceptance["materializationRecordDigest"]
                != materialization["recordDigest"]
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_replay_invalid",
                    "accepted result no longer binds the exact materialization and decision",
                )
        elif view["acceptance"] is not None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_replay_invalid",
                "accepted result exists without its exact accepted-head decision",
            )
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "acceptanceId": acceptance_id,
            "state": view["state"],
            "materializationRecordDigest": materialization["recordDigest"],
            "partialMergeRevisionId": materialization["partialMerge"]["revisionId"],
            "rewriteRevisionId": materialization["rewrite"]["revisionId"],
            "writerVariantId": materialization["writer"]["variantId"],
            "sentinelRevisionId": materialization["sentinel"]["revisionId"],
            "derivedDiffId": materialization["derivedCandidate"]["diffId"],
            "derivedSentinelRevisionId": (
                derived_sentinel["revisionId"] if derived_sentinel is not None else None
            ),
            "derivedSentinelRecordDigest": (
                derived_sentinel["recordDigest"] if derived_sentinel is not None else None
            ),
            "derivedSentinelMergeEligible": (
                derived_sentinel["verdict"]["mergeEligible"]
                if derived_sentinel is not None
                else None
            ),
            "decisionId": decision_id,
            "resultingHead": resulting_head,
            "valid": True,
            "writePerformed": False,
        }

    def _orphan_disposition_document(
        self, row: Mapping[str, Any]
    ) -> dict[str, Any]:
        record = json_load(row.get("record_json"), None)
        if (
            not isinstance(record, Mapping)
            or record.get("schemaVersion") != ORPHAN_DISPOSITION_VERSION
            or record.get("storeVersion") != STORE_VERSION
            or record.get("dispositionId") != row.get("disposition_id")
            or record.get("projectId") != row.get("project_id")
            or record.get("orphanKey") != row.get("orphan_key")
            or record.get("discoveryDigest") != row.get("discovery_digest")
            or record.get("idempotencyKey") != row.get("idempotency_key")
            or record.get("action") != row.get("action")
            or record.get("authority") != ORPHAN_DISPOSITION_AUTHORITY
            or record.get("truthBoundary") != ORPHAN_TRUTH_BOUNDARY
            or record.get("actorId") != row.get("actor_id")
            or record.get("createdAt") != row.get("created_at")
            or record.get("recordDigest") != row.get("record_digest")
            or record.get("recordDigest") != _sealed(record)
        ):
            raise PartialMergeAcceptanceError(
                "partial_merge_orphan_disposition_store_tampered",
                "partial merge orphan disposition failed immutable replay",
            )
        return _copy(dict(record))

    def _orphan_items(self, connection: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
        cx = connection or self.db.connection

        def rows(query: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
            return [dict(row) for row in cx.execute(query, params).fetchall()]

        projects = rows("SELECT id,current_manuscript_version_id FROM projects", ())
        current_by_project = {
            item["id"]: item["current_manuscript_version_id"] for item in projects
        }
        references = rows(
            """SELECT id,project_id,digest,artifact_kind,relation,record_digest,created_at
               FROM content_artifact_references
               WHERE id LIKE 'aref-pma-%' ORDER BY project_id,id""",
            (),
        )
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        pattern = re.compile(r"^aref-pma-([a-f0-9]{24})-(target|diff)$")
        for reference in references:
            matched = pattern.fullmatch(reference["id"])
            if matched is None:
                continue
            grouped.setdefault((reference["project_id"], matched.group(1)), []).append(
                reference
            )
        result: list[dict[str, Any]] = []
        for (project_id, stable), artifacts in sorted(grouped.items()):
            orphan_key = f"pma-{stable}"
            branch_rows = rows(
                "SELECT * FROM revision_branches WHERE project_id=? AND branch_key=?",
                (project_id, f"partial-derived-{stable}"),
            )
            branch = branch_rows[0] if len(branch_rows) == 1 else None
            diff_rows = (
                rows(
                    """SELECT * FROM revision_branch_diffs
                       WHERE project_id=? AND branch_id=? ORDER BY created_at,id""",
                    (project_id, branch["id"]),
                )
                if branch is not None
                else []
            )
            if not diff_rows:
                reference_ids = [item["id"] for item in artifacts]
                if reference_ids:
                    placeholders = ",".join("?" for _ in reference_ids)
                    diff_rows = rows(
                        f"""SELECT * FROM revision_branch_diffs
                            WHERE project_id=? AND (
                              target_reference_id IN ({placeholders})
                              OR diff_reference_id IN ({placeholders})
                            ) ORDER BY created_at,id""",
                        (project_id, *reference_ids, *reference_ids),
                    )
            diff = diff_rows[0] if len(diff_rows) == 1 else None
            attached = rows(
                """SELECT acceptance_id FROM partial_merge_acceptance_materializations
                   WHERE project_id=? AND (branch_id=? OR diff_id=?)""",
                (
                    project_id,
                    branch["id"] if branch is not None else "",
                    diff["id"] if diff is not None else "",
                ),
            )
            if attached:
                continue
            decision_rows = (
                rows(
                    """SELECT id,decision,resulting_head_version_id,record_digest
                       FROM revision_head_decisions
                       WHERE project_id=? AND proposal_type='branch-diff' AND proposal_id=?""",
                    (project_id, diff["id"]),
                )
                if diff is not None
                else []
            )
            accepted_decision = next(
                (item for item in decision_rows if item["decision"] == "accept"), None
            )
            accepted_head_mutation_observed = bool(
                accepted_decision is not None
                or (
                    diff is not None
                    and current_by_project.get(project_id) == diff["candidate_version_id"]
                )
            )
            stage = (
                "artifacts-branch-diff-candidate"
                if diff is not None
                else "artifacts-branch"
                if branch is not None
                else "artifacts-only"
            )
            discovery = {
                "orphanKey": orphan_key,
                "projectId": project_id,
                "state": "inert-unattached-pre-materialization",
                "stage": stage,
                "artifacts": [
                    {
                        "referenceId": item["id"],
                        "digest": item["digest"],
                        "artifactKind": item["artifact_kind"],
                        "relation": item["relation"],
                        "recordDigest": item["record_digest"],
                    }
                    for item in sorted(artifacts, key=lambda value: value["id"])
                ],
                "branch": (
                    {
                        "branchId": branch["id"],
                        "branchKey": branch["branch_key"],
                        "recordDigest": branch["record_digest"],
                    }
                    if branch is not None
                    else None
                ),
                "diff": (
                    {
                        "diffId": diff["id"],
                        "recordDigest": diff["record_digest"],
                        "candidateManuscriptVersionId": diff["candidate_version_id"],
                        "targetDigest": diff["target_artifact_digest"],
                        "diffArtifactDigest": diff["diff_artifact_digest"],
                    }
                    if diff is not None
                    else None
                ),
                "decisionIds": sorted(item["id"] for item in decision_rows),
                "acceptedHeadMutationObserved": accepted_head_mutation_observed,
            }
            discovery_digest = _digest_document(discovery)
            disposition_row = cx.execute(
                """SELECT * FROM partial_merge_acceptance_orphan_dispositions
                   WHERE project_id=? AND orphan_key=?""",
                (project_id, orphan_key),
            ).fetchone()
            disposition = (
                self._orphan_disposition_document(dict(disposition_row))
                if disposition_row is not None
                else None
            )
            result.append(
                {
                    **discovery,
                    "discoveryDigest": discovery_digest,
                    "valid": not accepted_head_mutation_observed
                    and len(branch_rows) <= 1
                    and len(diff_rows) <= 1,
                    "safeDispositionAllowed": disposition is None
                    and not accepted_head_mutation_observed
                    and len(branch_rows) <= 1
                    and len(diff_rows) <= 1,
                    "disposition": disposition,
                }
            )
        return result

    def scan_orphans(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown", "project was not found", status=404
            )
        items = [
            item for item in self._orphan_items() if item["projectId"] == project_id
        ]
        return {
            "schemaVersion": ORPHAN_SCAN_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "undisposedCount": sum(item["disposition"] is None for item in items),
            "invalidCount": sum(not item["valid"] for item in items),
            "writePerformed": False,
            "truthBoundary": ORPHAN_TRUTH_BOUNDARY,
        }

    def dispose_orphan(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _human_actor(actor_id)
        request = validate_orphan_disposition_request(value)
        existing = self.db.one(
            """SELECT * FROM partial_merge_acceptance_orphan_dispositions
               WHERE disposition_id=? OR (project_id=? AND orphan_key=?)
                  OR (project_id=? AND idempotency_key=?)""",
            (
                request["dispositionId"],
                project_id,
                request["orphanKey"],
                project_id,
                request["idempotencyKey"],
            ),
        )
        if existing is not None:
            record = self._orphan_disposition_document(existing)
            if (
                record["projectId"] != project_id
                or record["orphanKey"] != request["orphanKey"]
                or record["discoveryDigest"] != request["expectedDiscoveryDigest"]
                or record["idempotencyKey"] != request["idempotencyKey"]
                or record["reason"] != request["reason"]
            ):
                raise PartialMergeAcceptanceError(
                    "partial_merge_orphan_disposition_idempotency_conflict",
                    "orphan disposition identity is bound to different immutable inputs",
                )
            return {
                "disposition": record,
                "idempotentReplay": True,
                "mutationPerformed": False,
            }
        created_at = utc_now()
        try:
            with self.db.transaction() as connection:
                item = next(
                    (
                        candidate
                        for candidate in self._orphan_items(connection)
                        if candidate["projectId"] == project_id
                        and candidate["orphanKey"] == request["orphanKey"]
                    ),
                    None,
                )
                if item is None:
                    raise PartialMergeAcceptanceError(
                        "partial_merge_orphan_unknown",
                        "orphan key is not an unattached partial materialization artifact set",
                        status=404,
                    )
                if item["discoveryDigest"] != request["expectedDiscoveryDigest"]:
                    raise PartialMergeAcceptanceError(
                        "partial_merge_orphan_discovery_stale",
                        "orphan components changed after discovery",
                    )
                if item["safeDispositionAllowed"] is not True:
                    raise PartialMergeAcceptanceError(
                        "partial_merge_orphan_disposition_unsafe",
                        "orphan cannot be disposed because it is ambiguous, already disposed, or moved accepted state",
                    )
                discovery = {
                    key: _copy(item[key])
                    for key in (
                        "orphanKey",
                        "projectId",
                        "state",
                        "stage",
                        "artifacts",
                        "branch",
                        "diff",
                        "decisionIds",
                        "acceptedHeadMutationObserved",
                    )
                }
                record = {
                    "schemaVersion": ORPHAN_DISPOSITION_VERSION,
                    "storeVersion": STORE_VERSION,
                    "dispositionId": request["dispositionId"],
                    "projectId": project_id,
                    "orphanKey": request["orphanKey"],
                    "discoveryDigest": request["expectedDiscoveryDigest"],
                    "discovery": discovery,
                    "idempotencyKey": request["idempotencyKey"],
                    "action": "preserve-inert",
                    "reason": request["reason"],
                    "authority": _copy(ORPHAN_DISPOSITION_AUTHORITY),
                    "truthBoundary": ORPHAN_TRUTH_BOUNDARY,
                    "actorId": actor_id,
                    "createdAt": created_at,
                }
                record["recordDigest"] = _sealed(record)
                connection.execute(
                    """INSERT INTO partial_merge_acceptance_orphan_dispositions(
                       disposition_id,project_id,orphan_key,discovery_digest,idempotency_key,
                       action,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        request["dispositionId"],
                        project_id,
                        request["orphanKey"],
                        request["expectedDiscoveryDigest"],
                        request["idempotencyKey"],
                        "preserve-inert",
                        json_dump(record),
                        record["recordDigest"],
                        actor_id,
                        created_at,
                    ),
                )
                self.db.append_event(
                    "partial-merge.orphan-disposed",
                    "partial-merge-acceptance-orphan",
                    request["orphanKey"],
                    {
                        "projectId": project_id,
                        "dispositionId": request["dispositionId"],
                        "discoveryDigest": request["expectedDiscoveryDigest"],
                        "action": "preserve-inert",
                        "recordDigest": record["recordDigest"],
                        "bodyPersisted": False,
                        "cleanupPerformed": False,
                        "acceptedHeadMutationPerformed": False,
                    },
                    actor_id=actor_id,
                    correlation_id=request["dispositionId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise PartialMergeAcceptanceError(
                "partial_merge_orphan_disposition_write_conflict",
                "orphan disposition lost an append-only concurrency race",
            ) from error
        return {
            "disposition": record,
            "idempotentReplay": False,
            "mutationPerformed": False,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_unknown", "project was not found", status=404
            )
        rows = self.db.all(
            """SELECT acceptance_id FROM partial_merge_acceptance_materializations
               WHERE project_id=? ORDER BY created_at,acceptance_id""",
            (project_id,),
        )
        items = []
        for row in rows:
            try:
                replay = self.replay(project_id, row["acceptance_id"])
                items.append(
                    {
                        "acceptanceId": row["acceptance_id"],
                        "state": replay["state"],
                        "valid": True,
                        "materializationRecordDigest": replay["materializationRecordDigest"],
                        "derivedSentinelRevisionId": replay[
                            "derivedSentinelRevisionId"
                        ],
                        "derivedSentinelMergeEligible": replay[
                            "derivedSentinelMergeEligible"
                        ],
                        "decisionId": replay["decisionId"],
                    }
                )
            except PartialMergeAcceptanceError as error:
                items.append(
                    {
                        "acceptanceId": row["acceptance_id"],
                        "state": "invalid",
                        "valid": False,
                        "materializationRecordDigest": None,
                        "derivedSentinelRevisionId": None,
                        "derivedSentinelMergeEligible": None,
                        "decisionId": None,
                        "reasonCode": error.code,
                    }
                )
        orphan_discovery = self.scan_orphans(project_id)
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "valid": all(item["valid"] for item in items)
            and orphan_discovery["invalidCount"] == 0,
            "incompleteAcceptanceIds": [
                item["acceptanceId"]
                for item in items
                if item["valid"] and item["state"] != "accepted"
            ],
            "orphanDiscovery": orphan_discovery,
            "undisposedOrphanKeys": [
                item["orphanKey"]
                for item in orphan_discovery["items"]
                if item["disposition"] is None
            ],
            "repairPerformed": False,
            "writePerformed": False,
        }
