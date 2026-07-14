from __future__ import annotations

import copy
import hashlib
import sqlite3
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now
from .revision_passes import (
    CANONICAL_PASSES,
    RevisionPassPolicyError,
    evaluate_revision_pass_gate,
    replay_revision_pass_result,
    validate_revision_pass_decision,
    validate_revision_pass_history,
    validate_revision_pass_policy,
    validate_revision_pass_request,
    validate_revision_pass_result,
)


STORE_VERSION = "hapa-revision-pass-store/1.0.0"
PROJECTION_SCHEMA_VERSION = "hapa.revision-pass-store-projection.v1"
TRANSITION_SCHEMA_VERSION = "hapa.revision-pass-transition.v1"
EVALUATION_SCHEMA_VERSION = "hapa.revision-pass-stored-evaluation.v1"
HISTORY_SCHEMA_VERSION = "hapa.revision-pass-history.v1"
RECOVERY_SCHEMA_VERSION = "hapa.revision-pass-store-recovery.v1"

PASS_IDS = tuple(item["passId"] for item in CANONICAL_PASSES)
PASS_ORDINALS = {item["passId"]: int(item["ordinal"]) for item in CANONICAL_PASSES}

STORE_AUTHORITY = {
    "proposalOnly": True,
    "acceptanceAuthority": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "externalMutationPerformed": False,
    "providerInference": "not-invoked",
    "avatarParticipation": "not-invoked",
}


class RevisionPassStoreError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


