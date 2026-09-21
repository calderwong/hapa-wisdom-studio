from __future__ import annotations

import copy
import hashlib
import secrets
import sqlite3
from typing import Any, Callable, Mapping, Sequence

from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now


STORE_VERSION = "hapa-blind-evaluation-store/1.0.0"
PROFILE_SCHEMA_VERSION = "hapa.reader-profile.v1"
SESSION_SCHEMA_VERSION = "hapa.blind-evaluation-session.v1"
PACKET_SCHEMA_VERSION = "hapa.blind-evaluation-packet.v1"
RESULT_SCHEMA_VERSION = "hapa.blind-evaluation-result.v1"
SEAL_SCHEMA_VERSION = "hapa.blind-evaluation-seal.v1"
REPLAY_SCHEMA_VERSION = "hapa.blind-evaluation-replay.v1"
PROVIDER_PARTICIPANT_VERIFICATION_VERSION = "hapa.blind-reader-invocation-verification.v1"

REQUIRED_ROLES = ("primary", "companion", "sentinel", "holistic")
SCORE_DIMENSIONS = (
    "goalFit",
    "clarity",
    "engagement",
    "continuity",
    "voicePreservation",
)
MAX_SAMPLE_CHARACTERS = 120_000

BLINDING_POLICY = {
    "versionLabelsHidden": True,
    "branchNamesHidden": True,
    "changeSummariesHidden": True,
    "advocatePreferencesHidden": True,
    "cardRecommendationsHidden": True,
    "sampleOrderRandomized": True,
}

NO_MUTATION_AUTHORITY = {
    "evaluationOnly": True,
    "proposalOnly": True,
    "acceptanceAuthority": False,
    "acceptedHeadMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
}


class BlindEvaluationError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _text(value: Any, label: str, maximum: int = 8_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} exceeds its safe text contract",
            status=400,
        )
    return result


def _identifier(value: Any, label: str) -> str:
    result = _text(value, label, 240)
    if any(character.isspace() for character in result):
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} must not contain whitespace",
            status=400,
        )
    return result


def _human_actor(value: Any, label: str = "actorId") -> str:
    actor = _identifier(value, label)
    if actor != "human" and not actor.startswith("human:"):
        raise BlindEvaluationError(
            "blind_evaluation_human_authority_required",
            "reader-profile revisions require an explicit human actor",
            status=403,
        )
    return actor


def _exact(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _list(
    value: Any,
    label: str,
    *,
    maximum_items: int = 24,
    maximum_text: int = 1_000,
    allow_empty: bool = True,
) -> list[str]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes, bytearray))
        or len(value) > maximum_items
        or (not allow_empty and not value)
    ):
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} must be a bounded list",
            status=400,
        )
    result = [_text(item, f"{label}[{index}]", maximum_text) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} values must be unique",
            status=400,
        )
    return result


def validate_reader_profile(value: Mapping[str, Any]) -> dict[str, Any]:
    profile = _exact(
        value,
        {
            "schemaVersion",
            "name",
            "description",
            "audienceSignals",
            "intendedReaderExperience",
            "genreExpectations",
            "sensitivities",
            "priorities",
        },
        "readerProfile",
    )
    if profile["schemaVersion"] != PROFILE_SCHEMA_VERSION:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            "readerProfile.schemaVersion is unsupported",
            status=400,
        )
    profile["name"] = _text(profile["name"], "readerProfile.name", 200)
    profile["description"] = _text(profile["description"], "readerProfile.description", 2_000)
    for key in (
        "audienceSignals",
        "intendedReaderExperience",
        "genreExpectations",
        "sensitivities",
    ):
        profile[key] = _list(profile[key], f"readerProfile.{key}")
    if not isinstance(profile["priorities"], Sequence) or isinstance(
        profile["priorities"], (str, bytes, bytearray)
    ) or not 1 <= len(profile["priorities"]) <= 12:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            "readerProfile.priorities must contain 1 to 12 priorities",
            status=400,
        )
    priorities: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(profile["priorities"]):
        priority = _exact(raw, {"id", "label", "weight"}, f"readerProfile.priorities[{index}]")
        priority["id"] = _identifier(priority["id"], f"readerProfile.priorities[{index}].id")
        if priority["id"] in seen:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "readerProfile priority ids must be unique",
                status=400,
            )
        priority["label"] = _text(priority["label"], f"readerProfile.priorities[{index}].label", 400)
        weight = priority["weight"]
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 < weight <= 1:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                f"readerProfile.priorities[{index}].weight must be greater than zero and at most one",
                status=400,
            )
        priority["weight"] = round(float(weight), 6)
        priorities.append(priority)
        seen.add(priority["id"])
    profile["priorities"] = priorities
    return profile


