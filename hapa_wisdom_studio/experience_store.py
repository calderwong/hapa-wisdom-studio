from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now


LEDGER_VERSION = "hapa.card-experience-ledger.v2"
REQUEST_SCHEMA_VERSION = "hapa.card-experience-append.v1"
EVENT_SCHEMA_VERSION = "hapa.card-experience-event.v2"
LEGACY_SCHEMA_VERSION = "hapa.card-experience-legacy.v0"
APPEND_RESULT_SCHEMA_VERSION = "hapa.card-experience-append-result.v1"
PROJECTION_SCHEMA_VERSION = "hapa.card-experience-projection.v1"
HEALTH_SCHEMA_VERSION = "hapa.card-health.v1"
CURSOR_SCHEMA_VERSION = "hapa.card-experience-cursor.v1"
REPLAY_SCHEMA_VERSION = "hapa.card-experience-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.card-experience-recovery.v1"

EVENT_TYPES = (
    "routed", "gated-out", "run-sealed", "diagnosis-confirmed", "diagnosis-refuted",
    "intervention-proposed", "intervention-implemented", "evaluation-recorded",
    "accepted", "rejected", "deferred", "partial", "rolled-back",
    "guardrail-triggered", "human-override", "experience-note",
    "card-change-proposed", "card-change-approved", "card-retired",
    "experience-corrected", "experience-superseded",
)
ACTOR_TYPES = ("human", "deterministic-engine", "provider-model", "avatar", "system", "migration")
SOURCE_TYPES = (
    "none", "bounded-writing-digest", "evaluation-unit", "manuscript-version",
    "card-run-record", "proposal-decision", "story-artifact", "semantic-candidate",
    "content-artifact",
)
REFERENCE_TYPES = (
    "source-span-digest", "card-run-record", "story-artifact", "semantic-candidate",
    "content-artifact", "manuscript-version",
)
TRUTH_STATUSES = (
    "source-derived", "human-asserted", "agent-hypothesis", "synthetic-test",
    "human-decision", "correction", "legacy-unsealed-v0",
)
VERDICTS = ("accepted", "rejected", "deferred", "partial", "rolled-back", "confirmed", "refuted", "unknown")
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
FORBIDDEN_RAW_KEYS = {
    "writing", "text", "content", "quote", "sourceText", "manuscriptText",
    "rawManuscript", "replacementText", "beforeText", "afterText",
}

EVENT_DATA_FIELDS = {
    "applicable", "diagnosisConfirmed", "adopted", "interventionSucceeded",
    "realizedGain", "regression", "cost", "latencyMs", "confidence",
    "priorityScore", "truthStatus", "verdict", "noteDigest",
    "cardRunRecordDigest", "providerResponseDigest", "resultingRevisionId",
}


class ExperienceIntegrityError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


class ExperienceStaleTailError(ExperienceIntegrityError):
    pass


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _text(value: Any, path: str, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must be non-empty text", status=400)
    result = value.strip()
    if len(result) > maximum:
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} is too long", status=400)
    return result


def _optional_text(value: Any, path: str, maximum: int = 500) -> str | None:
    return None if value is None else _text(value, path, maximum)


def _sha(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    result = _text(value, path, 64)
    if not HEX_64.fullmatch(result):
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must be a lowercase SHA-256 digest", status=400)
    return result


def _datetime(value: Any, path: str) -> str:
    result = _text(value, path, 80)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must be an ISO date-time", status=400) from error
    if parsed.tzinfo is None:
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must include a timezone", status=400)
    return result


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must match its closed schema", status=400)
    return value


def _optional_bool(value: Any, path: str) -> bool | None:
    if value is not None and not isinstance(value, bool):
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must be boolean or null", status=400)
    return value


def _optional_number(value: Any, path: str, *, minimum: float | None = None, maximum: float | None = None) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} must be numeric or null", status=400)
    if minimum is not None and value < minimum or maximum is not None and value > maximum:
        raise ExperienceIntegrityError("experience_input_invalid", f"{path} is outside its allowed range", status=400)
    return value


