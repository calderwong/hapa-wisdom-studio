from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import ContentArtifactStore
from .branch_diff import (
    BranchDiffError,
    BranchDiffStore,
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .tool_authority import ToolAuthorityError, ToolAuthorityStore, authority_target
from .writer_generation import WriterGenerationStore


STORE_VERSION = "hapa-rewrite-variant-store/1.0.0"
CREATE_VERSION = "hapa.rewrite-variant-create.v1"
REVISION_REQUEST_VERSION = "hapa.rewrite-variant-revision-request.v1"
VARIANT_VERSION = "hapa.rewrite-variant.v1"
REVISION_VERSION = "hapa.rewrite-variant-revision.v1"
DETAIL_VERSION = "hapa.rewrite-variant-detail.v1"
LIST_VERSION = "hapa.rewrite-variant-list.v1"
TEMPLATE_VERSION = "hapa.rewrite-variant-template.v1"
REPLAY_VERSION = "hapa.rewrite-variant-replay.v1"
RECOVERY_VERSION = "hapa.rewrite-variant-recovery.v1"

AUTHORITY = {
    "outputDisposition": "editable-inert-branch-patch-proposals",
    "proposalOnly": True,
    "editableByAppendOnlyRevision": True,
    "mergeAllowed": False,
    "applyAllowed": False,
    "acceptedHeadMutationPerformed": False,
    "manuscriptVersionCreated": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanDecisionRequired": True,
    "independentEvaluationRequired": True,
    "avatarParticipation": "not-invoked",
}

TRUTH_BOUNDARY = (
    "A Rewrite Variant record preserves an exact Writer Generation proposal, its Card/protocol/provider lineage, "
    "and optional Mode receipt. Human or agent edits append new bounded proposal revisions reconstructed only "
    "inside the original source spans. They do not inherit provider authorship or Continuity Sentinel eligibility. "
    "No capture, edit, rollback pointer, replay, or recovery operation merges or applies prose, creates an accepted "
    "manuscript version, moves the accepted head, promotes canon, mutates Story state or Card Experience, invokes "
    "an Avatar, or writes an external system."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_SPANS = 512
_MAX_REPLACEMENT_CHARS = 500_000
_MAX_TOTAL_REPLACEMENT_CHARS = 500_000


class RewriteVariantError(RuntimeError):
    """A rewrite proposal violated its exact, append-only custody contract."""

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


def _digest(value: Any) -> str:
    material = value if isinstance(value, str) else json_dump(value)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any], field: str = "recordDigest") -> str:
    return _digest({key: _copy(item) for key, item in value.items() if key != field})


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} is not a safe identifier",
            status=400,
        )
    return value


def _digest_value(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _text(
    value: Any,
    label: str,
    *,
    maximum: int,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid", f"{label} must be text", status=400
        )
    result = value if allow_empty else value.strip()
    if (not allow_empty and not result) or len(result) > maximum:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} exceeds its bounded text contract",
            status=400,
        )
    if any(ord(character) < 32 and character not in "\t\n\r" for character in result):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} contains unsupported control characters",
            status=400,
        )
    return result


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid", f"{label} must be an object", status=400
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} must match its closed contract",
            status=400,
            details={"path": label, "missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def validate_create_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "rewriteVariantId",
            "sourceWriterVariantId",
            "expectedWriterVariantRecordDigest",
            "expectedGenerationRecordDigest",
            "modeReceipt",
            "idempotencyKey",
        },
        "rewriteVariantCreate",
    )
    if request["schemaVersion"] != CREATE_VERSION:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "rewriteVariantCreate.schemaVersion is unsupported",
            status=400,
        )
    for field in ("rewriteVariantId", "sourceWriterVariantId", "idempotencyKey"):
        request[field] = _identifier(request[field], f"rewriteVariantCreate.{field}")
    for field in ("expectedWriterVariantRecordDigest", "expectedGenerationRecordDigest"):
        request[field] = _digest_value(request[field], f"rewriteVariantCreate.{field}")
    if request["modeReceipt"] is not None:
        binding = _closed(
            request["modeReceipt"], {"runId", "recordDigest"}, "rewriteVariantCreate.modeReceipt"
        )
        binding["runId"] = _identifier(binding["runId"], "rewriteVariantCreate.modeReceipt.runId")
        binding["recordDigest"] = _digest_value(
            binding["recordDigest"], "rewriteVariantCreate.modeReceipt.recordDigest"
        )
        request["modeReceipt"] = binding
    return request


def validate_revision_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "revisionId",
            "parentRevisionId",
            "expectedParentRecordDigest",
            "idempotencyKey",
            "action",
            "title",
            "summary",
            "slotEdits",
            "rollbackTarget",
        },
        "rewriteVariantRevisionRequest",
    )
    if request["schemaVersion"] != REVISION_REQUEST_VERSION:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "rewriteVariantRevisionRequest.schemaVersion is unsupported",
            status=400,
        )
    for field in ("revisionId", "parentRevisionId", "idempotencyKey"):
        request[field] = _identifier(request[field], f"rewriteVariantRevisionRequest.{field}")
    request["expectedParentRecordDigest"] = _digest_value(
        request["expectedParentRecordDigest"],
        "rewriteVariantRevisionRequest.expectedParentRecordDigest",
    )
    if request["action"] not in {"edit", "rollback"}:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "rewriteVariantRevisionRequest.action must be edit or rollback",
            status=400,
        )
    request["title"] = _text(request["title"], "rewriteVariantRevisionRequest.title", maximum=500)
    request["summary"] = _text(
        request["summary"], "rewriteVariantRevisionRequest.summary", maximum=4_000
    )
    edits = request["slotEdits"]
    if not isinstance(edits, list) or len(edits) > _MAX_SPANS:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "rewriteVariantRevisionRequest.slotEdits must be a bounded array",
            status=400,
        )
    checked_edits = []
    total = 0
    for index, raw in enumerate(edits):
        edit = _closed(
            raw,
            {"spanOrdinal", "operationId", "replacementText", "rationale"},
            f"rewriteVariantRevisionRequest.slotEdits[{index}]",
        )
        ordinal = edit["spanOrdinal"]
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or not 1 <= ordinal <= _MAX_SPANS:
            raise RewriteVariantError(
                "rewrite_variant_contract_invalid",
                f"rewriteVariantRevisionRequest.slotEdits[{index}].spanOrdinal is invalid",
                status=400,
            )
        edit["operationId"] = _identifier(
            edit["operationId"],
            f"rewriteVariantRevisionRequest.slotEdits[{index}].operationId",
        )
        edit["replacementText"] = _text(
            edit["replacementText"],
            f"rewriteVariantRevisionRequest.slotEdits[{index}].replacementText",
            maximum=_MAX_REPLACEMENT_CHARS,
            allow_empty=True,
        )
        total += len(edit["replacementText"])
        edit["rationale"] = _text(
            edit["rationale"],
            f"rewriteVariantRevisionRequest.slotEdits[{index}].rationale",
            maximum=4_000,
        )
        checked_edits.append(edit)
    if total > _MAX_TOTAL_REPLACEMENT_CHARS:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "rewriteVariantRevisionRequest replacement text exceeds the total bounded change budget",
            status=400,
        )
    request["slotEdits"] = checked_edits
    if request["rollbackTarget"] is not None:
        target = _closed(
            request["rollbackTarget"],
            {"revisionId", "recordDigest"},
            "rewriteVariantRevisionRequest.rollbackTarget",
        )
        target["revisionId"] = _identifier(
            target["revisionId"], "rewriteVariantRevisionRequest.rollbackTarget.revisionId"
        )
        target["recordDigest"] = _digest_value(
            target["recordDigest"], "rewriteVariantRevisionRequest.rollbackTarget.recordDigest"
        )
        request["rollbackTarget"] = target
    if request["action"] == "edit" and (not checked_edits or request["rollbackTarget"] is not None):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "an edit requires slotEdits and forbids rollbackTarget",
            status=400,
        )
    if request["action"] == "rollback" and (checked_edits or request["rollbackTarget"] is None):
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            "a rollback requires one exact rollbackTarget and no slotEdits",
            status=400,
        )
    return request