def _scope(value: Mapping[str, Any] | None, baseline_length: int, candidate_length: int) -> dict[str, Any]:
    if value is None:
        if max(baseline_length, candidate_length) > MAX_SAMPLE_CHARACTERS:
            raise BlindEvaluationError(
                "blind_evaluation_scope_required",
                "novel-scale comparisons require an explicit bounded scope",
                status=400,
            )
        return {
            "label": "Full submitted versions",
            "baseline": {"startOffset": 0, "endOffset": baseline_length},
            "candidate": {"startOffset": 0, "endOffset": candidate_length},
        }
    item = _exact(value, {"label", "baseline", "candidate"}, "scope")
    item["label"] = _text(item["label"], "scope.label", 400)
    for key, length in (("baseline", baseline_length), ("candidate", candidate_length)):
        bounds = _exact(item[key], {"startOffset", "endOffset"}, f"scope.{key}")
        start, end = bounds["startOffset"], bounds["endOffset"]
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, int)
            or not isinstance(end, int)
            or start < 0
            or end <= start
            or end > length
            or end - start > MAX_SAMPLE_CHARACTERS
        ):
            raise BlindEvaluationError(
                "blind_evaluation_scope_invalid",
                f"scope.{key} must identify 1 to {MAX_SAMPLE_CHARACTERS} characters in its version",
                status=400,
            )
        item[key] = bounds
    return item


def _participant(value: Mapping[str, Any], profile_revision_id: str) -> dict[str, Any]:
    participant = _exact(
        value,
        {
            "actorId",
            "participantType",
            "audienceProfileRevisionId",
            "audienceMatchRationale",
            "executionProvenance",
        },
        "participant",
    )
    participant["actorId"] = _identifier(participant["actorId"], "participant.actorId")
    if participant["participantType"] not in {"human", "provider-model"}:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            "participant.participantType must be human or provider-model",
            status=400,
        )
    if participant["audienceProfileRevisionId"] != profile_revision_id:
        raise BlindEvaluationError(
            "blind_evaluation_audience_mismatch",
            "participant must use the session's pinned reader profile revision",
            status=409,
        )
    participant["audienceMatchRationale"] = _text(
        participant["audienceMatchRationale"],
        "participant.audienceMatchRationale",
        2_000,
    )
    provenance = participant["executionProvenance"]
    if participant["participantType"] == "human":
        if provenance is not None:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "human participation must not claim provider execution provenance",
                status=400,
            )
    else:
        provenance = _exact(
            provenance,
            {
                "providerId",
                "providerVersion",
                "modelId",
                "modelVersion",
                "invocationId",
                "verificationStatus",
            },
            "participant.executionProvenance",
        )
        for key in ("providerId", "providerVersion", "modelId", "modelVersion", "invocationId"):
            provenance[key] = _identifier(provenance[key], f"participant.executionProvenance.{key}")
        if provenance["verificationStatus"] != "verified":
            raise BlindEvaluationError(
                "blind_evaluation_provider_unverified",
                "provider-model participation requires verified execution provenance",
                status=409,
            )
        participant["executionProvenance"] = provenance
    return participant