def _assert_no_raw_content(value: Any, path: str = "request") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in FORBIDDEN_RAW_KEYS:
                raise ExperienceIntegrityError(
                    "experience_raw_manuscript_forbidden",
                    f"{path}.{key} is forbidden; store an opaque reference and digest instead",
                    status=400,
                )
            _assert_no_raw_content(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_no_raw_content(item, f"{path}[{index}]")


def chain_id(project_id: str | None, card_id: str) -> str:
    return f"experience-chain-{_digest({'schemaVersion': LEDGER_VERSION, 'projectId': project_id, 'cardId': card_id})[:24]}"


def blank_event_data(**overrides: Any) -> dict[str, Any]:
    result = {
        "applicable": None,
        "diagnosisConfirmed": None,
        "adopted": None,
        "interventionSucceeded": None,
        "realizedGain": None,
        "regression": None,
        "cost": None,
        "latencyMs": None,
        "confidence": None,
        "priorityScore": None,
        "truthStatus": "human-asserted",
        "verdict": None,
        "noteDigest": None,
        "cardRunRecordDigest": None,
        "providerResponseDigest": None,
        "resultingRevisionId": None,
    }
    unknown = set(overrides) - EVENT_DATA_FIELDS
    if unknown:
        raise ExperienceIntegrityError("experience_input_invalid", f"unknown eventData fields: {', '.join(sorted(unknown))}", status=400)
    result.update(overrides)
    return result


def empty_provenance(*, actor_id: str, actor_type: str) -> dict[str, Any]:
    return {
        "actor": {
            "actorId": actor_id,
            "actorType": actor_type,
            "avatarRole": None,
            "providerId": None,
            "modelId": None,
        },
        "source": {
            "sourceType": "none",
            "sourceId": None,
            "sourceDigest": None,
            "manuscriptVersionId": None,
            "unitId": None,
        },
        "run": {
            "runId": None,
            "cardRunRecordId": None,
            "cardRunRecordDigest": None,
        },
        "proposal": {"proposalId": None, "transactionId": None},
        "decision": {
            "decisionId": None,
            "decisionType": None,
            "decisionDigest": None,
            "rationaleDigest": None,
            "resultingRevisionId": None,
        },
    }


def validate_provenance(value: Any) -> dict[str, Any]:
    provenance = _copy(_exact(value, "provenance", {"actor", "source", "run", "proposal", "decision"}))
    actor = _exact(provenance["actor"], "provenance.actor", {"actorId", "actorType", "avatarRole", "providerId", "modelId"})
    actor["actorId"] = _text(actor["actorId"], "provenance.actor.actorId", 300)
    if actor["actorType"] not in ACTOR_TYPES:
        raise ExperienceIntegrityError("experience_input_invalid", "provenance.actor.actorType is unsupported", status=400)
    for key in ("avatarRole", "providerId", "modelId"):
        actor[key] = _optional_text(actor[key], f"provenance.actor.{key}", 300)

    source = _exact(provenance["source"], "provenance.source", {"sourceType", "sourceId", "sourceDigest", "manuscriptVersionId", "unitId"})
    if source["sourceType"] not in SOURCE_TYPES:
        raise ExperienceIntegrityError("experience_input_invalid", "provenance.source.sourceType is unsupported", status=400)
    source["sourceId"] = _optional_text(source["sourceId"], "provenance.source.sourceId")
    source["sourceDigest"] = _sha(source["sourceDigest"], "provenance.source.sourceDigest", nullable=True)
    source["manuscriptVersionId"] = _optional_text(source["manuscriptVersionId"], "provenance.source.manuscriptVersionId")
    source["unitId"] = _optional_text(source["unitId"], "provenance.source.unitId")
    if source["sourceType"] == "none" and any(source[key] is not None for key in ("sourceId", "sourceDigest", "manuscriptVersionId", "unitId")):
        raise ExperienceIntegrityError("experience_input_invalid", "none source provenance cannot carry source bindings", status=400)
    if source["sourceType"] != "none" and (source["sourceId"] is None or source["sourceDigest"] is None):
        raise ExperienceIntegrityError("experience_input_invalid", "source provenance requires sourceId and sourceDigest", status=400)

    run = _exact(provenance["run"], "provenance.run", {"runId", "cardRunRecordId", "cardRunRecordDigest"})
    run["runId"] = _optional_text(run["runId"], "provenance.run.runId")
    run["cardRunRecordId"] = _optional_text(run["cardRunRecordId"], "provenance.run.cardRunRecordId")
    run["cardRunRecordDigest"] = _sha(run["cardRunRecordDigest"], "provenance.run.cardRunRecordDigest", nullable=True)
    if run["runId"] is None and any(run[key] is not None for key in ("cardRunRecordId", "cardRunRecordDigest")):
        raise ExperienceIntegrityError("experience_input_invalid", "Card run provenance requires runId", status=400)
    if (run["cardRunRecordId"] is None) != (run["cardRunRecordDigest"] is None):
        raise ExperienceIntegrityError("experience_input_invalid", "Card run record ID and digest must appear together", status=400)

    proposal = _exact(provenance["proposal"], "provenance.proposal", {"proposalId", "transactionId"})
    proposal["proposalId"] = _optional_text(proposal["proposalId"], "provenance.proposal.proposalId")
    proposal["transactionId"] = _optional_text(proposal["transactionId"], "provenance.proposal.transactionId")
    if (proposal["proposalId"] is None) != (proposal["transactionId"] is None):
        raise ExperienceIntegrityError("experience_input_invalid", "proposalId and transactionId must appear together", status=400)

    decision = _exact(provenance["decision"], "provenance.decision", {"decisionId", "decisionType", "decisionDigest", "rationaleDigest", "resultingRevisionId"})
    decision["decisionId"] = _optional_text(decision["decisionId"], "provenance.decision.decisionId")
    decision["decisionType"] = _optional_text(decision["decisionType"], "provenance.decision.decisionType", 100)
    decision["decisionDigest"] = _sha(decision["decisionDigest"], "provenance.decision.decisionDigest", nullable=True)
    decision["rationaleDigest"] = _sha(decision["rationaleDigest"], "provenance.decision.rationaleDigest", nullable=True)
    decision["resultingRevisionId"] = _optional_text(decision["resultingRevisionId"], "provenance.decision.resultingRevisionId")
    present = [decision[key] is not None for key in ("decisionId", "decisionType", "decisionDigest", "rationaleDigest")]
    if any(present) and not all(present):
        raise ExperienceIntegrityError("experience_input_invalid", "decision provenance is incomplete", status=400)
    if decision["decisionType"] is not None and decision["decisionType"] not in VERDICTS + ("human-override", "correction", "supersession"):
        raise ExperienceIntegrityError("experience_input_invalid", "decisionType is unsupported", status=400)
    return provenance


def validate_event_data(value: Any) -> dict[str, Any]:
    data = _copy(_exact(value, "eventData", EVENT_DATA_FIELDS))
    for key in ("applicable", "diagnosisConfirmed", "adopted", "interventionSucceeded", "regression"):
        data[key] = _optional_bool(data[key], f"eventData.{key}")
    data["realizedGain"] = _optional_number(data["realizedGain"], "eventData.realizedGain")
    data["cost"] = _optional_number(data["cost"], "eventData.cost", minimum=0)
    data["latencyMs"] = _optional_number(data["latencyMs"], "eventData.latencyMs", minimum=0)
    data["confidence"] = _optional_number(data["confidence"], "eventData.confidence", minimum=0, maximum=1)
    data["priorityScore"] = _optional_number(data["priorityScore"], "eventData.priorityScore", minimum=0, maximum=100)
    if data["truthStatus"] not in TRUTH_STATUSES:
        raise ExperienceIntegrityError("experience_input_invalid", "eventData.truthStatus is unsupported", status=400)
    if data["verdict"] is not None and data["verdict"] not in VERDICTS:
        raise ExperienceIntegrityError("experience_input_invalid", "eventData.verdict is unsupported", status=400)
    for key in ("noteDigest", "cardRunRecordDigest", "providerResponseDigest"):
        data[key] = _sha(data[key], f"eventData.{key}", nullable=True)
    data["resultingRevisionId"] = _optional_text(data["resultingRevisionId"], "eventData.resultingRevisionId")
    return data


def validate_evidence_refs(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 100:
        raise ExperienceIntegrityError("experience_input_invalid", "evidenceRefs must be an array of at most 100 references", status=400)
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(value):
        item = _copy(_exact(raw, f"evidenceRefs[{index}]", {"referenceType", "referenceId", "sourceDigest", "quoteDigest", "startOffset", "endOffset", "truthStatus"}))
        if item["referenceType"] not in REFERENCE_TYPES:
            raise ExperienceIntegrityError("experience_input_invalid", f"evidenceRefs[{index}].referenceType is unsupported", status=400)
        item["referenceId"] = _text(item["referenceId"], f"evidenceRefs[{index}].referenceId")
        item["sourceDigest"] = _sha(item["sourceDigest"], f"evidenceRefs[{index}].sourceDigest")
        item["quoteDigest"] = _sha(item["quoteDigest"], f"evidenceRefs[{index}].quoteDigest", nullable=True)
        if (item["startOffset"] is None) != (item["endOffset"] is None):
            raise ExperienceIntegrityError("experience_input_invalid", "evidence offsets must appear together", status=400)
        if item["startOffset"] is not None:
            if isinstance(item["startOffset"], bool) or not isinstance(item["startOffset"], int) or item["startOffset"] < 0:
                raise ExperienceIntegrityError("experience_input_invalid", "evidence startOffset is invalid", status=400)
            if isinstance(item["endOffset"], bool) or not isinstance(item["endOffset"], int) or item["endOffset"] <= item["startOffset"]:
                raise ExperienceIntegrityError("experience_input_invalid", "evidence endOffset is invalid", status=400)
        if item["truthStatus"] not in ("source-text-digest", "source-record-digest", "human-observation", "agent-hypothesis"):
            raise ExperienceIntegrityError("experience_input_invalid", "evidence truthStatus is unsupported", status=400)
        result.append(item)
    if len({item["referenceId"] for item in result}) != len(result):
        raise ExperienceIntegrityError("experience_input_invalid", "evidence reference IDs must be unique", status=400)
    return result


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(_exact(value, "request", {
        "schemaVersion", "projectId", "cardId", "cardRevisionId", "eventType",
        "contextFingerprint", "correctsEventId", "supersedesEventId", "idempotencyKey",
        "expectedTail", "provenance", "evidenceRefs", "eventData", "occurredAt",
    }))
    _assert_no_raw_content(request)
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise ExperienceIntegrityError("experience_input_invalid", "request schemaVersion is unsupported", status=400)
    request["projectId"] = _optional_text(request["projectId"], "projectId")
    request["cardId"] = _text(request["cardId"], "cardId")
    request["cardRevisionId"] = _text(request["cardRevisionId"], "cardRevisionId")
    if request["eventType"] not in EVENT_TYPES:
        raise ExperienceIntegrityError("experience_input_invalid", "eventType is unsupported", status=400)
    request["contextFingerprint"] = _sha(request["contextFingerprint"], "contextFingerprint", nullable=True)
    request["correctsEventId"] = _optional_text(request["correctsEventId"], "correctsEventId")
    request["supersedesEventId"] = _optional_text(request["supersedesEventId"], "supersedesEventId")
    if request["correctsEventId"] is not None and request["supersedesEventId"] is not None:
        raise ExperienceIntegrityError("experience_input_invalid", "one event cannot both correct and supersede", status=400)
    if request["eventType"] == "experience-corrected" and request["correctsEventId"] is None:
        raise ExperienceIntegrityError("experience_input_invalid", "experience-corrected requires correctsEventId", status=400)
    if request["eventType"] == "experience-superseded" and request["supersedesEventId"] is None:
        raise ExperienceIntegrityError("experience_input_invalid", "experience-superseded requires supersedesEventId", status=400)
    if request["eventType"] not in ("experience-corrected", "experience-superseded") and (request["correctsEventId"] or request["supersedesEventId"]):
        raise ExperienceIntegrityError("experience_input_invalid", "only correction event types may carry correction links", status=400)
    request["idempotencyKey"] = _text(request["idempotencyKey"], "idempotencyKey", 300)
    expected = _exact(request["expectedTail"], "expectedTail", {"chainId", "nextSequence", "eventId", "eventDigest", "legacyBoundaryDigest"})
    expected["chainId"] = _text(expected["chainId"], "expectedTail.chainId")
    if isinstance(expected["nextSequence"], bool) or not isinstance(expected["nextSequence"], int) or expected["nextSequence"] < 1:
        raise ExperienceIntegrityError("experience_input_invalid", "expectedTail.nextSequence must be positive", status=400)
    expected["eventId"] = _optional_text(expected["eventId"], "expectedTail.eventId")
    expected["eventDigest"] = _sha(expected["eventDigest"], "expectedTail.eventDigest", nullable=True)
    expected["legacyBoundaryDigest"] = _sha(expected["legacyBoundaryDigest"], "expectedTail.legacyBoundaryDigest")
    if (expected["eventId"] is None) != (expected["eventDigest"] is None):
        raise ExperienceIntegrityError("experience_input_invalid", "expected tail ID and digest must appear together", status=400)
    request["provenance"] = validate_provenance(request["provenance"])
    request["evidenceRefs"] = validate_evidence_refs(request["evidenceRefs"])
    request["eventData"] = validate_event_data(request["eventData"])
    request["occurredAt"] = _datetime(request["occurredAt"], "occurredAt")
    if request["eventType"] in ("experience-corrected", "experience-superseded") and request["eventData"]["noteDigest"] is None:
        raise ExperienceIntegrityError("experience_input_invalid", "corrections require a reason noteDigest", status=400)
    return request


def _record_content(event: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy(event[key]) for key in (
        "schemaVersion", "experienceEventId", "projectId", "cardId", "cardRevisionId",
        "eventType", "contextFingerprint", "correctsEventId", "supersedesEventId",
        "idempotencyKey", "legacyBoundaryDigest", "provenance", "evidenceRefs",
        "eventData", "occurredAt", "recordedAt",
    )}


def _event_digest(event: Mapping[str, Any]) -> str:
    return _digest({
        "ledgerVersion": LEDGER_VERSION,
        "chainId": event["chainId"],
        "chainSequence": event["chainSequence"],
        "previousEventId": event["previousEventId"],
        "previousEventDigest": event["previousEventDigest"],
        "recordDigest": event["recordDigest"],
    })


class ExperienceStore:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = cx.execute(query, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _all(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in cx.execute(query, params).fetchall()]

    @staticmethod
    def _scope_where() -> str:
        return "project_id IS ? AND card_id=?"

    def _legacy_rows(self, cx: sqlite3.Connection, project_id: str | None, card_id: str) -> list[dict[str, Any]]:
        return self._all(
            cx,
            f"SELECT rowid AS legacy_rowid,* FROM card_experiences WHERE {self._scope_where()} AND (ledger_version IS NULL OR ledger_version != ?) ORDER BY created_at,id",
            (project_id, card_id, LEDGER_VERSION),
        )

    def _legacy_document(self, row: Mapping[str, Any], scope_chain_id: str) -> dict[str, Any]:
        evidence_raw = str(row.get("evidence_json") or "[]")
        outcome_raw = str(row.get("outcome_json") or "{}")
        parents = json_load(str(row.get("parent_event_ids_json") or "[]"), [])
        if not isinstance(parents, list):
            parents = []
        body = {
            "experienceEventId": row["id"],
            "projectId": row.get("project_id"),
            "cardId": row["card_id"],
            "cardRevisionId": row.get("card_revision_id"),
            "runId": row.get("run_id"),
            "eventType": row["event_type"],
            "contextFingerprint": row.get("context_fingerprint"),
            "actorId": row["actor_id"],
            "avatarRole": row.get("avatar_role"),
            "confidence": row.get("confidence"),
            "evidencePayloadDigest": hashlib.sha256(evidence_raw.encode()).hexdigest(),
            "outcomePayloadDigest": hashlib.sha256(outcome_raw.encode()).hexdigest(),
            "parentEventIds": parents,
            "createdAt": row["created_at"],
        }
        return {
            "schemaVersion": LEGACY_SCHEMA_VERSION,
            "chainId": scope_chain_id,
            **body,
            "legacyStatus": "preserved-unsealed-v0",
            "legacyRecordDigest": _digest(body),
        }

    def _legacy_boundary(self, cx: sqlite3.Connection, project_id: str | None, card_id: str) -> tuple[str, list[dict[str, Any]]]:
        scope_chain_id = chain_id(project_id, card_id)
        documents = [self._legacy_document(row, scope_chain_id) for row in self._legacy_rows(cx, project_id, card_id)]
        digest = _digest({
            "schemaVersion": "hapa.card-experience-legacy-boundary.v1",
            "chainId": scope_chain_id,
            "legacyRecordDigests": [item["legacyRecordDigest"] for item in documents],
        })
        return digest, documents

    def _v2_rows(self, cx: sqlite3.Connection, project_id: str | None, card_id: str, *, after: int = 0) -> list[dict[str, Any]]:
        return self._all(
            cx,
            f"SELECT * FROM card_experiences WHERE {self._scope_where()} AND ledger_version=? AND chain_sequence>? ORDER BY chain_sequence",
            (project_id, card_id, LEDGER_VERSION, after),
        )

    def _validate_event_row(self, row: Mapping[str, Any], project_id: str | None, card_id: str, legacy_digest: str) -> dict[str, Any]:
        event = json_load(str(row.get("record_json") or ""), None)
        if not isinstance(event, dict):
            raise ExperienceIntegrityError("experience_chain_tampered", "stored Experience event is not a JSON document")
        required = {
            "schemaVersion", "experienceEventId", "chainId", "chainSequence", "projectId",
            "cardId", "cardRevisionId", "eventType", "contextFingerprint", "correctsEventId",
            "supersedesEventId", "previousEventId", "previousEventDigest", "idempotencyKey",
            "legacyBoundaryDigest", "provenance", "evidenceRefs", "eventData", "occurredAt",
            "recordedAt", "recordDigest", "eventDigest",
        }
        if set(event) != required or event.get("schemaVersion") != EVENT_SCHEMA_VERSION:
            raise ExperienceIntegrityError("experience_chain_tampered", "stored Experience event has an invalid closed shape")
        if event["projectId"] != project_id or event["cardId"] != card_id or event["chainId"] != chain_id(project_id, card_id):
            raise ExperienceIntegrityError("experience_chain_fork", "Experience event escaped its project/Card chain")
        if event["legacyBoundaryDigest"] != legacy_digest:
            raise ExperienceIntegrityError("experience_legacy_boundary_drift", "Experience event no longer binds the frozen legacy boundary")
        reconstructed_request = validate_append_request({
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "projectId": event["projectId"],
            "cardId": event["cardId"],
            "cardRevisionId": event["cardRevisionId"],
            "eventType": event["eventType"],
            "contextFingerprint": event["contextFingerprint"],
            "correctsEventId": event["correctsEventId"],
            "supersedesEventId": event["supersedesEventId"],
            "idempotencyKey": event["idempotencyKey"],
            "expectedTail": {
                "chainId": event["chainId"],
                "nextSequence": event["chainSequence"],
                "eventId": event["previousEventId"],
                "eventDigest": event["previousEventDigest"],
                "legacyBoundaryDigest": event["legacyBoundaryDigest"],
            },
            "provenance": event["provenance"],
            "evidenceRefs": event["evidenceRefs"],
            "eventData": event["eventData"],
            "occurredAt": event["occurredAt"],
        })
        if row.get("request_digest") != _digest(reconstructed_request):
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience request digest mismatch")
        self._validate_bindings(self.db.connection, reconstructed_request)
        if event["recordDigest"] != _digest(_record_content(event)):
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience record digest mismatch")
        if event["eventDigest"] != _event_digest(event):
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience event digest mismatch")
        expected_columns = {
            "id": event["experienceEventId"], "card_id": event["cardId"],
            "card_revision_id": event["cardRevisionId"], "project_id": event["projectId"],
            "run_id": event["provenance"]["run"]["runId"], "event_type": event["eventType"],
            "context_fingerprint": event["contextFingerprint"],
            "actor_id": event["provenance"]["actor"]["actorId"],
            "avatar_role": event["provenance"]["actor"]["avatarRole"],
            "confidence": event["eventData"]["confidence"], "ledger_version": LEDGER_VERSION,
            "chain_id": event["chainId"], "chain_sequence": event["chainSequence"],
            "previous_event_id": event["previousEventId"], "previous_event_digest": event["previousEventDigest"],
            "corrects_event_id": event["correctsEventId"], "supersedes_event_id": event["supersedesEventId"],
            "idempotency_key": event["idempotencyKey"], "request_digest": _digest(reconstructed_request),
            "record_digest": event["recordDigest"],
            "event_digest": event["eventDigest"], "legacy_boundary_digest": event["legacyBoundaryDigest"],
            "occurred_at": event["occurredAt"], "recorded_at": event["recordedAt"],
        }
        if any(row.get(key) != value for key, value in expected_columns.items()):
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience indexed columns drifted from the sealed record")
        if json_load(str(row.get("provenance_json") or ""), None) != event["provenance"]:
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience provenance column drifted")
        if json_load(str(row.get("evidence_json") or ""), None) != event["evidenceRefs"] or json_load(str(row.get("outcome_json") or ""), None) != event["eventData"]:
            raise ExperienceIntegrityError("experience_chain_tampered", "Experience safe payload columns drifted")
        return event

    def _health_input_for_legacy(self, cx: sqlite3.Connection, event_id: str) -> dict[str, Any]:
        row = self._one(cx, "SELECT * FROM card_experiences WHERE id=?", (event_id,))
        if row is None:
            raise ExperienceIntegrityError("experience_chain_gap", "current legacy Experience event is missing")
        outcome = json_load(str(row.get("outcome_json") or "{}"), {})
        if not isinstance(outcome, dict):
            outcome = {}
        return {
            "eventId": event_id,
            "eventType": row["event_type"],
            "legacy": True,
            "eventData": {
                **blank_event_data(truthStatus="legacy-unsealed-v0", confidence=row.get("confidence")),
                "applicable": outcome.get("applicable") if isinstance(outcome.get("applicable"), bool) else None,
                "priorityScore": outcome.get("priorityScore") if isinstance(outcome.get("priorityScore"), (int, float)) and not isinstance(outcome.get("priorityScore"), bool) else None,
                "verdict": row["event_type"] if row["event_type"] in VERDICTS else None,
            },
        }

    def _health_input_for_event(self, event: Mapping[str, Any]) -> dict[str, Any]:
        return {"eventId": event["experienceEventId"], "eventType": event["eventType"], "legacy": False, "eventData": _copy(event["eventData"])}

    def _build_health(self, current: Sequence[Mapping[str, Any]], *, historical_count: int, sealed_count: int, legacy_count: int) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for item in current:
            counts[item["eventType"]] = counts.get(item["eventType"], 0) + 1
        data = [item["eventData"] for item in current]
        def count_true(key: str) -> int:
            return sum(item.get(key) is True for item in data)
        def count_present(key: str) -> int:
            return sum(item.get(key) is not None for item in data)
        def mean(key: str) -> float | None:
            values = [float(item[key]) for item in data if isinstance(item.get(key), (int, float)) and not isinstance(item.get(key), bool)]
            return round(sum(values) / len(values), 6) if values else None
        applicable_assessed = count_present("applicable")
        applicable = count_true("applicable")
        intervention_assessed = count_present("interventionSucceeded")
        regressions_assessed = count_present("regression")
        health: dict[str, Any] = {
            "schemaVersion": HEALTH_SCHEMA_VERSION,
            "historicalEventCount": historical_count,
            "currentEventCount": len(current),
            "sealedV2EventCount": sealed_count,
            "legacyUnsealedEventCount": legacy_count,
            "eventTypeCounts": [
                {"eventType": key, "count": counts[key]} for key in sorted(counts)
            ],
            "applicableCount": applicable,
            "applicabilityAssessedCount": applicable_assessed,
            "diagnosisConfirmedCount": count_true("diagnosisConfirmed"),
            "diagnosisRefutedCount": sum(item.get("diagnosisConfirmed") is False for item in data),
            "adoptedCount": count_true("adopted"),
            "interventionSuccessCount": count_true("interventionSucceeded"),
            "interventionAssessedCount": intervention_assessed,
            "regressionCount": count_true("regression"),
            "regressionAssessedCount": regressions_assessed,
            "meanConfidence": mean("confidence"),
            "meanRealizedGain": mean("realizedGain"),
            "meanCost": mean("cost"),
            "meanLatencyMs": mean("latencyMs"),
            "triggerPrecision": round(applicable / applicable_assessed, 6) if applicable_assessed else None,
            "interventionSuccessRate": round(count_true("interventionSucceeded") / intervention_assessed, 6) if intervention_assessed else None,
            "regressionRate": round(count_true("regression") / regressions_assessed, 6) if regressions_assessed else None,
            "comparableCaseStatus": "eligible-for-percentiles" if applicable_assessed >= 8 else "insufficient-comparable-cases",
        }
        health["healthDigest"] = _digest(health)
        return health

    def _projection(self, project_id: str | None, card_id: str, legacy_digest: str, legacy_docs: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]], current_ids: Sequence[str]) -> dict[str, Any]:
        event_by_id = {event["experienceEventId"]: event for event in events}
        current_inputs: list[dict[str, Any]] = []
        legacy_ids = {item["experienceEventId"] for item in legacy_docs}
        for event_id in current_ids:
            if event_id in legacy_ids:
                current_inputs.append(self._health_input_for_legacy(self.db.connection, event_id))
            elif event_id in event_by_id:
                current_inputs.append(self._health_input_for_event(event_by_id[event_id]))
            else:
                row = self.db.one("SELECT * FROM card_experiences WHERE id=?", (event_id,))
                if row is None:
                    raise ExperienceIntegrityError("experience_chain_gap", "checkpoint current event is missing")
                current_inputs.append(self._health_input_for_event(self._validate_event_row(row, project_id, card_id, legacy_digest)))
        tail = events[-1] if events else None
        health = self._build_health(
            current_inputs,
            historical_count=len(legacy_docs) + len(events),
            sealed_count=len(events),
            legacy_count=len(legacy_docs),
        )
        projection: dict[str, Any] = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "chainId": chain_id(project_id, card_id),
            "projectId": project_id,
            "cardId": card_id,
            "legacyBoundary": {
                "eventCount": len(legacy_docs),
                "digest": legacy_digest,
                "truthStatus": "preserved-unsealed-v0" if legacy_docs else "empty",
            },
            "tail": {
                "sequence": int(tail["chainSequence"]) if tail else 0,
                "eventId": tail["experienceEventId"] if tail else None,
                "eventDigest": tail["eventDigest"] if tail else None,
            },
            "historicalEventCount": len(legacy_docs) + len(events),
            "sealedV2EventCount": len(events),
            "currentEventIds": list(current_ids),
            "currentEventCount": len(current_ids),
            "health": health,
        }
        projection["projectionDigest"] = _digest(projection)
        return projection

    def _rebuild(self, cx: sqlite3.Connection, project_id: str | None, card_id: str, *, cursor: Mapping[str, Any] | None = None) -> dict[str, Any]:
        legacy_digest, legacy_docs = self._legacy_boundary(cx, project_id, card_id)
        rows = self._v2_rows(cx, project_id, card_id)
        all_events: list[dict[str, Any]] = []
        current_ids = [item["experienceEventId"] for item in legacy_docs]
        start_sequence = 0
        previous_id = None
        previous_digest = None
        if cursor is not None:
            checked = self._validate_cursor(cx, cursor, project_id, card_id, legacy_digest)
            start_sequence = checked["throughSequence"]
            previous_id = checked["throughEventId"]
            previous_digest = checked["throughEventDigest"]
            current_ids = list(checked["projection"]["currentEventIds"])
        for row in rows:
            event = self._validate_event_row(row, project_id, card_id, legacy_digest)
            all_events.append(event)
            sequence = int(event["chainSequence"])
            if sequence <= start_sequence:
                continue
            if sequence != start_sequence + 1:
                raise ExperienceIntegrityError("experience_chain_gap", "Experience chain sequence is not contiguous")
            if event["previousEventId"] != previous_id or event["previousEventDigest"] != previous_digest:
                raise ExperienceIntegrityError("experience_chain_fork", "Experience chain parent does not match its preceding tail")
            target = event["correctsEventId"] or event["supersedesEventId"]
            if target is not None:
                if target not in current_ids:
                    raise ExperienceIntegrityError("experience_correction_fork", "Experience correction target is not current in this chain")
                current_ids.remove(target)
            current_ids.append(event["experienceEventId"])
            start_sequence = sequence
            previous_id = event["experienceEventId"]
            previous_digest = event["eventDigest"]
        return self._projection(project_id, card_id, legacy_digest, legacy_docs, all_events, current_ids)

    def _persist_projection(self, cx: sqlite3.Connection, projection: Mapping[str, Any]) -> None:
        health = projection["health"]
        cx.execute(
            """INSERT INTO card_experience_projections(
               chain_id,project_id,card_id,legacy_boundary_digest,tail_sequence,tail_event_id,
               tail_event_digest,projection_json,projection_digest,health_json,health_digest,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(chain_id) DO UPDATE SET
                 legacy_boundary_digest=excluded.legacy_boundary_digest,
                 tail_sequence=excluded.tail_sequence,
                 tail_event_id=excluded.tail_event_id,
                 tail_event_digest=excluded.tail_event_digest,
                 projection_json=excluded.projection_json,
                 projection_digest=excluded.projection_digest,
                 health_json=excluded.health_json,
                 health_digest=excluded.health_digest,
                 updated_at=excluded.updated_at""",
            (
                projection["chainId"], projection["projectId"], projection["cardId"],
                projection["legacyBoundary"]["digest"], projection["tail"]["sequence"],
                projection["tail"]["eventId"], projection["tail"]["eventDigest"],
                json_dump(projection), projection["projectionDigest"], json_dump(health),
                health["healthDigest"], utc_now(),
            ),
        )

    def tail(self, project_id: str | None, card_id: str, *, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
        cx = connection or self.db.connection
        legacy_digest, _ = self._legacy_boundary(cx, project_id, card_id)
        row = self._one(
            cx,
            "SELECT id,event_digest,chain_sequence FROM card_experiences WHERE chain_id=? AND ledger_version=? ORDER BY chain_sequence DESC LIMIT 1",
            (chain_id(project_id, card_id), LEDGER_VERSION),
        )
        return {
            "chainId": chain_id(project_id, card_id),
            "nextSequence": int(row["chain_sequence"]) + 1 if row else 1,
            "eventId": row["id"] if row else None,
            "eventDigest": row["event_digest"] if row else None,
            "legacyBoundaryDigest": legacy_digest,
        }

    def _validate_bindings(self, cx: sqlite3.Connection, request: Mapping[str, Any]) -> None:
        card_revision = self._one(cx, "SELECT card_id FROM card_revisions WHERE id=?", (request["cardRevisionId"],))
        if card_revision is None or card_revision["card_id"] != request["cardId"]:
            raise ExperienceIntegrityError("experience_card_revision_mismatch", "Card revision does not belong to the Experience Card")
        if request["projectId"] is not None and self._one(cx, "SELECT id FROM projects WHERE id=?", (request["projectId"],)) is None:
            raise ExperienceIntegrityError("experience_project_unknown", "Experience project does not exist", status=404)
        provenance = request["provenance"]
        source = provenance["source"]
        if source["manuscriptVersionId"] is not None:
            version = self._one(cx, "SELECT project_id,content_digest FROM manuscript_versions WHERE id=?", (source["manuscriptVersionId"],))
            if version is None or version["project_id"] != request["projectId"]:
                raise ExperienceIntegrityError("experience_source_ownership_mismatch", "source manuscript belongs to another project")
            if source["sourceType"] == "manuscript-version" and (source["sourceId"] != source["manuscriptVersionId"] or source["sourceDigest"] != version["content_digest"]):
                raise ExperienceIntegrityError("experience_source_digest_mismatch", "manuscript source binding is not exact")
        run = provenance["run"]
        if run["runId"] is not None:
            stored_run = self._one(cx, "SELECT project_id FROM analysis_runs WHERE id=?", (run["runId"],))
            if stored_run is None or stored_run["project_id"] != request["projectId"]:
                raise ExperienceIntegrityError("experience_run_ownership_mismatch", "analysis run belongs to another project")
        if run["cardRunRecordId"] is not None:
            stored = self._one(cx, "SELECT * FROM card_run_records WHERE id=?", (run["cardRunRecordId"],))
            if stored is None or (stored["run_id"], stored["card_id"], stored["card_revision_id"]) != (run["runId"], request["cardId"], request["cardRevisionId"]):
                raise ExperienceIntegrityError("experience_run_record_mismatch", "Card run record binding is invalid")
            payload = json_load(stored["record_json"], {})
            digest = payload.get("recordDigest") if isinstance(payload, dict) else None
            digest = digest if isinstance(digest, str) and HEX_64.fullmatch(digest) else _digest(payload)
            if run["cardRunRecordDigest"] != digest or request["eventData"]["cardRunRecordDigest"] != digest:
                raise ExperienceIntegrityError("experience_run_record_digest_mismatch", "Card run record digest binding is invalid")
        proposal = provenance["proposal"]
        if proposal["proposalId"] is not None:
            stored = self._one(
                cx,
                """SELECT p.transaction_id,t.run_id,t.project_id,p.status,p.resulting_revision_id
                   FROM proposals p JOIN revision_transactions t ON t.id=p.transaction_id WHERE p.id=?""",
                (proposal["proposalId"],),
            )
            if stored is None or stored["transaction_id"] != proposal["transactionId"] or stored["project_id"] != request["projectId"]:
                raise ExperienceIntegrityError("experience_proposal_ownership_mismatch", "proposal belongs to another project or transaction")
            if run["runId"] is not None and stored["run_id"] != run["runId"]:
                raise ExperienceIntegrityError("experience_proposal_run_mismatch", "proposal belongs to another run")
            decision = provenance["decision"]
            if decision["decisionType"] in ("accepted", "rejected", "deferred") and stored["status"] != decision["decisionType"]:
                raise ExperienceIntegrityError("experience_decision_mismatch", "proposal decision provenance is not current")

    def _validate_correction(self, cx: sqlite3.Connection, request: Mapping[str, Any], projection: Mapping[str, Any]) -> None:
        target_id = request["correctsEventId"] or request["supersedesEventId"]
        if target_id is None:
            return
        target = self._one(cx, "SELECT project_id,card_id FROM card_experiences WHERE id=?", (target_id,))
        if target is None:
            raise ExperienceIntegrityError("experience_correction_target_unknown", "correction target does not exist", status=404)
        if target["project_id"] != request["projectId"] or target["card_id"] != request["cardId"]:
            raise ExperienceIntegrityError("experience_correction_ownership_mismatch", "correction cannot cross project or Card ownership")
        if target_id not in projection["currentEventIds"]:
            raise ExperienceIntegrityError("experience_correction_fork", "correction target is already corrected or superseded")
        child = self._one(
            cx,
            "SELECT id FROM card_experiences WHERE ledger_version=? AND (corrects_event_id=? OR supersedes_event_id=?)",
            (LEDGER_VERSION, target_id, target_id),
        )
        if child is not None:
            raise ExperienceIntegrityError("experience_correction_fork", "correction target already has a correction child")

    def _append_in(self, cx: sqlite3.Connection, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        expected_chain = chain_id(request["projectId"], request["cardId"])
        if request["expectedTail"]["chainId"] != expected_chain:
            raise ExperienceIntegrityError("experience_chain_mismatch", "expected tail belongs to another project/Card chain")
        request_digest = _digest(request)
        existing = self._one(
            cx,
            "SELECT * FROM card_experiences WHERE chain_id=? AND idempotency_key=? AND ledger_version=?",
            (expected_chain, request["idempotencyKey"], LEDGER_VERSION),
        )
        if existing is not None:
            if existing["request_digest"] != request_digest:
                raise ExperienceIntegrityError("experience_idempotency_conflict", "idempotency key already names another Experience request")
            event = self._validate_event_row(existing, request["projectId"], request["cardId"], request["expectedTail"]["legacyBoundaryDigest"])
            projection = self._rebuild(cx, request["projectId"], request["cardId"])
            return {"schemaVersion": APPEND_RESULT_SCHEMA_VERSION, "idempotent": True, "event": event, "projection": projection}
        self._validate_bindings(cx, request)
        actual_tail = self.tail(request["projectId"], request["cardId"], connection=cx)
        if request["expectedTail"] != actual_tail:
            raise ExperienceStaleTailError("experience_tail_stale", "Experience tail moved; refresh before appending")
        before = self._rebuild(cx, request["projectId"], request["cardId"])
        self._validate_correction(cx, request, before)
        event_id = new_id("experience")
        recorded_at = utc_now()
        event: dict[str, Any] = {
            "schemaVersion": EVENT_SCHEMA_VERSION,
            "experienceEventId": event_id,
            "chainId": expected_chain,
            "chainSequence": actual_tail["nextSequence"],
            "projectId": request["projectId"],
            "cardId": request["cardId"],
            "cardRevisionId": request["cardRevisionId"],
            "eventType": request["eventType"],
            "contextFingerprint": request["contextFingerprint"],
            "correctsEventId": request["correctsEventId"],
            "supersedesEventId": request["supersedesEventId"],
            "previousEventId": actual_tail["eventId"],
            "previousEventDigest": actual_tail["eventDigest"],
            "idempotencyKey": request["idempotencyKey"],
            "legacyBoundaryDigest": actual_tail["legacyBoundaryDigest"],
            "provenance": request["provenance"],
            "evidenceRefs": request["evidenceRefs"],
            "eventData": request["eventData"],
            "occurredAt": request["occurredAt"],
            "recordedAt": recorded_at,
        }
        event["recordDigest"] = _digest(_record_content(event))
        event["eventDigest"] = _event_digest(event)
        actor = event["provenance"]["actor"]
        run = event["provenance"]["run"]
        parents = [item for item in (event["correctsEventId"], event["supersedesEventId"]) if item]
        cx.execute(
            """INSERT INTO card_experiences(
               id,card_id,card_revision_id,project_id,run_id,event_type,context_fingerprint,
               actor_id,avatar_role,confidence,evidence_json,outcome_json,parent_event_ids_json,created_at,
               ledger_version,chain_id,chain_sequence,previous_event_id,previous_event_digest,
               corrects_event_id,supersedes_event_id,idempotency_key,request_digest,record_json,
               record_digest,event_digest,legacy_boundary_digest,provenance_json,occurred_at,recorded_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                event_id, event["cardId"], event["cardRevisionId"], event["projectId"], run["runId"],
                event["eventType"], event["contextFingerprint"], actor["actorId"], actor["avatarRole"],
                event["eventData"]["confidence"], json_dump(event["evidenceRefs"]), json_dump(event["eventData"]),
                json_dump(parents), recorded_at, LEDGER_VERSION, event["chainId"], event["chainSequence"],
                event["previousEventId"], event["previousEventDigest"], event["correctsEventId"],
                event["supersedesEventId"], event["idempotencyKey"], request_digest, json_dump(event),
                event["recordDigest"], event["eventDigest"], event["legacyBoundaryDigest"],
                json_dump(event["provenance"]), event["occurredAt"], recorded_at,
            ),
        )
        projection = self._rebuild(cx, request["projectId"], request["cardId"])
        self._persist_projection(cx, projection)
        self.db.append_event(
            "card-experience.appended",
            "card-experience-chain",
            expected_chain,
            {
                "projectId": event["projectId"], "cardId": event["cardId"],
                "cardRevisionId": event["cardRevisionId"], "experienceEventId": event_id,
                "eventType": event["eventType"], "chainSequence": event["chainSequence"],
                "recordDigest": event["recordDigest"], "eventDigest": event["eventDigest"],
                "correctsEventId": event["correctsEventId"], "supersedesEventId": event["supersedesEventId"],
                "proposalId": event["provenance"]["proposal"]["proposalId"],
                "decisionId": event["provenance"]["decision"]["decisionId"],
                "rawManuscriptIncluded": False,
            },
            actor_id=actor["actorId"],
            causation_id=run["cardRunRecordId"],
            correlation_id=run["runId"],
            connection=cx,
        )
        return {"schemaVersion": APPEND_RESULT_SCHEMA_VERSION, "idempotent": False, "event": event, "projection": projection}

    def append(self, value: Mapping[str, Any], *, connection: sqlite3.Connection | None = None) -> dict[str, Any]:
        if connection is not None:
            return self._append_in(connection, value)
        try:
            with self.db.transaction() as cx:
                return self._append_in(cx, value)
        except sqlite3.IntegrityError as error:
            raise ExperienceStaleTailError("experience_append_race", "Experience append lost an optimistic concurrency race") from error

    def list(self, project_id: str | None, card_id: str, *, after_sequence: int = 0, include_legacy: bool = True) -> dict[str, Any]:
        if after_sequence < 0:
            raise ExperienceIntegrityError("experience_input_invalid", "after_sequence cannot be negative", status=400)
        legacy_digest, legacy = self._legacy_boundary(self.db.connection, project_id, card_id)
        rows = self._v2_rows(self.db.connection, project_id, card_id, after=after_sequence)
        events = [self._validate_event_row(row, project_id, card_id, legacy_digest) for row in rows]
        return {
            "schemaVersion": "hapa.card-experience-list.v1",
            "chainId": chain_id(project_id, card_id),
            "projectId": project_id,
            "cardId": card_id,
            "legacyBoundaryDigest": legacy_digest,
            "legacyEvents": legacy if include_legacy and after_sequence == 0 else [],
            "events": events,
            "counts": {"legacy": len(legacy), "sealedV2": len(events)},
        }

    def get(self, event_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM card_experiences WHERE id=?", (_text(event_id, "eventId"),))
        if row is None:
            return None
        project_id, card_id = row.get("project_id"), row["card_id"]
        legacy_digest, _ = self._legacy_boundary(self.db.connection, project_id, card_id)
        if row.get("ledger_version") == LEDGER_VERSION:
            return self._validate_event_row(row, project_id, card_id, legacy_digest)
        return self._legacy_document(row, chain_id(project_id, card_id))

    def projection(self, project_id: str | None, card_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM card_experience_projections WHERE chain_id=?",
            (chain_id(project_id, card_id),),
        )
        if row is None:
            projection = self._rebuild(self.db.connection, project_id, card_id)
            with self.db.transaction() as cx:
                self._persist_projection(cx, projection)
            return projection
        stored = json_load(row["projection_json"], None)
        health = json_load(row["health_json"], None)
        boundary = stored.get("legacyBoundary") if isinstance(stored, dict) else None
        tail = stored.get("tail") if isinstance(stored, dict) else None
        if (
            not isinstance(stored, dict)
            or not isinstance(health, dict)
            or not isinstance(boundary, dict)
            or not isinstance(tail, dict)
            or stored.get("projectionDigest") != _digest({key: value for key, value in stored.items() if key != "projectionDigest"})
            or row["projection_digest"] != stored.get("projectionDigest")
            or stored.get("health") != health
            or health.get("healthDigest") != _digest({key: value for key, value in health.items() if key != "healthDigest"})
            or row["health_digest"] != health.get("healthDigest")
            or (row["project_id"], row["card_id"], row["legacy_boundary_digest"])
                != (project_id, card_id, boundary.get("digest"))
            or (row["tail_sequence"], row["tail_event_id"], row["tail_event_digest"])
                != (tail.get("sequence"), tail.get("eventId"), tail.get("eventDigest"))
        ):
            raise ExperienceIntegrityError("experience_projection_tampered", "stored Experience projection digest is invalid")
        return stored

    def health(self, project_id: str | None, card_id: str) -> dict[str, Any]:
        return _copy(self.projection(project_id, card_id)["health"])

    def checkpoint(self, project_id: str | None, card_id: str, *, actor_id: str = "system:experience-checkpoint") -> dict[str, Any]:
        actor_id = _text(actor_id, "actorId", 300)
        with self.db.transaction() as cx:
            projection = self._rebuild(cx, project_id, card_id)
            tail = projection["tail"]
            existing = self._one(cx, "SELECT cursor_json FROM card_experience_checkpoints WHERE chain_id=? AND through_sequence=?", (projection["chainId"], tail["sequence"]))
            if existing is not None:
                return json_load(existing["cursor_json"], {})
            cursor: dict[str, Any] = {
                "schemaVersion": CURSOR_SCHEMA_VERSION,
                "checkpointId": new_id("experience-checkpoint"),
                "chainId": projection["chainId"],
                "projectId": project_id,
                "cardId": card_id,
                "legacyBoundaryDigest": projection["legacyBoundary"]["digest"],
                "throughSequence": tail["sequence"],
                "throughEventId": tail["eventId"],
                "throughEventDigest": tail["eventDigest"],
                "projection": projection,
                "createdAt": utc_now(),
            }
            cursor["cursorDigest"] = _digest(cursor)
            cx.execute(
                """INSERT INTO card_experience_checkpoints(
                   id,chain_id,project_id,card_id,through_sequence,through_event_id,through_event_digest,
                   legacy_boundary_digest,cursor_json,cursor_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    cursor["checkpointId"], cursor["chainId"], project_id, card_id,
                    cursor["throughSequence"], cursor["throughEventId"], cursor["throughEventDigest"],
                    cursor["legacyBoundaryDigest"], json_dump(cursor), cursor["cursorDigest"],
                    actor_id, cursor["createdAt"],
                ),
            )
            return cursor

    def _validate_cursor(self, cx: sqlite3.Connection, value: Mapping[str, Any], project_id: str | None, card_id: str, legacy_digest: str) -> dict[str, Any]:
        cursor = _copy(dict(value))
        required = {
            "schemaVersion", "checkpointId", "chainId", "projectId", "cardId",
            "legacyBoundaryDigest", "throughSequence", "throughEventId", "throughEventDigest",
            "projection", "createdAt", "cursorDigest",
        }
        if set(cursor) != required or cursor.get("schemaVersion") != CURSOR_SCHEMA_VERSION:
            raise ExperienceIntegrityError("experience_cursor_invalid", "Experience cursor has an invalid closed shape", status=400)
        supplied = cursor.pop("cursorDigest")
        if supplied != _digest(cursor):
            raise ExperienceIntegrityError("experience_cursor_tampered", "Experience cursor digest mismatch")
        cursor["cursorDigest"] = supplied
        if (cursor["projectId"], cursor["cardId"], cursor["chainId"], cursor["legacyBoundaryDigest"]) != (project_id, card_id, chain_id(project_id, card_id), legacy_digest):
            raise ExperienceIntegrityError("experience_cursor_scope_mismatch", "Experience cursor belongs to another chain")
        row = self._one(cx, "SELECT * FROM card_experience_checkpoints WHERE id=?", (cursor["checkpointId"],))
        if row is None or row["cursor_digest"] != supplied or json_load(row["cursor_json"], None) != cursor:
            raise ExperienceIntegrityError("experience_cursor_untrusted", "Experience cursor is not a persisted validated checkpoint")
        if cursor["throughSequence"] == 0:
            if cursor["throughEventId"] is not None or cursor["throughEventDigest"] is not None:
                raise ExperienceIntegrityError("experience_cursor_invalid", "sequence-zero cursor cannot name an event")
        else:
            tail = self._one(cx, "SELECT id,event_digest FROM card_experiences WHERE chain_id=? AND chain_sequence=? AND ledger_version=?", (cursor["chainId"], cursor["throughSequence"], LEDGER_VERSION))
            if tail is None or (tail["id"], tail["event_digest"]) != (cursor["throughEventId"], cursor["throughEventDigest"]):
                raise ExperienceIntegrityError("experience_cursor_stale", "Experience checkpoint tail no longer verifies")
        projection = cursor["projection"]
        if not isinstance(projection, dict) or projection.get("projectionDigest") != _digest({key: value for key, value in projection.items() if key != "projectionDigest"}):
            raise ExperienceIntegrityError("experience_cursor_tampered", "Experience cursor projection digest mismatch")
        return cursor

    def rebuild(self, project_id: str | None, card_id: str, *, cursor: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self._rebuild(self.db.connection, project_id, card_id, cursor=cursor)

    def replay(self, project_id: str | None, card_id: str, *, cursor: Mapping[str, Any] | None = None) -> dict[str, Any]:
        rebuilt = self._rebuild(self.db.connection, project_id, card_id, cursor=cursor)
        stored = self.db.one("SELECT projection_digest,health_digest FROM card_experience_projections WHERE chain_id=?", (rebuilt["chainId"],))
        projection_matches = bool(stored and stored["projection_digest"] == rebuilt["projectionDigest"] and stored["health_digest"] == rebuilt["health"]["healthDigest"])
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "chainId": rebuilt["chainId"],
            "projectId": project_id,
            "cardId": card_id,
            "fromCheckpointId": cursor.get("checkpointId") if cursor else None,
            "legacyBoundaryDigest": rebuilt["legacyBoundary"]["digest"],
            "tailSequence": rebuilt["tail"]["sequence"],
            "tailEventDigest": rebuilt["tail"]["eventDigest"],
            "projectionDigest": rebuilt["projectionDigest"],
            "healthDigest": rebuilt["health"]["healthDigest"],
            "projectionMatches": projection_matches,
            "deterministic": projection_matches,
            "writePerformed": False,
        }

    def recover(self, project_id: str | None, card_id: str, *, cursor: Mapping[str, Any] | None = None) -> dict[str, Any]:
        with self.db.transaction() as cx:
            rebuilt = self._rebuild(cx, project_id, card_id, cursor=cursor)
            prior = self._one(cx, "SELECT projection_digest,health_digest FROM card_experience_projections WHERE chain_id=?", (rebuilt["chainId"],))
            self._persist_projection(cx, rebuilt)
        repaired = not prior or prior["projection_digest"] != rebuilt["projectionDigest"] or prior["health_digest"] != rebuilt["health"]["healthDigest"]
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "chainId": rebuilt["chainId"],
            "projectId": project_id,
            "cardId": card_id,
            "fromCheckpointId": cursor.get("checkpointId") if cursor else None,
            "priorProjectionDigest": prior["projection_digest"] if prior else None,
            "projectionDigest": rebuilt["projectionDigest"],
            "healthDigest": rebuilt["health"]["healthDigest"],
            "projectionRepaired": repaired,
            "ledgerRowsChanged": 0,
        }


__all__ = [
    "APPEND_RESULT_SCHEMA_VERSION", "CURSOR_SCHEMA_VERSION", "EVENT_SCHEMA_VERSION",
    "ExperienceIntegrityError", "ExperienceStaleTailError", "ExperienceStore",
    "HEALTH_SCHEMA_VERSION", "LEDGER_VERSION", "PROJECTION_SCHEMA_VERSION",
    "RECOVERY_SCHEMA_VERSION", "REPLAY_SCHEMA_VERSION", "REQUEST_SCHEMA_VERSION",
    "blank_event_data", "chain_id", "empty_provenance", "validate_append_request",
]