class RewriteVariantStore:
    """Append-only editorial custody above sealed Writer Generation variants."""

    def __init__(
        self,
        db: Database,
        writer_store: WriterGenerationStore,
        *,
        artifact_store: ContentArtifactStore | None = None,
        branch_store: BranchDiffStore | None = None,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.writer = writer_store
        self.artifacts = artifact_store or writer_store.artifacts
        self.branches = branch_store or writer_store.branches
        self.tool_authority = authority_store or ToolAuthorityStore(db)
        self._init_schema()

    def _authorize_proposal(
        self,
        *,
        project_id: str,
        resource_id: str,
        subject_id: str | None,
        operation: str,
        expected_head_digest: str,
        request_binding: Mapping[str, Any],
        idempotency_key: str,
        actor_id: str,
    ) -> dict[str, Any]:
        target = authority_target(
            project_id=project_id,
            resource_type="rewrite-variant",
            resource_id=resource_id,
            subject_id=subject_id,
            operation=operation,
            expected_state_digest=expected_head_digest,
            request_binding=request_binding,
        )
        authority_key = "rewrite-authority-" + hashlib.sha256(
            f"{project_id}\0{actor_id}\0{idempotency_key}".encode("utf-8")
        ).hexdigest()[:32]
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action="propose",
                scope="rewrite-variant",
                target=target,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            raise RewriteVariantError(
                "rewrite_variant_tool_authority_denied",
                "Tool Authority denied this exact rewrite proposal operation.",
                status=error.status,
                details={
                    "auditRecordId": (
                        error.audit_record.get("recordId")
                        if error.audit_record
                        else None
                    ),
                    "reasonCode": (
                        error.audit_record.get("reasonCode")
                        if error.audit_record
                        else None
                    ),
                },
            ) from error

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS rewrite_variants (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              rewrite_variant_id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              source_writer_variant_id TEXT NOT NULL UNIQUE REFERENCES writer_generation_variants(variant_id),
              source_generation_id TEXT NOT NULL REFERENCES writer_generation_runs(generation_id),
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_rewrite_variants_project
              ON rewrite_variants(project_id,sequence);

            CREATE TABLE IF NOT EXISTS rewrite_variant_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              revision_id TEXT NOT NULL UNIQUE,
              rewrite_variant_id TEXT NOT NULL REFERENCES rewrite_variants(rewrite_variant_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES rewrite_variant_revisions(revision_id),
              rollback_target_revision_id TEXT REFERENCES rewrite_variant_revisions(revision_id),
              action TEXT NOT NULL CHECK(action IN ('import-provider-variant','edit','rollback')),
              idempotency_key TEXT NOT NULL,
              candidate_digest TEXT NOT NULL CHECK(length(candidate_digest)=64),
              branch_id TEXT NOT NULL REFERENCES revision_branches(id),
              diff_id TEXT NOT NULL REFERENCES revision_branch_diffs(id),
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(rewrite_variant_id,revision_number),
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_rewrite_variant_revisions_variant
              ON rewrite_variant_revisions(rewrite_variant_id,revision_number);

            CREATE TRIGGER IF NOT EXISTS rewrite_variants_no_update
            BEFORE UPDATE ON rewrite_variants
            BEGIN SELECT RAISE(ABORT, 'rewrite variants are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS rewrite_variants_no_delete
            BEFORE DELETE ON rewrite_variants
            BEGIN SELECT RAISE(ABORT, 'rewrite variants are durable'); END;
            CREATE TRIGGER IF NOT EXISTS rewrite_variant_revisions_no_update
            BEFORE UPDATE ON rewrite_variant_revisions
            BEGIN SELECT RAISE(ABORT, 'rewrite variant revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS rewrite_variant_revisions_no_delete
            BEFORE DELETE ON rewrite_variant_revisions
            BEGIN SELECT RAISE(ABORT, 'rewrite variant revisions are durable'); END;

            CREATE TRIGGER IF NOT EXISTS rewrite_edit_blocks_direct_head_accept
            BEFORE INSERT ON revision_head_decisions
            WHEN NEW.proposal_type='branch-diff'
             AND NEW.decision='accept'
             AND EXISTS(
               SELECT 1 FROM rewrite_variant_revisions revision
               WHERE revision.project_id=NEW.project_id
                 AND revision.diff_id=NEW.proposal_id
                 AND revision.action='edit'
             )
            BEGIN SELECT RAISE(ABORT, 'rewrite_edit_requires_reviewed_writer_lineage'); END;
            """
        )
        self.db.connection.commit()

    def _head(self, project_id: str) -> dict[str, str]:
        project_id = _identifier(project_id, "projectId")
        row = self.db.one(
            """SELECT p.current_manuscript_version_id AS manuscript_version_id,m.content_digest
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id AND m.project_id=p.id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise RewriteVariantError(
                "rewrite_variant_project_unknown", "project was not found", status=404
            )
        if not row.get("manuscript_version_id") or not row.get("content_digest"):
            raise RewriteVariantError(
                "rewrite_variant_manuscript_required",
                "project has no accepted manuscript head",
                status=409,
            )
        return {
            "manuscriptVersionId": str(row["manuscript_version_id"]),
            "manuscriptDigest": str(row["content_digest"]),
        }

    @staticmethod
    def _assert_head(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> None:
        if dict(expected) != dict(actual):
            raise RewriteVariantError(
                "rewrite_variant_accepted_head_stale",
                "the accepted manuscript head no longer matches the exact Writer base",
                status=409,
                details={"expected": dict(expected), "actual": dict(actual)},
            )

    def _table_exists(self, table: str) -> bool:
        return bool(
            self.db.one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            )
        )

    def _mode_candidates(
        self, project_id: str, generation_id: str, writer_variant_id: str
    ) -> list[dict[str, Any]]:
        if not self._table_exists("mode_orchestration_runs"):
            return []
        candidates = []
        for row in self.db.all(
            """SELECT * FROM mode_orchestration_runs
               WHERE project_id=? AND mode IN ('enhance','generate') ORDER BY created_at,run_id""",
            (project_id,),
        ):
            record = json_load(row["record_json"], {})
            result = record.get("executionResult") if isinstance(record, Mapping) else None
            if not isinstance(result, Mapping):
                continue
            references = [result.get("primaryReference"), *(result.get("references") or [])]
            if not any(
                isinstance(item, Mapping)
                and item.get("kind") == "writer-generation"
                and item.get("id") == generation_id
                for item in references
            ):
                continue
            payload = result.get("payload")
            variants = payload.get("variants") if isinstance(payload, Mapping) else None
            if not isinstance(variants, list) or not any(
                isinstance(item, Mapping) and item.get("variantId") == writer_variant_id
                for item in variants
            ):
                continue
            candidates.append(
                {
                    "runId": record.get("runId"),
                    "mode": record.get("mode"),
                    "recordDigest": record.get("recordDigest"),
                    "resultDigest": result.get("resultDigest"),
                }
            )
        return candidates

    def _mode_binding(
        self,
        project_id: str,
        generation_id: str,
        writer_variant_id: str,
        supplied: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        candidates = self._mode_candidates(project_id, generation_id, writer_variant_id)
        if supplied is None:
            if candidates:
                raise RewriteVariantError(
                    "rewrite_variant_mode_receipt_required",
                    "this Writer variant was produced through Mode Orchestration; select its exact receipt",
                    status=409,
                    details={"candidateReceipts": candidates},
                )
            return {
                "state": "not-routed-through-mode-orchestrator",
                "runId": None,
                "mode": None,
                "recordDigest": None,
                "resultDigest": None,
            }
        match = next(
            (
                item
                for item in candidates
                if item["runId"] == supplied["runId"]
                and item["recordDigest"] == supplied["recordDigest"]
            ),
            None,
        )
        if match is None:
            raise RewriteVariantError(
                "rewrite_variant_mode_receipt_mismatch",
                "the supplied Mode receipt does not bind this exact Writer variant",
                status=409,
            )
        row = self.db.one(
            "SELECT * FROM mode_orchestration_runs WHERE run_id=? AND project_id=?",
            (match["runId"], project_id),
        )
        record = json_load((row or {}).get("record_json"), {})
        result = record.get("executionResult") if isinstance(record, Mapping) else {}
        if (
            not row
            or record.get("recordDigest") != row["record_digest"]
            or _sealed(record) != row["record_digest"]
            or not isinstance(result, Mapping)
            or result.get("resultDigest") != row["result_digest"]
            or _sealed(result, "resultDigest") != row["result_digest"]
        ):
            raise RewriteVariantError(
                "rewrite_variant_mode_receipt_tampered",
                "the exact Mode receipt failed digest replay",
                status=409,
            )
        authority = record.get("authority") or {}
        if any(
            authority.get(field) is not False
            for field in (
                "mergeAllowed",
                "applyAllowed",
                "acceptedHeadMutationPerformed",
                "canonMutationPerformed",
                "externalMutationPerformed",
            )
        ):
            raise RewriteVariantError(
                "rewrite_variant_authority_invalid",
                "the Mode receipt exceeds proposal-only authority",
                status=409,
            )
        return {"state": "bound", **match}

    def _writer_source(
        self, project_id: str, writer_variant_id: str, *, require_current: bool
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        writer_variant_id = _identifier(writer_variant_id, "sourceWriterVariantId")
        row = self.db.one(
            """SELECT v.*,r.record_json AS generation_record_json,
                      r.record_digest AS generation_record_digest,
                      r.request_json,r.request_digest,r.invocation_json,r.invocation_digest,
                      r.command_json,r.command_digest
               FROM writer_generation_variants v
               JOIN writer_generation_runs r ON r.generation_id=v.generation_id
               WHERE v.variant_id=? AND v.project_id=? AND r.project_id=?""",
            (writer_variant_id, project_id, project_id),
        )
        if row is None:
            raise RewriteVariantError(
                "rewrite_variant_writer_source_unknown",
                "the Writer variant does not belong to this project",
                status=404,
            )
        replay = self.writer.replay(project_id, row["generation_id"])
        if replay.get("valid") is not True:
            raise RewriteVariantError(
                "rewrite_variant_writer_source_invalid",
                "the Writer generation failed deterministic replay",
                status=409,
                details={"failures": replay.get("failures") or []},
            )
        variant = json_load(row["record_json"], {})
        generation = json_load(row["generation_record_json"], {})
        request = json_load(row["request_json"], {})
        invocation = json_load(row["invocation_json"], {})
        command = json_load(row["command_json"], {})
        if (
            not isinstance(variant, Mapping)
            or variant.get("recordDigest") != row["record_digest"]
            or _sealed(variant) != row["record_digest"]
            or not isinstance(generation, Mapping)
            or generation.get("recordDigest") != row["generation_record_digest"]
            or _sealed(generation) != row["generation_record_digest"]
            or request.get("requestDigest") != row["request_digest"]
            or _digest({key: value for key, value in request.items() if key != "requestDigest"})
            != row["request_digest"]
            or _digest(invocation) != row["invocation_digest"]
            or _digest(command) != row["command_digest"]
        ):
            raise RewriteVariantError(
                "rewrite_variant_writer_source_tampered",
                "Writer generation source records failed exact digest replay",
                status=409,
            )
        expected_head = {
            "manuscriptVersionId": variant["sourceBinding"]["acceptedManuscriptVersionId"],
            "manuscriptDigest": variant["sourceBinding"]["acceptedManuscriptDigest"],
        }
        if require_current:
            self._assert_head(expected_head, self._head(project_id))
        base_reference_id = request["project"]["snapshotReferenceId"]
        base_content = self.artifacts.read_text(project_id, base_reference_id)
        if digest_text(base_content) != expected_head["manuscriptDigest"]:
            raise RewriteVariantError(
                "rewrite_variant_base_tampered",
                "the accepted Writer base snapshot no longer matches its digest",
                status=409,
            )
        candidate_reference_id = variant["branch"]["targetSnapshotReferenceId"]
        candidate_content = self.artifacts.read_text(project_id, candidate_reference_id)
        if digest_text(candidate_content) != variant["branch"]["targetDigest"]:
            raise RewriteVariantError(
                "rewrite_variant_candidate_tampered",
                "the Writer candidate snapshot no longer matches its digest",
                status=409,
            )
        transaction_row = self.db.one(
            "SELECT payload_json FROM revision_transactions WHERE id=? AND project_id=?",
            (request["transaction"]["transactionId"], project_id),
        )
        transaction = json_load((transaction_row or {}).get("payload_json"), {})
        if not isinstance(transaction, Mapping):
            raise RewriteVariantError(
                "rewrite_variant_transaction_missing",
                "the accepted Card transaction is unavailable",
                status=409,
            )
        source_diff = self.branches.get_diff(project_id, request["patchPreview"]["sourceDiffId"])
        if (
            source_diff is None
            or source_diff.get("recordDigest") != request["patchPreview"]["sourceDiffRecordDigest"]
            or self.branches.replay_diff(project_id, source_diff["diffId"]).get("valid") is not True
        ):
            raise RewriteVariantError(
                "rewrite_variant_source_diff_invalid",
                "the Patch Preview source BranchDiff failed exact replay",
                status=409,
            )
        slots = []
        allowed_changes = sorted(variant["allowedChanges"], key=lambda item: item["spanOrdinal"])
        request_spans = sorted(request["allowedSpans"], key=lambda item: item["spanOrdinal"])
        if len(allowed_changes) != len(request_spans):
            raise RewriteVariantError(
                "rewrite_variant_source_span_mismatch",
                "Writer variant and request span coverage differ",
                status=409,
            )
        for change, span in zip(allowed_changes, request_spans):
            if (
                change["spanOrdinal"] != span["spanOrdinal"]
                or change["operationId"] != span["operationId"]
                or change["sourceSpanId"] != span["sourceSpanId"]
                or change["permission"]["baseStartOffset"] != span["baseStartOffset"]
                or change["permission"]["baseEndOffset"] != span["baseEndOffset"]
                or change["permission"]["beforeDigest"] != span["baseTextDigest"]
                or change["permission"]["scopeIds"] != span["scopeIds"]
            ):
                raise RewriteVariantError(
                    "rewrite_variant_source_span_mismatch",
                    "Writer allowed changes do not replay against the exact provider request",
                    status=409,
                )
            start, end = span["baseStartOffset"], span["baseEndOffset"]
            if base_content[start:end] != span["baseText"] or digest_text(base_content[start:end]) != span["baseTextDigest"]:
                raise RewriteVariantError(
                    "rewrite_variant_source_span_mismatch",
                    "an exact Writer source span no longer replays against the accepted base",
                    status=409,
                )
            target_start = change["result"]["targetStartOffset"]
            target_end = change["result"]["targetEndOffset"]
            replacement = candidate_content[target_start:target_end]
            if digest_text(replacement) != change["result"]["afterDigest"]:
                raise RewriteVariantError(
                    "rewrite_variant_candidate_tampered",
                    "Writer replacement text does not match its sealed digest",
                    status=409,
                )
            slots.append(
                {
                    "spanOrdinal": span["spanOrdinal"],
                    "operationId": span["operationId"],
                    "sourceSpanId": span["sourceSpanId"],
                    "sourceOperation": span["sourceOperation"],
                    "baseStartOffset": start,
                    "baseEndOffset": end,
                    "baseTextDigest": span["baseTextDigest"],
                    "referenceTextDigest": span["referenceTextDigest"],
                    "scopeIds": _copy(span["scopeIds"]),
                    "replacementText": replacement,
                    "replacementDigest": digest_text(replacement),
                    "targetStartOffset": target_start,
                    "targetEndOffset": target_end,
                    "rationale": change["rationale"],
                }
            )
        protocol = []
        evidence_bindings = []
        for guidance in request["cardGuidance"]:
            evidence_digest = _digest(guidance["evidence"])
            counterevidence_digest = _digest(guidance["counterevidence"])
            protocol.append(
                {
                    "cardId": guidance["cardId"],
                    "cardRevisionId": guidance["cardRevisionId"],
                    "role": guidance["role"],
                    "protocolRunId": guidance["protocolRunId"],
                    "recordDigest": guidance["recordDigest"],
                    "truthStatus": guidance["truthStatus"],
                    "participantType": guidance["participantType"],
                    "providerId": guidance["providerId"],
                    "modelId": guidance["modelId"],
                    "evidenceDigest": evidence_digest,
                    "counterevidenceDigest": counterevidence_digest,
                }
            )
            evidence_bindings.append(
                {
                    "protocolRunId": guidance["protocolRunId"],
                    "evidenceDigest": evidence_digest,
                    "counterevidenceDigest": counterevidence_digest,
                }
            )
        return {
            "row": row,
            "variant": _copy(dict(variant)),
            "generation": _copy(dict(generation)),
            "request": request,
            "invocation": invocation,
            "command": command,
            "transaction": _copy(dict(transaction)),
            "sourceDiff": source_diff,
            "baseContent": base_content,
            "candidateContent": candidate_content,
            "slots": slots,
            "expectedHead": expected_head,
            "protocolProvenance": protocol,
            "semanticEvidenceBindings": evidence_bindings,
        }

    def _initial_revision(
        self,
        root_id: str,
        root_digest: str,
        source: Mapping[str, Any],
        mode_binding: Mapping[str, Any],
        actor_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        variant = source["variant"]
        stable = _digest({"rewriteVariantId": root_id, "sourceVariantId": variant["variantId"]})[:24]
        revision_id = f"rewrite-revision-{stable}"
        record = {
            "schemaVersion": REVISION_VERSION,
            "revisionId": revision_id,
            "rewriteVariantId": root_id,
            "revisionNumber": 1,
            "action": "import-provider-variant",
            "parentRevisionId": None,
            "parentRecordDigest": None,
            "rollbackTarget": None,
            "title": variant["title"],
            "summary": variant["summary"],
            "slotEdits": _copy(source["slots"]),
            "candidate": _copy(variant["branch"]),
            "lineage": {
                "rootRecordDigest": root_digest,
                "sourceGenerationId": variant["generationId"],
                "sourceGenerationRecordDigest": source["generation"]["recordDigest"],
                "sourceWriterVariantId": variant["variantId"],
                "sourceWriterVariantRecordDigest": variant["recordDigest"],
                "modeReceipt": _copy(mode_binding),
            },
            "editor": {
                "participantType": "provider-model",
                "actorId": None,
                "providerId": variant["implementationParticipant"]["providerId"],
                "modelId": variant["implementationParticipant"]["modelId"],
                "recordedBy": actor_id,
                "truthStatus": "attributed-sealed-provider-output",
            },
            "scopeValidation": {
                "state": "passed",
                "offsetUnit": "unicode-code-point",
                "exactSourceSpanCount": len(source["slots"]),
                "sourceSpanSetDigest": _digest(
                    [
                        {key: item[key] for key in (
                            "spanOrdinal", "operationId", "sourceSpanId", "sourceOperation",
                            "baseStartOffset", "baseEndOffset", "baseTextDigest",
                            "referenceTextDigest", "scopeIds"
                        )}
                        for item in source["slots"]
                    ]
                ),
                "outsideSourceSpansUnchanged": True,
                "mechanicalOnly": True,
            },
            "sentinelEligibility": {
                "rewriteRevisionEligible": False,
                "sourceWriterVariantLineageAvailable": True,
                "sourceWriterVariantId": variant["variantId"],
                "sourceWriterVariantRecordDigest": variant["recordDigest"],
                "reason": "Use the exact source Writer variant for Sentinel; this editorial projection is not a writer_generation_variants record.",
            },
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        record["recordDigest"] = _sealed(record)
        return record

    def capture(
        self,
        project_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _identifier(actor_id, "actorId")
        request = validate_create_request(request_value)
        command_digest = _digest(request)
        existing_rows = self.db.all(
            """SELECT * FROM rewrite_variants
               WHERE rewrite_variant_id=? OR source_writer_variant_id=?
                  OR (project_id=? AND idempotency_key=?)""",
            (
                request["rewriteVariantId"],
                request["sourceWriterVariantId"],
                project_id,
                request["idempotencyKey"],
            ),
        )
        if existing_rows:
            identities = {row["rewrite_variant_id"] for row in existing_rows}
            if (
                len(identities) != 1
                or next(iter(identities)) != request["rewriteVariantId"]
                or existing_rows[0]["project_id"] != project_id
                or existing_rows[0]["command_digest"] != command_digest
            ):
                raise RewriteVariantError(
                    "rewrite_variant_idempotency_conflict",
                    "rewrite variant identity or idempotency key is already bound to different work",
                    status=409,
                )
            detail = self.get(project_id, request["rewriteVariantId"])
            assert detail is not None
            return {**detail, "idempotentReplay": True}

        source = self._writer_source(project_id, request["sourceWriterVariantId"], require_current=True)
        if source["variant"]["recordDigest"] != request["expectedWriterVariantRecordDigest"]:
            raise RewriteVariantError(
                "rewrite_variant_writer_source_mismatch",
                "expected Writer variant digest does not match the sealed source",
                status=409,
            )
        if source["generation"]["recordDigest"] != request["expectedGenerationRecordDigest"]:
            raise RewriteVariantError(
                "rewrite_variant_generation_mismatch",
                "expected Writer generation digest does not match the sealed source",
                status=409,
            )
        mode_binding = self._mode_binding(
            project_id,
            source["variant"]["generationId"],
            source["variant"]["variantId"],
            request["modeReceipt"],
        )
        created_at = utc_now()
        transaction = source["transaction"]
        target = transaction.get("target") if isinstance(transaction.get("target"), Mapping) else {}
        request_document = source["request"]
        root = {
            "schemaVersion": VARIANT_VERSION,
            "storeVersion": STORE_VERSION,
            "rewriteVariantId": request["rewriteVariantId"],
            "projectId": project_id,
            "title": source["variant"]["title"],
            "sourceBinding": {
                "writerGenerationId": source["variant"]["generationId"],
                "writerGenerationRecordDigest": source["generation"]["recordDigest"],
                "writerVariantId": source["variant"]["variantId"],
                "writerVariantRecordDigest": source["variant"]["recordDigest"],
                "writerRequestId": request_document["requestId"],
                "writerRequestDigest": request_document["requestDigest"],
                "providerInvocationDigest": source["row"]["invocation_digest"],
            },
            "modeReceipt": mode_binding,
            "baseBinding": {
                **source["expectedHead"],
                "snapshotReferenceId": request_document["project"]["snapshotReferenceId"],
            },
            "stableTarget": {
                "evaluationUnitId": target.get("evaluationUnitId"),
                "unitType": target.get("unitType"),
                "patchPreviewProposalId": request_document["patchPreview"]["proposalId"],
                "patchPreviewRevisionId": request_document["patchPreview"]["revisionId"],
                "patchPreviewRevisionDigest": request_document["patchPreview"]["revisionRecordDigest"],
                "sourceDiffId": request_document["patchPreview"]["sourceDiffId"],
                "sourceDiffRecordDigest": request_document["patchPreview"]["sourceDiffRecordDigest"],
                "sourceTargetDigest": request_document["patchPreview"]["sourceTargetDigest"],
                "scope": _copy(source["sourceDiff"]["scope"]),
                "affectedStoryObjectIds": _copy(source["sourceDiff"]["affectedStoryObjectIds"]),
            },
            "allowedOperations": _copy(transaction["allowedOperations"]),
            "sourceSpans": [
                {
                    key: _copy(slot[key])
                    for key in (
                        "spanOrdinal",
                        "operationId",
                        "sourceSpanId",
                        "sourceOperation",
                        "baseStartOffset",
                        "baseEndOffset",
                        "baseTextDigest",
                        "referenceTextDigest",
                        "scopeIds",
                    )
                }
                for slot in source["slots"]
            ],
            "invariants": _copy(request_document["constraints"]["invariants"]),
            "intentionalAmbiguities": _copy(
                request_document["constraints"]["intentionalAmbiguities"]
            ),
            "cardProvenance": _copy(request_document["transaction"]["selectedCards"]),
            "protocolProvenance": _copy(source["protocolProvenance"]),
            "semanticProvenance": {
                "sourceKind": "sealed-card-protocol-guidance",
                "guidanceDigest": _digest(request_document["cardGuidance"]),
                "evidenceBindings": _copy(source["semanticEvidenceBindings"]),
                "semanticCertification": "not-performed",
            },
            "providerProvenance": _copy(source["variant"]["implementationParticipant"]),
            "initialRevisionId": "",
            "rollback": {
                "acceptedBaseVersionId": source["expectedHead"]["manuscriptVersionId"],
                "acceptedBaseDigest": source["expectedHead"]["manuscriptDigest"],
                "sourceWriterBranchId": source["variant"]["branch"]["branchId"],
                "sourceWriterDiffId": source["variant"]["branch"]["diffId"],
            },
            "authority": _copy(AUTHORITY),
            "actorId": actor_id,
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        initial_id = f"rewrite-revision-{_digest({'rewriteVariantId': root['rewriteVariantId'], 'sourceVariantId': source['variant']['variantId']})[:24]}"
        root["initialRevisionId"] = initial_id
        root["recordDigest"] = _sealed(root)
        initial = self._initial_revision(
            root["rewriteVariantId"], root["recordDigest"], source, mode_binding, actor_id, created_at
        )
        if initial["revisionId"] != initial_id:
            raise RewriteVariantError(
                "rewrite_variant_identity_invalid", "initial revision identity drifted", status=500
            )
        head_before = self._head(project_id)
        self._assert_head(source["expectedHead"], head_before)
        tool_authority = self._authorize_proposal(
            project_id=project_id,
            resource_id=root["rewriteVariantId"],
            subject_id=source["variant"]["variantId"],
            operation="capture",
            expected_head_digest=head_before["manuscriptDigest"],
            request_binding={
                "commandDigest": command_digest,
                "rootRecordDigest": root["recordDigest"],
                "initialRevisionId": initial["revisionId"],
                "initialRevisionRecordDigest": initial["recordDigest"],
                "sourceGenerationId": source["variant"]["generationId"],
                "sourceWriterVariantRecordDigest": source["variant"]["recordDigest"],
                "modeReceipt": mode_binding,
            },
            idempotency_key=request["idempotencyKey"],
            actor_id=actor_id,
        )
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    """INSERT INTO rewrite_variants(
                       rewrite_variant_id,project_id,source_writer_variant_id,source_generation_id,
                       idempotency_key,command_json,command_digest,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        root["rewriteVariantId"],
                        project_id,
                        source["variant"]["variantId"],
                        source["variant"]["generationId"],
                        request["idempotencyKey"],
                        json_dump(request),
                        command_digest,
                        json_dump(root),
                        root["recordDigest"],
                        actor_id,
                        created_at,
                    ),
                )
                connection.execute(
                    """INSERT INTO rewrite_variant_revisions(
                       revision_id,rewrite_variant_id,project_id,revision_number,parent_revision_id,
                       rollback_target_revision_id,action,idempotency_key,candidate_digest,branch_id,diff_id,
                       command_json,command_digest,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        initial["revisionId"],
                        root["rewriteVariantId"],
                        project_id,
                        1,
                        None,
                        None,
                        "import-provider-variant",
                        f"capture:{request['idempotencyKey']}",
                        initial["candidate"]["targetDigest"],
                        initial["candidate"]["branchId"],
                        initial["candidate"]["diffId"],
                        json_dump(request),
                        command_digest,
                        json_dump(initial),
                        initial["recordDigest"],
                        actor_id,
                        created_at,
                    ),
                )
                self.db.append_event(
                    "rewrite-variant.captured",
                    "rewrite-variant",
                    root["rewriteVariantId"],
                    {
                        "projectId": project_id,
                        "sourceWriterVariantId": source["variant"]["variantId"],
                        "sourceWriterVariantRecordDigest": source["variant"]["recordDigest"],
                        "sourceGenerationId": source["variant"]["generationId"],
                        "modeRunId": mode_binding["runId"],
                        "rootRecordDigest": root["recordDigest"],
                        "initialRevisionId": initial["revisionId"],
                        "initialRevisionRecordDigest": initial["recordDigest"],
                        "toolAuthorityRecordId": tool_authority["recordId"],
                        "toolAuthorityTargetDigest": tool_authority["targetDigest"],
                        "acceptedHeadMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "bodyFree": True,
                    },
                    actor_id=actor_id,
                    correlation_id=root["rewriteVariantId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise RewriteVariantError(
                "rewrite_variant_append_conflict",
                "rewrite variant capture lost an append-only concurrency race",
                status=409,
            ) from error
        self._assert_head(head_before, self._head(project_id))
        detail = self.get(project_id, root["rewriteVariantId"])
        assert detail is not None
        return {**detail, "idempotentReplay": False}

    @staticmethod
    def _reconstruct(
        base_content: str,
        source_spans: Sequence[Mapping[str, Any]],
        supplied_edits: Sequence[Mapping[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:
        spans = sorted(source_spans, key=lambda item: item["spanOrdinal"])
        edits = sorted(supplied_edits, key=lambda item: item["spanOrdinal"])
        expected = [(item["spanOrdinal"], item["operationId"]) for item in spans]
        actual = [(item["spanOrdinal"], item["operationId"]) for item in edits]
        if expected != actual or len(actual) != len(set(actual)):
            raise RewriteVariantError(
                "rewrite_variant_scope_invalid",
                "slotEdits must cover every exact source span once, in ordinal order",
                status=400,
                details={"expectedSlots": expected, "providedSlots": actual},
            )
        chunks: list[str] = []
        records: list[dict[str, Any]] = []
        cursor = 0
        target_cursor = 0
        for span, edit in zip(spans, edits):
            start, end = span["baseStartOffset"], span["baseEndOffset"]
            if start < cursor or end < start or end > len(base_content):
                raise RewriteVariantError(
                    "rewrite_variant_scope_invalid",
                    "stored exact source spans are invalid or overlap",
                    status=409,
                )
            unchanged = base_content[cursor:start]
            chunks.append(unchanged)
            target_cursor += len(unchanged)
            replacement = edit["replacementText"]
            target_start = target_cursor
            chunks.append(replacement)
            target_cursor += len(replacement)
            records.append(
                {
                    "spanOrdinal": span["spanOrdinal"],
                    "operationId": span["operationId"],
                    "sourceSpanId": span["sourceSpanId"],
                    "sourceOperation": span["sourceOperation"],
                    "baseStartOffset": start,
                    "baseEndOffset": end,
                    "baseTextDigest": span["baseTextDigest"],
                    "referenceTextDigest": span["referenceTextDigest"],
                    "scopeIds": _copy(span["scopeIds"]),
                    "replacementText": replacement,
                    "replacementDigest": digest_text(replacement),
                    "targetStartOffset": target_start,
                    "targetEndOffset": target_cursor,
                    "rationale": edit["rationale"],
                }
            )
            cursor = end
        chunks.append(base_content[cursor:])
        return "".join(chunks), records

    def _materialize_edit(
        self,
        project_id: str,
        root: Mapping[str, Any],
        revision_id: str,
        candidate_text: str,
        title: str,
        summary: str,
        actor_id: str,
    ) -> dict[str, Any]:
        stable = _digest({"rewriteVariantId": root["rewriteVariantId"], "revisionId": revision_id})[:24]
        candidate_digest = digest_text(candidate_text)
        target_reference_id = f"aref-rewrite-target-{stable}"
        diff_reference_id = f"aref-rewrite-diff-{stable}"
        branch_id = f"rewrite-branch-{stable}"
        diff_id = f"rewrite-diff-{stable}"
        transaction_id = root["sourceBinding"]["writerGenerationId"]
        # Artifact ownership remains the accepted Revision Transaction that
        # authorized the source Writer run, never the editable projection.
        source_variant_row = self.db.one(
            "SELECT record_json FROM writer_generation_variants WHERE variant_id=?",
            (root["sourceBinding"]["writerVariantId"],),
        )
        source_variant = json_load((source_variant_row or {}).get("record_json"), {})
        transaction_id = source_variant.get("sourceBinding", {}).get("revisionTransactionId")
        if not isinstance(transaction_id, str):
            raise RewriteVariantError(
                "rewrite_variant_source_invalid", "source Revision Transaction is unavailable"
            )
        target_put = self.artifacts.put_text(
            project_id,
            candidate_text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="revision-transaction",
            owner_id=transaction_id,
            relation="rewrite-variant-target",
            reference_id=target_reference_id,
            expected_digest=candidate_digest,
            attributes={
                "label": title,
                "sourceName": f"{revision_id}.md",
                "wordCount": len(candidate_text.split()),
                "changeSummary": summary,
                "annotations": {
                    "rewrite-variant-id": root["rewriteVariantId"],
                    "rewrite-revision-id": revision_id,
                    "authority": "proposal-only",
                },
            },
            actor_id="system:rewrite-variant-sealer",
        )
        base_content = self.artifacts.read_text(
            project_id, root["baseBinding"]["snapshotReferenceId"]
        )
        diff_text = canonical_unified_diff(
            base_content,
            candidate_text,
            root["baseBinding"]["manuscriptDigest"],
            candidate_digest,
        )
        diff_put = self.artifacts.put_text(
            project_id,
            diff_text,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="revision-transaction",
            owner_id=transaction_id,
            relation="rewrite-variant-diff",
            reference_id=diff_reference_id,
            attributes={
                "label": title,
                "sourceName": f"{revision_id}.diff",
                "changeSummary": summary,
                "baseArtifactDigest": root["baseBinding"]["manuscriptDigest"],
                "targetArtifactDigest": candidate_digest,
                "annotations": {
                    "rewrite-variant-id": root["rewriteVariantId"],
                    "rewrite-revision-id": revision_id,
                    "authority": "proposal-only",
                },
            },
            actor_id="system:rewrite-variant-sealer",
        )
        branch_result = self.branches.create_branch(
            project_id,
            branch_id,
            f"rewrite:{stable}",
            baseline_snapshot_reference_id=root["baseBinding"]["snapshotReferenceId"],
            expected_head_version_id=root["baseBinding"]["manuscriptVersionId"],
            expected_head_digest=root["baseBinding"]["manuscriptDigest"],
            actor_id="system:rewrite-variant-sealer",
        )
        diff_result = self.branches.propose_diff(
            project_id,
            branch_id,
            diff_id,
            target_snapshot_reference_id=target_put["reference"]["referenceId"],
            diff_reference_id=diff_put["reference"]["referenceId"],
            expected_head_version_id=root["baseBinding"]["manuscriptVersionId"],
            expected_head_digest=root["baseBinding"]["manuscriptDigest"],
            expected_parent_diff_id=None,
            scope=_copy(root["stableTarget"]["scope"]),
            affected_story_object_ids=_copy(root["stableTarget"]["affectedStoryObjectIds"]),
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": title,
                "intent": summary,
                "narrativeEffects": [summary],
                "continuityRisks": [
                    "This appended editorial revision has not completed independent Continuity Sentinel review."
                ],
            },
            actor_id="system:rewrite-variant-sealer",
        )
        if branch_result["headMutationPerformed"] or diff_result["headMutationPerformed"]:
            raise RewriteVariantError(
                "rewrite_variant_authority_invalid",
                "editable proposal materialization changed the accepted head",
                status=500,
            )
        diff = diff_result["diff"]
        if diff["target"]["snapshotDigest"] != candidate_digest:
            raise RewriteVariantError(
                "rewrite_variant_materialization_invalid",
                "materialized branch target digest drifted",
                status=500,
            )
        return {
            "branchId": branch_id,
            "branchRecordDigest": branch_result["branch"]["recordDigest"],
            "diffId": diff_id,
            "diffRecordDigest": diff["recordDigest"],
            "candidateManuscriptVersionId": diff["target"]["manuscriptVersionId"],
            "targetSnapshotReferenceId": target_put["reference"]["referenceId"],
            "targetDigest": candidate_digest,
            "diffArtifactReferenceId": diff_put["reference"]["referenceId"],
        }

    def revise(
        self,
        project_id: str,
        rewrite_variant_id: str,
        request_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        rewrite_variant_id = _identifier(rewrite_variant_id, "rewriteVariantId")
        actor_id = _identifier(actor_id, "actorId")
        request = validate_revision_request(request_value)
        command_digest = _digest(request)
        existing_rows = self.db.all(
            """SELECT * FROM rewrite_variant_revisions
               WHERE revision_id=? OR (project_id=? AND idempotency_key=?)""",
            (request["revisionId"], project_id, request["idempotencyKey"]),
        )
        if existing_rows:
            identities = {row["revision_id"] for row in existing_rows}
            if (
                len(identities) != 1
                or next(iter(identities)) != request["revisionId"]
                or existing_rows[0]["rewrite_variant_id"] != rewrite_variant_id
                or existing_rows[0]["command_digest"] != command_digest
            ):
                raise RewriteVariantError(
                    "rewrite_variant_idempotency_conflict",
                    "revision identity or idempotency key is already bound to different work",
                    status=409,
                )
            detail = self.get(project_id, rewrite_variant_id)
            assert detail is not None
            return {**detail, "idempotentReplay": True}
        root_row = self.db.one(
            "SELECT * FROM rewrite_variants WHERE rewrite_variant_id=? AND project_id=?",
            (rewrite_variant_id, project_id),
        )
        if root_row is None:
            raise RewriteVariantError(
                "rewrite_variant_unknown", "rewrite variant was not found", status=404
            )
        root = json_load(root_row["record_json"], {})
        if root.get("recordDigest") != root_row["record_digest"] or _sealed(root) != root_row["record_digest"]:
            raise RewriteVariantError(
                "rewrite_variant_store_tampered", "rewrite variant root failed digest replay"
            )
        tail_row = self.db.one(
            """SELECT * FROM rewrite_variant_revisions
               WHERE rewrite_variant_id=? ORDER BY revision_number DESC LIMIT 1""",
            (rewrite_variant_id,),
        )
        if tail_row is None:
            raise RewriteVariantError(
                "rewrite_variant_store_tampered", "rewrite variant has no initial revision"
            )
        parent = json_load(tail_row["record_json"], {})
        if (
            request["parentRevisionId"] != parent.get("revisionId")
            or request["expectedParentRecordDigest"] != parent.get("recordDigest")
            or parent.get("recordDigest") != tail_row["record_digest"]
            or _sealed(parent) != tail_row["record_digest"]
        ):
            raise RewriteVariantError(
                "rewrite_variant_parent_stale",
                "revision must append to the exact current proposal tail",
                status=409,
            )
        expected_head = {
            "manuscriptVersionId": root["baseBinding"]["manuscriptVersionId"],
            "manuscriptDigest": root["baseBinding"]["manuscriptDigest"],
        }
        head_before = self._head(project_id)
        self._assert_head(expected_head, head_before)
        base_content = self.artifacts.read_text(
            project_id, root["baseBinding"]["snapshotReferenceId"]
        )
        if digest_text(base_content) != root["baseBinding"]["manuscriptDigest"]:
            raise RewriteVariantError(
                "rewrite_variant_base_tampered", "accepted base snapshot failed digest replay"
            )
        rollback_target = None
        candidate_text: str | None = None
        if request["action"] == "edit":
            candidate_text, slot_edits = self._reconstruct(
                base_content, root["sourceSpans"], request["slotEdits"]
            )
            candidate_digest = digest_text(candidate_text)
            if candidate_digest == root["baseBinding"]["manuscriptDigest"]:
                raise RewriteVariantError(
                    "rewrite_variant_no_change",
                    "an edit must remain a genuine proposal rather than the accepted base",
                    status=400,
                )
            if candidate_digest == parent["candidate"]["targetDigest"]:
                raise RewriteVariantError(
                    "rewrite_variant_no_change",
                    "an edit must change at least one exact replacement",
                    status=400,
                )
            duplicate = self.db.one(
                """SELECT revision_id FROM rewrite_variant_revisions
                   WHERE rewrite_variant_id=? AND candidate_digest=?""",
                (rewrite_variant_id, candidate_digest),
            )
            if duplicate is not None:
                raise RewriteVariantError(
                    "rewrite_variant_duplicate_candidate",
                    "this exact candidate already exists; use an explicit rollback revision instead",
                    status=409,
                    details={"existingRevisionId": duplicate["revision_id"]},
                )
        else:
            target_binding = request["rollbackTarget"]
            assert target_binding is not None
            if target_binding["revisionId"] == parent["revisionId"]:
                raise RewriteVariantError(
                    "rewrite_variant_no_change",
                    "rollbackTarget must identify an earlier proposal revision",
                    status=400,
                )
            target_row = self.db.one(
                """SELECT * FROM rewrite_variant_revisions
                   WHERE revision_id=? AND rewrite_variant_id=? AND project_id=?""",
                (target_binding["revisionId"], rewrite_variant_id, project_id),
            )
            rollback_target = json_load((target_row or {}).get("record_json"), {})
            if (
                target_row is None
                or rollback_target.get("recordDigest") != target_binding["recordDigest"]
                or rollback_target.get("recordDigest") != target_row["record_digest"]
                or _sealed(rollback_target) != target_row["record_digest"]
            ):
                raise RewriteVariantError(
                    "rewrite_variant_rollback_target_invalid",
                    "rollbackTarget is not an exact earlier revision of this proposal",
                    status=409,
                )
            slot_edits = _copy(rollback_target["slotEdits"])
            candidate = _copy(rollback_target["candidate"])
            candidate_digest = candidate["targetDigest"]
        tool_authority = self._authorize_proposal(
            project_id=project_id,
            resource_id=request["revisionId"],
            subject_id=rewrite_variant_id,
            operation=request["action"],
            expected_head_digest=head_before["manuscriptDigest"],
            request_binding={
                "commandDigest": command_digest,
                "rootRecordDigest": root["recordDigest"],
                "parentRevisionId": parent["revisionId"],
                "parentRecordDigest": parent["recordDigest"],
                "candidateDigest": candidate_digest,
                "rollbackTarget": request["rollbackTarget"],
                "sourceSpanSetDigest": _digest(root["sourceSpans"]),
            },
            idempotency_key=request["idempotencyKey"],
            actor_id=actor_id,
        )
        if request["action"] == "edit":
            assert candidate_text is not None
            candidate = self._materialize_edit(
                project_id,
                root,
                request["revisionId"],
                candidate_text,
                request["title"],
                request["summary"],
                actor_id,
            )
        self._assert_head(head_before, self._head(project_id))
        revision_number = int(tail_row["revision_number"]) + 1
        created_at = utc_now()
        record = {
            "schemaVersion": REVISION_VERSION,
            "revisionId": request["revisionId"],
            "rewriteVariantId": rewrite_variant_id,
            "revisionNumber": revision_number,
            "action": request["action"],
            "parentRevisionId": parent["revisionId"],
            "parentRecordDigest": parent["recordDigest"],
            "rollbackTarget": (
                {
                    "revisionId": rollback_target["revisionId"],
                    "recordDigest": rollback_target["recordDigest"],
                }
                if rollback_target is not None
                else None
            ),
            "title": request["title"],
            "summary": request["summary"],
            "slotEdits": slot_edits,
            "candidate": candidate,
            "lineage": {
                "rootRecordDigest": root["recordDigest"],
                "sourceGenerationId": root["sourceBinding"]["writerGenerationId"],
                "sourceGenerationRecordDigest": root["sourceBinding"]["writerGenerationRecordDigest"],
                "sourceWriterVariantId": root["sourceBinding"]["writerVariantId"],
                "sourceWriterVariantRecordDigest": root["sourceBinding"]["writerVariantRecordDigest"],
                "modeReceipt": _copy(root["modeReceipt"]),
            },
            "editor": {
                "participantType": "requester-editor",
                "actorId": actor_id,
                "providerId": None,
                "modelId": None,
                "recordedBy": actor_id,
                "truthStatus": "authenticated-requester-proposal",
            },
            "scopeValidation": {
                "state": "passed",
                "offsetUnit": "unicode-code-point",
                "exactSourceSpanCount": len(root["sourceSpans"]),
                "sourceSpanSetDigest": _digest(root["sourceSpans"]),
                "outsideSourceSpansUnchanged": True,
                "mechanicalOnly": True,
            },
            "sentinelEligibility": {
                "rewriteRevisionEligible": False,
                "sourceWriterVariantLineageAvailable": True,
                "sourceWriterVariantId": root["sourceBinding"]["writerVariantId"],
                "sourceWriterVariantRecordDigest": root["sourceBinding"]["writerVariantRecordDigest"],
                "reason": (
                    "Edited and rollback projection revisions require a future explicit Writer-lineage adapter before Sentinel or accepted-head review."
                ),
            },
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        record["recordDigest"] = _sealed(record)
        try:
            with self.db.transaction() as connection:
                current_tail = connection.execute(
                    """SELECT revision_id,record_digest FROM rewrite_variant_revisions
                       WHERE rewrite_variant_id=? ORDER BY revision_number DESC LIMIT 1""",
                    (rewrite_variant_id,),
                ).fetchone()
                if (
                    current_tail is None
                    or current_tail["revision_id"] != parent["revisionId"]
                    or current_tail["record_digest"] != parent["recordDigest"]
                ):
                    raise RewriteVariantError(
                        "rewrite_variant_parent_stale",
                        "revision append lost the proposal-tail race",
                        status=409,
                    )
                connection.execute(
                    """INSERT INTO rewrite_variant_revisions(
                       revision_id,rewrite_variant_id,project_id,revision_number,parent_revision_id,
                       rollback_target_revision_id,action,idempotency_key,candidate_digest,branch_id,diff_id,
                       command_json,command_digest,record_json,record_digest,actor_id,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["revisionId"],
                        rewrite_variant_id,
                        project_id,
                        revision_number,
                        parent["revisionId"],
                        record["rollbackTarget"]["revisionId"] if record["rollbackTarget"] else None,
                        record["action"],
                        request["idempotencyKey"],
                        candidate_digest,
                        candidate["branchId"],
                        candidate["diffId"],
                        json_dump(request),
                        command_digest,
                        json_dump(record),
                        record["recordDigest"],
                        actor_id,
                        created_at,
                    ),
                )
                self.db.append_event(
                    "rewrite-variant.revision-appended",
                    "rewrite-variant",
                    rewrite_variant_id,
                    {
                        "projectId": project_id,
                        "revisionId": record["revisionId"],
                        "revisionNumber": revision_number,
                        "action": record["action"],
                        "parentRevisionId": parent["revisionId"],
                        "rollbackTargetRevisionId": (
                            record["rollbackTarget"]["revisionId"]
                            if record["rollbackTarget"]
                            else None
                        ),
                        "candidateDigest": candidate_digest,
                        "branchId": candidate["branchId"],
                        "diffId": candidate["diffId"],
                        "recordDigest": record["recordDigest"],
                        "toolAuthorityRecordId": tool_authority["recordId"],
                        "toolAuthorityTargetDigest": tool_authority["targetDigest"],
                        "acceptedHeadMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "bodyFree": True,
                    },
                    actor_id=actor_id,
                    correlation_id=rewrite_variant_id,
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise RewriteVariantError(
                "rewrite_variant_append_conflict",
                "rewrite variant revision lost an append-only concurrency race",
                status=409,
            ) from error
        self._assert_head(head_before, self._head(project_id))
        detail = self.get(project_id, rewrite_variant_id)
        assert detail is not None
        return {**detail, "idempotentReplay": False}

    def get_revision(
        self, project_id: str, rewrite_variant_id: str, revision_id: str
    ) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        rewrite_variant_id = _identifier(rewrite_variant_id, "rewriteVariantId")
        revision_id = _identifier(revision_id, "revisionId")
        row = self.db.one(
            """SELECT record_json FROM rewrite_variant_revisions
               WHERE project_id=? AND rewrite_variant_id=? AND revision_id=?""",
            (project_id, rewrite_variant_id, revision_id),
        )
        return json_load(row["record_json"], {}) if row else None

    def get(self, project_id: str, rewrite_variant_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        rewrite_variant_id = _identifier(rewrite_variant_id, "rewriteVariantId")
        row = self.db.one(
            "SELECT record_json FROM rewrite_variants WHERE project_id=? AND rewrite_variant_id=?",
            (project_id, rewrite_variant_id),
        )
        if row is None:
            return None
        root = json_load(row["record_json"], {})
        revisions = [
            json_load(item["record_json"], {})
            for item in self.db.all(
                """SELECT record_json FROM rewrite_variant_revisions
                   WHERE rewrite_variant_id=? ORDER BY revision_number""",
                (rewrite_variant_id,),
            )
        ]
        return {
            "schemaVersion": DETAIL_VERSION,
            "storeVersion": STORE_VERSION,
            "rewriteVariant": root,
            "revisions": revisions,
            "currentRevision": revisions[-1] if revisions else None,
            "revisionCount": len(revisions),
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    @staticmethod
    def _summary(detail: Mapping[str, Any]) -> dict[str, Any]:
        root = detail["rewriteVariant"]
        current = detail["currentRevision"] or {}
        return {
            "rewriteVariantId": root["rewriteVariantId"],
            "title": root["title"],
            "sourceWriterVariantId": root["sourceBinding"]["writerVariantId"],
            "sourceGenerationId": root["sourceBinding"]["writerGenerationId"],
            "modeReceipt": _copy(root["modeReceipt"]),
            "baseBinding": _copy(root["baseBinding"]),
            "stableTarget": {
                key: _copy(root["stableTarget"][key])
                for key in (
                    "evaluationUnitId",
                    "unitType",
                    "patchPreviewProposalId",
                    "patchPreviewRevisionId",
                )
            },
            "revisionCount": detail["revisionCount"],
            "currentRevision": {
                key: _copy(current.get(key))
                for key in (
                    "revisionId",
                    "revisionNumber",
                    "action",
                    "title",
                    "summary",
                    "candidate",
                    "sentinelEligibility",
                    "createdAt",
                    "recordDigest",
                )
            },
            "authority": _copy(AUTHORITY),
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._head(project_id)
        items = []
        for row in self.db.all(
            """SELECT rewrite_variant_id FROM rewrite_variants
               WHERE project_id=? ORDER BY sequence DESC""",
            (project_id,),
        ):
            detail = self.get(project_id, row["rewrite_variant_id"])
            if detail is not None:
                items.append(self._summary(detail))
        return {
            "schemaVersion": LIST_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def template(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._head(project_id)
        captured = {
            row["source_writer_variant_id"]: row["rewrite_variant_id"]
            for row in self.db.all(
                """SELECT source_writer_variant_id,rewrite_variant_id FROM rewrite_variants
                   WHERE project_id=?""",
                (project_id,),
            )
        }
        sources = []
        generations = self.writer.list(project_id)
        for generation in generations["items"]:
            run = generation["run"]
            for variant in generation["variants"]:
                mode_receipts = self._mode_candidates(
                    project_id, run["generationId"], variant["variantId"]
                )
                stable = _digest(
                    {"projectId": project_id, "writerVariantId": variant["variantId"]}
                )[:24]
                selected_receipt = mode_receipts[0] if len(mode_receipts) == 1 else None
                sources.append(
                    {
                        "writerVariantId": variant["variantId"],
                        "writerVariantRecordDigest": variant["recordDigest"],
                        "generationId": run["generationId"],
                        "generationRecordDigest": run["recordDigest"],
                        "title": variant["title"],
                        "providerId": variant["implementationParticipant"]["providerId"],
                        "modelId": variant["implementationParticipant"]["modelId"],
                        "acceptedHead": {
                            "manuscriptVersionId": variant["sourceBinding"]["acceptedManuscriptVersionId"],
                            "manuscriptDigest": variant["sourceBinding"]["acceptedManuscriptDigest"],
                        },
                        "modeReceipts": mode_receipts,
                        "modeSelectionRequired": len(mode_receipts) > 1,
                        "storedRewriteVariantId": captured.get(variant["variantId"]),
                        "createRequest": {
                            "schemaVersion": CREATE_VERSION,
                            "rewriteVariantId": f"rewrite-variant-{stable}",
                            "sourceWriterVariantId": variant["variantId"],
                            "expectedWriterVariantRecordDigest": variant["recordDigest"],
                            "expectedGenerationRecordDigest": run["recordDigest"],
                            "modeReceipt": (
                                {
                                    "runId": selected_receipt["runId"],
                                    "recordDigest": selected_receipt["recordDigest"],
                                }
                                if selected_receipt
                                else None
                            ),
                            "idempotencyKey": f"capture-{variant['variantId']}",
                        },
                    }
                )
        return {
            "schemaVersion": TEMPLATE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "sources": sources,
            "sourceCount": len(sources),
            "uncapturedCount": sum(1 for item in sources if item["storedRewriteVariantId"] is None),
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def replay(self, project_id: str, rewrite_variant_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        rewrite_variant_id = _identifier(rewrite_variant_id, "rewriteVariantId")
        root_row = self.db.one(
            "SELECT * FROM rewrite_variants WHERE project_id=? AND rewrite_variant_id=?",
            (project_id, rewrite_variant_id),
        )
        if root_row is None:
            raise RewriteVariantError(
                "rewrite_variant_unknown", "rewrite variant was not found", status=404
            )
        failures: list[str] = []
        root = json_load(root_row["record_json"], {})
        command = json_load(root_row["command_json"], {})
        if not isinstance(root, Mapping):
            failures.append("root-contract-mismatch")
            root = {}
        root_source_binding = (
            root.get("sourceBinding")
            if isinstance(root.get("sourceBinding"), Mapping)
            else {}
        )
        root_provider_provenance = (
            root.get("providerProvenance")
            if isinstance(root.get("providerProvenance"), Mapping)
            else {}
        )
        root_base_binding = (
            root.get("baseBinding")
            if isinstance(root.get("baseBinding"), Mapping)
            else {}
        )
        root_source_spans = (
            root.get("sourceSpans") if isinstance(root.get("sourceSpans"), list) else []
        )
        root_mode_receipt = (
            root.get("modeReceipt")
            if isinstance(root.get("modeReceipt"), Mapping)
            else {}
        )
        try:
            validate_create_request(command)
        except RewriteVariantError as error:
            failures.append(error.code)
        if _digest(command) != root_row["command_digest"]:
            failures.append("root-command-digest-mismatch")
        if not isinstance(command, Mapping):
            command = {}
        if root.get("recordDigest") != root_row["record_digest"] or _sealed(root) != root_row["record_digest"]:
            failures.append("root-record-digest-mismatch")
        if (
            root.get("schemaVersion") != VARIANT_VERSION
            or root.get("storeVersion") != STORE_VERSION
            or root.get("projectId") != project_id
            or root.get("rewriteVariantId") != rewrite_variant_id
            or root.get("authority") != AUTHORITY
            or root.get("truthBoundary") != TRUTH_BOUNDARY
            or root.get("actorId") != root_row["actor_id"]
            or root.get("createdAt") != root_row["created_at"]
            or command.get("rewriteVariantId") != rewrite_variant_id
            or command.get("sourceWriterVariantId") != root_row["source_writer_variant_id"]
            or command.get("idempotencyKey") != root_row["idempotency_key"]
            or root_source_binding.get("writerGenerationId")
            != root_row["source_generation_id"]
        ):
            failures.append("root-contract-mismatch")
        try:
            source = self._writer_source(
                project_id, root_row["source_writer_variant_id"], require_current=False
            )
            request_document = source["request"]
            transaction = source["transaction"]
            target = (
                transaction.get("target")
                if isinstance(transaction.get("target"), Mapping)
                else {}
            )
            expected_root_fields = {
                "title": source["variant"]["title"],
                "sourceBinding": {
                    "writerGenerationId": source["variant"]["generationId"],
                    "writerGenerationRecordDigest": source["generation"]["recordDigest"],
                    "writerVariantId": source["variant"]["variantId"],
                    "writerVariantRecordDigest": source["variant"]["recordDigest"],
                    "writerRequestId": request_document["requestId"],
                    "writerRequestDigest": request_document["requestDigest"],
                    "providerInvocationDigest": source["row"]["invocation_digest"],
                },
                "baseBinding": {
                    **source["expectedHead"],
                    "snapshotReferenceId": request_document["project"]["snapshotReferenceId"],
                },
                "stableTarget": {
                    "evaluationUnitId": target.get("evaluationUnitId"),
                    "unitType": target.get("unitType"),
                    "patchPreviewProposalId": request_document["patchPreview"]["proposalId"],
                    "patchPreviewRevisionId": request_document["patchPreview"]["revisionId"],
                    "patchPreviewRevisionDigest": request_document["patchPreview"]["revisionRecordDigest"],
                    "sourceDiffId": request_document["patchPreview"]["sourceDiffId"],
                    "sourceDiffRecordDigest": request_document["patchPreview"]["sourceDiffRecordDigest"],
                    "sourceTargetDigest": request_document["patchPreview"]["sourceTargetDigest"],
                    "scope": _copy(source["sourceDiff"]["scope"]),
                    "affectedStoryObjectIds": _copy(
                        source["sourceDiff"]["affectedStoryObjectIds"]
                    ),
                },
                "allowedOperations": _copy(transaction["allowedOperations"]),
                "sourceSpans": [
                    {
                        key: _copy(slot[key])
                        for key in (
                            "spanOrdinal",
                            "operationId",
                            "sourceSpanId",
                            "sourceOperation",
                            "baseStartOffset",
                            "baseEndOffset",
                            "baseTextDigest",
                            "referenceTextDigest",
                            "scopeIds",
                        )
                    }
                    for slot in source["slots"]
                ],
                "invariants": _copy(request_document["constraints"]["invariants"]),
                "intentionalAmbiguities": _copy(
                    request_document["constraints"]["intentionalAmbiguities"]
                ),
                "cardProvenance": _copy(
                    request_document["transaction"]["selectedCards"]
                ),
                "protocolProvenance": _copy(source["protocolProvenance"]),
                "semanticProvenance": {
                    "sourceKind": "sealed-card-protocol-guidance",
                    "guidanceDigest": _digest(request_document["cardGuidance"]),
                    "evidenceBindings": _copy(source["semanticEvidenceBindings"]),
                    "semanticCertification": "not-performed",
                },
                "providerProvenance": _copy(
                    source["variant"]["implementationParticipant"]
                ),
                "rollback": {
                    "acceptedBaseVersionId": source["expectedHead"]["manuscriptVersionId"],
                    "acceptedBaseDigest": source["expectedHead"]["manuscriptDigest"],
                    "sourceWriterBranchId": source["variant"]["branch"]["branchId"],
                    "sourceWriterDiffId": source["variant"]["branch"]["diffId"],
                },
            }
            for field, expected in expected_root_fields.items():
                if root.get(field) != expected:
                    failures.append(f"root-{field}-mismatch")
            supplied_mode = (
                {
                    "runId": root["modeReceipt"]["runId"],
                    "recordDigest": root["modeReceipt"]["recordDigest"],
                }
                if root_mode_receipt.get("state") == "bound"
                else None
            )
            expected_mode = self._mode_binding(
                project_id,
                source["variant"]["generationId"],
                source["variant"]["variantId"],
                supplied_mode,
            )
            if root.get("modeReceipt") != expected_mode:
                failures.append("root-mode-receipt-mismatch")
            base_content = source["baseContent"]
        except RewriteVariantError as error:
            failures.append(error.code)
            source = None
            base_content = ""
        except (AttributeError, KeyError, TypeError, BranchDiffError, ValueError) as error:
            failures.append(f"root-replay-error:{type(error).__name__}")
            source = None
            base_content = ""
        rows = self.db.all(
            """SELECT * FROM rewrite_variant_revisions
               WHERE rewrite_variant_id=? ORDER BY revision_number""",
            (rewrite_variant_id,),
        )
        revisions: dict[str, dict[str, Any]] = {}
        previous = None
        for index, row in enumerate(rows, start=1):
            revision = json_load(row["record_json"], {})
            if not isinstance(revision, Mapping):
                failures.append(f"revision-contract-mismatch:{row['revision_id']}")
                revision = {}
            revision_id = str(revision.get("revisionId") or row["revision_id"])
            revisions[revision_id] = revision
            revision_command = json_load(row["command_json"], {})
            try:
                if index == 1:
                    validate_create_request(revision_command)
                else:
                    validate_revision_request(revision_command)
            except RewriteVariantError as error:
                failures.append(f"revision-command-invalid:{revision_id}:{error.code}")
            if _digest(revision_command) != row["command_digest"]:
                failures.append(f"revision-command-digest-mismatch:{revision_id}")
            if not isinstance(revision_command, Mapping):
                revision_command = {}
            if row["revision_number"] != index or revision.get("revisionNumber") != index:
                failures.append(f"revision-number-mismatch:{revision_id}")
            if revision.get("recordDigest") != row["record_digest"] or _sealed(revision) != row["record_digest"]:
                failures.append(f"revision-record-digest-mismatch:{revision_id}")
            if revision.get("authority") != AUTHORITY:
                failures.append(f"revision-authority-mismatch:{revision_id}")
            rollback_binding = revision.get("rollbackTarget")
            stored_rollback_id = (
                rollback_binding.get("revisionId")
                if isinstance(rollback_binding, Mapping)
                else None
            )
            candidate = (
                revision.get("candidate")
                if isinstance(revision.get("candidate"), Mapping)
                else {}
            )
            if (
                revision.get("schemaVersion") != REVISION_VERSION
                or revision.get("revisionId") != row["revision_id"]
                or revision.get("rewriteVariantId") != rewrite_variant_id
                or revision.get("truthBoundary") != TRUTH_BOUNDARY
                or candidate.get("targetDigest") != row["candidate_digest"]
                or candidate.get("branchId") != row["branch_id"]
                or candidate.get("diffId") != row["diff_id"]
                or stored_rollback_id != row["rollback_target_revision_id"]
                or revision.get("action") != row["action"]
                or revision.get("parentRevisionId") != row["parent_revision_id"]
                or revision.get("createdAt") != row["created_at"]
            ):
                failures.append(f"revision-row-binding-mismatch:{revision_id}")
            if index == 1:
                command_bound = (
                    revision_command == command
                    and row["idempotency_key"]
                    == f"capture:{revision_command.get('idempotencyKey')}"
                )
                expected_editor = {
                    "participantType": "provider-model",
                    "actorId": None,
                    "providerId": root_provider_provenance.get("providerId"),
                    "modelId": root_provider_provenance.get("modelId"),
                    "recordedBy": row["actor_id"],
                    "truthStatus": "attributed-sealed-provider-output",
                }
            else:
                command_bound = (
                    revision_command.get("revisionId") == revision_id
                    and revision_command.get("parentRevisionId")
                    == revision.get("parentRevisionId")
                    and revision_command.get("expectedParentRecordDigest")
                    == revision.get("parentRecordDigest")
                    and revision_command.get("idempotencyKey") == row["idempotency_key"]
                    and revision_command.get("action") == revision.get("action")
                    and revision_command.get("title") == revision.get("title")
                    and revision_command.get("summary") == revision.get("summary")
                    and revision_command.get("rollbackTarget")
                    == revision.get("rollbackTarget")
                )
                expected_editor = {
                    "participantType": "requester-editor",
                    "actorId": row["actor_id"],
                    "providerId": None,
                    "modelId": None,
                    "recordedBy": row["actor_id"],
                    "truthStatus": "authenticated-requester-proposal",
                }
            if not command_bound:
                failures.append(f"revision-command-binding-mismatch:{revision_id}")
            if revision.get("editor") != expected_editor:
                failures.append(f"revision-editor-binding-mismatch:{revision_id}")
            expected_lineage = {
                "rootRecordDigest": root.get("recordDigest"),
                "sourceGenerationId": root_source_binding.get("writerGenerationId"),
                "sourceGenerationRecordDigest": root_source_binding.get(
                    "writerGenerationRecordDigest"
                ),
                "sourceWriterVariantId": root_source_binding.get("writerVariantId"),
                "sourceWriterVariantRecordDigest": root_source_binding.get(
                    "writerVariantRecordDigest"
                ),
                "modeReceipt": _copy(root.get("modeReceipt")),
            }
            if revision.get("lineage") != expected_lineage:
                failures.append(f"revision-lineage-mismatch:{revision_id}")
            expected_scope_validation = {
                "state": "passed",
                "offsetUnit": "unicode-code-point",
                "exactSourceSpanCount": len(root_source_spans),
                "sourceSpanSetDigest": _digest(root_source_spans),
                "outsideSourceSpansUnchanged": True,
                "mechanicalOnly": True,
            }
            expected_sentinel = {
                "rewriteRevisionEligible": False,
                "sourceWriterVariantLineageAvailable": True,
                "sourceWriterVariantId": root_source_binding.get("writerVariantId"),
                "sourceWriterVariantRecordDigest": root_source_binding.get(
                    "writerVariantRecordDigest"
                ),
                "reason": (
                    "Use the exact source Writer variant for Sentinel; this editorial projection is not a writer_generation_variants record."
                    if index == 1
                    else "Edited and rollback projection revisions require a future explicit Writer-lineage adapter before Sentinel or accepted-head review."
                ),
            }
            if (
                revision.get("scopeValidation") != expected_scope_validation
                or revision.get("sentinelEligibility") != expected_sentinel
            ):
                failures.append(f"revision-scope-authority-mismatch:{revision_id}")
            if previous is None:
                if (
                    revision.get("parentRevisionId") is not None
                    or revision.get("parentRecordDigest") is not None
                    or revision.get("action") != "import-provider-variant"
                ):
                    failures.append(f"initial-revision-invalid:{revision_id}")
            elif (
                revision.get("parentRevisionId") != previous.get("revisionId")
                or revision.get("parentRecordDigest") != previous.get("recordDigest")
            ):
                failures.append(f"revision-parent-mismatch:{revision_id}")
            try:
                action = revision.get("action")
                supplied: list[dict[str, Any]] | None = None
                if action == "import-provider-variant":
                    if source is not None:
                        supplied = [
                            {
                                "spanOrdinal": item["spanOrdinal"],
                                "operationId": item["operationId"],
                                "replacementText": item["replacementText"],
                                "rationale": item["rationale"],
                            }
                            for item in source["slots"]
                        ]
                        if revision.get("candidate") != source["variant"]["branch"]:
                            failures.append(f"initial-candidate-binding-mismatch:{revision_id}")
                elif action == "edit":
                    supplied = _copy(revision_command.get("slotEdits"))
                elif action == "rollback":
                    target = revision.get("rollbackTarget") or {}
                    target_revision = revisions.get(target.get("revisionId"))
                    if (
                        target_revision is None
                        or target_revision.get("recordDigest") != target.get("recordDigest")
                        or target_revision.get("candidate") != revision.get("candidate")
                    ):
                        failures.append(f"rollback-target-mismatch:{revision_id}")
                    else:
                        supplied = [
                            {
                                "spanOrdinal": item["spanOrdinal"],
                                "operationId": item["operationId"],
                                "replacementText": item["replacementText"],
                                "rationale": item["rationale"],
                            }
                            for item in target_revision["slotEdits"]
                        ]
                else:
                    failures.append(f"revision-action-invalid:{revision_id}")
                if supplied is not None and base_content:
                    candidate_text, replayed_edits = self._reconstruct(
                        base_content, root_source_spans, supplied
                    )
                    if digest_text(candidate_text) != revision["candidate"]["targetDigest"]:
                        failures.append(f"candidate-reconstruction-mismatch:{revision_id}")
                    if revision.get("slotEdits") != replayed_edits:
                        failures.append(f"slot-replay-mismatch:{revision_id}")
                branch_replay = self.branches.replay_diff(project_id, revision["candidate"]["diffId"])
                if branch_replay.get("valid") is not True:
                    failures.append(f"branch-replay-failed:{revision_id}")
                branch = self.branches.get_branch(
                    project_id,
                    revision["candidate"]["branchId"],
                    include_diffs=False,
                )
                diff = self.branches.get_diff(
                    project_id, revision["candidate"]["diffId"]
                )
                if (
                    branch is None
                    or diff is None
                    or branch.get("recordDigest")
                    != revision["candidate"]["branchRecordDigest"]
                    or diff.get("recordDigest")
                    != revision["candidate"]["diffRecordDigest"]
                    or diff.get("branchId") != revision["candidate"]["branchId"]
                    or diff.get("target", {}).get("manuscriptVersionId")
                    != revision["candidate"]["candidateManuscriptVersionId"]
                    or diff.get("target", {}).get("snapshotReferenceId")
                    != revision["candidate"]["targetSnapshotReferenceId"]
                    or diff.get("target", {}).get("snapshotDigest")
                    != revision["candidate"]["targetDigest"]
                    or diff.get("diffArtifact", {}).get("referenceId")
                    != revision["candidate"]["diffArtifactReferenceId"]
                ):
                    failures.append(f"candidate-branch-binding-mismatch:{revision_id}")
                candidate_text = self.artifacts.read_text(
                    project_id, revision["candidate"]["targetSnapshotReferenceId"]
                )
                if digest_text(candidate_text) != revision["candidate"]["targetDigest"]:
                    failures.append(f"candidate-artifact-mismatch:{revision_id}")
            except (
                AttributeError,
                KeyError,
                TypeError,
                BranchDiffError,
                RewriteVariantError,
                ValueError,
            ) as error:
                failures.append(f"revision-replay-error:{revision_id}:{type(error).__name__}")
            previous = revision
        if not rows or root.get("initialRevisionId") != rows[0]["revision_id"]:
            failures.append("initial-revision-binding-mismatch")
        current_head = self._head(project_id)
        expected_head = {
            "manuscriptVersionId": root_base_binding.get("manuscriptVersionId"),
            "manuscriptDigest": root_base_binding.get("manuscriptDigest"),
        }
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "rewriteVariantId": rewrite_variant_id,
            "valid": not failures,
            "failures": failures,
            "revisionCount": len(rows),
            "currentHeadMatchesBase": current_head == expected_head,
            "expectedBase": expected_head,
            "currentHead": current_head,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._head(project_id)
        reports = []
        for row in self.db.all(
            "SELECT rewrite_variant_id FROM rewrite_variants WHERE project_id=? ORDER BY sequence",
            (project_id,),
        ):
            reports.append(self.replay(project_id, row["rewrite_variant_id"]))
        stored_branches = {
            row["branch_id"]
            for row in self.db.all(
                "SELECT DISTINCT branch_id FROM rewrite_variant_revisions WHERE project_id=?",
                (project_id,),
            )
        }
        orphaned = [
            row["id"]
            for row in self.db.all(
                """SELECT id FROM revision_branches
                   WHERE project_id=? AND id LIKE 'rewrite-branch-%' ORDER BY created_at,id""",
                (project_id,),
            )
            if row["id"] not in stored_branches
        ]
        invalid = [item["rewriteVariantId"] for item in reports if not item["valid"]]
        stale = [
            item["rewriteVariantId"] for item in reports if not item["currentHeadMatchesBase"]
        ]
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "auditedCount": len(reports),
            "validCount": len(reports) - len(invalid),
            "invalidRewriteVariantIds": invalid,
            "staleRewriteVariantIds": stale,
            "orphanedMaterializationBranchIds": orphaned,
            "repairPerformed": False,
            "reports": reports,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
