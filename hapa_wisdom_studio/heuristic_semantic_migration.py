from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, utc_now
from .semantic import SemanticContractError, validate_semantic_batch
from .semantic_distiller import (
    SemanticDistillationError,
    validate_distillation_batch,
)


STORE_VERSION = "hapa-heuristic-semantic-migration-store/1.0.0"
COMMAND_VERSION = "hapa.heuristic-semantic-migration-command.v1"
REVISION_VERSION = "hapa.heuristic-semantic-migration-revision.v1"
TEMPLATE_VERSION = "hapa.heuristic-semantic-migration-template.v1"
PROJECTION_VERSION = "hapa.heuristic-semantic-migration-projection.v1"
LIST_VERSION = "hapa.heuristic-semantic-migration-list.v1"
REPLAY_VERSION = "hapa.heuristic-semantic-migration-replay.v1"
RECOVERY_VERSION = "hapa.heuristic-semantic-migration-recovery.v1"

MAPPING_KINDS = ("story-object", "card-answer")
SOURCE_KINDS = {
    "story-object": "legacy-story-object-revision",
    "card-answer": "legacy-wisdom-answer",
}
TARGET_KINDS = {
    "story-object": "semantic-distillation-candidate-revision",
    "card-answer": "semantic-card-answer-revision",
}
STORY_KIND_COMPATIBILITY = {
    "character": {"entity"},
    "plot_point": {"causal"},
    "timeline_event": {"chronology"},
}
HEURISTIC_DERIVERS = {
    "deterministic-distiller",
    "proper-name-extractor",
    "temporal-marker-extractor",
}

AUTHORITY = {
    "outputDisposition": "migration-ledger-and-read-projection-only",
    "legacyRecordMutationPerformed": False,
    "semanticRecordMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "cardRevisionMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "externalMutationPerformed": False,
    "avatarParticipation": "not-invoked",
    "humanMappingRequired": True,
}
TRUTH_BOUNDARY = (
    "This ledger never reinterprets, updates, deletes, or relabels a legacy heuristic record. An active "
    "mapping projects one exact, human-selected provider-backed semantic revision as its preferred successor "
    "while retaining the original as recoverable legacy evidence. Rollback appends a new ledger revision and "
    "restores the legacy record as preferred without erasing either side. Neither state is canon, an accepted-head "
    "decision, literary proof, or Avatar participation."
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_MAX_MAPPINGS = 1_000


class HeuristicSemanticMigrationError(ValueError):
    """A migration contract, provenance binding, or append-only invariant failed closed."""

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
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{path} must be an object",
            status=400,
        )
    item = dict(value)
    missing = sorted(fields - set(item))
    extra = sorted(set(item) - fields)
    if missing or extra:
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if extra:
            detail.append("unsupported " + ", ".join(extra))
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{path} does not match its closed contract ({'; '.join(detail)})",
            status=400,
        )
    return item


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{path} must be a bounded identifier",
            status=400,
        )
    return value


def _digest_value(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{path} must be a SHA-256 digest",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, path: str) -> str | None:
    return None if value is None else _identifier(value, path)


def _nullable_digest(value: Any, path: str) -> str | None:
    return None if value is None else _digest_value(value, path)


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{path} must be non-empty bounded text",
            status=400,
        )
    return value.strip()


def validate_migration_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _closed(
        value,
        {
            "schemaVersion",
            "action",
            "migrationId",
            "revisionId",
            "requestId",
            "idempotencyKey",
            "expectedHead",
            "expectedParentRevisionId",
            "expectedParentRevisionDigest",
            "mappings",
            "rationale",
        },
        "command",
    )
    if command["schemaVersion"] != COMMAND_VERSION:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"command.schemaVersion must be {COMMAND_VERSION}",
            status=400,
        )
    if command["action"] not in {"apply", "rollback"}:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            "command.action must be apply or rollback",
            status=400,
        )
    for field in ("migrationId", "revisionId", "requestId", "idempotencyKey"):
        command[field] = _identifier(command[field], f"command.{field}")
    command["rationale"] = _text(command["rationale"], "command.rationale")
    head = _closed(
        command["expectedHead"],
        {"manuscriptVersionId", "manuscriptDigest", "headDecisionId", "headDecisionDigest"},
        "command.expectedHead",
    )
    head["manuscriptVersionId"] = _identifier(
        head["manuscriptVersionId"], "command.expectedHead.manuscriptVersionId"
    )
    head["manuscriptDigest"] = _digest_value(
        head["manuscriptDigest"], "command.expectedHead.manuscriptDigest"
    )
    head["headDecisionId"] = _nullable_identifier(
        head["headDecisionId"], "command.expectedHead.headDecisionId"
    )
    head["headDecisionDigest"] = _nullable_digest(
        head["headDecisionDigest"], "command.expectedHead.headDecisionDigest"
    )
    if (head["headDecisionId"] is None) != (head["headDecisionDigest"] is None):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            "head decision ID and digest must both be present or both be null",
            status=400,
        )
    command["expectedHead"] = head
    command["expectedParentRevisionId"] = _nullable_identifier(
        command["expectedParentRevisionId"], "command.expectedParentRevisionId"
    )
    command["expectedParentRevisionDigest"] = _nullable_digest(
        command["expectedParentRevisionDigest"], "command.expectedParentRevisionDigest"
    )
    mappings = command["mappings"]
    if not isinstance(mappings, list) or len(mappings) > _MAX_MAPPINGS:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"command.mappings must be an array of at most {_MAX_MAPPINGS} items",
            status=400,
        )
    checked_mappings: list[dict[str, Any]] = []
    for index, raw in enumerate(mappings):
        item = _closed(
            raw,
            {
                "mappingId",
                "mappingKind",
                "sourceRecordId",
                "sourceRecordDigest",
                "targetRecordId",
                "targetRecordDigest",
            },
            f"command.mappings[{index}]",
        )
        item["mappingId"] = _identifier(item["mappingId"], f"command.mappings[{index}].mappingId")
        if item["mappingKind"] not in MAPPING_KINDS:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                f"command.mappings[{index}].mappingKind is unsupported",
                status=400,
            )
        item["sourceRecordId"] = _identifier(
            item["sourceRecordId"], f"command.mappings[{index}].sourceRecordId"
        )
        item["sourceRecordDigest"] = _digest_value(
            item["sourceRecordDigest"], f"command.mappings[{index}].sourceRecordDigest"
        )
        item["targetRecordId"] = _identifier(
            item["targetRecordId"], f"command.mappings[{index}].targetRecordId"
        )
        item["targetRecordDigest"] = _digest_value(
            item["targetRecordDigest"], f"command.mappings[{index}].targetRecordDigest"
        )
        checked_mappings.append(item)
    if len({item["mappingId"] for item in checked_mappings}) != len(checked_mappings):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_mapping_ambiguous",
            "mapping IDs must be unique",
            status=400,
        )
    if len({(item["mappingKind"], item["sourceRecordId"]) for item in checked_mappings}) != len(checked_mappings):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_mapping_ambiguous",
            "one legacy source cannot appear more than once in a migration",
            status=400,
        )
    if len({(item["mappingKind"], item["targetRecordId"]) for item in checked_mappings}) != len(checked_mappings):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_mapping_ambiguous",
            "one semantic target cannot be assigned to multiple legacy sources",
            status=400,
        )
    command["mappings"] = checked_mappings
    if command["action"] == "apply":
        if not checked_mappings:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "apply requires at least one exact mapping",
                status=400,
            )
        if command["expectedParentRevisionId"] is not None or command["expectedParentRevisionDigest"] is not None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "the first apply revision cannot declare a parent",
                status=400,
            )
    else:
        if checked_mappings:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "rollback references immutable stored mappings and must not resubmit them",
                status=400,
            )
        if command["expectedParentRevisionId"] is None or command["expectedParentRevisionDigest"] is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "rollback requires the exact current migration revision and digest",
                status=400,
            )
    return command


