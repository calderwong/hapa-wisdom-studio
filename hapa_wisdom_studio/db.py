from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA_VERSION = "hapa.wisdom-studio.db.v8"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def json_load(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def default_db_path() -> Path:
    configured = os.environ.get("HAPA_WISDOM_STUDIO_DB")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".hapa-wisdom-studio" / "wisdom-studio.sqlite3"


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or default_db_path()).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self._partial_merge_acceptance_permit_local = threading.local()
        self.connection.create_function(
            "hapa_partial_merge_acceptance_permit",
            11,
            self._partial_merge_acceptance_permit_check,
        )
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA synchronous = NORMAL")
        self.init_schema()

    def _partial_merge_acceptance_permit_check(self, *values: Any) -> int:
        supplied = tuple(None if value is None else str(value) for value in values)
        active = getattr(
            self._partial_merge_acceptance_permit_local,
            "binding",
            None,
        )
        return int(active is not None and active == supplied)

    @contextmanager
    def partial_merge_acceptance_decision_permit(
        self,
        binding: tuple[str, str, str, str, str, str, str, str, str, str, str],
    ) -> Iterator[None]:
        """Open one exact, thread-local partial-derived decision capability.

        The SQLite trigger sees only a one-shot exact tuple. Store construction
        never replaces this Database-owned callback, nested permits fail closed,
        and cleanup always runs after success or exception.
        """

        checked = tuple(str(value) for value in binding)
        if len(checked) != 11:
            raise RuntimeError("partial merge acceptance permit must have eleven bindings")
        if getattr(self._partial_merge_acceptance_permit_local, "binding", None) is not None:
            raise RuntimeError("partial merge acceptance decision permit is already active")
        self._partial_merge_acceptance_permit_local.binding = checked
        try:
            yield
        finally:
            current = getattr(
                self._partial_merge_acceptance_permit_local,
                "binding",
                None,
            )
            if current == checked:
                del self._partial_merge_acceptance_permit_local.binding
            else:
                self._partial_merge_acceptance_permit_local.binding = None

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            yield self.connection
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def one(self, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = self.connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def all(self, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.connection.execute(query, params).fetchall()]

    def append_event(
        self,
        event_type: str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
        actor_id: str = "system",
        causation_id: str | None = None,
        correlation_id: str | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> str:
        event_id = new_id("evt")
        cx = connection or self.connection
        cx.execute(
            """
            INSERT INTO events (
              id, event_type, aggregate_type, aggregate_id, actor_id,
              causation_id, correlation_id, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                event_type,
                aggregate_type,
                aggregate_id,
                actor_id,
                causation_id,
                correlation_id,
                json_dump(payload),
                utc_now(),
            ),
        )
        if connection is None:
            self.connection.commit()
        return event_id

    def init_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cards (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              kind TEXT NOT NULL DEFAULT 'wisdom',
              deck TEXT NOT NULL,
              subdeck TEXT NOT NULL DEFAULT '',
              current_revision_id TEXT,
              source_digest TEXT NOT NULL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS card_revisions (
              id TEXT PRIMARY KEY,
              card_id TEXT NOT NULL REFERENCES cards(id),
              revision_number INTEGER NOT NULL,
              parent_revision_id TEXT REFERENCES card_revisions(id),
              payload_json TEXT NOT NULL,
              reason TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(card_id, revision_number)
            );
            CREATE INDEX IF NOT EXISTS idx_card_revisions_card ON card_revisions(card_id, revision_number);
            CREATE TRIGGER IF NOT EXISTS card_revisions_no_update
            BEFORE UPDATE ON card_revisions
            BEGIN SELECT RAISE(ABORT, 'Card revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_revisions_no_delete
            BEFORE DELETE ON card_revisions
            BEGIN SELECT RAISE(ABORT, 'Card revisions are append-only'); END;

            CREATE TABLE IF NOT EXISTS card_experiences (
              id TEXT PRIMARY KEY,
              card_id TEXT NOT NULL REFERENCES cards(id),
              card_revision_id TEXT REFERENCES card_revisions(id),
              project_id TEXT,
              run_id TEXT,
              event_type TEXT NOT NULL,
              context_fingerprint TEXT,
              actor_id TEXT NOT NULL,
              avatar_role TEXT,
              confidence REAL,
              evidence_json TEXT NOT NULL DEFAULT '[]',
              outcome_json TEXT NOT NULL DEFAULT '{}',
              parent_event_ids_json TEXT NOT NULL DEFAULT '[]',
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_card_experience_card ON card_experiences(card_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_card_experience_run ON card_experiences(run_id);

            CREATE TABLE IF NOT EXISTS projects (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              kind TEXT NOT NULL DEFAULT 'novel',
              status TEXT NOT NULL DEFAULT 'active',
              constitution_json TEXT NOT NULL,
              current_manuscript_version_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS source_documents (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              source_name TEXT NOT NULL,
              media_type TEXT NOT NULL,
              source_path TEXT,
              content_digest TEXT NOT NULL,
              byte_count INTEGER NOT NULL,
              word_count INTEGER NOT NULL,
              imported_by TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS manuscript_versions (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              parent_version_id TEXT REFERENCES manuscript_versions(id),
              source_document_id TEXT REFERENCES source_documents(id),
              branch_name TEXT NOT NULL,
              content TEXT NOT NULL,
              content_digest TEXT NOT NULL,
              word_count INTEGER NOT NULL,
              change_summary TEXT NOT NULL,
              created_by TEXT NOT NULL,
              accepted INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_manuscript_project ON manuscript_versions(project_id, created_at);

            CREATE TABLE IF NOT EXISTS chunks (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              ordinal INTEGER NOT NULL,
              unit_type TEXT NOT NULL,
              title TEXT NOT NULL,
              content TEXT NOT NULL,
              content_digest TEXT NOT NULL,
              start_offset INTEGER NOT NULL,
              end_offset INTEGER NOT NULL,
              word_count INTEGER NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(manuscript_version_id, ordinal)
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_project ON chunks(project_id, manuscript_version_id, ordinal);

            CREATE TABLE IF NOT EXISTS hierarchy_manifests (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL UNIQUE REFERENCES manuscript_versions(id),
              schema_version TEXT NOT NULL,
              parser_version TEXT NOT NULL,
              source_digest TEXT NOT NULL,
              base_manifest_json TEXT NOT NULL,
              base_projection_digest TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hierarchy_manifests_project
              ON hierarchy_manifests(project_id, created_at);

            CREATE TABLE IF NOT EXISTS hierarchy_corrections (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              manifest_id TEXT NOT NULL REFERENCES hierarchy_manifests(id),
              correction_number INTEGER NOT NULL CHECK(correction_number > 0),
              parent_correction_id TEXT REFERENCES hierarchy_corrections(id),
              operation TEXT NOT NULL CHECK(operation IN ('split','merge')),
              payload_json TEXT NOT NULL,
              reason TEXT NOT NULL,
              before_digest TEXT NOT NULL,
              after_digest TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(manifest_id, correction_number),
              UNIQUE(parent_correction_id)
            );
            CREATE INDEX IF NOT EXISTS idx_hierarchy_corrections_manifest
              ON hierarchy_corrections(manifest_id, correction_number);

            CREATE TRIGGER IF NOT EXISTS hierarchy_manifests_no_update
            BEFORE UPDATE ON hierarchy_manifests
            BEGIN SELECT RAISE(ABORT, 'hierarchy manifests are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS hierarchy_manifests_no_delete
            BEFORE DELETE ON hierarchy_manifests
            BEGIN SELECT RAISE(ABORT, 'hierarchy manifests are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS hierarchy_corrections_no_update
            BEFORE UPDATE ON hierarchy_corrections
            BEGIN SELECT RAISE(ABORT, 'hierarchy corrections are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS hierarchy_corrections_no_delete
            BEFORE DELETE ON hierarchy_corrections
            BEGIN SELECT RAISE(ABORT, 'hierarchy corrections are append-only'); END;

            CREATE TABLE IF NOT EXISTS story_objects (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              object_type TEXT NOT NULL,
              stable_key TEXT NOT NULL,
              current_revision_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(project_id, object_type, stable_key)
            );
            CREATE INDEX IF NOT EXISTS idx_story_objects_project ON story_objects(project_id, object_type);

            CREATE TABLE IF NOT EXISTS story_object_revisions (
              id TEXT PRIMARY KEY,
              story_object_id TEXT NOT NULL REFERENCES story_objects(id),
              revision_number INTEGER NOT NULL,
              parent_revision_id TEXT REFERENCES story_object_revisions(id),
              payload_json TEXT NOT NULL,
              source_refs_json TEXT NOT NULL DEFAULT '[]',
              truth_status TEXT NOT NULL,
              confidence REAL,
              derived_by TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(story_object_id, revision_number)
            );

            CREATE TABLE IF NOT EXISTS story_edges (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              source_object_id TEXT NOT NULL REFERENCES story_objects(id),
              relationship TEXT NOT NULL,
              target_object_id TEXT NOT NULL REFERENCES story_objects(id),
              status TEXT NOT NULL DEFAULT 'active',
              evidence_json TEXT NOT NULL DEFAULT '[]',
              actor_id TEXT NOT NULL,
              supersedes_edge_id TEXT REFERENCES story_edges(id),
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS story_artifacts (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              artifact_type TEXT NOT NULL CHECK(artifact_type IN ('storyboard','scene-card','beat')),
              stable_key TEXT NOT NULL,
              alternative_group_id TEXT,
              current_revision_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(project_id, artifact_type, stable_key)
            );
            CREATE INDEX IF NOT EXISTS idx_story_artifacts_project
              ON story_artifacts(project_id, artifact_type, stable_key);
            CREATE INDEX IF NOT EXISTS idx_story_artifacts_alternative_group
              ON story_artifacts(project_id, alternative_group_id);

            CREATE TABLE IF NOT EXISTS story_artifact_revisions (
              id TEXT PRIMARY KEY,
              artifact_id TEXT NOT NULL REFERENCES story_artifacts(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES story_artifact_revisions(id),
              decision_state TEXT NOT NULL CHECK(decision_state IN (
                'draft','proposed','accepted','rejected','deferred','superseded'
              )),
              payload_json TEXT NOT NULL,
              links_json TEXT NOT NULL,
              provenance_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(artifact_id, revision_number),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_story_artifact_revisions_identity
              ON story_artifact_revisions(artifact_id, revision_number);

            CREATE TRIGGER IF NOT EXISTS story_artifacts_identity_immutable
            BEFORE UPDATE ON story_artifacts
            WHEN OLD.id IS NOT NEW.id
              OR OLD.project_id IS NOT NEW.project_id
              OR OLD.artifact_type IS NOT NEW.artifact_type
              OR OLD.stable_key IS NOT NEW.stable_key
              OR OLD.alternative_group_id IS NOT NEW.alternative_group_id
              OR OLD.created_at IS NOT NEW.created_at
            BEGIN SELECT RAISE(ABORT, 'story artifact identity is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS story_artifacts_no_delete
            BEFORE DELETE ON story_artifacts
            BEGIN SELECT RAISE(ABORT, 'story artifacts are durable projections'); END;
            CREATE TRIGGER IF NOT EXISTS story_artifact_revisions_no_update
            BEFORE UPDATE ON story_artifact_revisions
            BEGIN SELECT RAISE(ABORT, 'story artifact revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS story_artifact_revisions_no_delete
            BEFORE DELETE ON story_artifact_revisions
            BEGIN SELECT RAISE(ABORT, 'story artifact revisions are append-only'); END;

            CREATE TABLE IF NOT EXISTS wisdom_answers (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              card_id TEXT NOT NULL REFERENCES cards(id),
              target_id TEXT,
              answer_text TEXT NOT NULL,
              evidence_json TEXT NOT NULL,
              confidence REAL,
              truth_status TEXT NOT NULL,
              run_id TEXT,
              supersedes_answer_id TEXT REFERENCES wisdom_answers(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_answers_project ON wisdom_answers(project_id, card_id, created_at);

            CREATE TABLE IF NOT EXISTS analysis_runs (
              id TEXT PRIMARY KEY,
              project_id TEXT REFERENCES projects(id),
              mode TEXT NOT NULL,
              status TEXT NOT NULL,
              context_packet_json TEXT NOT NULL,
              selected_cards_json TEXT NOT NULL,
              agent_roster_json TEXT NOT NULL,
              output_json TEXT NOT NULL,
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL,
              completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS card_run_records (
              id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL REFERENCES analysis_runs(id),
              card_id TEXT NOT NULL REFERENCES cards(id),
              card_revision_id TEXT REFERENCES card_revisions(id),
              role TEXT NOT NULL,
              advocate_id TEXT NOT NULL,
              record_json TEXT NOT NULL,
              sealed_at TEXT NOT NULL,
              UNIQUE(run_id, card_id)
            );
            CREATE TRIGGER IF NOT EXISTS card_run_records_no_update
            BEFORE UPDATE ON card_run_records
            BEGIN SELECT RAISE(ABORT, 'sealed Card protocol records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_run_records_no_delete
            BEFORE DELETE ON card_run_records
            BEGIN SELECT RAISE(ABORT, 'sealed Card protocol records are append-only'); END;

            CREATE TABLE IF NOT EXISTS revision_transactions (
              id TEXT PRIMARY KEY,
              run_id TEXT NOT NULL REFERENCES analysis_runs(id),
              project_id TEXT REFERENCES projects(id),
              base_version_id TEXT REFERENCES manuscript_versions(id),
              status TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL,
              decided_at TEXT
            );

            CREATE TABLE IF NOT EXISTS proposals (
              id TEXT PRIMARY KEY,
              transaction_id TEXT NOT NULL REFERENCES revision_transactions(id),
              target_type TEXT NOT NULL,
              target_id TEXT,
              operation TEXT NOT NULL,
              base_revision_id TEXT,
              patch_json TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'proposed',
              decision_actor TEXT,
              decision_rationale TEXT,
              resulting_revision_id TEXT,
              created_at TEXT NOT NULL,
              decided_at TEXT
            );

            CREATE TABLE IF NOT EXISTS opportunity_tickets (
              id TEXT PRIMARY KEY,
              project_id TEXT REFERENCES projects(id),
              card_id TEXT REFERENCES cards(id),
              run_id TEXT REFERENCES analysis_runs(id),
              scope TEXT NOT NULL,
              title TEXT NOT NULL,
              evidence_json TEXT NOT NULL,
              priority REAL NOT NULL,
              dependency_status TEXT NOT NULL,
              status TEXT NOT NULL,
              expected_gain REAL,
              regression_risk REAL,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS opportunity_ticket_events (
              id TEXT PRIMARY KEY,
              ticket_id TEXT NOT NULL REFERENCES opportunity_tickets(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              sequence INTEGER NOT NULL,
              event_type TEXT NOT NULL,
              from_state TEXT NOT NULL,
              to_state TEXT NOT NULL,
              reason TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              author_priority REAL NOT NULL,
              dependency_status TEXT NOT NULL,
              unit_key TEXT NOT NULL,
              previous_record_digest TEXT,
              record_digest TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(ticket_id, sequence)
            );
            CREATE INDEX IF NOT EXISTS idx_opportunity_ticket_events_project
              ON opportunity_ticket_events(project_id, created_at, id);
            CREATE TRIGGER IF NOT EXISTS opportunity_ticket_events_no_update
            BEFORE UPDATE ON opportunity_ticket_events
            BEGIN SELECT RAISE(ABORT, 'opportunity workflow events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS opportunity_ticket_events_no_delete
            BEFORE DELETE ON opportunity_ticket_events
            BEGIN SELECT RAISE(ABORT, 'opportunity workflow events are append-only'); END;

            CREATE TABLE IF NOT EXISTS semantic_batches (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              run_id TEXT,
              payload_digest TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_batches_project
              ON semantic_batches(project_id, manuscript_version_id, created_at);

            CREATE TABLE IF NOT EXISTS semantic_assertions (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              assertion_type TEXT NOT NULL CHECK(assertion_type IN ('claim','relationship','card-answer')),
              current_revision_id TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_assertions_project
              ON semantic_assertions(project_id, assertion_type, updated_at);

            CREATE TABLE IF NOT EXISTS semantic_assertion_revisions (
              id TEXT PRIMARY KEY,
              semantic_id TEXT NOT NULL REFERENCES semantic_assertions(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES semantic_assertion_revisions(id),
              batch_id TEXT NOT NULL REFERENCES semantic_batches(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL,
              truth_status TEXT NOT NULL,
              confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
              provider_invocation_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(semantic_id, revision_number),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_revisions_identity
              ON semantic_assertion_revisions(semantic_id, revision_number);
            CREATE INDEX IF NOT EXISTS idx_semantic_revisions_batch
              ON semantic_assertion_revisions(batch_id);

            CREATE TRIGGER IF NOT EXISTS semantic_batches_no_update
            BEFORE UPDATE ON semantic_batches
            BEGIN SELECT RAISE(ABORT, 'semantic batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_batches_no_delete
            BEFORE DELETE ON semantic_batches
            BEGIN SELECT RAISE(ABORT, 'semantic batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_revisions_no_update
            BEFORE UPDATE ON semantic_assertion_revisions
            BEGIN SELECT RAISE(ABORT, 'semantic revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_revisions_no_delete
            BEFORE DELETE ON semantic_assertion_revisions
            BEGIN SELECT RAISE(ABORT, 'semantic revisions are append-only'); END;

            CREATE TABLE IF NOT EXISTS semantic_distillation_batches (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              hierarchy_unit_id TEXT NOT NULL,
              request_id TEXT NOT NULL,
              request_digest TEXT NOT NULL,
              provider_id TEXT NOT NULL,
              provider_version TEXT NOT NULL,
              model_id TEXT NOT NULL,
              model_version TEXT NOT NULL,
              adapter_id TEXT NOT NULL,
              adapter_version TEXT NOT NULL,
              prompt_id TEXT NOT NULL,
              prompt_version TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL,
              candidate_count INTEGER NOT NULL CHECK(candidate_count >= 0),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_batches_project
              ON semantic_distillation_batches(project_id, manuscript_version_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_batches_unit
              ON semantic_distillation_batches(project_id, hierarchy_unit_id, created_at);

            CREATE TABLE IF NOT EXISTS semantic_distillation_candidates (
              revision_id TEXT PRIMARY KEY,
              candidate_id TEXT NOT NULL,
              batch_id TEXT NOT NULL REFERENCES semantic_distillation_batches(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              hierarchy_unit_id TEXT NOT NULL,
              candidate_key TEXT NOT NULL,
              semantic_kind TEXT NOT NULL CHECK(semantic_kind IN ('entity','relationship','causal','chronology','reader-effect','world-system')),
              evidence_status TEXT NOT NULL CHECK(evidence_status IN ('supported','conflicting','insufficient-evidence')),
              confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(batch_id, candidate_id),
              UNIQUE(batch_id, candidate_key)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_candidates_queue
              ON semantic_distillation_candidates(project_id, semantic_kind, created_at);
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_candidates_identity
              ON semantic_distillation_candidates(project_id, candidate_id, created_at);

            CREATE TABLE IF NOT EXISTS semantic_distillation_review_decisions (
              id TEXT PRIMARY KEY,
              candidate_revision_id TEXT NOT NULL REFERENCES semantic_distillation_candidates(revision_id),
              decision TEXT NOT NULL CHECK(decision IN ('confirm-candidate','reject','defer','needs-revision')),
              rationale TEXT NOT NULL,
              supersedes_decision_id TEXT REFERENCES semantic_distillation_review_decisions(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(supersedes_decision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_review_candidate
              ON semantic_distillation_review_decisions(candidate_revision_id, created_at);

            CREATE TRIGGER IF NOT EXISTS semantic_distillation_batches_no_update
            BEFORE UPDATE ON semantic_distillation_batches
            BEGIN SELECT RAISE(ABORT, 'semantic distillation batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_batches_no_delete
            BEFORE DELETE ON semantic_distillation_batches
            BEGIN SELECT RAISE(ABORT, 'semantic distillation batches are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_candidates_no_update
            BEFORE UPDATE ON semantic_distillation_candidates
            BEGIN SELECT RAISE(ABORT, 'semantic distillation candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_candidates_no_delete
            BEFORE DELETE ON semantic_distillation_candidates
            BEGIN SELECT RAISE(ABORT, 'semantic distillation candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_reviews_no_update
            BEFORE UPDATE ON semantic_distillation_review_decisions
            BEGIN SELECT RAISE(ABORT, 'semantic distillation review decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_reviews_no_delete
            BEFORE DELETE ON semantic_distillation_review_decisions
            BEGIN SELECT RAISE(ABORT, 'semantic distillation review decisions are append-only'); END;

            CREATE TABLE IF NOT EXISTS semantic_distillation_incremental_runs (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              base_manuscript_version_id TEXT REFERENCES manuscript_versions(id),
              target_manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              plan_id TEXT NOT NULL,
              plan_digest TEXT NOT NULL,
              plan_json TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL,
              reused_unit_count INTEGER NOT NULL CHECK(reused_unit_count >= 0),
              recomputed_unit_count INTEGER NOT NULL CHECK(recomputed_unit_count >= 0),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_distillation_incremental_project
              ON semantic_distillation_incremental_runs(project_id,target_manuscript_version_id,created_at);
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_incremental_runs_no_update
            BEFORE UPDATE ON semantic_distillation_incremental_runs
            BEGIN SELECT RAISE(ABORT, 'semantic distillation incremental runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_distillation_incremental_runs_no_delete
            BEFORE DELETE ON semantic_distillation_incremental_runs
            BEGIN SELECT RAISE(ABORT, 'semantic distillation incremental runs are append-only'); END;

            CREATE TABLE IF NOT EXISTS events (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              event_type TEXT NOT NULL,
              aggregate_type TEXT NOT NULL,
              aggregate_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              causation_id TEXT,
              correlation_id TEXT,
              payload_json TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_aggregate ON events(aggregate_type, aggregate_id, sequence);
            """
        )
        self._migrate_card_experience_integrity()
        self.connection.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES('schema_version', ?)",
            (SCHEMA_VERSION,),
        )
        self.connection.commit()

    def _migrate_card_experience_integrity(self) -> None:
        """Add the v2 Experience ledger without rewriting legacy rows.

        SQLite cannot add the new checks and foreign keys to the historical
        table in place. Nullable v2 columns therefore distinguish preserved
        legacy-unsealed-v0 rows from fully sealed v2 events. Partial indexes,
        insert guards, and append-only triggers enforce the new contract while
        keeping every pre-migration byte available for truthful replay.
        """

        columns = {
            str(row["name"])
            for row in self.connection.execute("PRAGMA table_info(card_experiences)").fetchall()
        }
        additions = (
            ("ledger_version", "TEXT"),
            ("chain_id", "TEXT"),
            ("chain_sequence", "INTEGER"),
            ("previous_event_id", "TEXT"),
            ("previous_event_digest", "TEXT"),
            ("corrects_event_id", "TEXT"),
            ("supersedes_event_id", "TEXT"),
            ("idempotency_key", "TEXT"),
            ("request_digest", "TEXT"),
            ("record_json", "TEXT"),
            ("record_digest", "TEXT"),
            ("event_digest", "TEXT"),
            ("legacy_boundary_digest", "TEXT"),
            ("provenance_json", "TEXT"),
            ("occurred_at", "TEXT"),
            ("recorded_at", "TEXT"),
        )
        for name, declaration in additions:
            if name not in columns:
                self.connection.execute(
                    f"ALTER TABLE card_experiences ADD COLUMN {name} {declaration}"
                )

        self.connection.executescript(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_experience_chain_sequence
              ON card_experiences(chain_id, chain_sequence)
              WHERE ledger_version='hapa.card-experience-ledger.v2';
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_experience_chain_idempotency
              ON card_experiences(chain_id, idempotency_key)
              WHERE ledger_version='hapa.card-experience-ledger.v2';
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_experience_event_digest
              ON card_experiences(event_digest)
              WHERE ledger_version='hapa.card-experience-ledger.v2';
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_experience_corrects_once
              ON card_experiences(corrects_event_id)
              WHERE ledger_version='hapa.card-experience-ledger.v2'
                AND corrects_event_id IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_experience_supersedes_once
              ON card_experiences(supersedes_event_id)
              WHERE ledger_version='hapa.card-experience-ledger.v2'
                AND supersedes_event_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_card_experience_chain_tail
              ON card_experiences(chain_id, chain_sequence DESC)
              WHERE ledger_version='hapa.card-experience-ledger.v2';

            CREATE TABLE IF NOT EXISTS card_experience_projections (
              chain_id TEXT PRIMARY KEY,
              project_id TEXT,
              card_id TEXT NOT NULL REFERENCES cards(id),
              legacy_boundary_digest TEXT NOT NULL CHECK(length(legacy_boundary_digest)=64),
              tail_sequence INTEGER NOT NULL CHECK(tail_sequence >= 0),
              tail_event_id TEXT,
              tail_event_digest TEXT,
              projection_json TEXT NOT NULL,
              projection_digest TEXT NOT NULL CHECK(length(projection_digest)=64),
              health_json TEXT NOT NULL,
              health_digest TEXT NOT NULL CHECK(length(health_digest)=64),
              updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_card_experience_projection_scope
              ON card_experience_projections(project_id, card_id);

            CREATE TABLE IF NOT EXISTS card_experience_checkpoints (
              id TEXT PRIMARY KEY,
              chain_id TEXT NOT NULL,
              project_id TEXT,
              card_id TEXT NOT NULL REFERENCES cards(id),
              through_sequence INTEGER NOT NULL CHECK(through_sequence >= 0),
              through_event_id TEXT,
              through_event_digest TEXT,
              legacy_boundary_digest TEXT NOT NULL CHECK(length(legacy_boundary_digest)=64),
              cursor_json TEXT NOT NULL,
              cursor_digest TEXT NOT NULL CHECK(length(cursor_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(chain_id, through_sequence),
              UNIQUE(cursor_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_card_experience_checkpoint_scope
              ON card_experience_checkpoints(project_id, card_id, through_sequence);

            CREATE TRIGGER IF NOT EXISTS card_experiences_v2_insert_guard
            BEFORE INSERT ON card_experiences
            WHEN NEW.ledger_version='hapa.card-experience-ledger.v2'
              AND (
                NEW.chain_id IS NULL OR NEW.chain_sequence IS NULL OR NEW.chain_sequence < 1
                OR NEW.idempotency_key IS NULL OR NEW.request_digest IS NULL
                OR length(NEW.request_digest) != 64
                OR NEW.record_json IS NULL OR NEW.record_digest IS NULL
                OR length(NEW.record_digest) != 64
                OR NEW.event_digest IS NULL OR length(NEW.event_digest) != 64
                OR NEW.legacy_boundary_digest IS NULL OR length(NEW.legacy_boundary_digest) != 64
                OR NEW.provenance_json IS NULL OR NEW.occurred_at IS NULL OR NEW.recorded_at IS NULL
                OR NEW.card_revision_id IS NULL
              )
            BEGIN SELECT RAISE(ABORT, 'sealed Experience v2 fields are required'); END;

            CREATE TRIGGER IF NOT EXISTS card_experiences_legacy_after_seal_guard
            BEFORE INSERT ON card_experiences
            WHEN (NEW.ledger_version IS NULL OR NEW.ledger_version!='hapa.card-experience-ledger.v2')
              AND EXISTS (
                SELECT 1 FROM card_experiences existing
                WHERE existing.ledger_version='hapa.card-experience-ledger.v2'
                  AND existing.project_id IS NEW.project_id
                  AND existing.card_id=NEW.card_id
              )
            BEGIN SELECT RAISE(ABORT, 'legacy Experience rows cannot extend a sealed chain'); END;

            CREATE TRIGGER IF NOT EXISTS card_experiences_no_update
            BEFORE UPDATE ON card_experiences
            BEGIN SELECT RAISE(ABORT, 'Card Experience is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_experiences_no_delete
            BEFORE DELETE ON card_experiences
            BEGIN SELECT RAISE(ABORT, 'Card Experience is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_experience_checkpoints_no_update
            BEFORE UPDATE ON card_experience_checkpoints
            BEGIN SELECT RAISE(ABORT, 'Experience checkpoints are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_experience_checkpoints_no_delete
            BEFORE DELETE ON card_experience_checkpoints
            BEGIN SELECT RAISE(ABORT, 'Experience checkpoints are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_experience_projection_identity_immutable
            BEFORE UPDATE ON card_experience_projections
            WHEN OLD.chain_id IS NOT NEW.chain_id
              OR OLD.project_id IS NOT NEW.project_id
              OR OLD.card_id IS NOT NEW.card_id
            BEGIN SELECT RAISE(ABORT, 'Experience projection identity is immutable'); END;
            """
        )

    def counts(self) -> dict[str, int]:
        names = [
            "cards", "card_revisions", "card_experiences", "projects",
            "source_documents", "manuscript_versions", "chunks", "story_objects",
            "hierarchy_manifests", "hierarchy_corrections",
            "story_object_revisions", "wisdom_answers", "analysis_runs", "card_run_records",
            "revision_transactions", "proposals", "opportunity_tickets", "opportunity_ticket_events",
            "semantic_batches", "semantic_assertions", "semantic_assertion_revisions", "events",
            "story_artifacts", "story_artifact_revisions",
            "semantic_distillation_batches", "semantic_distillation_candidates",
            "semantic_distillation_review_decisions",
            "semantic_distillation_incremental_runs",
        ]
        optional_names = [
            "avatar_executor_bindings",
            "avatar_execution_jobs",
            "avatar_execution_events",
            "avatar_execution_outputs",
            "content_artifact_blobs",
            "content_artifact_references",
            "revision_pass_tracks",
            "revision_pass_policy_snapshots",
            "revision_pass_transitions",
            "revision_pass_evaluations",
            "revision_pass_decisions",
            "card_experience_projections",
            "card_experience_checkpoints",
            "reader_profiles",
            "reader_profile_revisions",
            "blind_evaluation_sessions",
            "blind_evaluation_results",
            "blind_evaluation_seals",
            "council_dissent_syntheses",
            "card_governance_cases",
            "card_governance_events",
            "reverse_outline_plans",
            "reverse_outline_plan_events",
        ]
        for name in optional_names:
            exists = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (name,),
            ).fetchone()
            if exists:
                names.append(name)
        return {
            name: int(self.connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
            for name in names
        }
