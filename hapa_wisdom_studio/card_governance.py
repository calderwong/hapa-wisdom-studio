from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now
from .experience_store import LEDGER_VERSION as EXPERIENCE_LEDGER_VERSION
from .experience_store import ExperienceStore


STORE_VERSION = "hapa-card-governance-store/1.0.0"
COMMAND_SCHEMA_VERSION = "hapa.card-governance-command.v1"
EVENT_SCHEMA_VERSION = "hapa.card-governance-event.v1"
CASE_APPEND_SCHEMA_VERSION = "hapa.card-governance-case-append.v1"
CASE_SCHEMA_VERSION = "hapa.card-governance-case.v1"
PROJECTION_SCHEMA_VERSION = "hapa.card-governance-projection.v1"
ROUTING_SCHEMA_VERSION = "hapa.card-governance-routing.v1"

LIFECYCLE_STATUSES = ("draft", "active", "deprecated", "retired")
GOVERNANCE_ACTIONS = (
    "register",
    "definition-change",
    "activate",
    "deprecate",
    "reactivate",
    "retire",
    "supersede",
)
CHANGE_CLASSES = ("none", "patch", "minor", "major")
CASE_TYPES = ("experience-case", "quality-case", "editorial-case")
CASE_TRUTH_STATUSES = ("human-observation", "synthetic-quality-case", "agent-hypothesis")
SOURCE_REFERENCE_TYPES = ("experience", "external-artifact")
EVIDENCE_REFERENCE_TYPES = ("experience", "case")
ROUTABLE_STATUSES = ("active", "deprecated")

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


class CardGovernanceError(ValueError):
    """A lifecycle command violated the closed Card-governance contract."""

    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


class CardGovernanceStaleTailError(CardGovernanceError):
    """The lifecycle chain moved after the caller read it."""


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must be a safe identifier",
            status=400,
        )
    return value


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} exceeds its bounded text contract",
            status=400,
        )
    return result


def _timestamp(value: Any, label: str) -> str:
    result = _text(value, label, 80)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must be an ISO-8601 date-time",
            status=400,
        ) from error
    if parsed.tzinfo is None:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return result


def _digest_value(value: Any, label: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise CardGovernanceError(
            "card_governance_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _semver(value: Any, label: str = "semanticVersion") -> str:
    if not isinstance(value, str) or not _SEMVER_RE.fullmatch(value):
        raise CardGovernanceError(
            "card_governance_semver_invalid",
            f"{label} must be a strict MAJOR.MINOR.PATCH semantic version",
            status=400,
        )
    return value


def _semver_tuple(value: str) -> tuple[int, int, int]:
    match = _SEMVER_RE.fullmatch(value)
    if match is None:
        raise CardGovernanceError("card_governance_semver_invalid", "stored semantic version is invalid")
    return tuple(int(match.group(index)) for index in (1, 2, 3))  # type: ignore[return-value]


def _expected_bump(previous: str, change_class: str) -> str:
    major, minor, patch = _semver_tuple(previous)
    if change_class == "major":
        return f"{major + 1}.0.0"
    if change_class == "minor":
        return f"{major}.{minor + 1}.0"
    if change_class == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return previous


def _legacy_semver(payload: Mapping[str, Any]) -> str:
    raw = str(payload.get("provenance", {}).get("catalogVersion") or "0.0.0").strip()
    if _SEMVER_RE.fullmatch(raw):
        return raw
    if re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", raw):
        return f"{raw}.0"
    return "0.0.0"


def _approval(value: Any) -> dict[str, Any]:
    approval = _closed(
        value,
        {"approvalId", "approverActorId", "approverKind", "decision", "statement", "approvedAt"},
        "approval",
    )
    approval["approvalId"] = _identifier(approval["approvalId"], "approval.approvalId")
    approval["approverActorId"] = _identifier(
        approval["approverActorId"], "approval.approverActorId"
    )
    if approval["approverActorId"] != "human" and not approval["approverActorId"].startswith("human:"):
        raise CardGovernanceError(
            "card_governance_human_approval_required",
            "Card lifecycle changes require an explicit human approverActorId",
            status=403,
        )
    if approval["approverKind"] != "human" or approval["decision"] != "approved":
        raise CardGovernanceError(
            "card_governance_human_approval_required",
            "Card lifecycle changes require an explicit human approved decision",
            status=403,
        )
    approval["statement"] = _text(approval["statement"], "approval.statement", 2_000)
    approval["approvedAt"] = _timestamp(approval["approvedAt"], "approval.approvedAt")
    return approval


def _evidence_inputs(value: Any, *, required: bool) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 100 or (required and not value):
        qualifier = "a non-empty" if required else "an"
        raise CardGovernanceError(
            "card_governance_evidence_required" if required else "card_governance_input_invalid",
            f"evidenceRefs must be {qualifier} array of at most 100 immutable references",
            status=400,
        )
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, raw in enumerate(value):
        item = _closed(raw, {"recordType", "recordId", "recordDigest"}, f"evidenceRefs[{index}]")
        if item["recordType"] not in EVIDENCE_REFERENCE_TYPES:
            raise CardGovernanceError(
                "card_governance_input_invalid",
                f"evidenceRefs[{index}].recordType is unsupported",
                status=400,
            )
        item["recordId"] = _identifier(item["recordId"], f"evidenceRefs[{index}].recordId")
        item["recordDigest"] = _digest_value(
            item["recordDigest"], f"evidenceRefs[{index}].recordDigest"
        )
        key = (item["recordType"], item["recordId"])
        if key in seen:
            raise CardGovernanceError(
                "card_governance_input_invalid",
                "evidenceRefs must not repeat an immutable record",
                status=400,
            )
        seen.add(key)
        result.append(item)
    return result


def _expected_tail(value: Any) -> dict[str, Any]:
    tail = _closed(value, {"nextSequence", "eventId", "eventDigest"}, "expectedTail")
    if isinstance(tail["nextSequence"], bool) or not isinstance(tail["nextSequence"], int) or tail["nextSequence"] < 1:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            "expectedTail.nextSequence must be a positive integer",
            status=400,
        )
    if tail["eventId"] is not None:
        tail["eventId"] = _identifier(tail["eventId"], "expectedTail.eventId")
    tail["eventDigest"] = _digest_value(
        tail["eventDigest"], "expectedTail.eventDigest", nullable=True
    )
    if (tail["eventId"] is None) != (tail["eventDigest"] is None):
        raise CardGovernanceError(
            "card_governance_input_invalid",
            "expectedTail event ID and digest must appear together",
            status=400,
        )
    return tail


def validate_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _closed(
        value,
        {
            "schemaVersion", "action", "cardId", "expectedTail",
            "expectedCurrentCardRevisionId", "currentCardRevisionId", "semanticVersion",
            "changeClass", "targetStatus", "evidenceRefs", "approval", "supersession",
            "reason", "idempotencyKey", "actorId",
        },
        "command",
    )
    if command["schemaVersion"] != COMMAND_SCHEMA_VERSION:
        raise CardGovernanceError(
            "card_governance_input_invalid", "command schemaVersion is unsupported", status=400
        )
    if command["action"] not in GOVERNANCE_ACTIONS:
        raise CardGovernanceError(
            "card_governance_input_invalid", "command action is unsupported", status=400
        )
    command["cardId"] = _identifier(command["cardId"], "cardId")
    command["expectedTail"] = _expected_tail(command["expectedTail"])
    command["expectedCurrentCardRevisionId"] = _identifier(
        command["expectedCurrentCardRevisionId"], "expectedCurrentCardRevisionId"
    )
    command["currentCardRevisionId"] = _identifier(
        command["currentCardRevisionId"], "currentCardRevisionId"
    )
    command["semanticVersion"] = _semver(command["semanticVersion"])
    if command["changeClass"] not in CHANGE_CLASSES:
        raise CardGovernanceError(
            "card_governance_input_invalid", "changeClass is unsupported", status=400
        )
    if command["targetStatus"] not in LIFECYCLE_STATUSES:
        raise CardGovernanceError(
            "card_governance_input_invalid", "targetStatus is unsupported", status=400
        )
    command["evidenceRefs"] = _evidence_inputs(
        command["evidenceRefs"], required=command["action"] != "register"
    )
    command["approval"] = _approval(command["approval"])
    supersession = _closed(
        command["supersession"], {"cardId", "cardRevisionId"}, "supersession"
    )
    if supersession["cardId"] is not None:
        supersession["cardId"] = _identifier(supersession["cardId"], "supersession.cardId")
    if supersession["cardRevisionId"] is not None:
        supersession["cardRevisionId"] = _identifier(
            supersession["cardRevisionId"], "supersession.cardRevisionId"
        )
    if (supersession["cardId"] is None) != (supersession["cardRevisionId"] is None):
        raise CardGovernanceError(
            "card_governance_input_invalid",
            "supersession Card and revision IDs must appear together",
            status=400,
        )
    if command["action"] == "supersede":
        if supersession["cardId"] is None:
            raise CardGovernanceError(
                "card_governance_input_invalid",
                "supersede requires an exact replacement Card and revision",
                status=400,
            )
    elif supersession["cardId"] is not None:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            "only supersede may carry a replacement Card",
            status=400,
        )
    command["supersession"] = supersession
    command["reason"] = _text(command["reason"], "reason", 4_000)
    command["idempotencyKey"] = _identifier(command["idempotencyKey"], "idempotencyKey")
    command["actorId"] = _identifier(command["actorId"], "actorId")
    return command


