from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from typing import Any, Mapping, Sequence

from .artifact_store import ArtifactStoreError, ContentArtifactStore
from .branch_diff import BranchDiffError, BranchDiffStore
from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .patch_preview import PatchPreviewError, PatchPreviewStore


STORE_VERSION = "hapa-continuity-sentinel-store/1.0.0"
COMMAND_VERSION = "hapa.continuity-sentinel-command.v1"
REVISION_VERSION = "hapa.continuity-sentinel-revision.v1"
TEMPLATE_VERSION = "hapa.continuity-sentinel-template.v1"
LIST_VERSION = "hapa.continuity-sentinel-list.v1"
REPLAY_VERSION = "hapa.continuity-sentinel-replay.v1"
RECOVERY_VERSION = "hapa.continuity-sentinel-recovery.v1"

DOMAINS = (
    "character",
    "relationship",
    "world",
    "timeline",
    "inventory",
    "injury",
    "ability",
    "knowledge",
    "promise-open-loop",
    "causality",
    "canon-constraint",
)
SEVERITIES = ("critical", "high", "medium", "low")
ASSESSMENT_STATES = ("no-change-observed", "candidate-change", "unknown", "conflict")
EVIDENCE_ROLES = (
    "before-state",
    "after-state",
    "conflict",
    "unknown",
    "constraint",
    "causal-prerequisite",
    "causal-result",
    "loop-origin",
    "loop-resolution",
)
CHANGE_TYPES = (
    "add",
    "remove",
    "modify",
    "transfer",
    "open",
    "resolve",
    "break",
    "reveal",
    "conceal",
    "cause",
    "prevent",
    "preserve",
)
INTENTIONALITIES = ("explicit", "inferred", "unknown")
CONFLICT_TYPES = (
    "contradiction",
    "impossible-transition",
    "missing-prerequisite",
    "timeline-collision",
    "knowledge-leak",
    "canon-violation",
    "causal-gap",
    "unresolved-loop",
    "ambiguous-state",
)
CANON_STATUSES = ("preserved", "violated", "unknown")
AUTHORITY_KINDS = ("revision-protected-invariant", "project-constitution")
EDGE_RELATIONS = (
    "causes",
    "requires",
    "enables",
    "disables",
    "transfers",
    "reveals",
    "opens",
    "resolves",
    "constrains",
    "conflicts-with",
)

THRESHOLDS = {
    "criticalConflictMaximum": 0,
    "criticalUnknownMaximum": 0,
    "criticalCanonExceptionMaximum": 0,
    "highConflictMaximum": 0,
    "highUnknownMaximum": 0,
    "unresolvedCanonMaximum": 0,
    "orphanPropagationMaximum": 0,
}
AUTHORITY = {
    "outputDisposition": "continuity-proposal-and-merge-eligibility-gate",
    "proposalOnly": True,
    "mergePerformed": False,
    "applyPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanMergeDecisionRequired": True,
    "producerSelfCertificationAllowed": False,
    "avatarParticipation": "not-invoked",
}
TRUTH_BOUNDARY = (
    "The Sentinel stores an explicit, evidence-anchored candidate-state assessment for one exact Writer "
    "variant and computes thresholds independently in trusted host code. Passing means eligible for a separate "
    "human merge review, not continuity proof, acceptance, canon promotion, story-state mutation, or manuscript "
    "mutation. Omitted defects can still exist; Avatar participation is not claimed without a separate sealed "
    "executor record."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_STATE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,399}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_ITEMS = 2_000
_MAX_TEXT = 20_000
_MAX_EVIDENCE_TEXT = 200_000


class ContinuitySentinelError(ValueError):
    """A Continuity Sentinel contract failed closed."""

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
        self.details = _copy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": _copy(self.details),
        }


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    material = value if isinstance(value, str) else json_dump(value)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any], field: str = "recordDigest") -> str:
    return _digest({key: _copy(item) for key, item in value.items() if key != field})


def _closed(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be an object", status=400
        )
    item = dict(value)
    missing = sorted(fields - set(item))
    extra = sorted(set(item) - fields)
    if missing or extra:
        parts = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if extra:
            parts.append("unsupported " + ", ".join(extra))
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid",
            f"{path} does not match its closed contract ({'; '.join(parts)})",
            status=400,
        )
    return item


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be a bounded identifier", status=400
        )
    return value


def _state_key(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _STATE_KEY_RE.fullmatch(value):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be a bounded state key", status=400
        )
    return value


def _digest_value(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be a SHA-256 digest", status=400
        )
    return value


def _text(value: Any, path: str, *, maximum: int = _MAX_TEXT, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > maximum or (not allow_empty and not value.strip()):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be bounded text", status=400
        )
    return value


def _number(value: Any, path: str, minimum: float = 0.0, maximum: float = 1.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be numeric", status=400
        )
    result = float(value)
    if not minimum <= result <= maximum:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid",
            f"{path} must be from {minimum} through {maximum}",
            status=400,
        )
    return result


def _array(value: Any, path: str, *, minimum: int = 0, maximum: int = _MAX_ITEMS) -> list[Any]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid",
            f"{path} must contain {minimum} through {maximum} items",
            status=400,
        )
    return value


def _id_array(value: Any, path: str, *, minimum: int = 0) -> list[str]:
    result = [_identifier(item, f"{path}[{index}]") for index, item in enumerate(_array(value, path, minimum=minimum))]
    if len(result) != len(set(result)):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must not contain duplicates", status=400
        )
    return result


def _state_key_array(value: Any, path: str) -> list[str]:
    result = [_state_key(item, f"{path}[{index}]") for index, item in enumerate(_array(value, path))]
    if len(result) != len(set(result)):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must not contain duplicates", status=400
        )
    return result


def _enum(value: Any, choices: Sequence[str], path: str) -> str:
    if value not in choices:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid",
            f"{path} must be one of {', '.join(choices)}",
            status=400,
        )
    return str(value)


def _validate_state_value(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or "kind" not in value:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} must be an explicit typed state value", status=400
        )
    kind = value["kind"]
    fields = {
        "text": {"kind", "text"},
        "number": {"kind", "number"},
        "boolean": {"kind", "boolean"},
        "reference": {"kind", "referenceId"},
        "reference-set": {"kind", "referenceIds"},
        "status": {"kind", "status"},
        "unknown": {"kind"},
        "absent": {"kind"},
    }
    if kind not in fields:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path}.kind is unsupported", status=400
        )
    item = _closed(value, fields[str(kind)], path)
    if kind == "text":
        _text(item["text"], f"{path}.text", maximum=100_000, allow_empty=True)
    elif kind == "number":
        if (
            isinstance(item["number"], bool)
            or not isinstance(item["number"], (int, float))
            or not math.isfinite(float(item["number"]))
        ):
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid", f"{path}.number must be a finite number", status=400
            )
    elif kind == "boolean" and not isinstance(item["boolean"], bool):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path}.boolean must be boolean", status=400
        )
    elif kind == "reference":
        _identifier(item["referenceId"], f"{path}.referenceId")
    elif kind == "reference-set":
        _id_array(item["referenceIds"], f"{path}.referenceIds")
    elif kind == "status":
        _text(item["status"], f"{path}.status", maximum=500)
    return _copy(item)


def _unique(items: Sequence[Mapping[str, Any]], field: str, path: str) -> set[str]:
    values = [str(item[field]) for item in items]
    if len(values) != len(set(values)):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", f"{path} repeats {field}", status=400
        )
    return set(values)