class StaleRevisionPassStateError(RevisionPassStoreError):
    """The caller tried to append to a transition or decision tail that moved."""


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _text(value: Any, label: str, maximum: int = 8_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RevisionPassStoreError("revision_pass_store_input_invalid", f"{label} must be non-empty text", status=400)
    result = value.strip()
    if len(result) > maximum:
        raise RevisionPassStoreError("revision_pass_store_input_invalid", f"{label} is too long", status=400)
    return result


def _pass_id(value: Any, label: str = "passId") -> str:
    result = _text(value, label, 100)
    if result not in PASS_ORDINALS:
        raise RevisionPassStoreError("revision_pass_store_input_invalid", f"{label} is unsupported", status=400)
    return result


def _row(value: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
    return dict(value) if value is not None else None


class RevisionPassStore:
    """Durable, append-only storage around the deterministic revision-pass gate.

    A track is unique per project/branch. Its latest immutable transition is the
    sole current pass projection. Decision chains are scoped to a frozen policy
    snapshot because rebasing to a new accepted manuscript head intentionally
    starts a new chain instead of joining decisions from different base states.
    """

    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS revision_pass_tracks (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_name TEXT NOT NULL,
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, branch_name)
            );
            CREATE INDEX IF NOT EXISTS idx_revision_pass_tracks_project
              ON revision_pass_tracks(project_id, branch_name);

            CREATE TABLE IF NOT EXISTS revision_pass_policy_snapshots (
              id TEXT PRIMARY KEY,
              track_id TEXT NOT NULL REFERENCES revision_pass_tracks(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_name TEXT NOT NULL,
              policy_id TEXT NOT NULL,
              policy_digest TEXT NOT NULL CHECK(length(policy_digest) = 64),
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(track_id, policy_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_revision_pass_policy_project
              ON revision_pass_policy_snapshots(project_id, branch_name, created_at);

            CREATE TABLE IF NOT EXISTS revision_pass_transitions (
              id TEXT PRIMARY KEY,
              track_id TEXT NOT NULL REFERENCES revision_pass_tracks(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_transition_id TEXT REFERENCES revision_pass_transitions(id),
              parent_transition_digest TEXT,
              from_pass_id TEXT,
              to_pass_id TEXT NOT NULL,
              policy_snapshot_id TEXT NOT NULL REFERENCES revision_pass_policy_snapshots(id),
              policy_digest TEXT NOT NULL CHECK(length(policy_digest) = 64),
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              reason TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(track_id, sequence),
              UNIQUE(parent_transition_id),
              UNIQUE(track_id, record_digest)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_pass_transition_root
              ON revision_pass_transitions(track_id) WHERE parent_transition_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_revision_pass_transition_current
              ON revision_pass_transitions(track_id, sequence DESC);

            CREATE TABLE IF NOT EXISTS revision_pass_evaluations (
              id TEXT PRIMARY KEY,
              evaluation_id TEXT NOT NULL,
              track_id TEXT NOT NULL REFERENCES revision_pass_tracks(id),
              transition_id TEXT NOT NULL REFERENCES revision_pass_transitions(id),
              policy_snapshot_id TEXT NOT NULL REFERENCES revision_pass_policy_snapshots(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              branch_name TEXT NOT NULL,
              base_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              base_version_digest TEXT NOT NULL CHECK(length(base_version_digest) = 64),
              accepted_head_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              accepted_head_digest TEXT NOT NULL CHECK(length(accepted_head_digest) = 64),
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
              result_json TEXT NOT NULL,
              result_digest TEXT NOT NULL CHECK(length(result_digest) = 64),
              previous_decision_digest TEXT,
              terminal_decision_digest TEXT NOT NULL CHECK(length(terminal_decision_digest) = 64),
              decision_count INTEGER NOT NULL CHECK(decision_count > 0),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(track_id, evaluation_id)
            );
            CREATE INDEX IF NOT EXISTS idx_revision_pass_evaluation_project
              ON revision_pass_evaluations(project_id, branch_name, created_at, id);

            CREATE TABLE IF NOT EXISTS revision_pass_decisions (
              id TEXT PRIMARY KEY,
              decision_id TEXT NOT NULL,
              evaluation_row_id TEXT NOT NULL REFERENCES revision_pass_evaluations(id),
              evaluation_id TEXT NOT NULL,
              track_id TEXT NOT NULL REFERENCES revision_pass_tracks(id),
              policy_snapshot_id TEXT NOT NULL REFERENCES revision_pass_policy_snapshots(id),
              chain_sequence INTEGER NOT NULL CHECK(chain_sequence > 0),
              evaluation_ordinal INTEGER NOT NULL CHECK(evaluation_ordinal > 0),
              status TEXT NOT NULL CHECK(status IN (
                'eligible-proposal','deferred','blocked','exception-proposal'
              )),
              scheduled_pass_id TEXT,
              exception_id TEXT,
              previous_decision_digest TEXT,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              payload_json TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(track_id, policy_snapshot_id, chain_sequence),
              UNIQUE(track_id, policy_snapshot_id, decision_id),
              UNIQUE(track_id, policy_snapshot_id, record_digest),
              UNIQUE(evaluation_row_id, evaluation_ordinal)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_pass_decision_parent
              ON revision_pass_decisions(track_id, policy_snapshot_id, previous_decision_digest)
              WHERE previous_decision_digest IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_revision_pass_decision_root
              ON revision_pass_decisions(track_id, policy_snapshot_id)
              WHERE previous_decision_digest IS NULL;
            CREATE INDEX IF NOT EXISTS idx_revision_pass_decision_projector
              ON revision_pass_decisions(track_id, policy_snapshot_id, chain_sequence);

            CREATE TRIGGER IF NOT EXISTS revision_pass_tracks_no_update
            BEFORE UPDATE ON revision_pass_tracks
            BEGIN SELECT RAISE(ABORT, 'revision pass tracks are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_tracks_no_delete
            BEFORE DELETE ON revision_pass_tracks
            BEGIN SELECT RAISE(ABORT, 'revision pass tracks are durable'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_policies_no_update
            BEFORE UPDATE ON revision_pass_policy_snapshots
            BEGIN SELECT RAISE(ABORT, 'revision pass policy snapshots are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_policies_no_delete
            BEFORE DELETE ON revision_pass_policy_snapshots
            BEGIN SELECT RAISE(ABORT, 'revision pass policy snapshots are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_transitions_no_update
            BEFORE UPDATE ON revision_pass_transitions
            BEGIN SELECT RAISE(ABORT, 'revision pass transitions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_transitions_no_delete
            BEFORE DELETE ON revision_pass_transitions
            BEGIN SELECT RAISE(ABORT, 'revision pass transitions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_evaluations_no_update
            BEFORE UPDATE ON revision_pass_evaluations
            BEGIN SELECT RAISE(ABORT, 'revision pass evaluations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_evaluations_no_delete
            BEFORE DELETE ON revision_pass_evaluations
            BEGIN SELECT RAISE(ABORT, 'revision pass evaluations are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_decisions_no_update
            BEFORE UPDATE ON revision_pass_decisions
            BEGIN SELECT RAISE(ABORT, 'revision pass decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS revision_pass_decisions_no_delete
            BEFORE DELETE ON revision_pass_decisions
            BEGIN SELECT RAISE(ABORT, 'revision pass decisions are append-only'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        return _row(cx.execute(query, params).fetchone())

    @staticmethod
    def _all(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(item) for item in cx.execute(query, params).fetchall()]

    def _track_row(self, cx: sqlite3.Connection, project_id: str, branch_name: str) -> dict[str, Any]:
        row = self._one(
            cx,
            "SELECT * FROM revision_pass_tracks WHERE project_id=? AND branch_name=?",
            (project_id, branch_name),
        )
        if row is None:
            raise KeyError(f"revision pass track not found: {project_id}/{branch_name}")
        return row

    def _current_head(self, cx: sqlite3.Connection, project_id: str) -> dict[str, Any]:
        row = self._one(
            cx,
            """SELECT p.id AS project_id,p.current_manuscript_version_id AS version_id,
                      m.content_digest AS digest,m.branch_name,m.accepted
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise KeyError(project_id)
        if not row["version_id"] or not row["digest"]:
            raise RevisionPassStoreError("revision_pass_accepted_head_missing", "project has no accepted manuscript head")
        if not bool(row["accepted"]):
            raise RevisionPassStoreError("revision_pass_accepted_head_invalid", "project current manuscript is not accepted")
        return {
            "projectId": row["project_id"],
            "versionId": row["version_id"],
            "digest": row["digest"],
            "branchName": row["branch_name"],
        }

    @staticmethod
    def _assert_policy_head(policy: Mapping[str, Any], head: Mapping[str, Any], branch_name: str) -> None:
        expected = (policy["projectId"], policy["baseVersionId"], policy["baseVersionDigest"])
        actual = (head["projectId"], head["versionId"], head["digest"])
        if expected != actual:
            raise RevisionPassStoreError(
                "revision_pass_accepted_head_stale",
                "revision-pass policy is not bound to the current accepted manuscript head",
            )
        if head["branchName"] != branch_name:
            raise RevisionPassStoreError(
                "revision_pass_branch_stale",
                "revision-pass branch is not the current accepted manuscript branch",
            )

    def _policy_row(self, cx: sqlite3.Connection, snapshot_id: str) -> dict[str, Any]:
        row = self._one(cx, "SELECT * FROM revision_pass_policy_snapshots WHERE id=?", (snapshot_id,))
        if row is None:
            raise RevisionPassStoreError("revision_pass_store_corrupt", "revision-pass policy snapshot is missing")
        return row

    def _policy_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        payload = json_load(str(row["payload_json"]), None)
        if not isinstance(payload, dict):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored revision-pass policy is not JSON")
        try:
            policy = validate_revision_pass_policy(payload)
        except RevisionPassPolicyError as error:
            raise RevisionPassStoreError("revision_pass_store_tampered", f"stored revision-pass policy failed validation: {error}") from error
        if (
            policy["policyId"] != row["policy_id"]
            or policy["policyDigest"] != row["policy_digest"]
            or policy["policyDigest"] != row["payload_digest"]
            or policy["projectId"] != row["project_id"]
            or policy["baseVersionId"] != row["base_version_id"]
            or policy["baseVersionDigest"] != row["base_version_digest"]
        ):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored revision-pass policy columns drifted from its payload")
        return policy

    def _insert_policy_snapshot(
        self,
        cx: sqlite3.Connection,
        track: Mapping[str, Any],
        policy: Mapping[str, Any],
        actor_id: str,
    ) -> dict[str, Any]:
        validated = validate_revision_pass_policy(policy)
        existing = self._one(
            cx,
            "SELECT * FROM revision_pass_policy_snapshots WHERE track_id=? AND policy_digest=?",
            (track["id"], validated["policyDigest"]),
        )
        if existing is not None:
            if self._policy_document(existing) != validated:
                raise RevisionPassStoreError("revision_pass_policy_identity_conflict", "policy digest has conflicting stored payload")
            return existing
        snapshot_id = new_id("revpass-policy")
        now = utc_now()
        cx.execute(
            """INSERT INTO revision_pass_policy_snapshots(
               id,track_id,project_id,branch_name,policy_id,policy_digest,base_version_id,
               base_version_digest,payload_json,payload_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                snapshot_id, track["id"], track["project_id"], track["branch_name"],
                validated["policyId"], validated["policyDigest"], validated["baseVersionId"],
                validated["baseVersionDigest"], json_dump(validated), validated["policyDigest"],
                actor_id, now,
            ),
        )
        self.db.append_event(
            "revision-pass.policy-snapshot-appended",
            "revision-pass-track",
            track["id"],
            {
                "projectId": track["project_id"],
                "branchName": track["branch_name"],
                "policySnapshotId": snapshot_id,
                "policyId": validated["policyId"],
                "policyDigest": validated["policyDigest"],
                "baseVersionId": validated["baseVersionId"],
                "baseVersionDigest": validated["baseVersionDigest"],
                **STORE_AUTHORITY,
            },
            actor_id=actor_id,
            correlation_id=track["id"],
            connection=cx,
        )
        stored = self._one(cx, "SELECT * FROM revision_pass_policy_snapshots WHERE id=?", (snapshot_id,))
        if stored is None:
            raise RevisionPassStoreError("revision_pass_store_write_failed", "policy snapshot was not stored")
        return stored

    def _current_transition_row(self, cx: sqlite3.Connection, track_id: str) -> dict[str, Any]:
        row = self._one(
            cx,
            "SELECT * FROM revision_pass_transitions WHERE track_id=? ORDER BY sequence DESC LIMIT 1",
            (track_id,),
        )
        if row is None:
            raise RevisionPassStoreError("revision_pass_store_corrupt", "revision-pass track has no transition root")
        self._transition_document(row)
        return row

    def _transition_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        payload = json_load(str(row["record_json"]), None)
        if not isinstance(payload, dict):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass transition is not JSON")
        required = {
            "schemaVersion", "transitionId", "trackId", "projectId", "branchName", "sequence",
            "parentTransitionId", "parentTransitionDigest", "fromPassId", "toPassId",
            "policySnapshotId", "policyDigest", "baseVersionId", "baseVersionDigest",
            "reason", "actorId", "createdAt", "authority", "recordDigest",
        }
        if set(payload) != required or payload.get("schemaVersion") != TRANSITION_SCHEMA_VERSION:
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass transition has an invalid closed record")
        digest = payload.get("recordDigest")
        without = {key: _copy(value) for key, value in payload.items() if key != "recordDigest"}
        if not isinstance(digest, str) or _digest(without) != digest:
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass transition digest does not replay")
        expected = {
            "transitionId": row["id"],
            "trackId": row["track_id"],
            "sequence": row["sequence"],
            "parentTransitionId": row["parent_transition_id"],
            "parentTransitionDigest": row["parent_transition_digest"],
            "fromPassId": row["from_pass_id"],
            "toPassId": row["to_pass_id"],
            "policySnapshotId": row["policy_snapshot_id"],
            "policyDigest": row["policy_digest"],
            "baseVersionId": row["base_version_id"],
            "baseVersionDigest": row["base_version_digest"],
            "reason": row["reason"],
            "recordDigest": row["record_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }
        if any(payload.get(key) != value for key, value in expected.items()):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass transition columns drifted from its payload")
        if payload.get("authority") != STORE_AUTHORITY:
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass transition authority boundary drifted")
        _pass_id(payload.get("toPassId"), "toPassId")
        if payload.get("fromPassId") is not None:
            _pass_id(payload.get("fromPassId"), "fromPassId")
        return payload

    def _append_transition(
        self,
        cx: sqlite3.Connection,
        track: Mapping[str, Any],
        snapshot: Mapping[str, Any],
        to_pass_id: str,
        reason: str,
        actor_id: str,
        parent: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        policy = self._policy_document(snapshot)
        transition_id = new_id("revpass-transition")
        sequence = int(parent["sequence"]) + 1 if parent else 1
        created_at = utc_now()
        document = {
            "schemaVersion": TRANSITION_SCHEMA_VERSION,
            "transitionId": transition_id,
            "trackId": track["id"],
            "projectId": track["project_id"],
            "branchName": track["branch_name"],
            "sequence": sequence,
            "parentTransitionId": parent["id"] if parent else None,
            "parentTransitionDigest": parent["record_digest"] if parent else None,
            "fromPassId": parent["to_pass_id"] if parent else None,
            "toPassId": to_pass_id,
            "policySnapshotId": snapshot["id"],
            "policyDigest": policy["policyDigest"],
            "baseVersionId": policy["baseVersionId"],
            "baseVersionDigest": policy["baseVersionDigest"],
            "reason": reason,
            "actorId": actor_id,
            "createdAt": created_at,
            "authority": _copy(STORE_AUTHORITY),
        }
        document["recordDigest"] = _digest(document)
        cx.execute(
            """INSERT INTO revision_pass_transitions(
               id,track_id,sequence,parent_transition_id,parent_transition_digest,from_pass_id,
               to_pass_id,policy_snapshot_id,policy_digest,base_version_id,base_version_digest,
               reason,record_json,record_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                transition_id, track["id"], sequence, document["parentTransitionId"],
                document["parentTransitionDigest"], document["fromPassId"], to_pass_id,
                snapshot["id"], policy["policyDigest"], policy["baseVersionId"],
                policy["baseVersionDigest"], reason, json_dump(document), document["recordDigest"],
                actor_id, created_at,
            ),
        )
        self.db.append_event(
            "revision-pass.transition-appended",
            "revision-pass-track",
            track["id"],
            {
                "projectId": track["project_id"],
                "branchName": track["branch_name"],
                "transitionId": transition_id,
                "parentTransitionId": document["parentTransitionId"],
                "fromPassId": document["fromPassId"],
                "toPassId": to_pass_id,
                "policySnapshotId": snapshot["id"],
                "policyDigest": policy["policyDigest"],
                "recordDigest": document["recordDigest"],
                **STORE_AUTHORITY,
            },
            actor_id=actor_id,
            causation_id=document["parentTransitionId"],
            correlation_id=track["id"],
            connection=cx,
        )
        stored = self._one(cx, "SELECT * FROM revision_pass_transitions WHERE id=?", (transition_id,))
        if stored is None:
            raise RevisionPassStoreError("revision_pass_store_write_failed", "pass transition was not stored")
        return stored

    def create_track(
        self,
        policy: Mapping[str, Any],
        *,
        branch_name: str | None = None,
        initial_pass_id: str = "macro-architecture",
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        validated = validate_revision_pass_policy(policy)
        initial_pass_id = _pass_id(initial_pass_id, "initialPassId")
        actor_id = _text(actor_id, "actorId", 200)
        try:
            with self.db.transaction() as cx:
                head = self._current_head(cx, validated["projectId"])
                resolved_branch = _text(branch_name or head["branchName"], "branchName", 300)
                self._assert_policy_head(validated, head, resolved_branch)
                existing = self._one(
                    cx,
                    "SELECT id FROM revision_pass_tracks WHERE project_id=? AND branch_name=?",
                    (validated["projectId"], resolved_branch),
                )
                if existing is not None:
                    raise RevisionPassStoreError(
                        "revision_pass_track_exists",
                        "a revision-pass track already exists for this project branch",
                    )
                track_id = new_id("revpass-track")
                created_at = utc_now()
                cx.execute(
                    "INSERT INTO revision_pass_tracks(id,project_id,branch_name,created_by,created_at) VALUES(?,?,?,?,?)",
                    (track_id, validated["projectId"], resolved_branch, actor_id, created_at),
                )
                track = self._track_row(cx, validated["projectId"], resolved_branch)
                self.db.append_event(
                    "revision-pass.track-created",
                    "revision-pass-track",
                    track_id,
                    {
                        "projectId": validated["projectId"],
                        "branchName": resolved_branch,
                        "initialPassId": initial_pass_id,
                        **STORE_AUTHORITY,
                    },
                    actor_id=actor_id,
                    correlation_id=track_id,
                    connection=cx,
                )
                snapshot = self._insert_policy_snapshot(cx, track, validated, actor_id)
                self._append_transition(
                    cx, track, snapshot, initial_pass_id,
                    "Initialize the ordered revision-pass track.", actor_id, None,
                )
        except sqlite3.IntegrityError as error:
            raise RevisionPassStoreError("revision_pass_store_conflict", "revision-pass track append conflicted") from error
        return self.current(validated["projectId"], resolved_branch)

    def transition(
        self,
        project_id: str,
        branch_name: str,
        to_pass_id: str,
        *,
        reason: str,
        expected_transition_id: str,
        actor_id: str = "human:operator",
        policy: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        branch_name = _text(branch_name, "branchName", 300)
        to_pass_id = _pass_id(to_pass_id, "toPassId")
        reason = _text(reason, "reason")
        expected_transition_id = _text(expected_transition_id, "expectedTransitionId", 300)
        actor_id = _text(actor_id, "actorId", 200)
        validated_policy = validate_revision_pass_policy(policy) if policy is not None else None
        try:
            with self.db.transaction() as cx:
                track = self._track_row(cx, project_id, branch_name)
                current = self._current_transition_row(cx, track["id"])
                if current["id"] != expected_transition_id:
                    raise StaleRevisionPassStateError(
                        "revision_pass_transition_stale",
                        "revision-pass transition parent is stale; refresh before changing passes",
                    )
                if validated_policy is not None:
                    if validated_policy["projectId"] != project_id:
                        raise RevisionPassStoreError("revision_pass_policy_project_mismatch", "policy belongs to another project")
                    head = self._current_head(cx, project_id)
                    self._assert_policy_head(validated_policy, head, branch_name)
                    snapshot = self._insert_policy_snapshot(cx, track, validated_policy, actor_id)
                else:
                    snapshot = self._policy_row(cx, current["policy_snapshot_id"])
                    current_policy = self._policy_document(snapshot)
                    head = self._current_head(cx, project_id)
                    self._assert_policy_head(current_policy, head, branch_name)
                if current["to_pass_id"] == to_pass_id and current["policy_snapshot_id"] == snapshot["id"]:
                    raise RevisionPassStoreError("revision_pass_transition_noop", "pass transition would not change pass or policy")
                appended = self._append_transition(cx, track, snapshot, to_pass_id, reason, actor_id, current)
                transition_id = appended["id"]
        except sqlite3.IntegrityError as error:
            raise StaleRevisionPassStateError(
                "revision_pass_transition_stale",
                "revision-pass transition parent moved during append",
            ) from error
        projection = self.current(project_id, branch_name)
        if projection["currentTransition"]["transitionId"] != transition_id:
            raise RevisionPassStoreError("revision_pass_store_projection_stale", "appended pass transition is not current")
        return projection

    def _decision_rows(
        self,
        cx: sqlite3.Connection,
        track_id: str,
        policy_snapshot_id: str,
    ) -> list[dict[str, Any]]:
        return self._all(
            cx,
            """SELECT * FROM revision_pass_decisions
               WHERE track_id=? AND policy_snapshot_id=? ORDER BY chain_sequence""",
            (track_id, policy_snapshot_id),
        )

    def _decision_documents(self, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = []
        expected_sequence = 1
        for row in rows:
            payload = json_load(str(row["payload_json"]), None)
            if not isinstance(payload, dict):
                raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass decision is not JSON")
            try:
                decision = validate_revision_pass_decision(payload)
            except RevisionPassPolicyError as error:
                raise RevisionPassStoreError("revision_pass_store_tampered", f"stored pass decision failed validation: {error}") from error
            if int(row["chain_sequence"]) != expected_sequence:
                raise RevisionPassStoreError("revision_pass_store_stale_tail", "stored pass decision sequence is not contiguous")
            expected_sequence += 1
            expected = {
                "decision_id": decision["decisionId"],
                "evaluation_id": decision["evaluationId"],
                "status": decision["status"],
                "scheduled_pass_id": decision["scheduledPassId"],
                "exception_id": decision["exceptionId"],
                "previous_decision_digest": decision["previousDecisionDigest"],
                "record_digest": decision["recordDigest"],
            }
            if any(row[key] != value for key, value in expected.items()):
                raise RevisionPassStoreError("revision_pass_store_tampered", "stored pass decision columns drifted from its payload")
            documents.append(decision)
        try:
            validate_revision_pass_history(documents)
        except RevisionPassPolicyError as error:
            raise RevisionPassStoreError("revision_pass_store_stale_tail", f"stored pass decision chain is invalid: {error}") from error
        return documents

    @staticmethod
    def _decision_tail(documents: Sequence[Mapping[str, Any]]) -> str | None:
        return documents[-1]["recordDigest"] if documents else None

    def evaluate_and_append(
        self,
        project_id: str,
        branch_name: str,
        request: Mapping[str, Any],
        *,
        expected_transition_id: str,
        expected_decision_digest: str | None,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        branch_name = _text(branch_name, "branchName", 300)
        expected_transition_id = _text(expected_transition_id, "expectedTransitionId", 300)
        actor_id = _text(actor_id, "actorId", 200)
        request_input = _copy(dict(request))
        try:
            with self.db.transaction() as cx:
                track = self._track_row(cx, project_id, branch_name)
                existing = self._one(
                    cx,
                    "SELECT * FROM revision_pass_evaluations WHERE track_id=? AND evaluation_id=?",
                    (track["id"], request_input.get("evaluationId")),
                )
                if existing is not None:
                    stored_request = json_load(str(existing["request_json"]), None)
                    if stored_request != request_input:
                        raise RevisionPassStoreError(
                            "revision_pass_evaluation_identity_conflict",
                            "evaluation identity already names a different request",
                        )
                    self._replay_evaluation_row(cx, existing)
                    document = self._evaluation_document(cx, existing, include_decisions=True)
                    document["idempotentReplay"] = True
                    return document

                current = self._current_transition_row(cx, track["id"])
                if current["id"] != expected_transition_id:
                    raise StaleRevisionPassStateError(
                        "revision_pass_transition_stale",
                        "revision-pass evaluation names a stale current pass transition",
                    )
                snapshot = self._policy_row(cx, current["policy_snapshot_id"])
                policy = self._policy_document(snapshot)
                validated_request = validate_revision_pass_request(request_input, policy)
                if validated_request["projectId"] != project_id:
                    raise RevisionPassStoreError("revision_pass_request_project_mismatch", "gate request belongs to another project")
                if validated_request["currentPassId"] != current["to_pass_id"]:
                    raise StaleRevisionPassStateError(
                        "revision_pass_current_pass_stale",
                        "gate request does not name the current project-branch pass",
                    )
                head = self._current_head(cx, project_id)
                self._assert_policy_head(policy, head, branch_name)
                decision_rows = self._decision_rows(cx, track["id"], snapshot["id"])
                prior_decisions = self._decision_documents(decision_rows)
                tail = self._decision_tail(prior_decisions)
                if expected_decision_digest != tail or validated_request["previousDecisionDigest"] != tail:
                    raise StaleRevisionPassStateError(
                        "revision_pass_decision_tail_stale",
                        "revision-pass decision tail moved; refresh before evaluating",
                    )
                result = evaluate_revision_pass_gate(
                    policy,
                    validated_request,
                    current_accepted_head={
                        "projectId": project_id,
                        "versionId": head["versionId"],
                        "digest": head["digest"],
                    },
                    previous_decisions=prior_decisions,
                )
                evaluation_row_id = new_id("revpass-evaluation")
                created_at = utc_now()
                request_digest = _digest(validated_request)
                cx.execute(
                    """INSERT INTO revision_pass_evaluations(
                       id,evaluation_id,track_id,transition_id,policy_snapshot_id,project_id,
                       branch_name,base_version_id,base_version_digest,accepted_head_version_id,
                       accepted_head_digest,request_json,request_digest,result_json,result_digest,
                       previous_decision_digest,terminal_decision_digest,decision_count,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        evaluation_row_id, result["evaluationId"], track["id"], current["id"],
                        snapshot["id"], project_id, branch_name, result["baseVersionId"],
                        result["baseVersionDigest"], head["versionId"], head["digest"],
                        json_dump(validated_request), request_digest, json_dump(result),
                        result["resultDigest"], result["previousDecisionDigest"],
                        result["terminalDecisionDigest"], result["decisionCount"], actor_id, created_at,
                    ),
                )
                chain_sequence = len(prior_decisions)
                for ordinal, decision in enumerate(result["decisions"], start=1):
                    chain_sequence += 1
                    row_id = new_id("revpass-decision-row")
                    cx.execute(
                        """INSERT INTO revision_pass_decisions(
                           id,decision_id,evaluation_row_id,evaluation_id,track_id,policy_snapshot_id,
                           chain_sequence,evaluation_ordinal,status,scheduled_pass_id,exception_id,
                           previous_decision_digest,record_digest,payload_json,actor_id,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            row_id, decision["decisionId"], evaluation_row_id, decision["evaluationId"],
                            track["id"], snapshot["id"], chain_sequence, ordinal, decision["status"],
                            decision["scheduledPassId"], decision["exceptionId"],
                            decision["previousDecisionDigest"], decision["recordDigest"],
                            json_dump(decision), actor_id, created_at,
                        ),
                    )
                    self.db.append_event(
                        "revision-pass.decision-appended",
                        "revision-pass-decision",
                        decision["decisionId"],
                        {
                            "projectId": project_id,
                            "branchName": branch_name,
                            "trackId": track["id"],
                            "evaluationId": result["evaluationId"],
                            "transitionId": current["id"],
                            "policySnapshotId": snapshot["id"],
                            "decisionId": decision["decisionId"],
                            "status": decision["status"],
                            "scheduledPassId": decision["scheduledPassId"],
                            "exceptionId": decision["exceptionId"],
                            "previousDecisionDigest": decision["previousDecisionDigest"],
                            "recordDigest": decision["recordDigest"],
                            **STORE_AUTHORITY,
                        },
                        actor_id=actor_id,
                        causation_id=decision["previousDecisionDigest"],
                        correlation_id=result["evaluationId"],
                        connection=cx,
                    )
                self.db.append_event(
                    "revision-pass.evaluation-appended",
                    "revision-pass-evaluation",
                    result["evaluationId"],
                    {
                        "projectId": project_id,
                        "branchName": branch_name,
                        "trackId": track["id"],
                        "transitionId": current["id"],
                        "policySnapshotId": snapshot["id"],
                        "requestDigest": request_digest,
                        "resultDigest": result["resultDigest"],
                        "previousDecisionDigest": result["previousDecisionDigest"],
                        "terminalDecisionDigest": result["terminalDecisionDigest"],
                        "decisionCount": result["decisionCount"],
                        "counts": result["counts"],
                        **STORE_AUTHORITY,
                    },
                    actor_id=actor_id,
                    causation_id=validated_request["transactionId"],
                    correlation_id=result["evaluationId"],
                    connection=cx,
                )
                stored = self._one(cx, "SELECT * FROM revision_pass_evaluations WHERE id=?", (evaluation_row_id,))
                if stored is None:
                    raise RevisionPassStoreError("revision_pass_store_write_failed", "gate evaluation was not stored")
                document = self._evaluation_document(cx, stored, include_decisions=True)
                document["idempotentReplay"] = False
                return document
        except sqlite3.IntegrityError as error:
            raise StaleRevisionPassStateError(
                "revision_pass_decision_tail_stale",
                "revision-pass evaluation lost an append race and was not stored",
            ) from error

    def _evaluation_document(
        self,
        cx: sqlite3.Connection,
        row: Mapping[str, Any],
        *,
        include_decisions: bool,
    ) -> dict[str, Any]:
        request = json_load(str(row["request_json"]), None)
        result = json_load(str(row["result_json"]), None)
        if not isinstance(request, dict) or not isinstance(result, dict):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored gate request/result is not JSON")
        snapshot = self._policy_row(cx, row["policy_snapshot_id"])
        policy = self._policy_document(snapshot)
        try:
            validated_request = validate_revision_pass_request(request, policy)
            validated_result = validate_revision_pass_result(result)
        except RevisionPassPolicyError as error:
            raise RevisionPassStoreError("revision_pass_store_tampered", f"stored gate request/result failed validation: {error}") from error
        if _digest(validated_request) != row["request_digest"] or validated_result["resultDigest"] != row["result_digest"]:
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored gate request/result digest drifted")
        shared = {
            "evaluationId": "evaluationId",
            "transactionId": "transactionId",
            "projectId": "projectId",
            "baseVersionId": "baseVersionId",
            "baseVersionDigest": "baseVersionDigest",
            "policyDigest": "policyDigest",
            "currentPassId": "currentPassId",
            "evaluatedAt": "evaluatedAt",
            "previousDecisionDigest": "previousDecisionDigest",
        }
        if any(validated_request[request_key] != validated_result[result_key] for request_key, result_key in shared.items()):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored gate request/result lineage drifted")
        expected = {
            "evaluation_id": validated_result["evaluationId"],
            "project_id": validated_result["projectId"],
            "base_version_id": validated_result["baseVersionId"],
            "base_version_digest": validated_result["baseVersionDigest"],
            "accepted_head_version_id": validated_result["baseVersionId"],
            "accepted_head_digest": validated_result["baseVersionDigest"],
            "previous_decision_digest": validated_result["previousDecisionDigest"],
            "terminal_decision_digest": validated_result["terminalDecisionDigest"],
            "decision_count": validated_result["decisionCount"],
        }
        if any(row[key] != value for key, value in expected.items()):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored gate evaluation columns drifted from its result")
        decision_rows = self._all(
            cx,
            "SELECT * FROM revision_pass_decisions WHERE evaluation_row_id=? ORDER BY evaluation_ordinal",
            (row["id"],),
        )
        decisions: list[dict[str, Any]] = []
        for ordinal, decision_row in enumerate(decision_rows, start=1):
            if int(decision_row["evaluation_ordinal"]) != ordinal:
                raise RevisionPassStoreError("revision_pass_store_tampered", "stored evaluation decision ordinals are not contiguous")
            payload = json_load(str(decision_row["payload_json"]), None)
            if not isinstance(payload, dict):
                raise RevisionPassStoreError("revision_pass_store_tampered", "stored evaluation decision is not JSON")
            try:
                decisions.append(validate_revision_pass_decision(payload))
            except RevisionPassPolicyError as error:
                raise RevisionPassStoreError("revision_pass_store_tampered", f"stored evaluation decision failed validation: {error}") from error
        if decisions != validated_result["decisions"] or len(decisions) != int(row["decision_count"]):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored evaluation decision projection does not match its sealed result")
        document = {
            "schemaVersion": EVALUATION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "evaluationStoreId": row["id"],
            "evaluationId": row["evaluation_id"],
            "trackId": row["track_id"],
            "transitionId": row["transition_id"],
            "policySnapshotId": row["policy_snapshot_id"],
            "projectId": row["project_id"],
            "branchName": row["branch_name"],
            "acceptedHeadBinding": {
                "projectId": row["project_id"],
                "versionId": row["accepted_head_version_id"],
                "digest": row["accepted_head_digest"],
            },
            "policy": policy,
            "gateRequest": validated_request,
            "gateResult": validated_result,
            "requestDigest": row["request_digest"],
            "resultDigest": row["result_digest"],
            "previousDecisionDigest": row["previous_decision_digest"],
            "terminalDecisionDigest": row["terminal_decision_digest"],
            "decisionCount": row["decision_count"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "authority": _copy(STORE_AUTHORITY),
        }
        if include_decisions:
            document["decisions"] = decisions
        return document

    def current(self, project_id: str, branch_name: str) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        branch_name = _text(branch_name, "branchName", 300)
        cx = self.db.connection
        track = self._track_row(cx, project_id, branch_name)
        transition_row = self._current_transition_row(cx, track["id"])
        transition = self._transition_document(transition_row)
        snapshot = self._policy_row(cx, transition_row["policy_snapshot_id"])
        policy = self._policy_document(snapshot)
        if (
            transition["projectId"] != project_id
            or transition["branchName"] != branch_name
            or transition["policyDigest"] != policy["policyDigest"]
            or transition["baseVersionId"] != policy["baseVersionId"]
            or transition["baseVersionDigest"] != policy["baseVersionDigest"]
        ):
            raise RevisionPassStoreError("revision_pass_store_tampered", "current pass projection drifted from its track or policy")
        decisions = self._decision_documents(self._decision_rows(cx, track["id"], snapshot["id"]))
        return {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "trackId": track["id"],
            "projectId": project_id,
            "branchName": branch_name,
            "currentPassId": transition["toPassId"],
            "currentPassOrdinal": PASS_ORDINALS[transition["toPassId"]],
            "currentTransition": transition,
            "policySnapshotId": snapshot["id"],
            "policy": policy,
            "decisionTailDigest": self._decision_tail(decisions),
            "decisionCount": len(decisions),
            "createdBy": track["created_by"],
            "createdAt": track["created_at"],
            "authority": _copy(STORE_AUTHORITY),
        }

    def get_evaluation(
        self,
        project_id: str,
        branch_name: str,
        evaluation_id: str,
        *,
        include_decisions: bool = True,
    ) -> dict[str, Any] | None:
        project_id = _text(project_id, "projectId", 300)
        branch_name = _text(branch_name, "branchName", 300)
        evaluation_id = _text(evaluation_id, "evaluationId", 300)
        row = self.db.one(
            """SELECT e.* FROM revision_pass_evaluations e
               JOIN revision_pass_tracks t ON t.id=e.track_id
               WHERE e.project_id=? AND e.branch_name=? AND e.evaluation_id=?
                 AND t.project_id=? AND t.branch_name=?""",
            (project_id, branch_name, evaluation_id, project_id, branch_name),
        )
        if row is None:
            return None
        return self._evaluation_document(self.db.connection, row, include_decisions=include_decisions)

    def history(
        self,
        project_id: str,
        *,
        branch_name: str | None = None,
        include_evaluations: bool = True,
        include_decisions: bool = False,
    ) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        clauses = ["project_id=?"]
        params: list[Any] = [project_id]
        if branch_name is not None:
            branch_name = _text(branch_name, "branchName", 300)
            clauses.append("branch_name=?")
            params.append(branch_name)
        tracks = self.db.all(
            "SELECT * FROM revision_pass_tracks WHERE " + " AND ".join(clauses) + " ORDER BY branch_name",
            tuple(params),
        )
        items: list[dict[str, Any]] = []
        evaluation_count = 0
        decision_count = 0
        for track in tracks:
            transition_rows = self.db.all(
                "SELECT * FROM revision_pass_transitions WHERE track_id=? ORDER BY sequence",
                (track["id"],),
            )
            transitions = [self._transition_document(row) for row in transition_rows]
            evaluation_rows = self.db.all(
                "SELECT * FROM revision_pass_evaluations WHERE track_id=? ORDER BY created_at,id",
                (track["id"],),
            )
            evaluation_count += len(evaluation_rows)
            evaluations: list[dict[str, Any]] = []
            for row in evaluation_rows:
                document = self._evaluation_document(
                    self.db.connection, row, include_decisions=include_decisions,
                )
                decision_count += int(document["decisionCount"])
                if include_evaluations:
                    evaluations.append(document)
            current = transitions[-1] if transitions else None
            items.append({
                "trackId": track["id"],
                "projectId": project_id,
                "branchName": track["branch_name"],
                "currentPassId": current["toPassId"] if current else None,
                "currentTransitionId": current["transitionId"] if current else None,
                "transitions": transitions,
                "evaluationCount": len(evaluation_rows),
                **({"evaluations": evaluations} if include_evaluations else {}),
            })
        return {
            "schemaVersion": HISTORY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "branchName": branch_name,
            "tracks": items,
            "counts": {
                "tracks": len(items),
                "transitions": sum(len(item["transitions"]) for item in items),
                "evaluations": evaluation_count,
                "decisions": decision_count,
            },
            "authority": _copy(STORE_AUTHORITY),
        }

    def _replay_evaluation_row(self, cx: sqlite3.Connection, row: Mapping[str, Any]) -> dict[str, Any]:
        stored = self._evaluation_document(cx, row, include_decisions=True)
        version = self._one(
            cx,
            "SELECT project_id,content_digest FROM manuscript_versions WHERE id=?",
            (row["accepted_head_version_id"],),
        )
        if (
            version is None
            or version["project_id"] != row["project_id"]
            or version["content_digest"] != row["accepted_head_digest"]
        ):
            raise RevisionPassStoreError("revision_pass_store_tampered", "stored accepted-head binding no longer verifies")
        all_rows = self._decision_rows(cx, row["track_id"], row["policy_snapshot_id"])
        prior_rows = [item for item in all_rows if int(item["chain_sequence"]) < int(
            self._one(
                cx,
                "SELECT MIN(chain_sequence) AS first_sequence FROM revision_pass_decisions WHERE evaluation_row_id=?",
                (row["id"],),
            )["first_sequence"]
        )]
        prior = self._decision_documents(prior_rows)
        try:
            replay = replay_revision_pass_result(
                stored["policy"],
                stored["gateRequest"],
                stored["gateResult"],
                current_accepted_head=stored["acceptedHeadBinding"],
                previous_decisions=prior,
            )
        except RevisionPassPolicyError as error:
            raise RevisionPassStoreError("revision_pass_store_replay_mismatch", f"stored gate evaluation failed exact replay: {error}") from error
        return {
            "ok": True,
            "schemaVersion": "hapa.revision-pass-store-replay.v1",
            "storeVersion": STORE_VERSION,
            "projectId": row["project_id"],
            "branchName": row["branch_name"],
            "evaluationId": row["evaluation_id"],
            "requestDigest": row["request_digest"],
            "resultDigest": replay["resultDigest"],
            "terminalDecisionDigest": replay["terminalDecisionDigest"],
            "decisionCount": replay["decisionCount"],
            "writePerformed": False,
            "authority": _copy(STORE_AUTHORITY),
        }

    def replay(self, project_id: str, branch_name: str, evaluation_id: str) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        branch_name = _text(branch_name, "branchName", 300)
        evaluation_id = _text(evaluation_id, "evaluationId", 300)
        row = self.db.one(
            """SELECT * FROM revision_pass_evaluations
               WHERE project_id=? AND branch_name=? AND evaluation_id=?""",
            (project_id, branch_name, evaluation_id),
        )
        if row is None:
            raise KeyError(evaluation_id)
        return self._replay_evaluation_row(self.db.connection, row)

    def recover(self, project_id: str, *, branch_name: str | None = None) -> dict[str, Any]:
        project_id = _text(project_id, "projectId", 300)
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise KeyError(project_id)
        history = self.history(
            project_id,
            branch_name=branch_name,
            include_evaluations=False,
            include_decisions=False,
        )
        policy_count = 0
        replay_count = 0
        for item in history["tracks"]:
            track_id = item["trackId"]
            snapshots = self.db.all(
                "SELECT * FROM revision_pass_policy_snapshots WHERE track_id=? ORDER BY created_at,id",
                (track_id,),
            )
            policy_count += len(snapshots)
            snapshot_ids = set()
            for snapshot in snapshots:
                policy = self._policy_document(snapshot)
                if snapshot["project_id"] != project_id or snapshot["branch_name"] != item["branchName"]:
                    raise RevisionPassStoreError("revision_pass_store_tampered", "policy snapshot escaped its project branch")
                version = self.db.one(
                    "SELECT project_id,content_digest FROM manuscript_versions WHERE id=?",
                    (policy["baseVersionId"],),
                )
                if version is None or version["project_id"] != project_id or version["content_digest"] != policy["baseVersionDigest"]:
                    raise RevisionPassStoreError("revision_pass_store_tampered", "policy base manuscript binding does not verify")
                snapshot_ids.add(snapshot["id"])

            transition_rows = self.db.all(
                "SELECT * FROM revision_pass_transitions WHERE track_id=? ORDER BY sequence",
                (track_id,),
            )
            if not transition_rows:
                raise RevisionPassStoreError("revision_pass_store_stale_tail", "revision-pass track has no transition root")
            parent_id = None
            parent_digest = None
            parent_pass_id = None
            for sequence, transition_row in enumerate(transition_rows, start=1):
                transition = self._transition_document(transition_row)
                if (
                    transition["sequence"] != sequence
                    or transition["parentTransitionId"] != parent_id
                    or transition["parentTransitionDigest"] != parent_digest
                    or transition["fromPassId"] != parent_pass_id
                    or transition["policySnapshotId"] not in snapshot_ids
                    or transition["projectId"] != project_id
                    or transition["branchName"] != item["branchName"]
                ):
                    raise RevisionPassStoreError("revision_pass_store_stale_tail", "pass transition lineage is not a single project-branch chain")
                snapshot = next(value for value in snapshots if value["id"] == transition["policySnapshotId"])
                if (
                    transition["policyDigest"] != snapshot["policy_digest"]
                    or transition["baseVersionId"] != snapshot["base_version_id"]
                    or transition["baseVersionDigest"] != snapshot["base_version_digest"]
                ):
                    raise RevisionPassStoreError("revision_pass_store_tampered", "pass transition policy binding drifted")
                parent_id = transition["transitionId"]
                parent_digest = transition["recordDigest"]
                parent_pass_id = transition["toPassId"]

            for snapshot in snapshots:
                decision_rows = self._decision_rows(self.db.connection, track_id, snapshot["id"])
                self._decision_documents(decision_rows)
            evaluation_rows = self.db.all(
                "SELECT * FROM revision_pass_evaluations WHERE track_id=? ORDER BY created_at,id",
                (track_id,),
            )
            for evaluation in evaluation_rows:
                if evaluation["project_id"] != project_id or evaluation["branch_name"] != item["branchName"]:
                    raise RevisionPassStoreError("revision_pass_store_tampered", "evaluation escaped its project branch")
                transition = self.db.one(
                    "SELECT * FROM revision_pass_transitions WHERE id=? AND track_id=?",
                    (evaluation["transition_id"], track_id),
                )
                if transition is None or transition["policy_snapshot_id"] != evaluation["policy_snapshot_id"]:
                    raise RevisionPassStoreError("revision_pass_store_tampered", "evaluation transition binding does not verify")
                transition_document = self._transition_document(transition)
                stored_evaluation = self._evaluation_document(
                    self.db.connection, evaluation, include_decisions=False,
                )
                if stored_evaluation["gateRequest"]["currentPassId"] != transition_document["toPassId"]:
                    raise RevisionPassStoreError("revision_pass_store_tampered", "evaluation was not bound to its recorded current pass")
                self._replay_evaluation_row(self.db.connection, evaluation)
                replay_count += 1
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "branchName": branch_name,
            "valid": True,
            "trackCount": history["counts"]["tracks"],
            "policySnapshotCount": policy_count,
            "transitionCount": history["counts"]["transitions"],
            "evaluationCount": history["counts"]["evaluations"],
            "decisionCount": history["counts"]["decisions"],
            "replayedEvaluationCount": replay_count,
            "repairAvailable": False,
            "writePerformed": False,
            "authority": _copy(STORE_AUTHORITY),
        }