def validate_case_append(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "caseId", "cardId", "cardRevisionId", "caseType", "summary",
            "sourceRefs", "truthStatus", "actorId", "observedAt",
        },
        "case",
    )
    if request["schemaVersion"] != CASE_APPEND_SCHEMA_VERSION:
        raise CardGovernanceError(
            "card_governance_input_invalid", "case schemaVersion is unsupported", status=400
        )
    for field in ("caseId", "cardId", "cardRevisionId", "actorId"):
        request[field] = _identifier(request[field], field)
    if request["caseType"] not in CASE_TYPES:
        raise CardGovernanceError(
            "card_governance_input_invalid", "caseType is unsupported", status=400
        )
    request["summary"] = _text(request["summary"], "summary", 8_000)
    if request["truthStatus"] not in CASE_TRUTH_STATUSES:
        raise CardGovernanceError(
            "card_governance_input_invalid", "case truthStatus is unsupported", status=400
        )
    request["observedAt"] = _timestamp(request["observedAt"], "observedAt")
    if not isinstance(request["sourceRefs"], list) or not request["sourceRefs"] or len(request["sourceRefs"]) > 100:
        raise CardGovernanceError(
            "card_governance_input_invalid",
            "case sourceRefs must contain one to 100 immutable records",
            status=400,
        )
    seen: set[tuple[str, str]] = set()
    refs: list[dict[str, Any]] = []
    for index, raw in enumerate(request["sourceRefs"]):
        item = _closed(raw, {"recordType", "recordId", "recordDigest"}, f"sourceRefs[{index}]")
        if item["recordType"] not in SOURCE_REFERENCE_TYPES:
            raise CardGovernanceError(
                "card_governance_input_invalid",
                f"sourceRefs[{index}].recordType is unsupported",
                status=400,
            )
        item["recordId"] = _identifier(item["recordId"], f"sourceRefs[{index}].recordId")
        item["recordDigest"] = _digest_value(
            item["recordDigest"], f"sourceRefs[{index}].recordDigest"
        )
        key = (item["recordType"], item["recordId"])
        if key in seen:
            raise CardGovernanceError(
                "card_governance_input_invalid", "case sourceRefs contain a duplicate", status=400
            )
        seen.add(key)
        refs.append(item)
    request["sourceRefs"] = refs
    return request