def validate_continuity_sentinel_command(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "sentinelId",
            "revisionId",
            "requestId",
            "idempotencyKey",
            "writerVariantId",
            "expectedWriterVariantRecordDigest",
            "expectedConstitutionDigest",
            "expectedParentRevisionId",
            "expectedParentRevisionDigest",
            "analysis",
        },
        "command",
    )
    if item["schemaVersion"] != COMMAND_VERSION:
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", "command.schemaVersion is unsupported", status=400
        )
    for field in (
        "sentinelId", "revisionId", "requestId", "idempotencyKey", "writerVariantId"
    ):
        _identifier(item[field], f"command.{field}")
    _digest_value(item["expectedWriterVariantRecordDigest"], "command.expectedWriterVariantRecordDigest")
    _digest_value(item["expectedConstitutionDigest"], "command.expectedConstitutionDigest")
    for field in ("expectedParentRevisionId", "expectedParentRevisionDigest"):
        if item[field] is not None:
            (_identifier if field.endswith("Id") else _digest_value)(item[field], f"command.{field}")
    if (item["expectedParentRevisionId"] is None) != (item["expectedParentRevisionDigest"] is None):
        raise ContinuitySentinelError(
            "continuity_sentinel_contract_invalid", "parent revision id and digest must both be null or both be set", status=400
        )

    analysis = _closed(
        item["analysis"],
        {
            "summary",
            "evidenceAnchors",
            "candidateChanges",
            "unknowns",
            "conflicts",
            "canonConstraints",
            "propagationEdges",
            "domainAssessments",
        },
        "command.analysis",
    )
    _text(analysis["summary"], "command.analysis.summary", maximum=8_000)

    anchors = _array(analysis["evidenceAnchors"], "analysis.evidenceAnchors", minimum=1)
    for index, raw in enumerate(anchors):
        anchor = _closed(
            raw,
            {"evidenceId", "sourceKind", "startOffset", "endOffset", "exactText", "textDigest", "role"},
            f"analysis.evidenceAnchors[{index}]",
        )
        _identifier(anchor["evidenceId"], f"evidence[{index}].evidenceId")
        _enum(anchor["sourceKind"], ("accepted-base", "writer-variant"), f"evidence[{index}].sourceKind")
        for field in ("startOffset", "endOffset"):
            if isinstance(anchor[field], bool) or not isinstance(anchor[field], int) or anchor[field] < 0:
                raise ContinuitySentinelError(
                    "continuity_sentinel_contract_invalid", f"evidence[{index}].{field} must be non-negative", status=400
                )
        if anchor["endOffset"] <= anchor["startOffset"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid", f"evidence[{index}] must be non-empty", status=400
            )
        exact = _text(anchor["exactText"], f"evidence[{index}].exactText", maximum=_MAX_EVIDENCE_TEXT)
        if digest_text(exact) != _digest_value(anchor["textDigest"], f"evidence[{index}].textDigest"):
            raise ContinuitySentinelError(
                "continuity_sentinel_evidence_invalid", f"evidence[{index}] text digest does not match", status=400
            )
        _enum(anchor["role"], EVIDENCE_ROLES, f"evidence[{index}].role")
    evidence_ids = _unique(anchors, "evidenceId", "analysis.evidenceAnchors")

    changes = _array(analysis["candidateChanges"], "analysis.candidateChanges")
    for index, raw in enumerate(changes):
        change = _closed(
            raw,
            {
                "changeId", "domain", "stateKey", "subjectIds", "changeType", "intentionality",
                "before", "after", "evidenceIds", "sourceOperationIds", "dependentStateKeys",
                "confidence", "rationale",
            },
            f"analysis.candidateChanges[{index}]",
        )
        _identifier(change["changeId"], f"change[{index}].changeId")
        _enum(change["domain"], DOMAINS, f"change[{index}].domain")
        _state_key(change["stateKey"], f"change[{index}].stateKey")
        _id_array(change["subjectIds"], f"change[{index}].subjectIds", minimum=1)
        _enum(change["changeType"], CHANGE_TYPES, f"change[{index}].changeType")
        _enum(change["intentionality"], INTENTIONALITIES, f"change[{index}].intentionality")
        _validate_state_value(change["before"], f"change[{index}].before")
        _validate_state_value(change["after"], f"change[{index}].after")
        _id_array(change["evidenceIds"], f"change[{index}].evidenceIds", minimum=1)
        _id_array(change["sourceOperationIds"], f"change[{index}].sourceOperationIds", minimum=1)
        _state_key_array(change["dependentStateKeys"], f"change[{index}].dependentStateKeys")
        _number(change["confidence"], f"change[{index}].confidence")
        _text(change["rationale"], f"change[{index}].rationale")
    change_ids = _unique(changes, "changeId", "analysis.candidateChanges")

    unknowns = _array(analysis["unknowns"], "analysis.unknowns")
    for index, raw in enumerate(unknowns):
        unknown = _closed(
            raw,
            {
                "unknownId", "domain", "stateKey", "question", "severity", "evidenceIds",
                "sourceOperationIds", "dependentStateKeys", "rationale",
            },
            f"analysis.unknowns[{index}]",
        )
        _identifier(unknown["unknownId"], f"unknown[{index}].unknownId")
        _enum(unknown["domain"], DOMAINS, f"unknown[{index}].domain")
        _state_key(unknown["stateKey"], f"unknown[{index}].stateKey")
        _text(unknown["question"], f"unknown[{index}].question")
        _enum(unknown["severity"], SEVERITIES, f"unknown[{index}].severity")
        _id_array(unknown["evidenceIds"], f"unknown[{index}].evidenceIds", minimum=1)
        _id_array(unknown["sourceOperationIds"], f"unknown[{index}].sourceOperationIds", minimum=1)
        _state_key_array(unknown["dependentStateKeys"], f"unknown[{index}].dependentStateKeys")
        _text(unknown["rationale"], f"unknown[{index}].rationale")
    unknown_ids = _unique(unknowns, "unknownId", "analysis.unknowns")

    conflicts = _array(analysis["conflicts"], "analysis.conflicts")
    for index, raw in enumerate(conflicts):
        conflict = _closed(
            raw,
            {
                "conflictId", "domain", "stateKey", "conflictType", "severity", "changeIds",
                "evidenceIds", "sourceOperationIds", "dependentStateKeys", "description", "remediation",
            },
            f"analysis.conflicts[{index}]",
        )
        _identifier(conflict["conflictId"], f"conflict[{index}].conflictId")
        _enum(conflict["domain"], DOMAINS, f"conflict[{index}].domain")
        _state_key(conflict["stateKey"], f"conflict[{index}].stateKey")
        _enum(conflict["conflictType"], CONFLICT_TYPES, f"conflict[{index}].conflictType")
        _enum(conflict["severity"], SEVERITIES, f"conflict[{index}].severity")
        _id_array(conflict["changeIds"], f"conflict[{index}].changeIds")
        _id_array(conflict["evidenceIds"], f"conflict[{index}].evidenceIds", minimum=1)
        _id_array(conflict["sourceOperationIds"], f"conflict[{index}].sourceOperationIds", minimum=1)
        _state_key_array(conflict["dependentStateKeys"], f"conflict[{index}].dependentStateKeys")
        _text(conflict["description"], f"conflict[{index}].description")
        _text(conflict["remediation"], f"conflict[{index}].remediation")
    conflict_ids = _unique(conflicts, "conflictId", "analysis.conflicts")

    constraints = _array(analysis["canonConstraints"], "analysis.canonConstraints")
    for index, raw in enumerate(constraints):
        constraint = _closed(
            raw,
            {
                "constraintId", "statement", "criticality", "status", "authority",
                "evidenceIds", "changeIds", "rationale",
            },
            f"analysis.canonConstraints[{index}]",
        )
        _identifier(constraint["constraintId"], f"constraint[{index}].constraintId")
        _text(constraint["statement"], f"constraint[{index}].statement", maximum=100_000)
        _enum(constraint["criticality"], SEVERITIES, f"constraint[{index}].criticality")
        _enum(constraint["status"], CANON_STATUSES, f"constraint[{index}].status")
        authority = _closed(
            constraint["authority"], {"kind", "recordId", "recordDigest"}, f"constraint[{index}].authority"
        )
        _enum(authority["kind"], AUTHORITY_KINDS, f"constraint[{index}].authority.kind")
        _identifier(authority["recordId"], f"constraint[{index}].authority.recordId")
        _digest_value(authority["recordDigest"], f"constraint[{index}].authority.recordDigest")
        _id_array(constraint["evidenceIds"], f"constraint[{index}].evidenceIds", minimum=1)
        _id_array(constraint["changeIds"], f"constraint[{index}].changeIds")
        _text(constraint["rationale"], f"constraint[{index}].rationale")
    constraint_ids = _unique(constraints, "constraintId", "analysis.canonConstraints")

    edges = _array(analysis["propagationEdges"], "analysis.propagationEdges")
    for index, raw in enumerate(edges):
        edge = _closed(
            raw,
            {"edgeId", "fromStateKey", "toStateKey", "relation", "changeIds", "evidenceIds", "rationale"},
            f"analysis.propagationEdges[{index}]",
        )
        _identifier(edge["edgeId"], f"edge[{index}].edgeId")
        origin = _state_key(edge["fromStateKey"], f"edge[{index}].fromStateKey")
        target = _state_key(edge["toStateKey"], f"edge[{index}].toStateKey")
        if origin == target:
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid", f"edge[{index}] cannot be a self-loop", status=400
            )
        _enum(edge["relation"], EDGE_RELATIONS, f"edge[{index}].relation")
        _id_array(edge["changeIds"], f"edge[{index}].changeIds", minimum=1)
        _id_array(edge["evidenceIds"], f"edge[{index}].evidenceIds", minimum=1)
        _text(edge["rationale"], f"edge[{index}].rationale")
    _unique(edges, "edgeId", "analysis.propagationEdges")

    assessments = _array(
        analysis["domainAssessments"], "analysis.domainAssessments", minimum=len(DOMAINS), maximum=len(DOMAINS)
    )
    for index, raw in enumerate(assessments):
        assessment = _closed(
            raw,
            {
                "domain", "state", "changeIds", "unknownIds", "conflictIds", "evidenceIds",
                "sourceOperationIds", "rationale",
            },
            f"analysis.domainAssessments[{index}]",
        )
        _enum(assessment["domain"], DOMAINS, f"assessment[{index}].domain")
        _enum(assessment["state"], ASSESSMENT_STATES, f"assessment[{index}].state")
        _id_array(assessment["changeIds"], f"assessment[{index}].changeIds")
        _id_array(assessment["unknownIds"], f"assessment[{index}].unknownIds")
        _id_array(assessment["conflictIds"], f"assessment[{index}].conflictIds")
        _id_array(assessment["evidenceIds"], f"assessment[{index}].evidenceIds", minimum=1)
        _id_array(assessment["sourceOperationIds"], f"assessment[{index}].sourceOperationIds")
        _text(assessment["rationale"], f"assessment[{index}].rationale")
    if [entry["domain"] for entry in assessments] != list(DOMAINS):
        raise ContinuitySentinelError(
            "continuity_sentinel_domain_coverage_incomplete",
            "domainAssessments must cover every Sentinel domain exactly once in canonical order",
            status=400,
        )

    def require_references(values: Sequence[str], allowed: set[str], path: str) -> None:
        missing = sorted(set(values) - allowed)
        if missing:
            raise ContinuitySentinelError(
                "continuity_sentinel_reference_invalid",
                f"{path} contains unknown references",
                status=400,
                details={"unknownReferences": missing},
            )

    for collection, path in ((changes, "candidateChanges"), (unknowns, "unknowns"), (conflicts, "conflicts")):
        for entry in collection:
            require_references(entry["evidenceIds"], evidence_ids, f"{path}.evidenceIds")
            if path == "conflicts":
                require_references(entry["changeIds"], change_ids, "conflicts.changeIds")
    for constraint in constraints:
        require_references(constraint["evidenceIds"], evidence_ids, "canonConstraints.evidenceIds")
        require_references(constraint["changeIds"], change_ids, "canonConstraints.changeIds")
    for edge in edges:
        require_references(edge["changeIds"], change_ids, "propagationEdges.changeIds")
        require_references(edge["evidenceIds"], evidence_ids, "propagationEdges.evidenceIds")
    for assessment in assessments:
        require_references(assessment["changeIds"], change_ids, "domainAssessments.changeIds")
        require_references(assessment["unknownIds"], unknown_ids, "domainAssessments.unknownIds")
        require_references(assessment["conflictIds"], conflict_ids, "domainAssessments.conflictIds")
        require_references(assessment["evidenceIds"], evidence_ids, "domainAssessments.evidenceIds")
        domain = assessment["domain"]
        expected_changes = {entry["changeId"] for entry in changes if entry["domain"] == domain}
        expected_unknowns = {entry["unknownId"] for entry in unknowns if entry["domain"] == domain}
        expected_conflicts = {entry["conflictId"] for entry in conflicts if entry["domain"] == domain}
        if (
            set(assessment["changeIds"]) != expected_changes
            or set(assessment["unknownIds"]) != expected_unknowns
            or set(assessment["conflictIds"]) != expected_conflicts
        ):
            raise ContinuitySentinelError(
                "continuity_sentinel_domain_coverage_incomplete",
                f"{domain} assessment must reference all and only its detailed records",
                status=400,
            )
        expected_state = (
            "conflict" if expected_conflicts else "unknown" if expected_unknowns else
            "candidate-change" if expected_changes else "no-change-observed"
        )
        if assessment["state"] != expected_state:
            raise ContinuitySentinelError(
                "continuity_sentinel_domain_state_invalid",
                f"{domain} assessment state must be {expected_state}",
                status=400,
            )
    return _copy(item)