class BlindEvaluationStore:
    """Append-only, audience-matched A/B evaluation with delayed unblinding.

    Reviewer packets never expose version ids, branch names, change summaries,
    Card recommendations, or Advocate preferences. A separately stored mapping
    is revealed only by the immutable seal after all four required reader roles
    have submitted grounded results. Sealing evaluates; it cannot accept prose.
    """

    def __init__(
        self,
        db: Database,
        *,
        random_bit: Callable[[], int] | None = None,
        provider_participant_verifier: Callable[[Mapping[str, Any]], Mapping[str, Any] | None] | None = None,
    ):
        self.db = db
        self._random_bit = random_bit or (lambda: secrets.randbits(1))
        self._provider_participant_verifier = provider_participant_verifier
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS reader_profiles (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              current_revision_id TEXT,
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reader_profiles_project
              ON reader_profiles(project_id, created_at);

            CREATE TABLE IF NOT EXISTS reader_profile_revisions (
              id TEXT PRIMARY KEY,
              profile_id TEXT NOT NULL REFERENCES reader_profiles(id),
              project_id TEXT NOT NULL REFERENCES projects(id),
              revision_number INTEGER NOT NULL CHECK(revision_number > 0),
              parent_revision_id TEXT REFERENCES reader_profile_revisions(id),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64),
              reason TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(profile_id, revision_number),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_reader_profile_revisions_profile
              ON reader_profile_revisions(profile_id, revision_number);

            CREATE TABLE IF NOT EXISTS blind_evaluation_sessions (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              audience_profile_revision_id TEXT NOT NULL REFERENCES reader_profile_revisions(id),
              public_record_json TEXT NOT NULL,
              public_record_digest TEXT NOT NULL CHECK(length(public_record_digest)=64),
              secret_mapping_json TEXT NOT NULL,
              secret_mapping_digest TEXT NOT NULL CHECK(length(secret_mapping_digest)=64),
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_blind_evaluation_sessions_project
              ON blind_evaluation_sessions(project_id, created_at);

            CREATE TABLE IF NOT EXISTS blind_evaluation_results (
              id TEXT PRIMARY KEY,
              session_id TEXT NOT NULL REFERENCES blind_evaluation_sessions(id),
              role TEXT NOT NULL CHECK(role IN ('primary','companion','sentinel','holistic')),
              evaluator_id TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(session_id, role)
            );
            CREATE INDEX IF NOT EXISTS idx_blind_evaluation_results_session
              ON blind_evaluation_results(session_id, role);

            CREATE TABLE IF NOT EXISTS blind_evaluation_seals (
              id TEXT PRIMARY KEY,
              session_id TEXT NOT NULL UNIQUE REFERENCES blind_evaluation_sessions(id),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS reader_profiles_identity_immutable
            BEFORE UPDATE ON reader_profiles
            WHEN OLD.id IS NOT NEW.id
              OR OLD.project_id IS NOT NEW.project_id
              OR OLD.created_by IS NOT NEW.created_by
              OR OLD.created_at IS NOT NEW.created_at
            BEGIN SELECT RAISE(ABORT, 'reader profile identity is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profiles_no_delete
            BEFORE DELETE ON reader_profiles
            BEGIN SELECT RAISE(ABORT, 'reader profiles are durable'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_revisions_no_update
            BEFORE UPDATE ON reader_profile_revisions
            BEGIN SELECT RAISE(ABORT, 'reader profile revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reader_profile_revisions_no_delete
            BEFORE DELETE ON reader_profile_revisions
            BEGIN SELECT RAISE(ABORT, 'reader profile revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_sessions_no_update
            BEFORE UPDATE ON blind_evaluation_sessions
            BEGIN SELECT RAISE(ABORT, 'blind evaluation sessions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_sessions_no_delete
            BEFORE DELETE ON blind_evaluation_sessions
            BEGIN SELECT RAISE(ABORT, 'blind evaluation sessions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_results_no_update
            BEFORE UPDATE ON blind_evaluation_results
            BEGIN SELECT RAISE(ABORT, 'blind evaluation results are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_results_no_delete
            BEFORE DELETE ON blind_evaluation_results
            BEGIN SELECT RAISE(ABORT, 'blind evaluation results are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_seals_no_update
            BEFORE UPDATE ON blind_evaluation_seals
            BEGIN SELECT RAISE(ABORT, 'blind evaluation seals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS blind_evaluation_seals_no_delete
            BEFORE DELETE ON blind_evaluation_seals
            BEGIN SELECT RAISE(ABORT, 'blind evaluation seals are append-only'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def create_profile(
        self,
        project_id: str,
        payload: Mapping[str, Any],
        *,
        reason: str,
        actor_id: str = "human:author",
    ) -> dict[str, Any]:
        checked = validate_reader_profile(payload)
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise BlindEvaluationError("blind_evaluation_project_missing", "project does not exist", status=404)
        profile_id, revision_id, now = new_id("reader-profile"), new_id("reader-profile-rev"), utc_now()
        record = {
            "schemaVersion": PROFILE_SCHEMA_VERSION,
            "profileId": profile_id,
            "revisionId": revision_id,
            "revisionNumber": 1,
            "parentRevisionId": None,
            "projectId": project_id,
            "payload": checked,
            "payloadDigest": _digest_document(checked),
            "reason": _text(reason, "reason", 2_000),
            "actorId": _human_actor(actor_id),
            "createdAt": now,
        }
        with self.db.transaction() as cx:
            cx.execute(
                "INSERT INTO reader_profiles(id,project_id,current_revision_id,created_by,created_at) VALUES(?,?,?,?,?)",
                (profile_id, project_id, revision_id, record["actorId"], now),
            )
            cx.execute(
                """INSERT INTO reader_profile_revisions(
                   id,profile_id,project_id,revision_number,parent_revision_id,payload_json,payload_digest,
                   reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (revision_id, profile_id, project_id, 1, None, json_dump(checked), record["payloadDigest"], record["reason"], record["actorId"], now),
            )
            self.db.append_event(
                "blind-evaluation.reader-profile-created",
                "reader-profile",
                profile_id,
                {"revisionId": revision_id, "payloadDigest": record["payloadDigest"]},
                actor_id=record["actorId"],
                connection=cx,
            )
        return record

    def revise_profile(
        self,
        project_id: str,
        profile_id: str,
        expected_parent_revision_id: str,
        payload: Mapping[str, Any],
        *,
        reason: str,
        actor_id: str = "human:author",
    ) -> dict[str, Any]:
        checked = validate_reader_profile(payload)
        parent = self.db.one(
            """SELECT r.* FROM reader_profile_revisions r
               JOIN reader_profiles p ON p.id=r.profile_id
               WHERE r.id=? AND r.profile_id=? AND r.project_id=? AND p.current_revision_id=r.id""",
            (expected_parent_revision_id, profile_id, project_id),
        )
        if not parent:
            raise BlindEvaluationError(
                "blind_evaluation_profile_stale",
                "reader profile parent is missing or no longer current",
                status=409,
            )
        revision_id, now = new_id("reader-profile-rev"), utc_now()
        record = {
            "schemaVersion": PROFILE_SCHEMA_VERSION,
            "profileId": profile_id,
            "revisionId": revision_id,
            "revisionNumber": int(parent["revision_number"]) + 1,
            "parentRevisionId": expected_parent_revision_id,
            "projectId": project_id,
            "payload": checked,
            "payloadDigest": _digest_document(checked),
            "reason": _text(reason, "reason", 2_000),
            "actorId": _human_actor(actor_id),
            "createdAt": now,
        }
        with self.db.transaction() as cx:
            current = cx.execute("SELECT current_revision_id FROM reader_profiles WHERE id=?", (profile_id,)).fetchone()
            if current is None or current[0] != expected_parent_revision_id:
                raise BlindEvaluationError("blind_evaluation_profile_stale", "reader profile changed", status=409)
            cx.execute(
                """INSERT INTO reader_profile_revisions(
                   id,profile_id,project_id,revision_number,parent_revision_id,payload_json,payload_digest,
                   reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (revision_id, profile_id, project_id, record["revisionNumber"], expected_parent_revision_id, json_dump(checked), record["payloadDigest"], record["reason"], record["actorId"], now),
            )
            cx.execute("UPDATE reader_profiles SET current_revision_id=? WHERE id=?", (revision_id, profile_id))
            self.db.append_event(
                "blind-evaluation.reader-profile-revised",
                "reader-profile",
                profile_id,
                {"revisionId": revision_id, "parentRevisionId": expected_parent_revision_id, "payloadDigest": record["payloadDigest"]},
                actor_id=record["actorId"],
                connection=cx,
            )
        return record

    def get_profile_revision(self, revision_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM reader_profile_revisions WHERE id=?", (revision_id,))
        if not row:
            return None
        return {
            "schemaVersion": PROFILE_SCHEMA_VERSION,
            "profileId": row["profile_id"],
            "revisionId": row["id"],
            "revisionNumber": int(row["revision_number"]),
            "parentRevisionId": row["parent_revision_id"],
            "projectId": row["project_id"],
            "payload": json_load(row["payload_json"], {}),
            "payloadDigest": row["payload_digest"],
            "reason": row["reason"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def get_profile(
        self,
        project_id: str,
        profile_id: str,
        *,
        include_history: bool = True,
    ) -> dict[str, Any] | None:
        identity = self.db.one(
            "SELECT * FROM reader_profiles WHERE id=? AND project_id=?",
            (profile_id, project_id),
        )
        if not identity:
            return None
        current = self.get_profile_revision(identity["current_revision_id"])
        if not current:
            raise BlindEvaluationError(
                "blind_evaluation_integrity_failed",
                "reader profile current revision is missing",
            )
        result = {
            "profileId": profile_id,
            "projectId": project_id,
            "currentRevisionId": identity["current_revision_id"],
            "createdBy": identity["created_by"],
            "createdAt": identity["created_at"],
            "current": current,
        }
        if include_history:
            result["history"] = [
                self.get_profile_revision(row["id"])
                for row in self.db.all(
                    "SELECT id FROM reader_profile_revisions WHERE profile_id=? ORDER BY revision_number DESC",
                    (profile_id,),
                )
            ]
        return result

    def list_profiles(self, project_id: str) -> list[dict[str, Any]]:
        return [
            self.get_profile(project_id, row["id"], include_history=False) or {}
            for row in self.db.all(
                "SELECT id FROM reader_profiles WHERE project_id=? ORDER BY created_at DESC,id DESC",
                (project_id,),
            )
        ]

    def create_session(
        self,
        project_id: str,
        baseline_version_id: str,
        candidate_version_id: str,
        audience_profile_revision_id: str,
        *,
        scope: Mapping[str, Any] | None = None,
        actor_id: str = "human:author",
    ) -> dict[str, Any]:
        if baseline_version_id == candidate_version_id:
            raise BlindEvaluationError(
                "blind_evaluation_versions_identical",
                "baseline and candidate must be distinct manuscript versions",
                status=400,
            )
        versions = {
            row["id"]: row
            for row in self.db.all(
                "SELECT * FROM manuscript_versions WHERE project_id=? AND id IN (?,?)",
                (project_id, baseline_version_id, candidate_version_id),
            )
        }
        if set(versions) != {baseline_version_id, candidate_version_id}:
            raise BlindEvaluationError(
                "blind_evaluation_version_missing",
                "both manuscript versions must exist in the project",
                status=404,
            )
        profile = self.get_profile_revision(audience_profile_revision_id)
        if not profile or profile["projectId"] != project_id:
            raise BlindEvaluationError(
                "blind_evaluation_profile_missing",
                "reader profile revision does not exist in the project",
                status=404,
            )
        baseline, candidate = versions[baseline_version_id], versions[candidate_version_id]
        checked_scope = _scope(scope, len(baseline["content"]), len(candidate["content"]))
        excerpts = {
            "baseline": baseline["content"][checked_scope["baseline"]["startOffset"]:checked_scope["baseline"]["endOffset"]],
            "candidate": candidate["content"][checked_scope["candidate"]["startOffset"]:checked_scope["candidate"]["endOffset"]],
        }
        if excerpts["baseline"] == excerpts["candidate"]:
            raise BlindEvaluationError(
                "blind_evaluation_samples_identical",
                "the bounded baseline and candidate samples are identical",
                status=400,
            )
        bit = self._random_bit()
        if bit not in (0, 1):
            raise BlindEvaluationError("blind_evaluation_randomizer_invalid", "randomizer must return zero or one")
        role_by_slot = {"A": "baseline", "B": "candidate"} if bit == 0 else {"A": "candidate", "B": "baseline"}
        sample_ids = {"A": new_id("blind-sample"), "B": new_id("blind-sample")}
        sample_digests = {slot: digest_text(excerpts[version_role]) for slot, version_role in role_by_slot.items()}
        session_id, now = new_id("blind-eval"), utc_now()
        actor = _identifier(actor_id, "actorId")
        public = {
            "schemaVersion": SESSION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "sessionId": session_id,
            "projectId": project_id,
            "audienceProfileRevisionId": audience_profile_revision_id,
            "scopeLabel": checked_scope["label"],
            "requiredRoles": list(REQUIRED_ROLES),
            "sampleIds": sample_ids,
            "sampleDigests": sample_digests,
            "blinding": _copy(BLINDING_POLICY),
            "authority": _copy(NO_MUTATION_AUTHORITY),
            "createdBy": actor,
            "createdAt": now,
        }
        public_digest = _digest_document(public)
        secret = {
            "sessionId": session_id,
            "roleBySlot": role_by_slot,
            "versions": {
                "baseline": {
                    "manuscriptVersionId": baseline_version_id,
                    "contentDigest": baseline["content_digest"],
                    **checked_scope["baseline"],
                },
                "candidate": {
                    "manuscriptVersionId": candidate_version_id,
                    "contentDigest": candidate["content_digest"],
                    **checked_scope["candidate"],
                },
            },
            "excerptDigests": {key: digest_text(value) for key, value in excerpts.items()},
        }
        secret_digest = _digest_document(secret)
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO blind_evaluation_sessions(
                   id,project_id,audience_profile_revision_id,public_record_json,public_record_digest,
                   secret_mapping_json,secret_mapping_digest,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (session_id, project_id, audience_profile_revision_id, json_dump(public), public_digest, json_dump(secret), secret_digest, actor, now),
            )
            self.db.append_event(
                "blind-evaluation.session-created",
                "blind-evaluation-session",
                session_id,
                {"publicRecordDigest": public_digest, "blindingPolicyDigest": _digest_document(BLINDING_POLICY)},
                actor_id=actor,
                connection=cx,
            )
        return self.get_session(session_id) or {}

    def _session_row(self, session_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM blind_evaluation_sessions WHERE id=?", (session_id,))
        if not row:
            raise BlindEvaluationError("blind_evaluation_session_missing", "blind evaluation session does not exist", status=404)
        return row

    def get_packet(self, session_id: str) -> dict[str, Any]:
        row = self._session_row(session_id)
        public = json_load(row["public_record_json"], {})
        secret = json_load(row["secret_mapping_json"], {})
        profile = self.get_profile_revision(row["audience_profile_revision_id"])
        if not profile:
            raise BlindEvaluationError("blind_evaluation_integrity_failed", "pinned reader profile revision is missing")
        samples: list[dict[str, Any]] = []
        for slot in ("A", "B"):
            version_role = secret["roleBySlot"][slot]
            version = secret["versions"][version_role]
            row_version = self.db.one(
                "SELECT content,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
                (version["manuscriptVersionId"], row["project_id"]),
            )
            if not row_version or row_version["content_digest"] != version["contentDigest"]:
                raise BlindEvaluationError("blind_evaluation_integrity_failed", "pinned manuscript version is missing or changed")
            content = row_version["content"][version["startOffset"]:version["endOffset"]]
            if digest_text(content) != public["sampleDigests"][slot]:
                raise BlindEvaluationError("blind_evaluation_integrity_failed", "blind sample digest does not replay")
            samples.append(
                {
                    "slot": slot,
                    "sampleId": public["sampleIds"][slot],
                    "content": content,
                    "contentDigest": public["sampleDigests"][slot],
                }
            )
        packet = {
            "schemaVersion": PACKET_SCHEMA_VERSION,
            "sessionId": session_id,
            "scopeLabel": public["scopeLabel"],
            "readerProfile": profile,
            "requiredRoles": list(REQUIRED_ROLES),
            "scoreDimensions": list(SCORE_DIMENSIONS),
            "samples": samples,
            "blinding": _copy(BLINDING_POLICY),
            "authority": _copy(NO_MUTATION_AUTHORITY),
        }
        packet["packetDigest"] = _digest_document(packet)
        return packet

    def _validate_assessments(self, value: Any, packet: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)) or len(value) != 2:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "assessments must contain exactly one record for each blind sample",
                status=400,
            )
        sample_ids = {item["slot"]: item["sampleId"] for item in packet["samples"]}
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, raw in enumerate(value):
            item = _exact(raw, {"slot", "sampleId", "scores", "notes"}, f"assessments[{index}]")
            slot = item["slot"]
            if slot not in {"A", "B"} or slot in seen or item["sampleId"] != sample_ids.get(slot):
                raise BlindEvaluationError(
                    "blind_evaluation_input_invalid",
                    "assessments must use each session sample exactly once",
                    status=400,
                )
            scores = _exact(item["scores"], set(SCORE_DIMENSIONS), f"assessments[{index}].scores")
            for dimension, score in scores.items():
                if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 4:
                    raise BlindEvaluationError(
                        "blind_evaluation_input_invalid",
                        f"assessments[{index}].scores.{dimension} must be between zero and four",
                        status=400,
                    )
                scores[dimension] = round(float(score), 3)
            item["scores"] = scores
            item["notes"] = _text(item["notes"], f"assessments[{index}].notes", 4_000)
            result.append(item)
            seen.add(slot)
        return sorted(result, key=lambda item: item["slot"])

    def _validate_evidence(self, value: Any, packet: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)) or len(value) > 24:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "evidence must be a bounded list",
                status=400,
            )
        samples = {item["slot"]: item for item in packet["samples"]}
        result: list[dict[str, Any]] = []
        for index, raw in enumerate(value):
            item = _exact(
                raw,
                {"slot", "quote", "startOffset", "endOffset", "quoteDigest", "sampleDigest"},
                f"evidence[{index}]",
            )
            sample = samples.get(item["slot"])
            start, end = item["startOffset"], item["endOffset"]
            if (
                not sample
                or isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, int)
                or not isinstance(end, int)
                or start < 0
                or end <= start
                or end > len(sample["content"])
                or sample["content"][start:end] != item["quote"]
                or digest_text(item["quote"]) != item["quoteDigest"]
                or sample["contentDigest"] != item["sampleDigest"]
            ):
                raise BlindEvaluationError(
                    "blind_evaluation_evidence_invalid",
                    f"evidence[{index}] is not an exact blind-sample anchor",
                    status=400,
                )
            result.append(item)
        return result

    def _verify_provider_participant(
        self,
        *,
        session_id: str,
        project_id: str,
        role: str,
        participant: Mapping[str, Any],
    ) -> None:
        if participant.get("participantType") != "provider-model":
            return
        verifier = self._provider_participant_verifier
        if verifier is None:
            raise BlindEvaluationError(
                "blind_evaluation_provider_verification_unavailable",
                "provider-model readers require a trusted sealed blind-reader invocation verifier; none is configured",
                status=409,
            )
        provenance = participant.get("executionProvenance") or {}
        context = {
            "schemaVersion": PROVIDER_PARTICIPANT_VERIFICATION_VERSION,
            "projectId": project_id,
            "sessionId": session_id,
            "role": role,
            "participant": _copy(dict(participant)),
        }
        try:
            attestation = verifier(_copy(context))
        except Exception as error:
            raise BlindEvaluationError(
                "blind_evaluation_provider_verification_failed",
                "the trusted blind-reader invocation verifier rejected this participation claim",
                status=409,
            ) from error
        required = {
            "schemaVersion": PROVIDER_PARTICIPANT_VERIFICATION_VERSION,
            "verified": True,
            "sealed": True,
            "purpose": "blind-reader-evaluation",
            "projectId": project_id,
            "sessionId": session_id,
            "role": role,
            "invocationId": provenance.get("invocationId"),
            "providerId": provenance.get("providerId"),
            "modelId": provenance.get("modelId"),
        }
        if not isinstance(attestation, Mapping) or dict(attestation) != required:
            raise BlindEvaluationError(
                "blind_evaluation_provider_verification_failed",
                "provider-model participation was not proven by an exact sealed blind-reader invocation",
                status=409,
            )

    def submit_result(
        self,
        session_id: str,
        *,
        role: str,
        participant: Mapping[str, Any],
        preferred_sample: str,
        confidence: float,
        assessments: Sequence[Mapping[str, Any]],
        rationale: str,
        tradeoffs: Sequence[str],
        evidence: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        if role not in REQUIRED_ROLES:
            raise BlindEvaluationError("blind_evaluation_input_invalid", "role is unsupported", status=400)
        if preferred_sample not in {"A", "B", "tie", "abstain"}:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "preferredSample must be A, B, tie, or abstain",
                status=400,
            )
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "confidence must be between zero and one",
                status=400,
            )
        row = self._session_row(session_id)
        if self.db.one("SELECT id FROM blind_evaluation_seals WHERE session_id=?", (session_id,)):
            raise BlindEvaluationError("blind_evaluation_already_sealed", "sealed sessions cannot accept new results")
        packet = self.get_packet(session_id)
        checked_participant = _participant(participant, row["audience_profile_revision_id"])
        self._verify_provider_participant(
            session_id=session_id,
            project_id=row["project_id"],
            role=role,
            participant=checked_participant,
        )
        secret = json_load(row["secret_mapping_json"], {})
        candidate_version = self.db.one(
            "SELECT created_by FROM manuscript_versions WHERE id=?",
            (secret["versions"]["candidate"]["manuscriptVersionId"],),
        )
        if candidate_version and candidate_version["created_by"] == checked_participant["actorId"]:
            raise BlindEvaluationError(
                "blind_evaluation_self_certification_forbidden",
                "the candidate author or generator cannot submit its own blind evaluation",
                status=403,
            )
        now, result_id = utc_now(), new_id("blind-result")
        record = {
            "schemaVersion": RESULT_SCHEMA_VERSION,
            "resultId": result_id,
            "sessionId": session_id,
            "role": role,
            "participant": checked_participant,
            "preferredSample": preferred_sample,
            "confidence": round(float(confidence), 6),
            "assessments": self._validate_assessments(assessments, packet),
            "rationale": _text(rationale, "rationale", 8_000),
            "tradeoffs": _list(tradeoffs, "tradeoffs", maximum_items=16, maximum_text=2_000),
            "evidence": self._validate_evidence(evidence, packet),
            "blindingAttestation": _copy(BLINDING_POLICY),
            "authority": _copy(NO_MUTATION_AUTHORITY),
            "createdAt": now,
        }
        record["recordDigest"] = _digest_document(record)
        try:
            with self.db.transaction() as cx:
                cx.execute(
                    """INSERT INTO blind_evaluation_results(
                       id,session_id,role,evaluator_id,payload_json,payload_digest,created_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (result_id, session_id, role, checked_participant["actorId"], json_dump(record), record["recordDigest"], now),
                )
                self.db.append_event(
                    "blind-evaluation.result-submitted",
                    "blind-evaluation-session",
                    session_id,
                    {"resultId": result_id, "role": role, "recordDigest": record["recordDigest"]},
                    actor_id=checked_participant["actorId"],
                    connection=cx,
                )
        except sqlite3.IntegrityError as error:
            raise BlindEvaluationError(
                "blind_evaluation_role_already_submitted",
                f"the {role} role already has an immutable result",
                status=409,
            ) from error
        return record

    def _result_records(self, session_id: str) -> list[dict[str, Any]]:
        return [
            json_load(row["payload_json"], {})
            for row in self.db.all(
                "SELECT payload_json FROM blind_evaluation_results WHERE session_id=? ORDER BY role",
                (session_id,),
            )
        ]

    def seal(self, session_id: str, *, actor_id: str = "system:evaluation-sealer") -> dict[str, Any]:
        row = self._session_row(session_id)
        existing = self.db.one("SELECT payload_json FROM blind_evaluation_seals WHERE session_id=?", (session_id,))
        if existing:
            return json_load(existing["payload_json"], {})
        results = self._result_records(session_id)
        completed = {item["role"] for item in results}
        missing = [role for role in REQUIRED_ROLES if role not in completed]
        if missing:
            raise BlindEvaluationError(
                "blind_evaluation_incomplete",
                f"cannot unblind until these roles submit: {', '.join(missing)}",
                status=409,
            )
        public = json_load(row["public_record_json"], {})
        secret = json_load(row["secret_mapping_json"], {})
        votes = {"baseline": 0, "candidate": 0, "tie": 0, "abstain": 0}
        score_totals = {"baseline": [], "candidate": []}
        role_outcomes: list[dict[str, Any]] = []
        for result in sorted(results, key=lambda item: REQUIRED_ROLES.index(item["role"])):
            preferred = result["preferredSample"]
            version_role = preferred if preferred in {"tie", "abstain"} else secret["roleBySlot"][preferred]
            votes[version_role] += 1
            assessments = {item["slot"]: item for item in result["assessments"]}
            for slot, assessment in assessments.items():
                mapped = secret["roleBySlot"][slot]
                score_totals[mapped].append(
                    sum(float(assessment["scores"][dimension]) for dimension in SCORE_DIMENSIONS)
                    / len(SCORE_DIMENSIONS)
                )
            role_outcomes.append(
                {
                    "role": result["role"],
                    "resultId": result["resultId"],
                    "evaluatorId": result["participant"]["actorId"],
                    "participantType": result["participant"]["participantType"],
                    "preferredVersionRole": version_role,
                    "confidence": result["confidence"],
                    "recordDigest": result["recordDigest"],
                }
            )
        if votes["candidate"] > votes["baseline"]:
            outcome = "candidate-preferred"
        elif votes["baseline"] > votes["candidate"]:
            outcome = "baseline-preferred"
        elif votes["candidate"] == votes["baseline"] == 0 and votes["tie"] > 0:
            outcome = "tie"
        elif votes["candidate"] == votes["baseline"] == 0:
            outcome = "insufficient-judgment"
        else:
            outcome = "no-consensus"
        revealed = {
            slot: {
                "versionRole": version_role,
                **secret["versions"][version_role],
                "excerptDigest": secret["excerptDigests"][version_role],
            }
            for slot, version_role in secret["roleBySlot"].items()
        }
        now, seal_id, actor = utc_now(), new_id("blind-seal"), _identifier(actor_id, "actorId")
        seal = {
            "schemaVersion": SEAL_SCHEMA_VERSION,
            "sealId": seal_id,
            "sessionId": session_id,
            "publicRecordDigest": row["public_record_digest"],
            "secretMappingDigest": row["secret_mapping_digest"],
            "revealedMapping": revealed,
            "roleOutcomes": role_outcomes,
            "voteCounts": votes,
            "meanScores": {
                key: round(sum(values) / len(values), 6) if values else None
                for key, values in score_totals.items()
            },
            "outcome": outcome,
            "combinedRoleDisclosure": {
                actor_key: sorted(item["role"] for item in role_outcomes if item["evaluatorId"] == actor_key)
                for actor_key in sorted({item["evaluatorId"] for item in role_outcomes})
            },
            "interpretation": "Evaluation evidence only; a human must separately accept or reject any revision.",
            "authority": _copy(NO_MUTATION_AUTHORITY),
            "sealedBy": actor,
            "sealedAt": now,
        }
        seal["sealDigest"] = _digest_document(seal)
        with self.db.transaction() as cx:
            if cx.execute("SELECT 1 FROM blind_evaluation_seals WHERE session_id=?", (session_id,)).fetchone():
                raise BlindEvaluationError("blind_evaluation_already_sealed", "session was sealed concurrently")
            cx.execute(
                """INSERT INTO blind_evaluation_seals(
                   id,session_id,payload_json,payload_digest,actor_id,created_at) VALUES(?,?,?,?,?,?)""",
                (seal_id, session_id, json_dump(seal), seal["sealDigest"], actor, now),
            )
            self.db.append_event(
                "blind-evaluation.session-sealed",
                "blind-evaluation-session",
                session_id,
                {"sealId": seal_id, "outcome": outcome, "sealDigest": seal["sealDigest"]},
                actor_id=actor,
                connection=cx,
            )
        return seal

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM blind_evaluation_sessions WHERE id=?", (session_id,))
        if not row:
            return None
        public = json_load(row["public_record_json"], {})
        results = self._result_records(session_id)
        seal_row = self.db.one("SELECT payload_json FROM blind_evaluation_seals WHERE session_id=?", (session_id,))
        seal = json_load(seal_row["payload_json"], {}) if seal_row else None
        completed = sorted((item["role"] for item in results), key=REQUIRED_ROLES.index)
        return {
            **public,
            "publicRecordDigest": row["public_record_digest"],
            "state": "sealed" if seal else ("ready-to-seal" if len(completed) == len(REQUIRED_ROLES) else "collecting"),
            "completedRoles": completed,
            "missingRoles": [role for role in REQUIRED_ROLES if role not in completed],
            "results": results,
            "seal": seal,
        }

    def list_sessions(self, project_id: str) -> list[dict[str, Any]]:
        return [
            self.get_session(row["id"]) or {}
            for row in self.db.all(
                "SELECT id FROM blind_evaluation_sessions WHERE project_id=? ORDER BY created_at DESC,id DESC",
                (project_id,),
            )
        ]

    def replay(self, session_id: str) -> dict[str, Any]:
        row = self._session_row(session_id)
        observations: list[dict[str, Any]] = []

        def check(code: str, passed: bool, detail: str) -> None:
            observations.append({"code": code, "passed": bool(passed), "detail": detail})

        public = json_load(row["public_record_json"], {})
        secret = json_load(row["secret_mapping_json"], {})
        check("public-record-digest", _digest_document(public) == row["public_record_digest"], "public record replays")
        check("secret-mapping-digest", _digest_document(secret) == row["secret_mapping_digest"], "private randomization mapping replays")
        try:
            packet = self.get_packet(session_id)
            check("sample-grounding", True, f"{len(packet['samples'])} samples match pinned manuscript bytes")
        except BlindEvaluationError as error:
            packet = None
            check("sample-grounding", False, str(error))
        results = self._result_records(session_id)
        result_rows = {
            row_result["id"]: row_result
            for row_result in self.db.all("SELECT id,payload_digest FROM blind_evaluation_results WHERE session_id=?", (session_id,))
        }
        result_ok = all(
            result.get("recordDigest") == _digest_document({key: value for key, value in result.items() if key != "recordDigest"})
            and result_rows.get(result.get("resultId"), {}).get("payload_digest") == result.get("recordDigest")
            for result in results
        )
        check("result-digests", result_ok, f"{len(results)} immutable role results replay")
        seal_row = self.db.one("SELECT payload_json,payload_digest FROM blind_evaluation_seals WHERE session_id=?", (session_id,))
        if seal_row:
            seal = json_load(seal_row["payload_json"], {})
            seal_ok = seal.get("sealDigest") == _digest_document({key: value for key, value in seal.items() if key != "sealDigest"})
            seal_ok = seal_ok and seal_row["payload_digest"] == seal.get("sealDigest")
            check("seal-digest", seal_ok, "unblinding seal replays")
        else:
            check("seal-absent", True, "session remains blinded")
        healthy = all(item["passed"] for item in observations)
        replay = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "sessionId": session_id,
            "healthy": healthy,
            "observations": observations,
            "authority": _copy(NO_MUTATION_AUTHORITY),
        }
        replay["replayDigest"] = _digest_document(replay)
        return replay