def validate_event(value: Mapping[str, Any]) -> dict[str, Any]:
    event = _closed(
        value,
        {
            "schemaVersion", "eventId", "cardId", "sequence", "parentEventId",
            "parentEventDigest", "action", "status", "semanticVersion", "changeClass",
            "definitionChanged", "priorCardRevisionId", "currentCardRevisionId", "evidenceRefs",
            "approval", "supersession", "reason", "idempotencyKey", "requestDigest",
            "actorId", "createdAt", "eventDigest",
        },
        "event",
    )
    if event["schemaVersion"] != EVENT_SCHEMA_VERSION:
        raise CardGovernanceError("card_governance_integrity_failed", "event schemaVersion is unsupported")
    for field in ("eventId", "cardId", "priorCardRevisionId", "currentCardRevisionId", "idempotencyKey", "actorId"):
        event[field] = _identifier(event[field], f"event.{field}")
    if isinstance(event["sequence"], bool) or not isinstance(event["sequence"], int) or event["sequence"] < 1:
        raise CardGovernanceError("card_governance_integrity_failed", "event sequence is invalid")
    if event["parentEventId"] is not None:
        event["parentEventId"] = _identifier(event["parentEventId"], "event.parentEventId")
    event["parentEventDigest"] = _digest_value(
        event["parentEventDigest"], "event.parentEventDigest", nullable=True
    )
    if (event["parentEventId"] is None) != (event["parentEventDigest"] is None):
        raise CardGovernanceError("card_governance_integrity_failed", "event parent binding is incomplete")
    if event["action"] not in GOVERNANCE_ACTIONS or event["status"] not in LIFECYCLE_STATUSES:
        raise CardGovernanceError("card_governance_integrity_failed", "event lifecycle values are invalid")
    event["semanticVersion"] = _semver(event["semanticVersion"], "event.semanticVersion")
    if event["changeClass"] not in CHANGE_CLASSES:
        raise CardGovernanceError("card_governance_integrity_failed", "event changeClass is invalid")
    if not isinstance(event["definitionChanged"], bool):
        raise CardGovernanceError("card_governance_integrity_failed", "event definitionChanged is invalid")
    if event["definitionChanged"] != (event["action"] == "definition-change"):
        raise CardGovernanceError("card_governance_integrity_failed", "event definition-change flag is inconsistent")
    required_evidence = event["action"] != "register"
    raw_refs = event["evidenceRefs"]
    if not isinstance(raw_refs, list) or len(raw_refs) > 100 or (required_evidence and not raw_refs):
        raise CardGovernanceError("card_governance_integrity_failed", "event evidenceRefs are invalid")
    for index, raw in enumerate(raw_refs):
        item = _closed(
            raw,
            {"recordType", "recordId", "recordDigest", "cardId", "cardRevisionId", "truthStatus"},
            f"event.evidenceRefs[{index}]",
        )
        if item["recordType"] not in EVIDENCE_REFERENCE_TYPES:
            raise CardGovernanceError("card_governance_integrity_failed", "event evidence type is invalid")
        for field in ("recordId", "cardId", "cardRevisionId"):
            _identifier(item[field], f"event.evidenceRefs[{index}].{field}")
        _digest_value(item["recordDigest"], f"event.evidenceRefs[{index}].recordDigest")
        if item["truthStatus"] != "immutable-sealed-record":
            raise CardGovernanceError("card_governance_integrity_failed", "event evidence truth status is invalid")
        if (item["cardId"], item["cardRevisionId"]) != (
            event["cardId"], event["priorCardRevisionId"]
        ):
            raise CardGovernanceError(
                "card_governance_integrity_failed",
                "event evidence is not bound to the exact prior Card revision",
            )
    approval = _closed(
        event["approval"],
        {"approvalId", "approverActorId", "approverKind", "decision", "statement", "approvedAt", "approvalDigest"},
        "event.approval",
    )
    approval_digest = approval.pop("approvalDigest", None)
    checked_approval = _approval(approval)
    if approval_digest != _digest(checked_approval):
        raise CardGovernanceError("card_governance_integrity_failed", "event approval digest is invalid")
    checked_approval["approvalDigest"] = approval_digest
    event["approval"] = checked_approval
    supersession = _closed(
        event["supersession"], {"cardId", "cardRevisionId"}, "event.supersession"
    )
    if supersession["cardId"] is not None:
        _identifier(supersession["cardId"], "event.supersession.cardId")
        _identifier(supersession["cardRevisionId"], "event.supersession.cardRevisionId")
    if (supersession["cardId"] is None) != (supersession["cardRevisionId"] is None):
        raise CardGovernanceError("card_governance_integrity_failed", "event supersession is incomplete")
    if (event["action"] == "supersede") != (supersession["cardId"] is not None):
        raise CardGovernanceError("card_governance_integrity_failed", "event supersession action is inconsistent")
    event["reason"] = _text(event["reason"], "event.reason", 4_000)
    event["requestDigest"] = _digest_value(event["requestDigest"], "event.requestDigest")
    event["createdAt"] = _timestamp(event["createdAt"], "event.createdAt")
    supplied = event.pop("eventDigest", None)
    if supplied != _digest(event):
        raise CardGovernanceError("card_governance_integrity_failed", "event digest is invalid")
    event["eventDigest"] = supplied
    return event