class ContinuitySentinelStore:
    """Append-only post-generation candidate-state reasoning and merge gating."""

    def __init__(
        self,
        db: Database,
        artifact_store: ContentArtifactStore,
        branch_store: BranchDiffStore,
        preview_store: PatchPreviewStore,
    ):
        self.db = db
        self.artifacts = artifact_store
        self.branches = branch_store
        self.previews = preview_store
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS continuity_sentinel_runs (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              sentinel_id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              writer_variant_id TEXT NOT NULL REFERENCES writer_generation_variants(variant_id),
              writer_variant_digest TEXT NOT NULL CHECK(length(writer_variant_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(project_id,writer_variant_id)
            );
            CREATE INDEX IF NOT EXISTS idx_continuity_sentinel_runs_project
              ON continuity_sentinel_runs(project_id,sequence);

            CREATE TABLE IF NOT EXISTS continuity_sentinel_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              revision_id TEXT NOT NULL UNIQUE,
              sentinel_id TEXT NOT NULL REFERENCES continuity_sentinel_runs(sentinel_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES continuity_sentinel_revisions(revision_id),
              parent_revision_digest TEXT,
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              merge_eligible INTEGER NOT NULL CHECK(merge_eligible IN (0,1)),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(sentinel_id,revision_number),
              UNIQUE(project_id,request_id),
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_continuity_sentinel_revisions_run
              ON continuity_sentinel_revisions(sentinel_id,revision_number);

            CREATE TRIGGER IF NOT EXISTS continuity_sentinel_runs_no_update
            BEFORE UPDATE ON continuity_sentinel_runs
            BEGIN SELECT RAISE(ABORT, 'continuity sentinel runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_sentinel_runs_no_delete
            BEFORE DELETE ON continuity_sentinel_runs
            BEGIN SELECT RAISE(ABORT, 'continuity sentinel runs are durable'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_sentinel_revisions_no_update
            BEFORE UPDATE ON continuity_sentinel_revisions
            BEGIN SELECT RAISE(ABORT, 'continuity sentinel revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS continuity_sentinel_revisions_no_delete
            BEFORE DELETE ON continuity_sentinel_revisions
            BEGIN SELECT RAISE(ABORT, 'continuity sentinel revisions are durable'); END;

            CREATE TRIGGER IF NOT EXISTS writer_variant_accept_requires_continuity_sentinel
            BEFORE INSERT ON revision_head_decisions
            WHEN NEW.proposal_type='branch-diff' AND NEW.decision='accept'
             AND EXISTS (
               SELECT 1 FROM writer_generation_variants v
               WHERE v.project_id=NEW.project_id AND v.diff_id=NEW.proposal_id
             )
             AND NOT EXISTS (
               SELECT 1
               FROM continuity_sentinel_runs s
               JOIN continuity_sentinel_revisions r ON r.sentinel_id=s.sentinel_id
               WHERE s.project_id=NEW.project_id
                 AND s.writer_variant_id=(
                   SELECT v.variant_id FROM writer_generation_variants v
                   WHERE v.project_id=NEW.project_id AND v.diff_id=NEW.proposal_id
                 )
                 AND r.revision_number=(
                   SELECT MAX(r2.revision_number) FROM continuity_sentinel_revisions r2
                   WHERE r2.sentinel_id=s.sentinel_id
                 )
                 AND r.merge_eligible=1
             )
            BEGIN SELECT RAISE(ABORT, 'writer variant requires a passing current continuity sentinel'); END;
            """
        )
        self.db.connection.commit()

    def _variant_row(self, project_id: str, variant_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        row = self.db.one(
            "SELECT * FROM writer_generation_variants WHERE variant_id=? AND project_id=?",
            (variant_id, project_id),
        )
        if row is None:
            raise ContinuitySentinelError(
                "continuity_sentinel_variant_unknown", "Writer variant was not found", status=404
            )
        record = json_load(row["record_json"], {})
        if not isinstance(record, Mapping) or _sealed(record) != row["record_digest"] or record.get("recordDigest") != row["record_digest"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer variant failed sealed-record replay"
            )
        return row, dict(record)

    @staticmethod
    def _constraint_id(kind: str, path: str, statement: str) -> str:
        stable = hashlib.sha256(f"{kind}:{path}:{statement}".encode("utf-8")).hexdigest()[:20]
        return f"sentinel-constraint-{stable}"

    def _mandatory_constraints(
        self,
        transaction: Mapping[str, Any],
        transaction_id: str,
        transaction_digest: str,
        constitution: Mapping[str, Any],
        project_id: str,
        constitution_digest: str,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        protected = transaction.get("protectedInvariants")
        if not isinstance(protected, list) or any(not isinstance(value, str) or not value.strip() for value in protected):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "revision transaction protected invariants are invalid"
            )
        for index, statement in enumerate(protected):
            result.append({
                "constraintId": self._constraint_id("revision", str(index), statement),
                "statement": statement,
                "criticality": "critical",
                "authority": {
                    "kind": "revision-protected-invariant",
                    "recordId": transaction_id,
                    "recordDigest": transaction_digest,
                },
                "sourcePath": f"protectedInvariants[{index}]",
            })
        constitution_fields = (
            ("canonConstraints", "critical"),
            ("voiceAndStyleInvariants", "high"),
            ("representationAndEthicalConstraints", "critical"),
        )
        for field, criticality in constitution_fields:
            values = constitution.get(field, [])
            if not isinstance(values, list):
                raise ContinuitySentinelError(
                    "continuity_sentinel_source_invalid", f"project constitution {field} must be an array"
                )
            for index, value in enumerate(values):
                statement = _text(value, f"constitution.{field}[{index}]", maximum=100_000)
                path = f"{field}[{index}]"
                result.append({
                    "constraintId": self._constraint_id("constitution", path, statement),
                    "statement": statement,
                    "criticality": criticality,
                    "authority": {
                        "kind": "project-constitution",
                        "recordId": project_id,
                        "recordDigest": constitution_digest,
                    },
                    "sourcePath": path,
                })
        format_constraints = constitution.get("formatAndLengthConstraints", {})
        if not isinstance(format_constraints, Mapping):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "project constitution formatAndLengthConstraints must be an object"
            )
        for key in sorted(format_constraints):
            value = format_constraints[key]
            if value in (None, "", [], {}):
                continue
            statement = f"{key}: {json_dump(value) if isinstance(value, (dict, list)) else value}"
            path = f"formatAndLengthConstraints.{key}"
            result.append({
                "constraintId": self._constraint_id("constitution", path, statement),
                "statement": statement,
                "criticality": "high",
                "authority": {
                    "kind": "project-constitution",
                    "recordId": project_id,
                    "recordDigest": constitution_digest,
                },
                "sourcePath": path,
            })
        return result

    def _source_state(
        self,
        project_id: str,
        variant_id: str,
        expected_variant_digest: str,
        *,
        expected_constitution_digest: str | None,
        require_current: bool,
        constitution_snapshot: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        row, variant = self._variant_row(project_id, variant_id)
        if row["record_digest"] != expected_variant_digest:
            raise ContinuitySentinelError(
                "continuity_sentinel_variant_stale", "Writer variant record digest does not match the caller binding"
            )
        run_row = self.db.one(
            "SELECT * FROM writer_generation_runs WHERE generation_id=? AND project_id=?",
            (variant["generationId"], project_id),
        )
        if run_row is None:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer generation run is missing"
            )
        run = json_load(run_row["record_json"], {})
        request = json_load(run_row["request_json"], {})
        if (
            not isinstance(run, Mapping)
            or _sealed(run) != run_row["record_digest"]
            or run.get("recordDigest") != run_row["record_digest"]
            or _digest(request) != run_row["request_digest"]
        ):
            # Writer requests seal their material without requestDigest.
            request_material = {key: value for key, value in request.items() if key != "requestDigest"}
            if not isinstance(run, Mapping) or _sealed(run) != run_row["record_digest"] or _digest(request_material) != run_row["request_digest"]:
                raise ContinuitySentinelError(
                    "continuity_sentinel_source_invalid", "Writer generation lineage failed replay"
                )
        source = variant["sourceBinding"]
        if (
            source["revisionTransactionId"] != run["transactionBinding"]["transactionId"]
            or source["transactionDigest"] != run["transactionBinding"]["transactionDigest"]
            or source["patchPreviewRevisionId"] != run["patchPreviewBinding"]["revisionId"]
            or source["patchPreviewRevisionDigest"] != run["patchPreviewBinding"]["revisionRecordDigest"]
        ):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer variant and generation lineage disagree"
            )
        diff = self.branches.get_diff(project_id, variant["branch"]["diffId"])
        if diff is None or diff["recordDigest"] != variant["branch"]["diffRecordDigest"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer BranchDiff binding failed replay"
            )
        branch_replay = self.branches.replay_diff(project_id, diff["diffId"])
        if branch_replay.get("valid") is False:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer BranchDiff replay failed"
            )
        if (
            diff["branchId"] != variant["branch"]["branchId"]
            or diff["target"]["snapshotDigest"] != variant["branch"]["targetDigest"]
        ):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer BranchDiff target drifted"
            )
        self.artifacts.replay_reference(project_id, variant["branch"]["targetSnapshotReferenceId"])
        candidate = self.artifacts.read_text(project_id, variant["branch"]["targetSnapshotReferenceId"])
        if digest_text(candidate) != variant["branch"]["targetDigest"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Writer candidate text failed digest replay"
            )
        base_row = self.db.one(
            "SELECT content,content_digest,accepted FROM manuscript_versions WHERE id=? AND project_id=?",
            (source["acceptedManuscriptVersionId"], project_id),
        )
        if (
            base_row is None
            or not bool(base_row["accepted"])
            or base_row["content_digest"] != source["acceptedManuscriptDigest"]
            or digest_text(base_row["content"]) != base_row["content_digest"]
        ):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "accepted base manuscript failed digest replay"
            )
        project = self.db.one(
            "SELECT current_manuscript_version_id,constitution_json FROM projects WHERE id=?", (project_id,)
        )
        if project is None:
            raise ContinuitySentinelError(
                "continuity_sentinel_project_unknown", "project was not found", status=404
            )
        current_constitution = json_load(project["constitution_json"], {})
        if not isinstance(current_constitution, Mapping):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "project constitution is invalid"
            )
        constitution = constitution_snapshot if constitution_snapshot is not None else current_constitution
        if not isinstance(constitution, Mapping):
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "bound project constitution snapshot is invalid"
            )
        constitution_digest = _digest(constitution)
        if expected_constitution_digest is not None and constitution_digest != expected_constitution_digest:
            raise ContinuitySentinelError(
                "continuity_sentinel_constitution_stale", "project constitution changed after template binding"
            )
        if require_current and project["current_manuscript_version_id"] != source["acceptedManuscriptVersionId"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_base_stale", "accepted manuscript head changed after Writer generation"
            )
        transaction_row = self.db.one(
            "SELECT * FROM revision_transactions WHERE id=? AND project_id=?",
            (source["revisionTransactionId"], project_id),
        )
        proposal_row = self.db.one(
            "SELECT * FROM proposals WHERE id=? AND transaction_id=?",
            (source["acceptedProposalId"], source["revisionTransactionId"]),
        )
        if transaction_row is None or proposal_row is None or transaction_row["status"] != "accepted" or proposal_row["status"] != "accepted":
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "accepted Revision Transaction lineage is incomplete"
            )
        transaction = json_load(transaction_row["payload_json"], {})
        transaction_digest = _digest(transaction)
        if transaction_digest != source["transactionDigest"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Revision Transaction digest drifted"
            )
        try:
            preview = self.previews.preview(
                project_id, source["patchPreviewProposalId"], revision_id=source["patchPreviewRevisionId"]
            )
        except PatchPreviewError as error:
            raise ContinuitySentinelError(error.code, str(error), status=error.status) from error
        if preview["revision"]["recordDigest"] != source["patchPreviewRevisionDigest"]:
            raise ContinuitySentinelError(
                "continuity_sentinel_source_invalid", "Patch Preview revision digest drifted"
            )
        card_guidance = request.get("cardGuidance")
        if not isinstance(card_guidance, list) or not card_guidance:
            raise ContinuitySentinelError(
                "continuity_sentinel_card_lineage_invalid", "Writer request has no sealed Card guidance"
            )
        cards: list[dict[str, Any]] = []
        for binding in card_guidance:
            row_card = self.db.one(
                """SELECT * FROM card_run_records
                   WHERE id=? AND run_id=? AND card_id=? AND card_revision_id=? AND role=?""",
                (
                    binding["protocolRunId"], transaction_row["run_id"], binding["cardId"],
                    binding["cardRevisionId"], binding["role"],
                ),
            )
            if row_card is None:
                raise ContinuitySentinelError(
                    "continuity_sentinel_card_lineage_invalid", "a selected Card run binding is missing"
                )
            record = json_load(row_card["record_json"], {})
            record_digest = record.get("recordDigest") if isinstance(record, Mapping) else None
            if isinstance(record_digest, str) and _DIGEST_RE.fullmatch(record_digest):
                if _sealed(record) != record_digest:
                    raise ContinuitySentinelError(
                        "continuity_sentinel_card_lineage_invalid",
                        "a sealed Card protocol record failed digest replay",
                    )
            else:
                record_digest = _digest(record)
            if record_digest != binding["recordDigest"]:
                raise ContinuitySentinelError(
                    "continuity_sentinel_card_lineage_invalid", "a selected Card run digest drifted"
                )
            if binding.get("avatarParticipation") != "not-invoked" or record.get("avatarParticipation", "not-invoked") != "not-invoked":
                raise ContinuitySentinelError(
                    "continuity_sentinel_actor_truth_invalid",
                    "Card lineage cannot claim Avatar participation without a sealed executor proof",
                )
            cards.append({
                "cardId": binding["cardId"],
                "cardRevisionId": binding["cardRevisionId"],
                "role": binding["role"],
                "protocolRunId": binding["protocolRunId"],
                "recordDigest": binding["recordDigest"],
            })
        constraints = self._mandatory_constraints(
            transaction,
            source["revisionTransactionId"],
            transaction_digest,
            constitution,
            project_id,
            constitution_digest,
        )
        return {
            "variant": variant,
            "variantDigest": row["record_digest"],
            "run": run,
            "runDigest": run_row["record_digest"],
            "diff": diff,
            "preview": preview,
            "transaction": transaction,
            "transactionDigest": transaction_digest,
            "cards": cards,
            "baseText": base_row["content"],
            "candidateText": candidate,
            "constitution": _copy(constitution),
            "constitutionDigest": constitution_digest,
            "constraints": constraints,
            "sourceOperations": {
                item["operationId"]: _copy(item) for item in variant["allowedChanges"]
            },
            "sourceOperationIds": {item["operationId"] for item in variant["allowedChanges"]},
        }

    def _source_binding(self, state: Mapping[str, Any]) -> dict[str, Any]:
        variant = state["variant"]
        source = variant["sourceBinding"]
        return {
            "writerVariant": {
                "variantId": variant["variantId"],
                "recordDigest": state["variantDigest"],
                "generationId": variant["generationId"],
                "generationRecordDigest": state["runDigest"],
            },
            "branchDiff": {
                "branchId": variant["branch"]["branchId"],
                "branchRecordDigest": variant["branch"]["branchRecordDigest"],
                "diffId": variant["branch"]["diffId"],
                "diffRecordDigest": variant["branch"]["diffRecordDigest"],
                "targetSnapshotReferenceId": variant["branch"]["targetSnapshotReferenceId"],
                "targetDigest": variant["branch"]["targetDigest"],
            },
            "patchPreview": {
                "proposalId": source["patchPreviewProposalId"],
                "revisionId": source["patchPreviewRevisionId"],
                "recordDigest": source["patchPreviewRevisionDigest"],
            },
            "revisionTransaction": {
                "transactionId": source["revisionTransactionId"],
                "recordDigest": source["transactionDigest"],
                "acceptedProposalId": source["acceptedProposalId"],
            },
            "acceptedBase": {
                "manuscriptVersionId": source["acceptedManuscriptVersionId"],
                "manuscriptDigest": source["acceptedManuscriptDigest"],
            },
            "cardRuns": _copy(state["cards"]),
            "constitution": {
                "projectId": variant["projectId"],
                "recordDigest": state["constitutionDigest"],
                "snapshotJson": json_dump(state["constitution"]),
            },
        }

    def _validate_analysis_against_source(
        self,
        analysis: Mapping[str, Any],
        state: Mapping[str, Any],
        *,
        candidate_source_kind: str = "writer-variant",
    ) -> dict[str, Any]:
        evidence_by_id = {entry["evidenceId"]: entry for entry in analysis["evidenceAnchors"]}
        for anchor in evidence_by_id.values():
            text = state["baseText"] if anchor["sourceKind"] == "accepted-base" else state["candidateText"]
            start = anchor["startOffset"]
            end = anchor["endOffset"]
            if end > len(text) or text[start:end] != anchor["exactText"]:
                raise ContinuitySentinelError(
                    "continuity_sentinel_evidence_invalid",
                    "evidence anchor does not replay against its exact bound manuscript",
                    details={"evidenceId": anchor["evidenceId"]},
                )
        operations = state["sourceOperationIds"]

        def overlaps(anchor: Mapping[str, Any], start: int, end: int) -> bool:
            if start == end:
                return anchor["startOffset"] <= start <= anchor["endOffset"]
            return anchor["startOffset"] < end and anchor["endOffset"] > start

        def require_operation_evidence(entry: Mapping[str, Any], path: str) -> None:
            cited = [evidence_by_id[evidence_id] for evidence_id in entry["evidenceIds"]]
            uncovered: list[str] = []
            for operation_id in entry["sourceOperationIds"]:
                operation = state["sourceOperations"][operation_id]
                permission = operation["permission"]
                result = operation["result"]
                base_covered = any(
                    anchor["sourceKind"] == "accepted-base"
                    and overlaps(
                        anchor,
                        permission["baseStartOffset"],
                        permission["baseEndOffset"],
                    )
                    for anchor in cited
                )
                candidate_covered = any(
                    anchor["sourceKind"] == candidate_source_kind
                    and overlaps(
                        anchor,
                        result["targetStartOffset"],
                        result["targetEndOffset"],
                    )
                    for anchor in cited
                )
                if not (base_covered and candidate_covered):
                    uncovered.append(operation_id)
            if uncovered:
                raise ContinuitySentinelError(
                    "continuity_sentinel_operation_evidence_incomplete",
                    f"{path} must cite accepted-base and Writer-variant evidence covering every referenced operation",
                    details={"uncoveredOperationIds": uncovered},
                )

        for collection_name in ("candidateChanges", "unknowns", "conflicts"):
            for entry in analysis[collection_name]:
                unsupported = sorted(set(entry["sourceOperationIds"]) - operations)
                if unsupported:
                    raise ContinuitySentinelError(
                        "continuity_sentinel_operation_binding_invalid",
                        f"{collection_name} references operations outside the Writer variant",
                        details={"unsupportedOperationIds": unsupported},
                    )
                require_operation_evidence(entry, collection_name)
        covered_operations: set[str] = set()
        for assessment in analysis["domainAssessments"]:
            unsupported = sorted(set(assessment["sourceOperationIds"]) - operations)
            if unsupported:
                raise ContinuitySentinelError(
                    "continuity_sentinel_operation_binding_invalid",
                    "domain assessment references operations outside the Writer variant",
                    details={"domain": assessment["domain"], "unsupportedOperationIds": unsupported},
                )
            require_operation_evidence(
                assessment,
                f"domain assessment {assessment['domain']}",
            )
            covered_operations.update(assessment["sourceOperationIds"])
        if covered_operations != operations:
            raise ContinuitySentinelError(
                "continuity_sentinel_operation_coverage_incomplete",
                "domain assessments must explicitly cover every Writer operation at least once",
                details={
                    "missingOperationIds": sorted(operations - covered_operations),
                    "unsupportedOperationIds": sorted(covered_operations - operations),
                },
            )
        required = [
            {
                "constraintId": entry["constraintId"],
                "statement": entry["statement"],
                "criticality": entry["criticality"],
                "authority": entry["authority"],
            }
            for entry in state["constraints"]
        ]
        supplied = [
            {
                "constraintId": entry["constraintId"],
                "statement": entry["statement"],
                "criticality": entry["criticality"],
                "authority": entry["authority"],
            }
            for entry in analysis["canonConstraints"]
        ]
        if supplied != required:
            raise ContinuitySentinelError(
                "continuity_sentinel_constraint_coverage_incomplete",
                "canonConstraints must cover every protected invariant and current constitution constraint once in template order",
                details={"required": required, "supplied": supplied},
            )
        known_keys: set[str] = set()
        dependent_keys: set[str] = set()
        for collection in (analysis["candidateChanges"], analysis["unknowns"], analysis["conflicts"]):
            for entry in collection:
                known_keys.add(entry["stateKey"])
                dependent_keys.update(entry["dependentStateKeys"])
        endpoints: set[str] = set()
        invalid_edges: list[str] = []
        for edge in analysis["propagationEdges"]:
            endpoints.update((edge["fromStateKey"], edge["toStateKey"]))
            if edge["fromStateKey"] not in known_keys | dependent_keys or edge["toStateKey"] not in known_keys | dependent_keys:
                invalid_edges.append(edge["edgeId"])
        if invalid_edges:
            raise ContinuitySentinelError(
                "continuity_sentinel_propagation_invalid",
                "propagation edges reference undeclared state keys",
                details={"edgeIds": invalid_edges},
            )
        orphan_keys = sorted(dependent_keys - endpoints)
        return {"orphanStateKeys": orphan_keys, "evidenceById": evidence_by_id}

    @staticmethod
    def _evaluate(analysis: Mapping[str, Any], orphan_keys: Sequence[str]) -> dict[str, Any]:
        conflicts = analysis["conflicts"]
        unknowns = analysis["unknowns"]
        constraints = analysis["canonConstraints"]
        counts = {
            "criticalConflicts": sum(item["severity"] == "critical" for item in conflicts),
            "criticalUnknowns": sum(item["severity"] == "critical" for item in unknowns),
            "criticalCanonExceptions": sum(
                item["criticality"] == "critical" and item["status"] != "preserved" for item in constraints
            ),
            "highConflicts": sum(item["severity"] == "high" for item in conflicts),
            "highUnknowns": sum(item["severity"] == "high" for item in unknowns),
            "unresolvedCanon": sum(item["status"] != "preserved" for item in constraints),
            "orphanPropagation": len(orphan_keys),
        }
        mapping = (
            ("criticalConflicts", "criticalConflictMaximum", "critical-conflict"),
            ("criticalUnknowns", "criticalUnknownMaximum", "critical-unknown"),
            ("criticalCanonExceptions", "criticalCanonExceptionMaximum", "critical-canon-exception"),
            ("highConflicts", "highConflictMaximum", "high-conflict"),
            ("highUnknowns", "highUnknownMaximum", "high-unknown"),
            ("unresolvedCanon", "unresolvedCanonMaximum", "unresolved-canon"),
            ("orphanPropagation", "orphanPropagationMaximum", "orphan-propagation"),
        )
        blockers = [
            {"code": code, "observed": counts[count_key], "maximum": THRESHOLDS[threshold_key]}
            for count_key, threshold_key, code in mapping
            if counts[count_key] > THRESHOLDS[threshold_key]
        ]
        return {
            "policyId": "hapa-continuity-sentinel-thresholds",
            "policyVersion": "1.0.0",
            "thresholds": _copy(THRESHOLDS),
            "counts": counts,
            "orphanStateKeys": list(orphan_keys),
            "blockers": blockers,
            "mergeEligibility": (
                "blocked-by-continuity-sentinel" if blockers else "eligible-for-separate-human-merge-review"
            ),
            "mergeEligible": not blockers,
            "humanMergeDecisionRequired": True,
            "producerSelfCertificationAllowed": False,
        }

    def template(self, project_id: str, writer_variant_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        writer_variant_id = _identifier(writer_variant_id, "writerVariantId")
        row, _ = self._variant_row(project_id, writer_variant_id)
        state = self._source_state(
            project_id,
            writer_variant_id,
            row["record_digest"],
            expected_constitution_digest=None,
            require_current=True,
            constitution_snapshot=None,
        )
        existing = self.db.one(
            "SELECT sentinel_id FROM continuity_sentinel_runs WHERE project_id=? AND writer_variant_id=?",
            (project_id, writer_variant_id),
        )
        latest = None
        if existing:
            latest_row = self.db.one(
                """SELECT revision_id,record_digest FROM continuity_sentinel_revisions
                   WHERE sentinel_id=? ORDER BY revision_number DESC LIMIT 1""",
                (existing["sentinel_id"],),
            )
            if latest_row:
                latest = {
                    "sentinelId": existing["sentinel_id"],
                    "revisionId": latest_row["revision_id"],
                    "recordDigest": latest_row["record_digest"],
                }
        return {
            "schemaVersion": TEMPLATE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "sourceBinding": self._source_binding(state),
            "expectedWriterVariantRecordDigest": state["variantDigest"],
            "expectedConstitutionDigest": state["constitutionDigest"],
            "sourceOperationIds": sorted(state["sourceOperationIds"]),
            "requiredDomains": list(DOMAINS),
            "requiredCanonConstraints": _copy(state["constraints"]),
            "latestRevision": latest,
            "thresholdPolicy": _copy(THRESHOLDS),
            "instructions": {
                "domainCoverage": "Assess every domain explicitly in canonical order; no domain defaults to pass.",
                "evidence": "Anchor every assessment to exact accepted-base or Writer-variant text offsets.",
                "propagation": "Connect every dependent state key with explicit causal or constraint edges.",
                "authority": "This records proposals and eligibility only; it cannot mutate story state, canon, or manuscript head.",
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def append(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _identifier(actor_id, "actorId")
        command = validate_continuity_sentinel_command(value)
        existing_revision = self.db.one(
            """SELECT * FROM continuity_sentinel_revisions
               WHERE revision_id=? OR (project_id=? AND request_id=?) OR (project_id=? AND idempotency_key=?)""",
            (
                command["revisionId"], project_id, command["requestId"],
                project_id, command["idempotencyKey"],
            ),
        )
        if existing_revision is not None:
            if existing_revision["command_digest"] != _digest(command) or existing_revision["project_id"] != project_id:
                raise ContinuitySentinelError(
                    "continuity_sentinel_idempotency_conflict", "revision identity is bound to different inputs"
                )
            record = json_load(existing_revision["record_json"], {})
            return {"revision": record, "idempotentReplay": True, "mutationPerformed": False}

        state = self._source_state(
            project_id,
            command["writerVariantId"],
            command["expectedWriterVariantRecordDigest"],
            expected_constitution_digest=command["expectedConstitutionDigest"],
            require_current=True,
            constitution_snapshot=None,
        )
        checked = self._validate_analysis_against_source(command["analysis"], state)
        verdict = self._evaluate(command["analysis"], checked["orphanStateKeys"])
        run = self.db.one(
            "SELECT * FROM continuity_sentinel_runs WHERE sentinel_id=? OR (project_id=? AND writer_variant_id=?)",
            (command["sentinelId"], project_id, command["writerVariantId"]),
        )
        if run is None:
            if command["expectedParentRevisionId"] is not None:
                raise ContinuitySentinelError(
                    "continuity_sentinel_parent_invalid", "first Sentinel revision cannot declare a parent"
                )
            revision_number = 1
            parent = None
        else:
            if (
                run["sentinel_id"] != command["sentinelId"]
                or run["project_id"] != project_id
                or run["writer_variant_id"] != command["writerVariantId"]
                or run["writer_variant_digest"] != command["expectedWriterVariantRecordDigest"]
            ):
                raise ContinuitySentinelError(
                    "continuity_sentinel_idempotency_conflict", "Sentinel identity is bound to another Writer variant"
                )
            parent = self.db.one(
                """SELECT * FROM continuity_sentinel_revisions
                   WHERE sentinel_id=? ORDER BY revision_number DESC LIMIT 1""",
                (command["sentinelId"],),
            )
            if parent is None:
                raise ContinuitySentinelError(
                    "continuity_sentinel_store_invalid", "Sentinel run has no root revision"
                )
            if (
                command["expectedParentRevisionId"] != parent["revision_id"]
                or command["expectedParentRevisionDigest"] != parent["record_digest"]
            ):
                raise ContinuitySentinelError(
                    "continuity_sentinel_parent_stale", "latest Sentinel revision changed"
                )
            revision_number = int(parent["revision_number"]) + 1
        created_at = utc_now()
        source_binding = self._source_binding(state)
        record = {
            "schemaVersion": REVISION_VERSION,
            "storeVersion": STORE_VERSION,
            "sentinelId": command["sentinelId"],
            "revisionId": command["revisionId"],
            "projectId": project_id,
            "revisionNumber": revision_number,
            "parentRevisionId": parent["revision_id"] if parent else None,
            "parentRevisionDigest": parent["record_digest"] if parent else None,
            "requestId": command["requestId"],
            "commandDigest": _digest(command),
            "sourceBinding": source_binding,
            "analysis": _copy(command["analysis"]),
            "verdict": verdict,
            "reasoningParticipant": {
                "actorId": actor_id,
                "participantType": "human" if actor_id.startswith("human:") else "agent-requester",
                "providerInference": "not-asserted",
                "avatarParticipation": "not-invoked",
            },
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        record["recordDigest"] = _sealed(record)
        try:
            with self.db.transaction() as connection:
                if run is None:
                    connection.execute(
                        """INSERT INTO continuity_sentinel_runs(
                           sentinel_id,project_id,writer_variant_id,writer_variant_digest,created_at)
                           VALUES(?,?,?,?,?)""",
                        (
                            command["sentinelId"], project_id, command["writerVariantId"],
                            command["expectedWriterVariantRecordDigest"], created_at,
                        ),
                    )
                connection.execute(
                    """INSERT INTO continuity_sentinel_revisions(
                       revision_id,sentinel_id,project_id,revision_number,parent_revision_id,
                       parent_revision_digest,request_id,idempotency_key,command_json,command_digest,
                       record_json,record_digest,merge_eligible,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        command["revisionId"], command["sentinelId"], project_id, revision_number,
                        record["parentRevisionId"], record["parentRevisionDigest"], command["requestId"],
                        command["idempotencyKey"], json_dump(command), record["commandDigest"],
                        json_dump(record), record["recordDigest"], 1 if verdict["mergeEligible"] else 0,
                        actor_id, created_at,
                    ),
                )
                self.db.append_event(
                    "continuity-sentinel.revision-appended",
                    "continuity-sentinel",
                    command["sentinelId"],
                    {
                        "projectId": project_id,
                        "revisionId": command["revisionId"],
                        "revisionNumber": revision_number,
                        "writerVariantId": command["writerVariantId"],
                        "writerVariantRecordDigest": command["expectedWriterVariantRecordDigest"],
                        "branchDiffId": source_binding["branchDiff"]["diffId"],
                        "patchPreviewRevisionId": source_binding["patchPreview"]["revisionId"],
                        "revisionTransactionId": source_binding["revisionTransaction"]["transactionId"],
                        "cardRunRecordDigests": [item["recordDigest"] for item in source_binding["cardRuns"]],
                        "mergeEligibility": verdict["mergeEligibility"],
                        "recordDigest": record["recordDigest"],
                        "acceptedHeadMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "storyStateMutationPerformed": False,
                        "avatarParticipation": "not-invoked",
                    },
                    actor_id=actor_id,
                    correlation_id=command["sentinelId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise ContinuitySentinelError(
                "continuity_sentinel_write_conflict", "Sentinel append conflicted with another writer", status=409
            ) from error
        return {"revision": record, "idempotentReplay": False, "mutationPerformed": False}

    def get(
        self, project_id: str, sentinel_id: str, *, revision_id: str | None = None
    ) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        sentinel_id = _identifier(sentinel_id, "sentinelId")
        if revision_id is not None:
            revision_id = _identifier(revision_id, "revisionId")
            row = self.db.one(
                """SELECT * FROM continuity_sentinel_revisions
                   WHERE project_id=? AND sentinel_id=? AND revision_id=?""",
                (project_id, sentinel_id, revision_id),
            )
        else:
            row = self.db.one(
                """SELECT * FROM continuity_sentinel_revisions
                   WHERE project_id=? AND sentinel_id=? ORDER BY revision_number DESC LIMIT 1""",
                (project_id, sentinel_id),
            )
        if row is None:
            return None
        record = json_load(row["record_json"], {})
        project = self.db.one(
            "SELECT current_manuscript_version_id,constitution_json FROM projects WHERE id=?", (project_id,)
        ) or {}
        constitution = json_load(project.get("constitution_json"), {})
        stale = (
            project.get("current_manuscript_version_id") != record["sourceBinding"]["acceptedBase"]["manuscriptVersionId"]
            or _digest(constitution) != record["sourceBinding"]["constitution"]["recordDigest"]
        )
        history = [
            {
                "revisionId": item["revision_id"],
                "revisionNumber": item["revision_number"],
                "recordDigest": item["record_digest"],
                "mergeEligible": bool(item["merge_eligible"]),
                "actorId": item["actor_id"],
                "createdAt": item["created_at"],
            }
            for item in self.db.all(
                """SELECT revision_id,revision_number,record_digest,merge_eligible,actor_id,created_at
                   FROM continuity_sentinel_revisions WHERE sentinel_id=? ORDER BY revision_number""",
                (sentinel_id,),
            )
        ]
        return {
            "schemaVersion": "hapa.continuity-sentinel.v1",
            "storeVersion": STORE_VERSION,
            "revision": record,
            "history": history,
            "sourceStale": stale,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise ContinuitySentinelError(
                "continuity_sentinel_project_unknown", "project was not found", status=404
            )
        rows = self.db.all(
            """SELECT s.sentinel_id,s.writer_variant_id,s.writer_variant_digest,
                      r.revision_id,r.revision_number,r.record_digest,r.merge_eligible,r.record_json,r.created_at
               FROM continuity_sentinel_runs s
               JOIN continuity_sentinel_revisions r ON r.sentinel_id=s.sentinel_id
               WHERE s.project_id=? AND r.revision_number=(
                 SELECT MAX(r2.revision_number) FROM continuity_sentinel_revisions r2
                 WHERE r2.sentinel_id=s.sentinel_id
               ) ORDER BY s.sequence DESC""",
            (project_id,),
        )
        items = []
        for row in rows:
            record = json_load(row["record_json"], {})
            items.append({
                "sentinelId": row["sentinel_id"],
                "writerVariantId": row["writer_variant_id"],
                "writerVariantRecordDigest": row["writer_variant_digest"],
                "latestRevisionId": row["revision_id"],
                "revisionNumber": row["revision_number"],
                "recordDigest": row["record_digest"],
                "mergeEligibility": record.get("verdict", {}).get("mergeEligibility"),
                "mergeEligible": bool(row["merge_eligible"]),
                "summary": record.get("analysis", {}).get("summary", ""),
                "counts": _copy(record.get("verdict", {}).get("counts", {})),
                "createdAt": row["created_at"],
            })
        return {
            "schemaVersion": LIST_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "bodyFree": True,
            "authority": _copy(AUTHORITY),
        }

    def replay(self, project_id: str, sentinel_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        sentinel_id = _identifier(sentinel_id, "sentinelId")
        rows = self.db.all(
            "SELECT * FROM continuity_sentinel_revisions WHERE project_id=? AND sentinel_id=? ORDER BY revision_number",
            (project_id, sentinel_id),
        )
        if not rows:
            raise ContinuitySentinelError(
                "continuity_sentinel_unknown", "Sentinel record was not found", status=404
            )
        failures: list[str] = []
        previous_id = None
        previous_digest = None
        for expected_number, row in enumerate(rows, start=1):
            command = json_load(row["command_json"], {})
            record = json_load(row["record_json"], {})
            try:
                validate_continuity_sentinel_command(command)
            except ContinuitySentinelError as error:
                failures.append(f"{row['revision_id']}:{error.code}")
                continue
            if row["revision_number"] != expected_number:
                failures.append(f"{row['revision_id']}:revision-sequence")
            if row["command_digest"] != _digest(command) or record.get("commandDigest") != row["command_digest"]:
                failures.append(f"{row['revision_id']}:command-digest")
            if _sealed(record) != row["record_digest"] or record.get("recordDigest") != row["record_digest"]:
                failures.append(f"{row['revision_id']}:record-digest")
            if record.get("parentRevisionId") != previous_id or record.get("parentRevisionDigest") != previous_digest:
                failures.append(f"{row['revision_id']}:parent-chain")
            try:
                state = self._source_state(
                    project_id,
                    command["writerVariantId"],
                    command["expectedWriterVariantRecordDigest"],
                    expected_constitution_digest=None,
                    require_current=False,
                    constitution_snapshot=json_load(
                        record.get("sourceBinding", {}).get("constitution", {}).get("snapshotJson"),
                        None,
                    ),
                )
                checked = self._validate_analysis_against_source(command["analysis"], state)
                expected_verdict = self._evaluate(command["analysis"], checked["orphanStateKeys"])
                if record.get("sourceBinding") != self._source_binding(state):
                    failures.append(f"{row['revision_id']}:source-binding")
                if record.get("analysis") != command["analysis"] or record.get("verdict") != expected_verdict:
                    failures.append(f"{row['revision_id']}:derived-content")
                if bool(row["merge_eligible"]) != expected_verdict["mergeEligible"]:
                    failures.append(f"{row['revision_id']}:eligibility-column")
            except (ContinuitySentinelError, BranchDiffError, PatchPreviewError, ArtifactStoreError) as error:
                failures.append(f"{row['revision_id']}:source-replay:{getattr(error, 'code', type(error).__name__)}")
            previous_id = row["revision_id"]
            previous_digest = row["record_digest"]
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "sentinelId": sentinel_id,
            "valid": not failures,
            "failures": failures,
            "revisionCount": len(rows),
            "latestRevisionId": rows[-1]["revision_id"],
            "latestMergeEligible": bool(rows[-1]["merge_eligible"]),
            "mutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise ContinuitySentinelError(
                "continuity_sentinel_project_unknown",
                "project was not found",
                status=404,
            )
        rows = self.db.all(
            "SELECT sentinel_id FROM continuity_sentinel_runs WHERE project_id=? ORDER BY sequence", (project_id,)
        )
        items = []
        for row in rows:
            try:
                items.append(self.replay(project_id, row["sentinel_id"]))
            except ContinuitySentinelError as error:
                items.append({"sentinelId": row["sentinel_id"], "valid": False, "failures": [error.code]})
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "validCount": sum(bool(item.get("valid")) for item in items),
            "invalidCount": sum(not bool(item.get("valid")) for item in items),
            "mutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }


__all__ = [
    "ASSESSMENT_STATES",
    "AUTHORITY",
    "COMMAND_VERSION",
    "ContinuitySentinelError",
    "ContinuitySentinelStore",
    "DOMAINS",
    "REVISION_VERSION",
    "STORE_VERSION",
    "THRESHOLDS",
    "TRUTH_BOUNDARY",
    "validate_continuity_sentinel_command",
]