class HeuristicSemanticMigrationStore:
    """Append explicit semantic supersessions without changing either source ledger."""

    def __init__(self, db: Database):
        self.db = db
        self._distillation_batch_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS heuristic_semantic_migrations (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              migration_id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_heuristic_semantic_migrations_project
              ON heuristic_semantic_migrations(project_id,sequence);

            CREATE TABLE IF NOT EXISTS heuristic_semantic_migration_revisions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              revision_id TEXT NOT NULL UNIQUE,
              migration_id TEXT NOT NULL REFERENCES heuristic_semantic_migrations(migration_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES heuristic_semantic_migration_revisions(revision_id),
              parent_record_digest TEXT,
              action TEXT NOT NULL CHECK(action IN ('apply','rollback')),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              active INTEGER NOT NULL CHECK(active IN (0,1)),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(migration_id,revision_number),
              UNIQUE(parent_revision_id),
              UNIQUE(project_id,request_id),
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_heuristic_semantic_migration_revisions
              ON heuristic_semantic_migration_revisions(migration_id,revision_number);

            CREATE TABLE IF NOT EXISTS heuristic_semantic_migration_items (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              mapping_id TEXT NOT NULL UNIQUE,
              migration_id TEXT NOT NULL REFERENCES heuristic_semantic_migrations(migration_id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              mapping_kind TEXT NOT NULL CHECK(mapping_kind IN ('story-object','card-answer')),
              source_record_id TEXT NOT NULL,
              target_record_id TEXT NOT NULL,
              source_snapshot_json TEXT NOT NULL,
              source_record_digest TEXT NOT NULL CHECK(length(source_record_digest)=64),
              target_snapshot_json TEXT NOT NULL,
              target_record_digest TEXT NOT NULL CHECK(length(target_record_digest)=64),
              provenance_json TEXT NOT NULL,
              mapping_digest TEXT NOT NULL CHECK(length(mapping_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(migration_id,mapping_kind,source_record_id),
              UNIQUE(migration_id,mapping_kind,target_record_id)
            );
            CREATE INDEX IF NOT EXISTS idx_heuristic_semantic_migration_items_source
              ON heuristic_semantic_migration_items(project_id,mapping_kind,source_record_id);
            CREATE INDEX IF NOT EXISTS idx_heuristic_semantic_migration_items_target
              ON heuristic_semantic_migration_items(project_id,mapping_kind,target_record_id);

            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migrations_no_update
            BEFORE UPDATE ON heuristic_semantic_migrations
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migrations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migrations_no_delete
            BEFORE DELETE ON heuristic_semantic_migrations
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migrations are durable'); END;
            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migration_revisions_no_update
            BEFORE UPDATE ON heuristic_semantic_migration_revisions
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migration revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migration_revisions_no_delete
            BEFORE DELETE ON heuristic_semantic_migration_revisions
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migration revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migration_items_no_update
            BEFORE UPDATE ON heuristic_semantic_migration_items
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migration mappings are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS heuristic_semantic_migration_items_no_delete
            BEFORE DELETE ON heuristic_semantic_migration_items
            BEGIN SELECT RAISE(ABORT, 'heuristic semantic migration mappings are durable'); END;

            CREATE TRIGGER IF NOT EXISTS story_object_revisions_no_update
            BEFORE UPDATE ON story_object_revisions
            BEGIN SELECT RAISE(ABORT, 'story object revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS story_object_revisions_no_delete
            BEFORE DELETE ON story_object_revisions
            BEGIN SELECT RAISE(ABORT, 'story object revisions are durable'); END;
            CREATE TRIGGER IF NOT EXISTS wisdom_answers_no_update
            BEFORE UPDATE ON wisdom_answers
            BEGIN SELECT RAISE(ABORT, 'legacy Wisdom answers are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS wisdom_answers_no_delete
            BEFORE DELETE ON wisdom_answers
            BEGIN SELECT RAISE(ABORT, 'legacy Wisdom answers are durable'); END;
            """
        )
        self.db.connection.commit()

    def _project(self, project_id: str) -> dict[str, Any]:
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if project is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_project_unknown",
                "project was not found",
                status=404,
            )
        return project

    def _table_exists(self, name: str) -> bool:
        return self.db.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone() is not None

    def _head_binding(self, project_id: str) -> dict[str, Any]:
        project = self._project(project_id)
        version_id = project.get("current_manuscript_version_id")
        if not version_id:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_head_missing",
                "project has no accepted manuscript head",
            )
        version = self.db.one(
            "SELECT id,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if version is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_head_invalid",
                "project accepted-head pointer is invalid",
            )
        decision_id = None
        decision_digest = None
        if self._table_exists("revision_head_decisions"):
            decision = self.db.one(
                "SELECT * FROM revision_head_decisions WHERE project_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id,),
            )
            if decision is not None:
                if (
                    decision["resulting_head_version_id"] != version["id"]
                    or decision["resulting_head_digest"] != version["content_digest"]
                ):
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_head_invalid",
                        "accepted-head decision tail does not match the project head",
                    )
                record = json_load(decision["record_json"], {})
                if not isinstance(record, Mapping) or _sealed(record) != decision["record_digest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_head_invalid",
                        "accepted-head decision tail failed sealed replay",
                    )
                decision_id = decision["id"]
                decision_digest = decision["record_digest"]
        return {
            "manuscriptVersionId": version["id"],
            "manuscriptDigest": version["content_digest"],
            "headDecisionId": decision_id,
            "headDecisionDigest": decision_digest,
        }

    @staticmethod
    def _assert_expected_head(expected: Mapping[str, Any], current: Mapping[str, Any]) -> None:
        if dict(expected) != dict(current):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_head_stale",
                "the accepted manuscript head or its decision tail changed",
                details={"expectedHead": dict(expected), "currentHead": dict(current)},
            )

    def _card_binding(self, card_id: str) -> dict[str, Any]:
        row = self.db.one(
            """SELECT c.id,c.current_revision_id,c.source_digest,r.revision_number,r.payload_json,
                      r.parent_revision_id,r.created_at
               FROM cards c LEFT JOIN card_revisions r ON r.id=c.current_revision_id
               WHERE c.id=?""",
            (card_id,),
        )
        if row is None or not row.get("current_revision_id") or row.get("payload_json") is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_card_stale",
                "Card has no current immutable revision",
                details={"cardId": card_id},
            )
        payload = json_load(row["payload_json"], None)
        if payload is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_card_invalid",
                "current Card revision payload is malformed",
                details={"cardId": card_id},
            )
        binding = {
            "cardId": row["id"],
            "cardRevisionId": row["current_revision_id"],
            "cardRevisionNumber": int(row["revision_number"]),
            "parentCardRevisionId": row["parent_revision_id"],
            "cardSourceDigest": row["source_digest"],
            "cardRevisionPayloadDigest": _digest(payload),
            "cardRevisionCreatedAt": row["created_at"],
        }
        binding["recordDigest"] = _sealed(binding)
        return binding

    def _story_source_snapshot(
        self,
        project_id: str,
        revision_id: str,
        head: Mapping[str, Any],
        *,
        require_current: bool,
    ) -> dict[str, Any]:
        row = self.db.one(
            """SELECT o.id AS story_object_id,o.project_id,o.object_type,o.stable_key,o.current_revision_id,
                      r.id AS revision_id,r.revision_number,r.parent_revision_id,r.payload_json,
                      r.source_refs_json,r.truth_status,r.confidence,r.derived_by,r.actor_id,r.created_at
               FROM story_object_revisions r JOIN story_objects o ON o.id=r.story_object_id
               WHERE r.id=? AND o.project_id=?""",
            (revision_id, project_id),
        )
        if row is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_unknown",
                "legacy Story Object revision was not found",
                status=404,
                details={"revisionId": revision_id},
            )
        if row["truth_status"] != "heuristic-inference" or row["derived_by"] not in HEURISTIC_DERIVERS:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_not_legacy_heuristic",
                "only explicitly labeled legacy heuristic Story Object revisions can be migrated",
                details={"revisionId": revision_id},
            )
        if row["object_type"] not in STORY_KIND_COMPATIBILITY:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_not_supported",
                "legacy Story Object type has no closed semantic migration mapping",
                details={"objectType": row["object_type"]},
            )
        if require_current and row["current_revision_id"] != row["revision_id"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_stale",
                "legacy Story Object revision is no longer the current revision",
                details={"revisionId": revision_id, "currentRevisionId": row["current_revision_id"]},
            )
        payload = json_load(row["payload_json"], None)
        refs = json_load(row["source_refs_json"], None)
        if not isinstance(payload, Mapping) or not isinstance(refs, list):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_invalid",
                "legacy Story Object revision payload or source references are malformed",
            )
        versions: set[str] = set()
        resolved_refs = []
        for index, raw_ref in enumerate(refs):
            if not isinstance(raw_ref, Mapping):
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_invalid",
                    "legacy Story Object source reference is malformed",
                )
            ref = dict(raw_ref)
            version_id = ref.get("manuscriptVersionId")
            chunk_id = ref.get("chunkId")
            chunk = None
            if chunk_id:
                chunk = self.db.one(
                    "SELECT manuscript_version_id,content_digest FROM chunks WHERE id=?",
                    (chunk_id,),
                )
                if chunk is None:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_source_stale",
                        "legacy Story Object source chunk is missing",
                        details={"revisionId": revision_id, "sourceRefIndex": index},
                    )
                if version_id and version_id != chunk["manuscript_version_id"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_source_invalid",
                        "legacy Story Object source reference conflicts with its chunk",
                    )
                version_id = chunk["manuscript_version_id"]
                if ref.get("contentDigest") and ref["contentDigest"] != chunk["content_digest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_source_stale",
                        "legacy Story Object source chunk digest changed",
                    )
            if version_id:
                versions.add(str(version_id))
            resolved_refs.append(
                {
                    "sourceRefIndex": index,
                    "manuscriptVersionId": version_id,
                    "chunkId": chunk_id,
                    "chunkDigest": chunk["content_digest"] if chunk else ref.get("contentDigest"),
                    "originalRefDigest": _digest(ref),
                }
            )
        if versions != {head["manuscriptVersionId"]}:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_stale",
                "legacy Story Object revision is not bound only to the current accepted head",
                details={"revisionId": revision_id, "sourceVersionIds": sorted(versions)},
            )
        snapshot = {
            "sourceKind": SOURCE_KINDS["story-object"],
            "projectId": row["project_id"],
            "storyObjectId": row["story_object_id"],
            "storyObjectType": row["object_type"],
            "stableKey": row["stable_key"],
            "revisionId": row["revision_id"],
            "revisionNumber": int(row["revision_number"]),
            "parentRevisionId": row["parent_revision_id"],
            "payload": dict(payload),
            "sourceRefs": _copy(refs),
            "resolvedSourceBindings": resolved_refs,
            "truthStatus": row["truth_status"],
            "truthLabel": "legacy-heuristic-preserved",
            "confidence": row["confidence"],
            "derivedBy": row["derived_by"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }
        snapshot["recordDigest"] = _sealed(snapshot)
        return snapshot

    def _answer_source_snapshot(
        self,
        project_id: str,
        answer_id: str,
        head: Mapping[str, Any],
        *,
        require_current: bool,
    ) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM wisdom_answers WHERE id=? AND project_id=?",
            (answer_id, project_id),
        )
        if row is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_unknown",
                "legacy Wisdom answer was not found",
                status=404,
                details={"answerId": answer_id},
            )
        if row["truth_status"] != "heuristic-inference":
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_not_legacy_heuristic",
                "only explicitly labeled legacy heuristic Wisdom answers can be migrated",
                details={"answerId": answer_id},
            )
        if require_current:
            newer = self.db.one(
                "SELECT id FROM wisdom_answers WHERE supersedes_answer_id=?",
                (answer_id,),
            )
            if newer is not None:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_stale",
                    "legacy Wisdom answer has already been superseded in its source ledger",
                    details={"answerId": answer_id, "newerAnswerId": newer["id"]},
                )
        if row["target_id"] != head["manuscriptVersionId"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_stale",
                "legacy Wisdom answer is not bound to the current accepted head",
                details={"answerId": answer_id, "targetId": row["target_id"]},
            )
        evidence = json_load(row["evidence_json"], None)
        if not isinstance(evidence, list):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_source_invalid",
                "legacy Wisdom answer evidence is malformed",
            )
        resolved_evidence = []
        for index, raw_evidence in enumerate(evidence):
            if not isinstance(raw_evidence, Mapping):
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_invalid",
                    "legacy Wisdom answer evidence entry is malformed",
                )
            chunk_id = raw_evidence.get("chunkId")
            if not isinstance(chunk_id, str) or not chunk_id:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_invalid",
                    "legacy Wisdom answer evidence lacks its source chunk identity",
                    details={"answerId": answer_id, "evidenceIndex": index},
                )
            chunk = self.db.one(
                "SELECT manuscript_version_id,content_digest FROM chunks WHERE id=?",
                (chunk_id,),
            )
            if chunk is None or chunk["manuscript_version_id"] != head["manuscriptVersionId"]:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_stale",
                    "legacy Wisdom answer evidence is not bound to the current accepted head",
                    details={"answerId": answer_id, "evidenceIndex": index},
                )
            if raw_evidence.get("contentDigest") != chunk["content_digest"]:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_source_stale",
                    "legacy Wisdom answer evidence chunk digest changed",
                    details={"answerId": answer_id, "evidenceIndex": index},
                )
            resolved_evidence.append(
                {
                    "evidenceIndex": index,
                    "chunkId": chunk_id,
                    "chunkDigest": chunk["content_digest"],
                    "manuscriptVersionId": chunk["manuscript_version_id"],
                    "originalEvidenceDigest": _digest(dict(raw_evidence)),
                }
            )
        card_binding = self._card_binding(row["card_id"])
        snapshot = {
            "sourceKind": SOURCE_KINDS["card-answer"],
            "answerId": row["id"],
            "projectId": row["project_id"],
            "cardId": row["card_id"],
            "targetManuscriptVersionId": row["target_id"],
            "answerText": row["answer_text"],
            "evidence": evidence,
            "resolvedEvidenceBindings": resolved_evidence,
            "confidence": row["confidence"],
            "truthStatus": row["truth_status"],
            "truthLabel": "legacy-tag-match-heuristic-preserved",
            "runId": row["run_id"],
            "supersedesAnswerId": row["supersedes_answer_id"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "legacyCardRevisionBinding": "not-recorded-at-creation",
            "migrationCardBinding": card_binding,
        }
        snapshot["recordDigest"] = _sealed(snapshot)
        return snapshot

    def _current_review_decision(self, candidate_revision_id: str) -> dict[str, Any]:
        rows = self.db.all(
            """SELECT d.* FROM semantic_distillation_review_decisions d
               WHERE d.candidate_revision_id=?
                 AND NOT EXISTS(
                   SELECT 1 FROM semantic_distillation_review_decisions newer
                   WHERE newer.supersedes_decision_id=d.id
                 )""",
            (candidate_revision_id,),
        )
        if len(rows) != 1:
            code = (
                "heuristic_semantic_migration_target_unreviewed"
                if not rows
                else "heuristic_semantic_migration_mapping_ambiguous"
            )
            raise HeuristicSemanticMigrationError(
                code,
                "semantic candidate must have exactly one current human review decision",
                details={"candidateRevisionId": candidate_revision_id, "decisionTailCount": len(rows)},
            )
        row = rows[0]
        if row["decision"] != "confirm-candidate":
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_not_confirmed",
                "semantic Story Object successor must be a human-confirmed provider candidate",
                details={"candidateRevisionId": candidate_revision_id, "decision": row["decision"]},
            )
        if not isinstance(row["actor_id"], str) or not row["actor_id"].startswith("human:"):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_unreviewed",
                "semantic candidate confirmation must be attributed to a human actor",
                details={"candidateRevisionId": candidate_revision_id},
            )
        snapshot = {
            "decisionId": row["id"],
            "decision": row["decision"],
            "rationale": row["rationale"],
            "supersedesDecisionId": row["supersedes_decision_id"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }
        snapshot["recordDigest"] = _sealed(snapshot)
        return snapshot

    def _story_target_snapshot(
        self,
        project_id: str,
        revision_id: str,
        head: Mapping[str, Any],
    ) -> dict[str, Any]:
        row = self.db.one(
            """SELECT c.*,b.request_id,b.request_digest,b.provider_id,b.provider_version,
                      b.model_id,b.model_version,b.adapter_id,b.adapter_version,b.prompt_id,b.prompt_version,
                      b.payload_json AS batch_payload_json,b.payload_digest AS batch_payload_digest,
                      b.actor_id AS batch_actor_id,b.created_at AS batch_created_at
               FROM semantic_distillation_candidates c
               JOIN semantic_distillation_batches b ON b.id=c.batch_id
               WHERE c.revision_id=? AND c.project_id=?""",
            (revision_id, project_id),
        )
        if row is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_unknown",
                "provider semantic candidate revision was not found",
                status=404,
                details={"revisionId": revision_id},
            )
        if row["manuscript_version_id"] != head["manuscriptVersionId"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_stale",
                "provider semantic candidate is not bound to the current accepted head",
                details={"revisionId": revision_id},
            )
        supported_semantic_kinds = {
            kind for kinds in STORY_KIND_COMPATIBILITY.values() for kind in kinds
        }
        if row["semantic_kind"] not in supported_semantic_kinds:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_not_supported",
                "provider semantic candidate kind has no closed legacy Story mapping",
                details={"revisionId": revision_id, "semanticKind": row["semantic_kind"]},
            )
        payload = json_load(row["payload_json"], None)
        batch_payload = json_load(row["batch_payload_json"], None)
        if not isinstance(payload, Mapping) or _digest(payload) != row["payload_digest"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "provider semantic candidate failed immutable payload replay",
            )
        if not isinstance(batch_payload, Mapping) or _digest(batch_payload) != row["batch_payload_digest"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "provider semantic candidate batch failed immutable payload replay",
            )
        cache_key = (row["batch_id"], row["batch_payload_digest"])
        checked_batch = self._distillation_batch_cache.get(cache_key)
        if checked_batch is None:
            request = batch_payload.get("inputs", {}).get("request", {})
            source_text = request.get("source", {}).get("text") if isinstance(request, Mapping) else None
            if not isinstance(source_text, str):
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_target_invalid",
                    "provider semantic candidate lacks its sealed source text",
                )
            try:
                checked_batch = validate_distillation_batch(batch_payload, source_text)
            except SemanticDistillationError as error:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_target_invalid",
                    "provider semantic candidate batch failed deterministic contract replay",
                    details={"semanticDistillationCode": error.code},
                ) from error
            self._distillation_batch_cache[cache_key] = checked_batch
        request = checked_batch["inputs"]["request"]
        unit = request["unit"]
        if (
            unit["projectId"] != project_id
            or unit["manuscriptVersionId"] != head["manuscriptVersionId"]
            or unit["manuscriptDigest"] != head["manuscriptDigest"]
            or request["requestId"] != row["request_id"]
            or request["requestDigest"] != row["request_digest"]
        ):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_stale",
                "provider semantic candidate request provenance does not bind the current exact head",
            )
        sealed_candidates = [
            candidate
            for candidate in checked_batch["candidateLayer"]["candidates"]
            if candidate.get("revisionId") == revision_id
        ]
        if len(sealed_candidates) != 1 or sealed_candidates[0] != payload:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "provider semantic candidate row does not match its sealed batch candidate",
            )
        execution = request["execution"]
        invocation_id = execution.get("invocationId")
        if not isinstance(invocation_id, str) or not invocation_id:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "provider semantic candidate lacks a sealed invocation identity",
            )
        review = self._current_review_decision(revision_id)
        snapshot = {
            "targetKind": TARGET_KINDS["story-object"],
            "projectId": row["project_id"],
            "candidateId": row["candidate_id"],
            "candidateRevisionId": row["revision_id"],
            "batchId": row["batch_id"],
            "manuscriptVersionId": row["manuscript_version_id"],
            "hierarchyUnitId": row["hierarchy_unit_id"],
            "candidateKey": row["candidate_key"],
            "semanticKind": row["semantic_kind"],
            "evidenceStatus": row["evidence_status"],
            "confidence": row["confidence"],
            "payload": dict(payload),
            "payloadDigest": row["payload_digest"],
            "humanReview": review,
            "providerBinding": {
                "invocationId": invocation_id,
                "requestId": row["request_id"],
                "requestDigest": row["request_digest"],
                "providerId": row["provider_id"],
                "providerVersion": row["provider_version"],
                "modelId": row["model_id"],
                "modelVersion": row["model_version"],
                "adapterId": row["adapter_id"],
                "adapterVersion": row["adapter_version"],
                "promptId": row["prompt_id"],
                "promptVersion": row["prompt_version"],
                "batchPayloadDigest": row["batch_payload_digest"],
                "batchActorId": row["batch_actor_id"],
                "batchCreatedAt": row["batch_created_at"],
            },
            "truthStatus": "provider-inference-confirmed-candidate-not-canon",
            "truthLabel": "provider-semantic-successor",
            "createdAt": row["created_at"],
        }
        snapshot["recordDigest"] = _sealed(snapshot)
        return snapshot

    @staticmethod
    def _required_provider_fields(execution: Mapping[str, Any]) -> bool:
        return all(
            isinstance(execution.get(field), str) and bool(execution.get(field))
            for field in (
                "providerId",
                "providerVersion",
                "modelId",
                "modelVersion",
                "adapterId",
                "adapterVersion",
            )
        )

    def _answer_target_snapshot(
        self,
        project_id: str,
        revision_id: str,
        head: Mapping[str, Any],
    ) -> dict[str, Any]:
        row = self.db.one(
            """SELECT r.*,a.project_id,a.assertion_type,a.current_revision_id,b.payload_digest AS batch_digest,
                      b.actor_id AS batch_actor_id,b.created_at AS batch_created_at,b.run_id AS batch_run_id
               FROM semantic_assertion_revisions r
               JOIN semantic_assertions a ON a.id=r.semantic_id
               JOIN semantic_batches b ON b.id=r.batch_id
               WHERE r.id=? AND a.project_id=?""",
            (revision_id, project_id),
        )
        if row is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_unknown",
                "provider semantic Card-answer revision was not found",
                status=404,
                details={"revisionId": revision_id},
            )
        if row["assertion_type"] != "card-answer" or row["truth_status"] != "provider-inference":
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic target is not a provider-inference Card answer",
            )
        if row["current_revision_id"] != row["id"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_stale",
                "semantic Card answer is no longer its assertion's current revision",
                details={"revisionId": revision_id, "currentRevisionId": row["current_revision_id"]},
            )
        if row["manuscript_version_id"] != head["manuscriptVersionId"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_stale",
                "semantic Card answer is not bound to the current accepted head",
            )
        payload = json_load(row["payload_json"], None)
        if not isinstance(payload, Mapping) or _digest(payload) != row["payload_digest"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer failed immutable payload replay",
            )
        try:
            validate_semantic_batch(
                {
                    "schemaVersion": "hapa.semantic-output-batch.v1",
                    "batchId": row["batch_id"],
                    "projectId": row["project_id"],
                    "manuscriptVersionId": row["manuscript_version_id"],
                    "runId": row["batch_run_id"],
                    "assertions": [dict(payload)],
                }
            )
        except SemanticContractError as error:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer failed its closed provider assertion contract",
                details={"semanticContractCode": error.code},
            ) from error
        details = payload.get("details")
        provenance = payload.get("providerProvenance")
        if not isinstance(details, Mapping) or details.get("kind") != "card-answer":
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer details are missing",
            )
        if not isinstance(provenance, Mapping):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer provider provenance is missing",
            )
        base = provenance.get("baseState")
        execution = provenance.get("executionProvenance")
        if not isinstance(base, Mapping) or not isinstance(execution, Mapping):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer provider provenance is incomplete",
            )
        if (
            base.get("projectId") != project_id
            or base.get("baseVersionId") != head["manuscriptVersionId"]
            or base.get("acceptedHeadDigest") != head["manuscriptDigest"]
            or provenance.get("invocationId") != row["provider_invocation_id"]
            or not self._required_provider_fields(execution)
        ):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_stale",
                "semantic Card answer provider/head provenance is stale or incomplete",
            )
        card_id = details.get("cardId")
        card_revision_id = details.get("cardRevisionId")
        if not isinstance(card_id, str) or not isinstance(card_revision_id, str):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_target_invalid",
                "semantic Card answer lacks exact Card revision provenance",
            )
        card_binding = self._card_binding(card_id)
        if card_binding["cardRevisionId"] != card_revision_id:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_card_stale",
                "semantic Card answer does not bind the current Card revision",
                details={
                    "cardId": card_id,
                    "targetCardRevisionId": card_revision_id,
                    "currentCardRevisionId": card_binding["cardRevisionId"],
                },
            )
        snapshot = {
            "targetKind": TARGET_KINDS["card-answer"],
            "projectId": row["project_id"],
            "semanticAssertionId": row["semantic_id"],
            "semanticRevisionId": row["id"],
            "revisionNumber": int(row["revision_number"]),
            "parentRevisionId": row["parent_revision_id"],
            "batchId": row["batch_id"],
            "batchDigest": row["batch_digest"],
            "manuscriptVersionId": row["manuscript_version_id"],
            "payload": dict(payload),
            "payloadDigest": row["payload_digest"],
            "truthStatus": row["truth_status"],
            "truthLabel": "provider-semantic-successor",
            "confidence": row["confidence"],
            "providerInvocationId": row["provider_invocation_id"],
            "providerProvenance": dict(provenance),
            "cardBinding": card_binding,
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "batchActorId": row["batch_actor_id"],
            "batchCreatedAt": row["batch_created_at"],
        }
        snapshot["recordDigest"] = _sealed(snapshot)
        return snapshot

    def _source_snapshot(
        self,
        project_id: str,
        mapping_kind: str,
        record_id: str,
        head: Mapping[str, Any],
        *,
        require_current: bool,
    ) -> dict[str, Any]:
        if mapping_kind == "story-object":
            return self._story_source_snapshot(
                project_id, record_id, head, require_current=require_current
            )
        return self._answer_source_snapshot(
            project_id, record_id, head, require_current=require_current
        )

    def _target_snapshot(
        self,
        project_id: str,
        mapping_kind: str,
        record_id: str,
        head: Mapping[str, Any],
    ) -> dict[str, Any]:
        if mapping_kind == "story-object":
            return self._story_target_snapshot(project_id, record_id, head)
        return self._answer_target_snapshot(project_id, record_id, head)

    @staticmethod
    def _assert_compatible(
        mapping_kind: str,
        source: Mapping[str, Any],
        target: Mapping[str, Any],
    ) -> None:
        if mapping_kind == "story-object":
            allowed = STORY_KIND_COMPATIBILITY.get(str(source.get("storyObjectType")), set())
            if target.get("semanticKind") not in allowed:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_mapping_incompatible",
                    "legacy Story Object and provider semantic kind are not compatible",
                    details={
                        "storyObjectType": source.get("storyObjectType"),
                        "semanticKind": target.get("semanticKind"),
                    },
                )
            return
        if source.get("cardId") != target.get("cardBinding", {}).get("cardId"):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_mapping_incompatible",
                "legacy and semantic Card answers must bind the same exact Card",
                details={
                    "sourceCardId": source.get("cardId"),
                    "targetCardId": target.get("cardBinding", {}).get("cardId"),
                },
            )
        if source.get("migrationCardBinding", {}).get("recordDigest") != target.get("cardBinding", {}).get("recordDigest"):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_card_stale",
                "legacy migration binding and semantic answer do not bind the same current Card revision",
            )

    @staticmethod
    def _mapping_record(
        request: Mapping[str, Any],
        source: Mapping[str, Any],
        target: Mapping[str, Any],
        head: Mapping[str, Any],
    ) -> dict[str, Any]:
        provenance = {
            "headBinding": _copy(dict(head)),
            "sourceKind": source["sourceKind"],
            "targetKind": target["targetKind"],
            "sourceTruthLabel": source["truthLabel"],
            "targetTruthLabel": target["truthLabel"],
            "cardBinding": _copy(target.get("cardBinding")),
            "providerBinding": _copy(
                target.get("providerBinding") or target.get("providerProvenance")
            ),
        }
        mapping = {
            "mappingId": request["mappingId"],
            "mappingKind": request["mappingKind"],
            "sourceRecordId": request["sourceRecordId"],
            "sourceRecordDigest": source["recordDigest"],
            "targetRecordId": request["targetRecordId"],
            "targetRecordDigest": target["recordDigest"],
            "source": _copy(dict(source)),
            "target": _copy(dict(target)),
            "provenance": provenance,
            "truthStatus": "provider-semantic-supersession-not-canon",
            "legacyRecovery": "retained-exactly",
        }
        mapping["mappingDigest"] = _sealed(mapping, "mappingDigest")
        return mapping

    def _active_mapping_rows(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            """SELECT i.*,r.revision_id AS active_revision_id,r.record_digest AS active_revision_digest
               FROM heuristic_semantic_migration_items i
               JOIN heuristic_semantic_migration_revisions r ON r.migration_id=i.migration_id
               WHERE i.project_id=? AND r.revision_number=(
                 SELECT MAX(r2.revision_number) FROM heuristic_semantic_migration_revisions r2
                 WHERE r2.migration_id=i.migration_id
               ) AND r.active=1
               ORDER BY i.sequence""",
            (project_id,),
        )

    def _assert_no_active_ambiguity(
        self,
        project_id: str,
        mappings: Sequence[Mapping[str, Any]],
        *,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        cx = connection or self.db.connection
        active = [
            dict(row)
            for row in cx.execute(
                """SELECT i.mapping_kind,i.source_record_id,i.target_record_id,i.migration_id
                   FROM heuristic_semantic_migration_items i
                   JOIN heuristic_semantic_migration_revisions r ON r.migration_id=i.migration_id
                   WHERE i.project_id=? AND r.revision_number=(
                     SELECT MAX(r2.revision_number) FROM heuristic_semantic_migration_revisions r2
                     WHERE r2.migration_id=i.migration_id
                   ) AND r.active=1""",
                (project_id,),
            ).fetchall()
        ]
        active_sources = {(row["mapping_kind"], row["source_record_id"]): row for row in active}
        active_targets = {(row["mapping_kind"], row["target_record_id"]): row for row in active}
        conflicts = []
        for mapping in mappings:
            source_key = (mapping["mappingKind"], mapping["sourceRecordId"])
            target_key = (mapping["mappingKind"], mapping["targetRecordId"])
            if source_key in active_sources:
                conflicts.append(
                    {
                        "reason": "legacy-source-already-has-active-successor",
                        "mappingId": mapping["mappingId"],
                        "activeMigrationId": active_sources[source_key]["migration_id"],
                    }
                )
            if target_key in active_targets:
                conflicts.append(
                    {
                        "reason": "semantic-target-already-has-active-legacy-source",
                        "mappingId": mapping["mappingId"],
                        "activeMigrationId": active_targets[target_key]["migration_id"],
                    }
                )
        if conflicts:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_mapping_ambiguous",
                "an active mapping already claims one of these exact source or target revisions",
                details={"conflicts": conflicts},
            )

    def template(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        head = self._head_binding(project_id)
        active_rows = self._active_mapping_rows(project_id)
        active_sources = {(row["mapping_kind"], row["source_record_id"]) for row in active_rows}
        active_targets = {(row["mapping_kind"], row["target_record_id"]) for row in active_rows}

        sources: list[dict[str, Any]] = []
        source_diagnostics: list[dict[str, Any]] = []
        story_rows = self.db.all(
            """SELECT r.id FROM story_object_revisions r JOIN story_objects o ON o.id=r.story_object_id
               WHERE o.project_id=? AND o.current_revision_id=r.id AND r.truth_status='heuristic-inference'
               ORDER BY o.object_type,o.stable_key""",
            (project_id,),
        )
        for row in story_rows:
            try:
                source = self._story_source_snapshot(
                    project_id, row["id"], head, require_current=True
                )
                source["mappingKind"] = "story-object"
                source["compatibleSemanticKinds"] = sorted(
                    STORY_KIND_COMPATIBILITY[source["storyObjectType"]]
                )
                source["mappingStatus"] = (
                    "active-provider-successor"
                    if ("story-object", row["id"]) in active_sources
                    else "eligible-unmapped-legacy"
                )
                sources.append(source)
            except HeuristicSemanticMigrationError as error:
                source_diagnostics.append(
                    {"mappingKind": "story-object", "sourceRecordId": row["id"], "code": error.code}
                )
        answer_rows = self.db.all(
            """SELECT a.id FROM wisdom_answers a
               WHERE a.project_id=? AND a.truth_status='heuristic-inference'
                 AND NOT EXISTS(SELECT 1 FROM wisdom_answers newer WHERE newer.supersedes_answer_id=a.id)
               ORDER BY a.card_id""",
            (project_id,),
        )
        for row in answer_rows:
            try:
                source = self._answer_source_snapshot(
                    project_id, row["id"], head, require_current=True
                )
                source["mappingKind"] = "card-answer"
                source["mappingStatus"] = (
                    "active-provider-successor"
                    if ("card-answer", row["id"]) in active_sources
                    else "eligible-unmapped-legacy"
                )
                sources.append(source)
            except HeuristicSemanticMigrationError as error:
                source_diagnostics.append(
                    {"mappingKind": "card-answer", "sourceRecordId": row["id"], "code": error.code}
                )

        targets: list[dict[str, Any]] = []
        target_diagnostics: list[dict[str, Any]] = []
        semantic_rows = self.db.all(
            "SELECT revision_id FROM semantic_distillation_candidates WHERE project_id=? AND manuscript_version_id=? ORDER BY created_at,revision_id",
            (project_id, head["manuscriptVersionId"]),
        )
        for row in semantic_rows:
            try:
                target = self._story_target_snapshot(project_id, row["revision_id"], head)
                target["mappingKind"] = "story-object"
                target["mappingStatus"] = (
                    "active-legacy-source"
                    if ("story-object", row["revision_id"]) in active_targets
                    else "eligible-unmapped-provider-semantic"
                )
                targets.append(target)
            except HeuristicSemanticMigrationError as error:
                target_diagnostics.append(
                    {"mappingKind": "story-object", "targetRecordId": row["revision_id"], "code": error.code}
                )
        card_rows = self.db.all(
            """SELECT r.id FROM semantic_assertion_revisions r
               JOIN semantic_assertions a ON a.id=r.semantic_id
               WHERE a.project_id=? AND a.assertion_type='card-answer'
                 AND a.current_revision_id=r.id AND r.manuscript_version_id=?
               ORDER BY r.id""",
            (project_id, head["manuscriptVersionId"]),
        )
        for row in card_rows:
            try:
                target = self._answer_target_snapshot(project_id, row["id"], head)
                target["mappingKind"] = "card-answer"
                target["mappingStatus"] = (
                    "active-legacy-source"
                    if ("card-answer", row["id"]) in active_targets
                    else "eligible-unmapped-provider-semantic"
                )
                targets.append(target)
            except HeuristicSemanticMigrationError as error:
                target_diagnostics.append(
                    {"mappingKind": "card-answer", "targetRecordId": row["id"], "code": error.code}
                )
        return {
            "schemaVersion": TEMPLATE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "expectedHead": head,
            "legacySources": sources,
            "semanticTargets": targets,
            "diagnostics": {
                "legacySources": source_diagnostics,
                "semanticTargets": target_diagnostics,
                "failClosedCount": len(source_diagnostics) + len(target_diagnostics),
            },
            "compatibility": {
                "storyObjectKinds": {
                    key: sorted(value) for key, value in STORY_KIND_COMPATIBILITY.items()
                },
                "cardAnswerRule": "exact-same-current-Card-revision",
                "automaticTextMatchingPerformed": False,
                "humanMappingRequired": True,
            },
            "truthLabels": {
                "legacy": "legacy-heuristic-preserved",
                "provider": "provider-semantic-successor",
                "active": "superseded-in-mixed-projection-but-recoverable",
                "rolledBack": "legacy-restored-as-preferred-provider-history-retained",
            },
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def apply(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        actor_id = _identifier(actor_id, "actorId")
        if not actor_id.startswith("human:"):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_authority_invalid",
                "an explicit migration mapping must be attributed to a human operator",
                status=403,
            )
        command = validate_migration_command(value)
        if command["action"] != "apply":
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "apply endpoint requires command.action=apply",
                status=400,
            )
        return self._append(project_id, command, actor_id)

    def rollback(
        self,
        project_id: str,
        migration_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        migration_id = _identifier(migration_id, "migrationId")
        actor_id = _identifier(actor_id, "actorId")
        if not actor_id.startswith("human:"):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_authority_invalid",
                "an explicit migration rollback must be attributed to a human operator",
                status=403,
            )
        command = validate_migration_command(value)
        if command["action"] != "rollback" or command["migrationId"] != migration_id:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_contract_invalid",
                "rollback endpoint and command migration identity must match",
                status=400,
            )
        return self._append(project_id, command, actor_id)

    def _idempotent_existing(
        self,
        project_id: str,
        command: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        row = self.db.one(
            """SELECT * FROM heuristic_semantic_migration_revisions
               WHERE revision_id=? OR (project_id=? AND request_id=?) OR (project_id=? AND idempotency_key=?)""",
            (
                command["revisionId"],
                project_id,
                command["requestId"],
                project_id,
                command["idempotencyKey"],
            ),
        )
        if row is None:
            return None
        if row["project_id"] != project_id or row["command_digest"] != _digest(command):
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_idempotency_conflict",
                "revision, request, or idempotency identity is bound to different inputs",
            )
        record = json_load(row["record_json"], {})
        if not isinstance(record, Mapping) or _sealed(record) != row["record_digest"]:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_store_invalid",
                "idempotent migration revision failed sealed replay",
            )
        return {
            "revision": dict(record),
            "idempotentReplay": True,
            "migrationLedgerMutationPerformed": False,
            **_copy(AUTHORITY),
        }

    def _append(
        self,
        project_id: str,
        command: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        existing = self._idempotent_existing(project_id, command)
        if existing is not None:
            return existing
        head = self._head_binding(project_id)
        self._assert_expected_head(command["expectedHead"], head)
        run = self.db.one(
            "SELECT * FROM heuristic_semantic_migrations WHERE migration_id=?",
            (command["migrationId"],),
        )
        latest = None
        mappings: list[dict[str, Any]] = []
        if command["action"] == "apply":
            if run is not None:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_idempotency_conflict",
                    "migration identity already exists",
                )
            self._assert_no_active_ambiguity(project_id, command["mappings"])
            for requested in command["mappings"]:
                source = self._source_snapshot(
                    project_id,
                    requested["mappingKind"],
                    requested["sourceRecordId"],
                    head,
                    require_current=True,
                )
                target = self._target_snapshot(
                    project_id,
                    requested["mappingKind"],
                    requested["targetRecordId"],
                    head,
                )
                if source["recordDigest"] != requested["sourceRecordDigest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_source_stale",
                        "legacy source digest changed since template inspection",
                        details={"mappingId": requested["mappingId"]},
                    )
                if target["recordDigest"] != requested["targetRecordDigest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_target_stale",
                        "semantic target digest changed since template inspection",
                        details={"mappingId": requested["mappingId"]},
                    )
                self._assert_compatible(requested["mappingKind"], source, target)
                mappings.append(self._mapping_record(requested, source, target, head))
            revision_number = 1
            active = True
        else:
            if run is None or run["project_id"] != project_id:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_unknown",
                    "migration was not found",
                    status=404,
                )
            latest = self.db.one(
                """SELECT * FROM heuristic_semantic_migration_revisions
                   WHERE migration_id=? ORDER BY revision_number DESC LIMIT 1""",
                (command["migrationId"],),
            )
            if latest is None:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_store_invalid",
                    "migration has no root revision",
                )
            if not bool(latest["active"]):
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_already_rolled_back",
                    "migration is already rolled back; exact command retry must reuse its idempotency identity",
                )
            if (
                command["expectedParentRevisionId"] != latest["revision_id"]
                or command["expectedParentRevisionDigest"] != latest["record_digest"]
            ):
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_parent_stale",
                    "migration revision tail changed",
                )
            revision_number = int(latest["revision_number"]) + 1
            active = False
        created_at = utc_now()
        record = {
            "schemaVersion": REVISION_VERSION,
            "storeVersion": STORE_VERSION,
            "migrationId": command["migrationId"],
            "revisionId": command["revisionId"],
            "projectId": project_id,
            "revisionNumber": revision_number,
            "parentRevisionId": latest["revision_id"] if latest else None,
            "parentRevisionDigest": latest["record_digest"] if latest else None,
            "action": command["action"],
            "state": "active-provider-semantic-supersession" if active else "rolled-back-legacy-preferred",
            "requestId": command["requestId"],
            "commandDigest": _digest(command),
            "headBinding": head,
            "mappingCount": len(mappings) if mappings else int(
                self.db.connection.execute(
                    "SELECT COUNT(*) FROM heuristic_semantic_migration_items WHERE migration_id=?",
                    (command["migrationId"],),
                ).fetchone()[0]
            ),
            "mappings": [
                {
                    key: _copy(mapping[key])
                    for key in (
                        "mappingId",
                        "mappingKind",
                        "sourceRecordId",
                        "sourceRecordDigest",
                        "targetRecordId",
                        "targetRecordDigest",
                        "provenance",
                        "mappingDigest",
                        "truthStatus",
                        "legacyRecovery",
                    )
                }
                for mapping in mappings
            ],
            "rationale": command["rationale"],
            "actorId": actor_id,
            "legacyHistoryErased": False,
            "semanticHistoryErased": False,
            "authority": _copy(AUTHORITY),
            "createdAt": created_at,
            "truthBoundary": TRUTH_BOUNDARY,
        }
        record["recordDigest"] = _sealed(record)
        try:
            with self.db.transaction() as connection:
                transaction_head = self._head_binding(project_id)
                self._assert_expected_head(command["expectedHead"], transaction_head)
                if command["action"] == "apply":
                    self._assert_no_active_ambiguity(
                        project_id, command["mappings"], connection=connection
                    )
                    for requested in command["mappings"]:
                        live_source = self._source_snapshot(
                            project_id,
                            requested["mappingKind"],
                            requested["sourceRecordId"],
                            transaction_head,
                            require_current=True,
                        )
                        live_target = self._target_snapshot(
                            project_id,
                            requested["mappingKind"],
                            requested["targetRecordId"],
                            transaction_head,
                        )
                        if live_source["recordDigest"] != requested["sourceRecordDigest"]:
                            raise HeuristicSemanticMigrationError(
                                "heuristic_semantic_migration_source_stale",
                                "legacy source changed before the atomic append",
                            )
                        if live_target["recordDigest"] != requested["targetRecordDigest"]:
                            raise HeuristicSemanticMigrationError(
                                "heuristic_semantic_migration_target_stale",
                                "semantic target changed before the atomic append",
                            )
                        self._assert_compatible(
                            requested["mappingKind"], live_source, live_target
                        )
                    connection.execute(
                        "INSERT INTO heuristic_semantic_migrations(migration_id,project_id,created_at) VALUES(?,?,?)",
                        (command["migrationId"], project_id, created_at),
                    )
                    for mapping in mappings:
                        connection.execute(
                            """INSERT INTO heuristic_semantic_migration_items(
                               mapping_id,migration_id,project_id,mapping_kind,source_record_id,target_record_id,
                               source_snapshot_json,source_record_digest,target_snapshot_json,target_record_digest,
                               provenance_json,mapping_digest,created_at)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (
                                mapping["mappingId"],
                                command["migrationId"],
                                project_id,
                                mapping["mappingKind"],
                                mapping["sourceRecordId"],
                                mapping["targetRecordId"],
                                json_dump(mapping["source"]),
                                mapping["sourceRecordDigest"],
                                json_dump(mapping["target"]),
                                mapping["targetRecordDigest"],
                                json_dump(mapping["provenance"]),
                                mapping["mappingDigest"],
                                created_at,
                            ),
                        )
                connection.execute(
                    """INSERT INTO heuristic_semantic_migration_revisions(
                       revision_id,migration_id,project_id,revision_number,parent_revision_id,
                       parent_record_digest,action,request_id,idempotency_key,command_json,command_digest,
                       record_json,record_digest,active,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        command["revisionId"],
                        command["migrationId"],
                        project_id,
                        revision_number,
                        record["parentRevisionId"],
                        record["parentRevisionDigest"],
                        command["action"],
                        command["requestId"],
                        command["idempotencyKey"],
                        json_dump(command),
                        record["commandDigest"],
                        json_dump(record),
                        record["recordDigest"],
                        1 if active else 0,
                        actor_id,
                        created_at,
                    ),
                )
                self.db.append_event(
                    "heuristic-semantic-migration.applied"
                    if active
                    else "heuristic-semantic-migration.rolled-back",
                    "heuristic-semantic-migration",
                    command["migrationId"],
                    {
                        "projectId": project_id,
                        "revisionId": command["revisionId"],
                        "revisionNumber": revision_number,
                        "action": command["action"],
                        "state": record["state"],
                        "headBinding": head,
                        "mappingCount": record["mappingCount"],
                        "recordDigest": record["recordDigest"],
                        "legacyHistoryErased": False,
                        "semanticHistoryErased": False,
                        "acceptedHeadMutationPerformed": False,
                        "canonMutationPerformed": False,
                        "avatarParticipation": "not-invoked",
                    },
                    actor_id=actor_id,
                    correlation_id=command["migrationId"],
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_write_conflict",
                "migration append conflicted with another writer",
            ) from error
        return {
            "revision": record,
            "idempotentReplay": False,
            "migrationLedgerMutationPerformed": True,
            **_copy(AUTHORITY),
        }

    def _items(self, migration_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM heuristic_semantic_migration_items WHERE migration_id=? ORDER BY sequence",
            (migration_id,),
        )
        items = []
        for row in rows:
            items.append(
                {
                    "mappingId": row["mapping_id"],
                    "mappingKind": row["mapping_kind"],
                    "sourceRecordId": row["source_record_id"],
                    "sourceRecordDigest": row["source_record_digest"],
                    "targetRecordId": row["target_record_id"],
                    "targetRecordDigest": row["target_record_digest"],
                    "source": json_load(row["source_snapshot_json"], {}),
                    "target": json_load(row["target_snapshot_json"], {}),
                    "provenance": json_load(row["provenance_json"], {}),
                    "mappingDigest": row["mapping_digest"],
                    "createdAt": row["created_at"],
                }
            )
        return items

    def get(self, project_id: str, migration_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        migration_id = _identifier(migration_id, "migrationId")
        run = self.db.one(
            "SELECT * FROM heuristic_semantic_migrations WHERE project_id=? AND migration_id=?",
            (project_id, migration_id),
        )
        if run is None:
            return None
        rows = self.db.all(
            "SELECT * FROM heuristic_semantic_migration_revisions WHERE migration_id=? ORDER BY revision_number",
            (migration_id,),
        )
        if not rows:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_store_invalid",
                "migration has no revisions",
            )
        latest = json_load(rows[-1]["record_json"], {})
        items = self._items(migration_id)
        current_head = self._head_binding(project_id)
        history = [
            {
                "revisionId": row["revision_id"],
                "revisionNumber": int(row["revision_number"]),
                "action": row["action"],
                "state": "active-provider-semantic-supersession"
                if bool(row["active"])
                else "rolled-back-legacy-preferred",
                "recordDigest": row["record_digest"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            }
            for row in rows
        ]
        return {
            "schemaVersion": "hapa.heuristic-semantic-migration.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "migrationId": migration_id,
            "latestRevision": latest,
            "state": latest.get("state"),
            "active": bool(rows[-1]["active"]),
            "sourceStale": latest.get("headBinding") != current_head,
            "currentHead": current_head,
            "items": items,
            "history": history,
            "legacyHistoryRecoverable": True,
            "semanticHistoryRecoverable": True,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def list(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project(project_id)
        rows = self.db.all(
            """SELECT m.migration_id,m.created_at,r.revision_id,r.revision_number,r.action,r.active,
                      r.record_digest,r.record_json,r.created_at AS revision_created_at,
                      (SELECT COUNT(*) FROM heuristic_semantic_migration_items i
                       WHERE i.migration_id=m.migration_id) AS mapping_count
               FROM heuristic_semantic_migrations m
               JOIN heuristic_semantic_migration_revisions r ON r.migration_id=m.migration_id
               WHERE m.project_id=? AND r.revision_number=(
                 SELECT MAX(r2.revision_number) FROM heuristic_semantic_migration_revisions r2
                 WHERE r2.migration_id=m.migration_id
               ) ORDER BY m.sequence DESC""",
            (project_id,),
        )
        items = []
        for row in rows:
            record = json_load(row["record_json"], {})
            items.append(
                {
                    "migrationId": row["migration_id"],
                    "latestRevisionId": row["revision_id"],
                    "revisionNumber": int(row["revision_number"]),
                    "recordDigest": row["record_digest"],
                    "action": row["action"],
                    "state": record.get("state"),
                    "active": bool(row["active"]),
                    "mappingCount": int(row["mapping_count"]),
                    "headBinding": _copy(record.get("headBinding")),
                    "rationale": record.get("rationale", ""),
                    "createdAt": row["created_at"],
                    "latestRevisionAt": row["revision_created_at"],
                }
            )
        return {
            "schemaVersion": LIST_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "activeCount": sum(item["active"] for item in items),
            "rolledBackCount": sum(not item["active"] for item in items),
            "authority": _copy(AUTHORITY),
        }

    @staticmethod
    def _source_summary(source: Mapping[str, Any]) -> dict[str, Any]:
        if source.get("sourceKind") == SOURCE_KINDS["story-object"]:
            payload = source.get("payload", {})
            return {
                "label": payload.get("name") or payload.get("title") or source.get("stableKey"),
                "type": source.get("storyObjectType"),
                "statement": payload.get("summary") or payload.get("event") or payload.get("description") or "",
            }
        return {
            "label": source.get("cardId"),
            "type": "card-answer",
            "statement": source.get("answerText", ""),
        }

    @staticmethod
    def _target_summary(target: Mapping[str, Any]) -> dict[str, Any]:
        payload = target.get("payload", {})
        return {
            "label": target.get("candidateKey") or target.get("cardBinding", {}).get("cardId"),
            "type": target.get("semanticKind") or "card-answer",
            "statement": payload.get("statement") or payload.get("details", {}).get("answer") or "",
        }

    def projection(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        head = self._head_binding(project_id)
        template = self.template(project_id)
        active_rows = self._active_mapping_rows(project_id)
        active_by_source = {
            (row["mapping_kind"], row["source_record_id"]): row for row in active_rows
        }
        active_health: dict[tuple[str, str], dict[str, Any]] = {}
        for active in active_rows:
            key = (active["mapping_kind"], active["source_record_id"])
            try:
                live_source = self._source_snapshot(
                    project_id,
                    active["mapping_kind"],
                    active["source_record_id"],
                    head,
                    require_current=True,
                )
                live_target = self._target_snapshot(
                    project_id,
                    active["mapping_kind"],
                    active["target_record_id"],
                    head,
                )
                self._assert_compatible(active["mapping_kind"], live_source, live_target)
                if live_source["recordDigest"] != active["source_record_digest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_source_stale",
                        "active mapping source digest no longer matches",
                    )
                if live_target["recordDigest"] != active["target_record_digest"]:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_target_stale",
                        "active mapping target digest no longer matches",
                    )
                active_health[key] = {"healthy": True, "source": live_source, "target": live_target}
            except HeuristicSemanticMigrationError as error:
                active_health[key] = {"healthy": False, "code": error.code}
        rows = []
        seen_active_sources: set[tuple[str, str]] = set()
        for source in template["legacySources"]:
            key = (source["mappingKind"], source.get("revisionId") or source.get("answerId"))
            active = active_by_source.get(key)
            if active is None:
                rows.append(
                    {
                        "mappingKind": source["mappingKind"],
                        "sourceRecordId": key[1],
                        "sourceRecordDigest": source["recordDigest"],
                        "legacyTruthLabel": source["truthLabel"],
                        "projectionState": "legacy-unmigrated",
                        "preferredRecord": "legacy",
                        "legacyRecoverable": True,
                        "sourceSummary": self._source_summary(source),
                        "target": None,
                        "migrationId": None,
                    }
                )
                continue
            seen_active_sources.add(key)
            target = json_load(active["target_snapshot_json"], {})
            health = active_health[key]
            if not health["healthy"]:
                rows.append(
                    {
                        "mappingKind": source["mappingKind"],
                        "sourceRecordId": key[1],
                        "sourceRecordDigest": active["source_record_digest"],
                        "legacyTruthLabel": source["truthLabel"],
                        "projectionState": "stale-active-mapping-fail-closed",
                        "preferredRecord": "none-pending-explicit-remigration-or-rollback",
                        "legacyRecoverable": True,
                        "sourceSummary": self._source_summary(source),
                        "target": {
                            "targetRecordId": active["target_record_id"],
                            "targetRecordDigest": active["target_record_digest"],
                            "truthLabel": target.get("truthLabel"),
                            "summary": self._target_summary(target),
                        },
                        "migrationId": active["migration_id"],
                        "migrationRevisionId": active["active_revision_id"],
                        "migrationRevisionDigest": active["active_revision_digest"],
                        "failClosedCode": health["code"],
                    }
                )
                continue
            rows.append(
                {
                    "mappingKind": source["mappingKind"],
                    "sourceRecordId": key[1],
                    "sourceRecordDigest": source["recordDigest"],
                    "legacyTruthLabel": source["truthLabel"],
                    "projectionState": "provider-semantic-successor-active",
                    "preferredRecord": "provider-semantic",
                    "legacyRecoverable": True,
                    "sourceSummary": self._source_summary(source),
                    "target": {
                        "targetRecordId": active["target_record_id"],
                        "targetRecordDigest": active["target_record_digest"],
                        "truthLabel": target.get("truthLabel"),
                        "summary": self._target_summary(target),
                    },
                    "migrationId": active["migration_id"],
                    "migrationRevisionId": active["active_revision_id"],
                    "migrationRevisionDigest": active["active_revision_digest"],
                }
            )
        for key, active in active_by_source.items():
            if key in seen_active_sources:
                continue
            source = json_load(active["source_snapshot_json"], {})
            target = json_load(active["target_snapshot_json"], {})
            health = active_health[key]
            rows.append(
                {
                    "mappingKind": active["mapping_kind"],
                    "sourceRecordId": active["source_record_id"],
                    "sourceRecordDigest": active["source_record_digest"],
                    "legacyTruthLabel": source.get("truthLabel", "legacy-heuristic-preserved"),
                    "projectionState": "stale-active-mapping-fail-closed",
                    "preferredRecord": "none-pending-explicit-remigration-or-rollback",
                    "legacyRecoverable": True,
                    "sourceSummary": self._source_summary(source),
                    "target": {
                        "targetRecordId": active["target_record_id"],
                        "targetRecordDigest": active["target_record_digest"],
                        "truthLabel": target.get("truthLabel"),
                        "summary": self._target_summary(target),
                    },
                    "migrationId": active["migration_id"],
                    "migrationRevisionId": active["active_revision_id"],
                    "migrationRevisionDigest": active["active_revision_digest"],
                    "failClosedCode": health.get(
                        "code", "heuristic_semantic_migration_source_stale"
                    ),
                }
            )
        healthy_mapped_targets = {
            (row["mapping_kind"], row["target_record_id"])
            for row in active_rows
            if active_health[(row["mapping_kind"], row["source_record_id"])]["healthy"]
        }
        unmapped_targets = [
            {
                "mappingKind": target["mappingKind"],
                "targetRecordId": target.get("candidateRevisionId") or target.get("semanticRevisionId"),
                "targetRecordDigest": target["recordDigest"],
                "truthLabel": target["truthLabel"],
                "projectionState": "provider-semantic-unmapped",
                "summary": self._target_summary(target),
            }
            for target in template["semanticTargets"]
            if (
                target["mappingKind"],
                target.get("candidateRevisionId") or target.get("semanticRevisionId"),
            )
            not in healthy_mapped_targets
        ]
        counts = Counter(row["projectionState"] for row in rows)
        document = {
            "schemaVersion": PROJECTION_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "headBinding": head,
            "rows": rows,
            "unmappedSemanticTargets": unmapped_targets,
            "counts": {
                "legacyRecordCount": len(rows),
                "activeSemanticSuccessorCount": counts["provider-semantic-successor-active"],
                "unmigratedLegacyCount": counts["legacy-unmigrated"],
                "staleActiveMappingCount": counts["stale-active-mapping-fail-closed"],
                "unmappedSemanticTargetCount": len(unmapped_targets),
                "failClosedDiagnosticCount": (
                    template["diagnostics"]["failClosedCount"]
                    + counts["stale-active-mapping-fail-closed"]
                ),
            },
            "mixedVersionSupport": True,
            "legacyHistoryRecoverable": True,
            "automaticTextMatchingPerformed": False,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
        document["projectionDigest"] = _sealed(document, "projectionDigest")
        return document

    def replay(self, project_id: str, migration_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        migration_id = _identifier(migration_id, "migrationId")
        rows = self.db.all(
            """SELECT * FROM heuristic_semantic_migration_revisions
               WHERE project_id=? AND migration_id=? ORDER BY revision_number""",
            (project_id, migration_id),
        )
        if not rows:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_unknown",
                "migration was not found",
                status=404,
            )
        failures: list[str] = []
        previous_id = None
        previous_digest = None
        for expected_number, row in enumerate(rows, start=1):
            command = json_load(row["command_json"], {})
            record = json_load(row["record_json"], {})
            try:
                checked = validate_migration_command(command)
            except HeuristicSemanticMigrationError as error:
                failures.append(f"{row['revision_id']}:{error.code}")
                continue
            if row["revision_number"] != expected_number:
                failures.append(f"{row['revision_id']}:revision-sequence")
            if row["command_digest"] != _digest(checked) or record.get("commandDigest") != row["command_digest"]:
                failures.append(f"{row['revision_id']}:command-digest")
            if _sealed(record) != row["record_digest"] or record.get("recordDigest") != row["record_digest"]:
                failures.append(f"{row['revision_id']}:record-digest")
            if record.get("parentRevisionId") != previous_id or record.get("parentRevisionDigest") != previous_digest:
                failures.append(f"{row['revision_id']}:parent-chain")
            if bool(row["active"]) != (row["action"] == "apply"):
                failures.append(f"{row['revision_id']}:active-state")
            previous_id = row["revision_id"]
            previous_digest = row["record_digest"]
        items = self._items(migration_id)
        seen_sources: set[tuple[str, str]] = set()
        seen_targets: set[tuple[str, str]] = set()
        for item in items:
            source = item["source"]
            target = item["target"]
            source_key = (item["mappingKind"], item["sourceRecordId"])
            target_key = (item["mappingKind"], item["targetRecordId"])
            if source_key in seen_sources or target_key in seen_targets:
                failures.append(f"{item['mappingId']}:ambiguous-mapping")
            seen_sources.add(source_key)
            seen_targets.add(target_key)
            if _sealed(source) != item["sourceRecordDigest"]:
                failures.append(f"{item['mappingId']}:source-snapshot-digest")
            if _sealed(target) != item["targetRecordDigest"]:
                failures.append(f"{item['mappingId']}:target-snapshot-digest")
            reconstructed = {
                "mappingId": item["mappingId"],
                "mappingKind": item["mappingKind"],
                "sourceRecordId": item["sourceRecordId"],
                "sourceRecordDigest": item["sourceRecordDigest"],
                "targetRecordId": item["targetRecordId"],
                "targetRecordDigest": item["targetRecordDigest"],
                "source": source,
                "target": target,
                "provenance": item["provenance"],
                "truthStatus": "provider-semantic-supersession-not-canon",
                "legacyRecovery": "retained-exactly",
            }
            if _sealed(reconstructed, "mappingDigest") != item["mappingDigest"]:
                failures.append(f"{item['mappingId']}:mapping-digest")
        latest_active = bool(rows[-1]["active"])
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "migrationId": migration_id,
            "valid": not failures,
            "failures": failures,
            "revisionCount": len(rows),
            "mappingCount": len(items),
            "latestRevisionId": rows[-1]["revision_id"],
            "latestState": "active-provider-semantic-supersession"
            if latest_active
            else "rolled-back-legacy-preferred",
            "legacyHistoryRecoverable": True,
            "semanticHistoryRecoverable": True,
            "mutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project(project_id)
        rows = self.db.all(
            "SELECT migration_id FROM heuristic_semantic_migrations WHERE project_id=? ORDER BY sequence",
            (project_id,),
        )
        items = []
        for row in rows:
            try:
                items.append(self.replay(project_id, row["migration_id"]))
            except HeuristicSemanticMigrationError as error:
                items.append(
                    {"migrationId": row["migration_id"], "valid": False, "failures": [error.code]}
                )
        active = self._active_mapping_rows(project_id)
        source_counts = Counter((row["mapping_kind"], row["source_record_id"]) for row in active)
        target_counts = Counter((row["mapping_kind"], row["target_record_id"]) for row in active)
        ambiguity = [
            {"kind": "source", "key": list(key), "count": count}
            for key, count in source_counts.items()
            if count > 1
        ] + [
            {"kind": "target", "key": list(key), "count": count}
            for key, count in target_counts.items()
            if count > 1
        ]
        projection = self.projection(project_id)
        stale_active_count = int(projection["counts"]["staleActiveMappingCount"])
        valid = (
            all(item.get("valid") for item in items)
            and not ambiguity
            and stale_active_count == 0
        )
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "valid": valid,
            "items": items,
            "migrationCount": len(items),
            "validCount": sum(bool(item.get("valid")) for item in items),
            "invalidCount": sum(not bool(item.get("valid")) for item in items),
            "activeMappingAmbiguities": ambiguity,
            "staleActiveMappingCount": stale_active_count,
            "projectionDigest": projection["projectionDigest"],
            "legacyHistoryRecoverable": True,
            "semanticHistoryRecoverable": True,
            "mutationPerformed": False,
            "authority": _copy(AUTHORITY),
        }


__all__ = [
    "AUTHORITY",
    "COMMAND_VERSION",
    "HeuristicSemanticMigrationError",
    "HeuristicSemanticMigrationStore",
    "LIST_VERSION",
    "MAPPING_KINDS",
    "PROJECTION_VERSION",
    "RECOVERY_VERSION",
    "REPLAY_VERSION",
    "REVISION_VERSION",
    "STORE_VERSION",
    "TEMPLATE_VERSION",
    "TRUTH_BOUNDARY",
    "validate_migration_command",
]