class CardGovernanceStore:
    """Append-only Card lifecycle governance over immutable Card revisions.

    Card content continues to live in ``card_revisions``. This store never
    rewrites a revision. It records which exact revision a human approved,
    which immutable Experience/case evidence justified a definition change,
    and which revision/status is eligible for routing.
    """

    def __init__(self, db: Database):
        self.db = db
        self.experiences = ExperienceStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS card_governance_cases (
              id TEXT PRIMARY KEY,
              card_id TEXT NOT NULL REFERENCES cards(id),
              card_revision_id TEXT NOT NULL REFERENCES card_revisions(id),
              case_type TEXT NOT NULL CHECK(case_type IN ('experience-case','quality-case','editorial-case')),
              record_json TEXT NOT NULL,
              case_digest TEXT NOT NULL CHECK(length(case_digest)=64),
              actor_id TEXT NOT NULL,
              observed_at TEXT NOT NULL,
              recorded_at TEXT NOT NULL,
              UNIQUE(case_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_card_governance_cases_card
              ON card_governance_cases(card_id,card_revision_id,recorded_at,id);

            CREATE TABLE IF NOT EXISTS card_governance_events (
              id TEXT PRIMARY KEY,
              card_id TEXT NOT NULL REFERENCES cards(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_event_id TEXT REFERENCES card_governance_events(id),
              parent_event_digest TEXT,
              action TEXT NOT NULL CHECK(action IN (
                'register','definition-change','activate','deprecate','reactivate','retire','supersede'
              )),
              status TEXT NOT NULL CHECK(status IN ('draft','active','deprecated','retired')),
              semantic_version TEXT NOT NULL,
              change_class TEXT NOT NULL CHECK(change_class IN ('none','patch','minor','major')),
              definition_changed INTEGER NOT NULL CHECK(definition_changed IN (0,1)),
              prior_card_revision_id TEXT NOT NULL REFERENCES card_revisions(id),
              current_card_revision_id TEXT NOT NULL REFERENCES card_revisions(id),
              superseded_by_card_id TEXT REFERENCES cards(id),
              superseded_by_revision_id TEXT REFERENCES card_revisions(id),
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              event_digest TEXT NOT NULL CHECK(length(event_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(card_id,sequence),
              UNIQUE(card_id,idempotency_key),
              UNIQUE(event_digest),
              UNIQUE(parent_event_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_governance_event_root
              ON card_governance_events(card_id) WHERE parent_event_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_card_governance_event_tail
              ON card_governance_events(card_id,sequence DESC);
            CREATE INDEX IF NOT EXISTS idx_card_governance_event_revision
              ON card_governance_events(card_id,current_card_revision_id,sequence);

            CREATE TRIGGER IF NOT EXISTS card_governance_cases_no_update
            BEFORE UPDATE ON card_governance_cases
            BEGIN SELECT RAISE(ABORT, 'Card governance cases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_governance_cases_no_delete
            BEFORE DELETE ON card_governance_cases
            BEGIN SELECT RAISE(ABORT, 'Card governance cases are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_governance_events_no_update
            BEFORE UPDATE ON card_governance_events
            BEGIN SELECT RAISE(ABORT, 'Card governance events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS card_governance_events_no_delete
            BEFORE DELETE ON card_governance_events
            BEGIN SELECT RAISE(ABORT, 'Card governance events are append-only'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = cx.execute(query, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _all(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in cx.execute(query, params).fetchall()]

    def _card(self, cx: sqlite3.Connection, card_id: str) -> dict[str, Any]:
        card = self._one(cx, "SELECT * FROM cards WHERE id=?", (card_id,))
        if card is None:
            raise CardGovernanceError(
                "card_governance_card_unknown", f"Card {card_id} does not exist", status=404
            )
        return card

    def _revision(self, cx: sqlite3.Connection, card_id: str, revision_id: str) -> dict[str, Any]:
        revision = self._one(
            cx,
            "SELECT * FROM card_revisions WHERE id=? AND card_id=?",
            (revision_id, card_id),
        )
        if revision is None:
            raise CardGovernanceError(
                "card_governance_revision_unknown",
                f"Card revision {revision_id} does not belong to {card_id}",
                status=404,
            )
        return revision

    def tail(self, card_id: str, *, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
        checked_id = _identifier(card_id, "cardId")
        cx = connection or self.db.connection
        self._card(cx, checked_id)
        row = self._one(
            cx,
            "SELECT id,event_digest,sequence FROM card_governance_events WHERE card_id=? ORDER BY sequence DESC LIMIT 1",
            (checked_id,),
        )
        return {
            "nextSequence": int(row["sequence"]) + 1 if row else 1,
            "eventId": row["id"] if row else None,
            "eventDigest": row["event_digest"] if row else None,
        }

    def _validate_case_source(
        self,
        cx: sqlite3.Connection,
        item: Mapping[str, Any],
        card_id: str,
        revision_id: str,
    ) -> None:
        if item["recordType"] != "experience":
            return
        row = self._one(
            cx,
            "SELECT ledger_version,card_id,card_revision_id,event_digest FROM card_experiences WHERE id=?",
            (item["recordId"],),
        )
        if row is None or row["ledger_version"] != EXPERIENCE_LEDGER_VERSION:
            raise CardGovernanceError(
                "card_governance_evidence_unsealed",
                "case source Experience must be a sealed v2 event",
                status=400,
            )
        event = self.experiences.get(item["recordId"])
        if event is None or (
            event["cardId"], event["cardRevisionId"], event["eventDigest"]
        ) != (card_id, revision_id, item["recordDigest"]):
            raise CardGovernanceError(
                "card_governance_evidence_mismatch",
                "case source Experience does not match the exact Card revision and digest",
                status=400,
            )

    def append_case(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_case_append(value)
        with self.db.transaction() as cx:
            self._card(cx, request["cardId"])
            self._revision(cx, request["cardId"], request["cardRevisionId"])
            for item in request["sourceRefs"]:
                self._validate_case_source(
                    cx, item, request["cardId"], request["cardRevisionId"]
                )
            existing = self._one(
                cx,
                "SELECT record_json FROM card_governance_cases WHERE id=?",
                (request["caseId"],),
            )
            if existing is not None:
                stored = json_load(existing["record_json"], {})
                expected_input = {
                    "caseId": request["caseId"],
                    "cardId": request["cardId"],
                    "cardRevisionId": request["cardRevisionId"],
                    "caseType": request["caseType"],
                    "summary": request["summary"],
                    "sourceRefs": request["sourceRefs"],
                    "truthStatus": request["truthStatus"],
                    "actorId": request["actorId"],
                    "observedAt": request["observedAt"],
                }
                actual_input = {
                    key: stored.get(key) for key in expected_input
                } if isinstance(stored, dict) else {}
                if actual_input != expected_input:
                    raise CardGovernanceError(
                        "card_governance_case_conflict",
                        "caseId already names a different immutable case",
                    )
                return stored
            recorded_at = utc_now()
            record = {
                "schemaVersion": CASE_SCHEMA_VERSION,
                "caseId": request["caseId"],
                "cardId": request["cardId"],
                "cardRevisionId": request["cardRevisionId"],
                "caseType": request["caseType"],
                "summary": request["summary"],
                "sourceRefs": request["sourceRefs"],
                "truthStatus": request["truthStatus"],
                "actorId": request["actorId"],
                "observedAt": request["observedAt"],
                "recordedAt": recorded_at,
            }
            record["caseDigest"] = _digest(record)
            cx.execute(
                """INSERT INTO card_governance_cases(
                   id,card_id,card_revision_id,case_type,record_json,case_digest,actor_id,observed_at,recorded_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    record["caseId"], record["cardId"], record["cardRevisionId"],
                    record["caseType"], json_dump(record), record["caseDigest"], record["actorId"],
                    record["observedAt"], record["recordedAt"],
                ),
            )
            self.db.append_event(
                "card.governance.case-recorded",
                "wisdom-card",
                record["cardId"],
                {
                    "caseId": record["caseId"],
                    "cardRevisionId": record["cardRevisionId"],
                    "caseDigest": record["caseDigest"],
                    "truthStatus": record["truthStatus"],
                },
                actor_id=record["actorId"],
                connection=cx,
            )
            return record

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT record_json,case_digest FROM card_governance_cases WHERE id=?",
            (_identifier(case_id, "caseId"),),
        )
        if row is None:
            return None
        record = json_load(row["record_json"], None)
        if not isinstance(record, dict) or record.get("caseDigest") != row["case_digest"]:
            raise CardGovernanceError("card_governance_integrity_failed", "stored case is malformed")
        supplied = record.pop("caseDigest", None)
        if supplied != _digest(record):
            raise CardGovernanceError("card_governance_integrity_failed", "stored case digest is invalid")
        record["caseDigest"] = supplied
        return record

    def _resolve_evidence(
        self,
        cx: sqlite3.Connection,
        refs: Sequence[Mapping[str, Any]],
        card_id: str,
        prior_revision_id: str,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in refs:
            if item["recordType"] == "experience":
                row = self._one(
                    cx,
                    "SELECT ledger_version,card_id,card_revision_id,event_digest FROM card_experiences WHERE id=?",
                    (item["recordId"],),
                )
                if row is None or row["ledger_version"] != EXPERIENCE_LEDGER_VERSION:
                    raise CardGovernanceError(
                        "card_governance_evidence_unsealed",
                        "definition/lifecycle evidence must cite a sealed Experience v2 event",
                        status=400,
                    )
                event = self.experiences.get(item["recordId"])
                actual = None if event is None else (
                    event["cardId"], event["cardRevisionId"], event["eventDigest"]
                )
            else:
                case = self.get_case(item["recordId"])
                actual = None if case is None else (
                    case["cardId"], case["cardRevisionId"], case["caseDigest"]
                )
            if actual != (card_id, prior_revision_id, item["recordDigest"]):
                raise CardGovernanceError(
                    "card_governance_evidence_mismatch",
                    "governance evidence must match the exact prior Card revision and immutable digest",
                    status=400,
                )
            result.append({
                "recordType": item["recordType"],
                "recordId": item["recordId"],
                "recordDigest": item["recordDigest"],
                "cardId": card_id,
                "cardRevisionId": prior_revision_id,
                "truthStatus": "immutable-sealed-record",
            })
        return result

    def _rows(self, cx: sqlite3.Connection, card_id: str) -> list[dict[str, Any]]:
        return self._all(
            cx,
            "SELECT * FROM card_governance_events WHERE card_id=? ORDER BY sequence",
            (card_id,),
        )

    def _events(self, cx: sqlite3.Connection, card_id: str) -> list[dict[str, Any]]:
        rows = self._rows(cx, card_id)
        events: list[dict[str, Any]] = []
        previous_id = None
        previous_digest = None
        for expected_sequence, row in enumerate(rows, start=1):
            record = json_load(row["record_json"], None)
            if not isinstance(record, dict):
                raise CardGovernanceError("card_governance_integrity_failed", "stored event is malformed")
            event = validate_event(record)
            if event["sequence"] != expected_sequence:
                raise CardGovernanceError("card_governance_integrity_failed", "lifecycle sequence contains a gap")
            if (event["parentEventId"], event["parentEventDigest"]) != (previous_id, previous_digest):
                raise CardGovernanceError("card_governance_integrity_failed", "lifecycle chain parent is invalid")
            expected_columns = (
                event["eventId"], event["cardId"], event["sequence"], event["parentEventId"],
                event["parentEventDigest"], event["action"], event["status"], event["semanticVersion"],
                event["changeClass"], int(event["definitionChanged"]), event["priorCardRevisionId"],
                event["currentCardRevisionId"], event["supersession"]["cardId"],
                event["supersession"]["cardRevisionId"], event["idempotencyKey"], event["requestDigest"],
                event["eventDigest"], event["actorId"], event["createdAt"],
            )
            actual_columns = (
                row["id"], row["card_id"], row["sequence"], row["parent_event_id"],
                row["parent_event_digest"], row["action"], row["status"], row["semantic_version"],
                row["change_class"], row["definition_changed"], row["prior_card_revision_id"],
                row["current_card_revision_id"], row["superseded_by_card_id"],
                row["superseded_by_revision_id"], row["idempotency_key"], row["request_digest"],
                row["event_digest"], row["actor_id"], row["created_at"],
            )
            if expected_columns != actual_columns:
                raise CardGovernanceError("card_governance_integrity_failed", "event columns differ from sealed record")
            previous_id, previous_digest = event["eventId"], event["eventDigest"]
            events.append(event)
        return events

    def history(self, card_id: str) -> dict[str, Any]:
        checked_id = _identifier(card_id, "cardId")
        self._card(self.db.connection, checked_id)
        events = self._events(self.db.connection, checked_id)
        document = {
            "schemaVersion": "hapa.card-governance-history.v1",
            "cardId": checked_id,
            "eventCount": len(events),
            "events": events,
        }
        document["historyDigest"] = _digest(document)
        return document

    def _build_projection(
        self,
        cx: sqlite3.Connection,
        card_id: str,
        events: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        card = self._card(cx, card_id)
        revisions = self._all(
            cx,
            "SELECT id,revision_number,payload_json FROM card_revisions WHERE card_id=? ORDER BY revision_number",
            (card_id,),
        )
        if not revisions:
            raise CardGovernanceError("card_governance_integrity_failed", "Card has no immutable revisions")
        if not events:
            current_row = next(
                (item for item in revisions if item["id"] == card["current_revision_id"]), None
            )
            if current_row is None:
                raise CardGovernanceError("card_governance_integrity_failed", "Card current revision is missing")
            payload = json_load(current_row["payload_json"], {})
            current = {
                "cardRevisionId": current_row["id"],
                "semanticVersion": _legacy_semver(payload),
                "status": "active",
                "routingEligible": True,
                "approvalStatus": "legacy-pre-governance-source-default",
                "supersededBy": None,
            }
            pending = None
            mode = "legacy-source-default"
            latest = None
        else:
            current = None
            pending = None
            for event in events:
                action = event["action"]
                if action == "register":
                    if event["status"] == "draft":
                        pending = {
                            "cardRevisionId": event["currentCardRevisionId"],
                            "semanticVersion": event["semanticVersion"],
                            "status": "draft",
                            "eventId": event["eventId"],
                        }
                    else:
                        current = {
                            "cardRevisionId": event["currentCardRevisionId"],
                            "semanticVersion": event["semanticVersion"],
                            "status": event["status"],
                            "routingEligible": event["status"] in ROUTABLE_STATUSES,
                            "approvalStatus": "explicit-human-approved",
                            "supersededBy": None,
                        }
                elif action == "definition-change":
                    pending = {
                        "cardRevisionId": event["currentCardRevisionId"],
                        "semanticVersion": event["semanticVersion"],
                        "status": "draft",
                        "eventId": event["eventId"],
                    }
                elif action == "activate":
                    current = {
                        "cardRevisionId": event["currentCardRevisionId"],
                        "semanticVersion": event["semanticVersion"],
                        "status": "active",
                        "routingEligible": True,
                        "approvalStatus": "explicit-human-approved",
                        "supersededBy": None,
                    }
                    pending = None
                elif action in ("deprecate", "reactivate"):
                    status = "deprecated" if action == "deprecate" else "active"
                    current = {
                        "cardRevisionId": event["currentCardRevisionId"],
                        "semanticVersion": event["semanticVersion"],
                        "status": status,
                        "routingEligible": True,
                        "approvalStatus": "explicit-human-approved",
                        "supersededBy": None,
                    }
                elif action in ("retire", "supersede"):
                    current = {
                        "cardRevisionId": event["currentCardRevisionId"],
                        "semanticVersion": event["semanticVersion"],
                        "status": "retired",
                        "routingEligible": False,
                        "approvalStatus": "explicit-human-approved",
                        "supersededBy": (
                            {
                                "cardId": event["supersession"]["cardId"],
                                "cardRevisionId": event["supersession"]["cardRevisionId"],
                            }
                            if action == "supersede" else None
                        ),
                    }
                    pending = None
            mode = "governed"
            latest_event = events[-1]
            latest = {
                "eventId": latest_event["eventId"],
                "eventDigest": latest_event["eventDigest"],
                "sequence": latest_event["sequence"],
                "action": latest_event["action"],
                "status": latest_event["status"],
            }
        history_material = [
            {"eventId": item["eventId"], "eventDigest": item["eventDigest"]}
            for item in events
        ]
        projection = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "cardId": card_id,
            "governanceMode": mode,
            "latest": latest,
            "current": current,
            "pendingDraft": pending,
            "historyCount": len(events),
            "historyDigest": _digest(history_material),
            "sourcePreservation": {
                "cardRevisionCount": len(revisions),
                "cardRevisionIds": [item["id"] for item in revisions],
                "databaseCurrentRevisionId": card["current_revision_id"],
                "revisionRowsRewritten": 0,
                "sourcePayloadsRewritten": 0,
            },
            "routingPolicy": {
                "defaultStatuses": list(ROUTABLE_STATUSES),
                "draftExcluded": True,
                "retiredExcluded": True,
                "supersededExcluded": True,
                "explicitNoncurrentRetrievalAllowed": True,
            },
        }
        projection["projectionDigest"] = _digest(projection)
        return projection

    def projection(self, card_id: str, *, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
        checked_id = _identifier(card_id, "cardId")
        cx = connection or self.db.connection
        events = self._events(cx, checked_id)
        return self._build_projection(cx, checked_id, events)

    def _validate_state(
        self,
        cx: sqlite3.Connection,
        command: Mapping[str, Any],
        projection: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
    ) -> None:
        action = command["action"]
        current = projection["current"]
        pending = projection["pendingDraft"]
        expected_revision = command["expectedCurrentCardRevisionId"]
        target_revision = command["currentCardRevisionId"]
        target_status = command["targetStatus"]
        change_class = command["changeClass"]
        version = command["semanticVersion"]

        if current is not None and current["status"] == "retired":
            raise CardGovernanceError(
                "card_governance_terminal",
                "retired and superseded Cards are terminal; append a replacement Card instead",
            )
        if action == "register":
            if events:
                raise CardGovernanceError("card_governance_already_registered", "Card is already governed")
            if target_status not in ("draft", "active") or change_class != "none":
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "registration must establish a draft or active Card without a version bump",
                    status=400,
                )
            if expected_revision != target_revision:
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "registration must bind the same exact prior/current Card revision",
                    status=400,
                )
            card = self._card(cx, command["cardId"])
            if card["current_revision_id"] != target_revision:
                raise CardGovernanceError(
                    "card_governance_revision_stale",
                    "registration does not name the Card's current revision",
                )
            return

        if not events:
            raise CardGovernanceError(
                "card_governance_registration_required",
                "register the current Card revision before changing its lifecycle",
            )
        if current is None:
            if action != "activate" or pending is None:
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "a draft-only Card may only be activated",
                )
            current_revision = pending["cardRevisionId"]
            current_version = pending["semanticVersion"]
        else:
            current_revision = current["cardRevisionId"]
            current_version = current["semanticVersion"]
        if expected_revision != current_revision:
            raise CardGovernanceError(
                "card_governance_revision_stale",
                "expected current Card revision does not match the governed projection",
            )

        if action == "definition-change":
            if pending is not None:
                raise CardGovernanceError(
                    "card_governance_draft_exists",
                    "activate or abandon the existing draft outside this append-only chain before staging another",
                )
            if current is None or current["status"] not in ROUTABLE_STATUSES:
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "definition changes require an active or deprecated current revision",
                )
            if target_status != "draft" or change_class == "none":
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "definition changes must create a draft with a major, minor, or patch bump",
                    status=400,
                )
            if target_revision == expected_revision:
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "definition change must name a new immutable Card revision",
                    status=400,
                )
            candidate = self._revision(cx, command["cardId"], target_revision)
            if candidate["parent_revision_id"] != expected_revision:
                raise CardGovernanceError(
                    "card_governance_revision_fork",
                    "definition candidate must directly descend from the exact prior Card revision",
                )
            expected_version = _expected_bump(current_version, change_class)
            if version != expected_version:
                raise CardGovernanceError(
                    "card_governance_semver_invalid",
                    f"{change_class} change from {current_version} must be {expected_version}",
                    status=400,
                )
            return

        if action == "activate":
            if pending is None or target_revision != pending["cardRevisionId"] or version != pending["semanticVersion"]:
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "activation must name the exact staged draft revision and semantic version",
                )
            if target_status != "active" or change_class != "none":
                raise CardGovernanceError(
                    "card_governance_transition_invalid",
                    "activation changes status only and cannot claim another definition bump",
                    status=400,
                )
            if events[-1]["action"] == "definition-change":
                staged_refs = {
                    (item["recordType"], item["recordId"], item["recordDigest"])
                    for item in events[-1]["evidenceRefs"]
                }
                command_refs = {
                    (item["recordType"], item["recordId"], item["recordDigest"])
                    for item in command["evidenceRefs"]
                }
                if not staged_refs.issubset(command_refs):
                    raise CardGovernanceError(
                        "card_governance_evidence_mismatch",
                        "activation must retain every immutable evidence record cited by the definition change",
                        status=400,
                    )
            return

        if pending is not None:
            raise CardGovernanceError(
                "card_governance_draft_exists",
                "status changes cannot bypass a staged draft",
            )
        if target_revision != expected_revision or version != current_version or change_class != "none":
            raise CardGovernanceError(
                "card_governance_transition_invalid",
                "status-only changes must retain the exact Card revision and semantic version",
                status=400,
            )
        if action == "deprecate" and (current["status"], target_status) != ("active", "deprecated"):
            raise CardGovernanceError("card_governance_transition_invalid", "deprecate requires active -> deprecated")
        if action == "reactivate" and (current["status"], target_status) != ("deprecated", "active"):
            raise CardGovernanceError("card_governance_transition_invalid", "reactivate requires deprecated -> active")
        if action in ("retire", "supersede") and target_status != "retired":
            raise CardGovernanceError("card_governance_transition_invalid", f"{action} must enter retired status")
        if action == "supersede":
            replacement_id = command["supersession"]["cardId"]
            replacement_revision = command["supersession"]["cardRevisionId"]
            if replacement_id == command["cardId"]:
                raise CardGovernanceError(
                    "card_governance_transition_invalid", "a Card cannot supersede itself", status=400
                )
            self._revision(cx, replacement_id, replacement_revision)
            replacement = self.projection(replacement_id, connection=cx)
            replacement_current = replacement["current"]
            if (
                replacement_current is None
                or replacement_current["cardRevisionId"] != replacement_revision
                or replacement_current["status"] not in ROUTABLE_STATUSES
            ):
                raise CardGovernanceError(
                    "card_governance_replacement_not_current",
                    "replacement must name an active or deprecated current Card revision",
                )

    def _set_pointer(self, cx: sqlite3.Connection, card_id: str, revision_id: str) -> None:
        revision = self._revision(cx, card_id, revision_id)
        payload = json_load(revision["payload_json"], {})
        cx.execute(
            """UPDATE cards SET current_revision_id=?,name=?,deck=?,subdeck=?,updated_at=? WHERE id=?""",
            (
                revision_id,
                str(payload.get("name") or card_id),
                str(payload.get("deck") or ""),
                str(payload.get("subdeck") or ""),
                utc_now(),
                card_id,
            ),
        )

    def apply(self, value: Mapping[str, Any]) -> dict[str, Any]:
        command = validate_command(value)
        request_digest = _digest(command)
        try:
            with self.db.transaction() as cx:
                self._card(cx, command["cardId"])
                self._revision(cx, command["cardId"], command["expectedCurrentCardRevisionId"])
                self._revision(cx, command["cardId"], command["currentCardRevisionId"])
                existing = self._one(
                    cx,
                    "SELECT request_digest,record_json FROM card_governance_events WHERE card_id=? AND idempotency_key=?",
                    (command["cardId"], command["idempotencyKey"]),
                )
                if existing is not None:
                    if existing["request_digest"] != request_digest:
                        raise CardGovernanceError(
                            "card_governance_idempotency_conflict",
                            "idempotencyKey already names another lifecycle command",
                        )
                    event = validate_event(json_load(existing["record_json"], {}))
                    return {
                        "schemaVersion": "hapa.card-governance-apply-result.v1",
                        "idempotent": True,
                        "event": event,
                        "projection": self.projection(command["cardId"], connection=cx),
                    }
                actual_tail = self.tail(command["cardId"], connection=cx)
                if command["expectedTail"] != actual_tail:
                    raise CardGovernanceStaleTailError(
                        "card_governance_tail_stale",
                        "Card governance tail moved; refresh before appending",
                    )
                events = self._events(cx, command["cardId"])
                projection = self._build_projection(cx, command["cardId"], events)
                self._validate_state(cx, command, projection, events)
                evidence = self._resolve_evidence(
                    cx,
                    command["evidenceRefs"],
                    command["cardId"],
                    command["expectedCurrentCardRevisionId"],
                )
                approval = _copy(command["approval"])
                approval["approvalDigest"] = _digest(approval)
                event = {
                    "schemaVersion": EVENT_SCHEMA_VERSION,
                    "eventId": new_id("cardgov"),
                    "cardId": command["cardId"],
                    "sequence": actual_tail["nextSequence"],
                    "parentEventId": actual_tail["eventId"],
                    "parentEventDigest": actual_tail["eventDigest"],
                    "action": command["action"],
                    "status": command["targetStatus"],
                    "semanticVersion": command["semanticVersion"],
                    "changeClass": command["changeClass"],
                    "definitionChanged": command["action"] == "definition-change",
                    "priorCardRevisionId": command["expectedCurrentCardRevisionId"],
                    "currentCardRevisionId": command["currentCardRevisionId"],
                    "evidenceRefs": evidence,
                    "approval": approval,
                    "supersession": command["supersession"],
                    "reason": command["reason"],
                    "idempotencyKey": command["idempotencyKey"],
                    "requestDigest": request_digest,
                    "actorId": command["actorId"],
                    "createdAt": utc_now(),
                }
                event["eventDigest"] = _digest(event)
                validate_event(event)
                cx.execute(
                    """INSERT INTO card_governance_events(
                       id,card_id,sequence,parent_event_id,parent_event_digest,action,status,semantic_version,
                       change_class,definition_changed,prior_card_revision_id,current_card_revision_id,
                       superseded_by_card_id,superseded_by_revision_id,idempotency_key,request_digest,
                       record_json,event_digest,actor_id,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        event["eventId"], event["cardId"], event["sequence"], event["parentEventId"],
                        event["parentEventDigest"], event["action"], event["status"], event["semanticVersion"],
                        event["changeClass"], int(event["definitionChanged"]), event["priorCardRevisionId"],
                        event["currentCardRevisionId"], event["supersession"]["cardId"],
                        event["supersession"]["cardRevisionId"], event["idempotencyKey"],
                        event["requestDigest"], json_dump(event), event["eventDigest"], event["actorId"],
                        event["createdAt"],
                    ),
                )
                if command["action"] == "definition-change":
                    card = self._card(cx, command["cardId"])
                    if card["current_revision_id"] not in (
                        command["expectedCurrentCardRevisionId"], command["currentCardRevisionId"]
                    ):
                        raise CardGovernanceError(
                            "card_governance_revision_stale",
                            "Card projection points to an unrelated revision",
                        )
                    self._set_pointer(cx, command["cardId"], command["expectedCurrentCardRevisionId"])
                elif command["action"] == "activate":
                    self._set_pointer(cx, command["cardId"], command["currentCardRevisionId"])
                self.db.append_event(
                    f"card.governance.{command['action']}",
                    "wisdom-card",
                    command["cardId"],
                    {
                        "governanceEventId": event["eventId"],
                        "eventDigest": event["eventDigest"],
                        "priorCardRevisionId": event["priorCardRevisionId"],
                        "currentCardRevisionId": event["currentCardRevisionId"],
                        "semanticVersion": event["semanticVersion"],
                        "status": event["status"],
                        "humanApprovalDigest": event["approval"]["approvalDigest"],
                        "evidenceRecordCount": len(event["evidenceRefs"]),
                    },
                    actor_id=command["actorId"],
                    connection=cx,
                )
                after = self.projection(command["cardId"], connection=cx)
                return {
                    "schemaVersion": "hapa.card-governance-apply-result.v1",
                    "idempotent": False,
                    "event": event,
                    "projection": after,
                }
        except sqlite3.IntegrityError as error:
            raise CardGovernanceStaleTailError(
                "card_governance_append_race",
                "Card governance append lost an optimistic concurrency race",
            ) from error

    def replay(self, card_id: str) -> dict[str, Any]:
        checked_id = _identifier(card_id, "cardId")
        before = self.db.all(
            "SELECT id,event_digest,record_json FROM card_governance_events WHERE card_id=? ORDER BY sequence",
            (checked_id,),
        )
        projection = self.projection(checked_id)
        after = self.db.all(
            "SELECT id,event_digest,record_json FROM card_governance_events WHERE card_id=? ORDER BY sequence",
            (checked_id,),
        )
        result = {
            "schemaVersion": "hapa.card-governance-replay.v1",
            "cardId": checked_id,
            "eventCount": len(before),
            "projection": projection,
            "ledgerRowsChanged": 0,
            "deterministic": before == after,
        }
        result["replayDigest"] = _digest(result)
        return result

    def revision(self, card_id: str, revision_id: str) -> dict[str, Any]:
        row = self._revision(
            self.db.connection,
            _identifier(card_id, "cardId"),
            _identifier(revision_id, "revisionId"),
        )
        payload = json_load(row["payload_json"], {})
        return {
            "cardId": row["card_id"],
            "cardRevisionId": row["id"],
            "revisionNumber": row["revision_number"],
            "parentCardRevisionId": row["parent_revision_id"],
            "reason": row["reason"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "payload": payload,
            "payloadDigest": _digest(payload),
        }

    def routing(self, explicit_card_ids: Sequence[str] | None = None) -> dict[str, Any]:
        explicit = explicit_card_ids is not None
        if explicit:
            if not isinstance(explicit_card_ids, (list, tuple)) or not explicit_card_ids:
                raise CardGovernanceError(
                    "card_governance_input_invalid",
                    "explicit Card routing requires a non-empty ordered Card ID array",
                    status=400,
                )
            requested = [_identifier(item, "explicitCardIds[]") for item in explicit_card_ids]
            if len(requested) != len(set(requested)):
                raise CardGovernanceError(
                    "card_governance_input_invalid", "explicitCardIds contains duplicates", status=400
                )
        else:
            requested = [row["id"] for row in self.db.all("SELECT id FROM cards ORDER BY deck,subdeck,id")]
        known = {row["id"] for row in self.db.all("SELECT id FROM cards")}
        unknown = sorted(set(requested) - known)
        if unknown:
            raise CardGovernanceError(
                "card_governance_card_unknown",
                f"unknown Card IDs: {', '.join(unknown)}",
                status=404,
            )
        items: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        for card_id in requested:
            projection = self.projection(card_id)
            current = projection["current"]
            selected = current or projection["pendingDraft"]
            if selected is None:
                raise CardGovernanceError(
                    "card_governance_integrity_failed", f"Card {card_id} has no retrievable revision"
                )
            eligible = bool(current and current["routingEligible"])
            superseded = bool(current and current["supersededBy"] is not None)
            status = selected["status"]
            reference = {
                "cardId": card_id,
                "cardRevisionId": selected["cardRevisionId"],
                "semanticVersion": selected["semanticVersion"],
                "status": status,
                "governanceMode": projection["governanceMode"],
                "superseded": superseded,
            }
            if eligible or explicit:
                items.append({
                    **reference,
                    "routingDisposition": (
                        "current" if eligible else "explicit-noncurrent"
                    ),
                })
            else:
                reason = (
                    "superseded"
                    if superseded else "retired" if status == "retired" else "draft"
                )
                excluded.append({**reference, "reason": reason})
        result = {
            "schemaVersion": ROUTING_SCHEMA_VERSION,
            "request": {"explicit": explicit, "cardIds": requested if explicit else []},
            "items": items,
            "excluded": excluded,
            "counts": {
                "considered": len(requested),
                "returned": len(items),
                "excluded": len(excluded),
                "explicitNoncurrent": sum(
                    item["routingDisposition"] == "explicit-noncurrent" for item in items
                ),
            },
            "policy": {
                "defaultStatuses": list(ROUTABLE_STATUSES),
                "draftExcluded": True,
                "retiredExcluded": True,
                "supersededExcluded": True,
                "explicitNoncurrentRetrievalAllowed": True,
                "deprecatedStillRoutable": True,
            },
        }
        result["routingDigest"] = _digest(result)
        return result


class CardGovernanceService:
    """Application boundary for lifecycle commands and routing projections.

    HTTP/CLI/UI adapters can delegate to this service later without duplicating
    approval, evidence, semantic-version, or current-routing policy.
    """

    def __init__(self, db: Database):
        self.store = CardGovernanceStore(db)

    def execute(self, command: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.apply(command)

    def record_case(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.store.append_case(request)

    def lifecycle(self, card_id: str) -> dict[str, Any]:
        projection = self.store.projection(card_id)
        history = self.store.history(card_id)
        result = {
            "schemaVersion": "hapa.card-governance-dossier.v1",
            "cardId": projection["cardId"],
            "projection": projection,
            "history": history,
        }
        result["dossierDigest"] = _digest(result)
        return result

    def routing(self, explicit_card_ids: Sequence[str] | None = None) -> dict[str, Any]:
        return self.store.routing(explicit_card_ids)
