from __future__ import annotations

import copy
import hashlib
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping

from .db import Database, json_dump, json_load, utc_now


PROPOSAL_REQUEST_SCHEMA_VERSION = "hapa.wisdom-candidate-proposal-request.v1"
PROPOSAL_SCHEMA_VERSION = "hapa.wisdom-candidate-proposal.v1"
DECISION_REQUEST_SCHEMA_VERSION = "hapa.wisdom-candidate-decision-request.v1"
DECISION_SCHEMA_VERSION = "hapa.wisdom-candidate-decision.v1"
REPLAY_SCHEMA_VERSION = "hapa.wisdom-candidate-replay.v1"

CANDIDATE_TYPES = (
    "definition-change",
    "counterexample",
    "operational-contract-amendment",
)
EVIDENCE_ROLES = ("supporting", "counterexample")
ACTOR_KINDS = ("human", "provider-model", "deterministic-extractor")
DECISIONS = ("approved-for-separate-authoring", "rejected", "deferred")

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_OPAQUE_PROVIDER_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,499}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")


class WisdomCandidateError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} must be a safe identifier", status=400
        )
    return value


def _text(value: Any, label: str, maximum: int = 8_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} must be non-empty text", status=400
        )
    result = value.strip()
    if len(result) > maximum or any(ord(char) < 32 and char not in "\t\n\r" for char in result):
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} exceeds its bounded text contract", status=400
        )
    return result


def _digest_value(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} must be a lowercase SHA-256 digest", status=400
        )
    return value


def _timestamp(value: Any, label: str) -> str:
    result = _text(value, label, 80)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} must be an ISO-8601 date-time", status=400
        ) from error
    if parsed.tzinfo is None:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", f"{label} must include a timezone", status=400
        )
    return result


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _nullable_provider_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not _OPAQUE_PROVIDER_ID.fullmatch(value)
        or value.startswith("/")
        or ".." in value.split("/")
    ):
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid",
            f"{label} must be a bounded opaque provider identifier",
            status=400,
        )
    return value


def validate_proposal_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "candidateId", "candidateType", "sourceCardId",
            "sourceCardRevisionId", "title", "rationale", "proposedChange",
            "preserve", "successTest", "caseRefs", "miner", "observedAt",
        },
        "proposal request",
    )
    if request["schemaVersion"] != PROPOSAL_REQUEST_SCHEMA_VERSION:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", "proposal schemaVersion is unsupported", status=400
        )
    for field in ("candidateId", "sourceCardId", "sourceCardRevisionId"):
        request[field] = _identifier(request[field], field)
    if request["candidateType"] not in CANDIDATE_TYPES:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", "candidateType is unsupported", status=400
        )
    for field in ("title", "rationale", "proposedChange", "preserve", "successTest"):
        request[field] = _text(request[field], field)
    request["observedAt"] = _timestamp(request["observedAt"], "observedAt")

    if not isinstance(request["caseRefs"], list) or not request["caseRefs"] or len(request["caseRefs"]) > 100:
        raise WisdomCandidateError(
            "wisdom_candidate_evidence_required",
            "caseRefs must contain one to 100 exact governance cases",
            status=400,
        )
    refs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(request["caseRefs"]):
        item = _closed(raw, {"caseId", "caseDigest", "evidenceRole"}, f"caseRefs[{index}]")
        item["caseId"] = _identifier(item["caseId"], f"caseRefs[{index}].caseId")
        item["caseDigest"] = _digest_value(item["caseDigest"], f"caseRefs[{index}].caseDigest")
        if item["evidenceRole"] not in EVIDENCE_ROLES:
            raise WisdomCandidateError(
                "wisdom_candidate_input_invalid", f"caseRefs[{index}].evidenceRole is unsupported", status=400
            )
        if item["caseId"] in seen:
            raise WisdomCandidateError(
                "wisdom_candidate_input_invalid", "caseRefs must not repeat a case", status=400
            )
        seen.add(item["caseId"])
        refs.append(item)
    if not any(item["evidenceRole"] == "supporting" for item in refs):
        raise WisdomCandidateError(
            "wisdom_candidate_evidence_required", "a proposal requires supporting case evidence", status=400
        )
    if request["candidateType"] == "counterexample" and not any(
        item["evidenceRole"] == "counterexample" for item in refs
    ):
        raise WisdomCandidateError(
            "wisdom_candidate_evidence_required",
            "a counterexample proposal requires an explicit counterexample case role",
            status=400,
        )
    request["caseRefs"] = refs

    miner = _closed(
        request["miner"],
        {"actorId", "actorKind", "providerId", "modelId", "invocationId"},
        "miner",
    )
    miner["actorId"] = _identifier(miner["actorId"], "miner.actorId")
    if miner["actorKind"] not in ACTOR_KINDS:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", "miner.actorKind is unsupported", status=400
        )
    for field in ("providerId", "modelId"):
        miner[field] = _nullable_provider_identifier(miner[field], f"miner.{field}")
    miner["invocationId"] = _nullable_identifier(miner["invocationId"], "miner.invocationId")
    provider_fields = (miner["providerId"], miner["modelId"], miner["invocationId"])
    if miner["actorKind"] == "provider-model":
        if any(item is None for item in provider_fields):
            raise WisdomCandidateError(
                "wisdom_candidate_input_invalid",
                "provider-model mining requires exact provider, model, and invocation IDs",
                status=400,
            )
    elif any(item is not None for item in provider_fields):
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid",
            "non-provider mining cannot claim provider provenance",
            status=400,
        )
    request["miner"] = miner
    return request


def validate_decision_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "decisionId", "candidateId", "candidateDigest",
            "decision", "statement", "actorId", "decidedAt",
        },
        "decision request",
    )
    if request["schemaVersion"] != DECISION_REQUEST_SCHEMA_VERSION:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", "decision schemaVersion is unsupported", status=400
        )
    for field in ("decisionId", "candidateId", "actorId"):
        request[field] = _identifier(request[field], field)
    request["candidateDigest"] = _digest_value(request["candidateDigest"], "candidateDigest")
    if request["decision"] not in DECISIONS:
        raise WisdomCandidateError(
            "wisdom_candidate_input_invalid", "decision is unsupported", status=400
        )
    if request["actorId"] != "human" and not request["actorId"].startswith("human:"):
        raise WisdomCandidateError(
            "wisdom_candidate_human_decision_required",
            "Wisdom candidate disposition requires an explicit human actor",
            status=403,
        )
    request["statement"] = _text(request["statement"], "statement", 4_000)
    request["decidedAt"] = _timestamp(request["decidedAt"], "decidedAt")
    return request


class WisdomCandidateStore:
    """Append-only proposal ledger; it has no Card-revision write authority."""

    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS wisdom_candidate_proposals (
              id TEXT PRIMARY KEY,
              source_card_id TEXT NOT NULL REFERENCES cards(id),
              source_card_revision_id TEXT NOT NULL REFERENCES card_revisions(id),
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              candidate_digest TEXT NOT NULL CHECK(length(candidate_digest)=64) UNIQUE,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_wisdom_candidates_card
              ON wisdom_candidate_proposals(source_card_id,source_card_revision_id,created_at,id);
            CREATE TABLE IF NOT EXISTS wisdom_candidate_decisions (
              id TEXT PRIMARY KEY,
              candidate_id TEXT NOT NULL UNIQUE REFERENCES wisdom_candidate_proposals(id),
              candidate_digest TEXT NOT NULL CHECK(length(candidate_digest)=64),
              record_json TEXT NOT NULL,
              decision_digest TEXT NOT NULL CHECK(length(decision_digest)=64) UNIQUE,
              actor_id TEXT NOT NULL,
              decided_at TEXT NOT NULL,
              recorded_at TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS wisdom_candidates_no_update
            BEFORE UPDATE ON wisdom_candidate_proposals
            BEGIN SELECT RAISE(ABORT, 'Wisdom candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS wisdom_candidates_no_delete
            BEFORE DELETE ON wisdom_candidate_proposals
            BEGIN SELECT RAISE(ABORT, 'Wisdom candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS wisdom_candidate_decisions_no_update
            BEFORE UPDATE ON wisdom_candidate_decisions
            BEGIN SELECT RAISE(ABORT, 'Wisdom candidate decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS wisdom_candidate_decisions_no_delete
            BEFORE DELETE ON wisdom_candidate_decisions
            BEGIN SELECT RAISE(ABORT, 'Wisdom candidate decisions are append-only'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(cx: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = cx.execute(query, params).fetchone()
        return dict(row) if row else None

    def propose(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_proposal_request(value)
        request_digest = _digest(request)
        with self.db.transaction() as cx:
            existing = self._one(cx, "SELECT record_json,request_digest FROM wisdom_candidate_proposals WHERE id=?", (request["candidateId"],))
            if existing is not None:
                if existing["request_digest"] != request_digest:
                    raise WisdomCandidateError(
                        "wisdom_candidate_conflict", "candidateId already names a different proposal"
                    )
                return self._decode_proposal(existing["record_json"])
            revision = self._one(
                cx,
                "SELECT payload_json FROM card_revisions WHERE id=? AND card_id=?",
                (request["sourceCardRevisionId"], request["sourceCardId"]),
            )
            if revision is None:
                raise WisdomCandidateError(
                    "wisdom_candidate_source_unknown",
                    "source Card revision is unavailable or belongs to another Card",
                    status=404,
                )
            payload = json_load(revision["payload_json"], None)
            if not isinstance(payload, dict):
                raise WisdomCandidateError("wisdom_candidate_source_invalid", "source Card revision is malformed")
            source_digest = _digest(payload)
            case_bindings = []
            for ref in request["caseRefs"]:
                row = self._one(
                    cx,
                    "SELECT record_json,case_digest FROM card_governance_cases WHERE id=?",
                    (ref["caseId"],),
                )
                if row is None:
                    raise WisdomCandidateError(
                        "wisdom_candidate_case_unknown", f"governance case {ref['caseId']} is unavailable", status=404
                    )
                case = json_load(row["record_json"], None)
                if not isinstance(case, dict) or row["case_digest"] != ref["caseDigest"] or case.get("caseDigest") != ref["caseDigest"]:
                    raise WisdomCandidateError(
                        "wisdom_candidate_case_mismatch", f"governance case {ref['caseId']} digest differs"
                    )
                sealed_digest = case.pop("caseDigest")
                if sealed_digest != _digest(case):
                    raise WisdomCandidateError(
                        "wisdom_candidate_case_mismatch", f"governance case {ref['caseId']} record digest is invalid"
                    )
                case["caseDigest"] = sealed_digest
                if (case.get("cardId"), case.get("cardRevisionId")) != (
                    request["sourceCardId"], request["sourceCardRevisionId"]
                ):
                    raise WisdomCandidateError(
                        "wisdom_candidate_case_mismatch",
                        f"governance case {ref['caseId']} is not bound to the exact source Card revision",
                    )
                case_bindings.append({
                    **ref,
                    "caseType": case.get("caseType"),
                    "caseTruthStatus": case.get("truthStatus"),
                    "truthStatus": "immutable-governance-case-binding",
                })
            output_contract = payload.get("outputContract") if isinstance(payload.get("outputContract"), dict) else {}
            provenance = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
            record: dict[str, Any] = {
                "schemaVersion": PROPOSAL_SCHEMA_VERSION,
                "candidateId": request["candidateId"],
                "candidateType": request["candidateType"],
                "sourceCard": {
                    "cardId": request["sourceCardId"],
                    "cardRevisionId": request["sourceCardRevisionId"],
                    "cardRevisionDigest": source_digest,
                    "catalogVersion": provenance.get("catalogVersion"),
                    "catalogDigest": provenance.get("catalogDigest"),
                    "catalogRowDigest": provenance.get("catalogRowDigest"),
                    "truthStatus": "exact-immutable-card-revision",
                },
                "operationalContract": {
                    "contractVersion": output_contract.get("contractVersion"),
                    "contractDigest": output_contract.get("contractDigest"),
                    "truthStatus": (
                        output_contract.get("truthStatus")
                        if output_contract
                        else "no-structured-operational-contract-on-source-revision"
                    ),
                },
                "proposal": {
                    "title": request["title"],
                    "rationale": request["rationale"],
                    "proposedChange": request["proposedChange"],
                    "preserve": request["preserve"],
                    "successTest": request["successTest"],
                    "truthStatus": "mined-wisdom-proposal-not-card-definition",
                },
                "caseBindings": case_bindings,
                "miner": request["miner"],
                "observedAt": request["observedAt"],
                "createdAt": utc_now(),
                "authority": {
                    "status": "candidate-only",
                    "canAlterCardRevision": False,
                    "canAlterCardRouting": False,
                    "canAlterCanon": False,
                    "requiredHumanBoundary": "explicit-human-decision",
                    "approvedNextAction": "author-a-separate-card-revision-and-submit-it-to-card-governance",
                },
            }
            record["candidateDigest"] = _digest(record)
            cx.execute(
                """INSERT INTO wisdom_candidate_proposals(
                   id,source_card_id,source_card_revision_id,request_digest,record_json,
                   candidate_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)""",
                (
                    record["candidateId"], request["sourceCardId"], request["sourceCardRevisionId"],
                    request_digest, json_dump(record), record["candidateDigest"],
                    request["miner"]["actorId"], record["createdAt"],
                ),
            )
            self.db.append_event(
                "card.wisdom-candidate-proposed",
                "wisdom-card",
                request["sourceCardId"],
                {
                    "candidateId": record["candidateId"],
                    "candidateDigest": record["candidateDigest"],
                    "sourceCardRevisionId": request["sourceCardRevisionId"],
                    "truthStatus": "candidate-only-not-card",
                },
                actor_id=request["miner"]["actorId"],
                connection=cx,
            )
            return record

    @staticmethod
    def _decode_proposal(raw: str) -> dict[str, Any]:
        record = json_load(raw, None)
        if not isinstance(record, dict):
            raise WisdomCandidateError("wisdom_candidate_integrity_failed", "stored proposal is malformed")
        supplied = record.pop("candidateDigest", None)
        if supplied != _digest(record):
            raise WisdomCandidateError("wisdom_candidate_integrity_failed", "stored proposal digest is invalid")
        record["candidateDigest"] = supplied
        return record

    @staticmethod
    def _decode_decision(raw: str) -> dict[str, Any]:
        record = json_load(raw, None)
        if not isinstance(record, dict):
            raise WisdomCandidateError("wisdom_candidate_integrity_failed", "stored decision is malformed")
        supplied = record.pop("decisionDigest", None)
        if supplied != _digest(record):
            raise WisdomCandidateError("wisdom_candidate_integrity_failed", "stored decision digest is invalid")
        record["decisionDigest"] = supplied
        return record

    def get(self, candidate_id: str) -> dict[str, Any] | None:
        checked = _identifier(candidate_id, "candidateId")
        row = self.db.one("SELECT record_json FROM wisdom_candidate_proposals WHERE id=?", (checked,))
        if row is None:
            return None
        proposal = self._decode_proposal(row["record_json"])
        decision_row = self.db.one("SELECT record_json FROM wisdom_candidate_decisions WHERE candidate_id=?", (checked,))
        decision = self._decode_decision(decision_row["record_json"]) if decision_row else None
        return {
            "proposal": proposal,
            "decision": decision,
            "effectiveStatus": decision["decision"] if decision else "pending-human-decision",
        }

    def list(self, *, source_card_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        params: list[Any] = []
        sql = "SELECT id FROM wisdom_candidate_proposals"
        if source_card_id is not None:
            sql += " WHERE source_card_id=?"
            params.append(_identifier(source_card_id, "sourceCardId"))
        sql += " ORDER BY created_at,id LIMIT ?"
        params.append(max(1, min(limit, 2_000)))
        return [self.get(row["id"]) for row in self.db.all(sql, tuple(params))]

    def decide(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_decision_request(value)
        with self.db.transaction() as cx:
            proposal_row = self._one(
                cx, "SELECT record_json,candidate_digest,source_card_id FROM wisdom_candidate_proposals WHERE id=?",
                (request["candidateId"],),
            )
            if proposal_row is None:
                raise WisdomCandidateError("wisdom_candidate_unknown", "candidate is unavailable", status=404)
            if proposal_row["candidate_digest"] != request["candidateDigest"]:
                raise WisdomCandidateError("wisdom_candidate_stale", "candidate digest changed or is incorrect")
            existing = self._one(cx, "SELECT record_json FROM wisdom_candidate_decisions WHERE candidate_id=?", (request["candidateId"],))
            if existing is not None:
                stored = self._decode_decision(existing["record_json"])
                expected = {
                    key: request[key]
                    for key in ("decisionId", "candidateId", "candidateDigest", "decision", "statement", "actorId", "decidedAt")
                }
                actual = {key: stored.get(key) for key in expected}
                if actual != expected:
                    raise WisdomCandidateError(
                        "wisdom_candidate_decision_conflict", "candidate already has a different immutable decision"
                    )
                return stored
            record: dict[str, Any] = {
                "schemaVersion": DECISION_SCHEMA_VERSION,
                "decisionId": request["decisionId"],
                "candidateId": request["candidateId"],
                "candidateDigest": request["candidateDigest"],
                "decision": request["decision"],
                "statement": request["statement"],
                "actorId": request["actorId"],
                "actorKind": "human",
                "decidedAt": request["decidedAt"],
                "recordedAt": utc_now(),
                "authority": {
                    "changesCardRevision": False,
                    "changesCardRouting": False,
                    "changesCanon": False,
                    "meaning": (
                        "permission-to-author-and-govern-a-separate-revision"
                        if request["decision"] == "approved-for-separate-authoring"
                        else "candidate-disposition-only"
                    ),
                },
            }
            record["decisionDigest"] = _digest(record)
            cx.execute(
                """INSERT INTO wisdom_candidate_decisions(
                   id,candidate_id,candidate_digest,record_json,decision_digest,actor_id,decided_at,recorded_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    record["decisionId"], record["candidateId"], record["candidateDigest"],
                    json_dump(record), record["decisionDigest"], record["actorId"],
                    record["decidedAt"], record["recordedAt"],
                ),
            )
            self.db.append_event(
                "card.wisdom-candidate-decided",
                "wisdom-card",
                proposal_row["source_card_id"],
                {
                    "candidateId": record["candidateId"],
                    "candidateDigest": record["candidateDigest"],
                    "decision": record["decision"],
                    "decisionDigest": record["decisionDigest"],
                    "cardMutationPerformed": False,
                },
                actor_id=record["actorId"],
                connection=cx,
            )
            return record

    def replay(self, candidate_id: str) -> dict[str, Any]:
        dossier = self.get(candidate_id)
        if dossier is None:
            raise WisdomCandidateError("wisdom_candidate_unknown", "candidate is unavailable", status=404)
        proposal = dossier["proposal"]
        problems: list[str] = []
        source = self.db.one(
            "SELECT payload_json FROM card_revisions WHERE id=? AND card_id=?",
            (proposal["sourceCard"]["cardRevisionId"], proposal["sourceCard"]["cardId"]),
        )
        payload = json_load(source["payload_json"], None) if source else None
        if not isinstance(payload, dict) or _digest(payload) != proposal["sourceCard"]["cardRevisionDigest"]:
            problems.append("source Card revision binding failed")
        for binding in proposal["caseBindings"]:
            case = self.db.one("SELECT case_digest,record_json FROM card_governance_cases WHERE id=?", (binding["caseId"],))
            case_record = json_load(case["record_json"], None) if case else None
            sealed_digest = case_record.pop("caseDigest", None) if isinstance(case_record, dict) else None
            if (
                case is None
                or case["case_digest"] != binding["caseDigest"]
                or sealed_digest != binding["caseDigest"]
                or not isinstance(case_record, dict)
                or _digest(case_record) != sealed_digest
            ):
                problems.append(f"case binding failed: {binding['caseId']}")
        current = self.db.one("SELECT current_revision_id FROM cards WHERE id=?", (proposal["sourceCard"]["cardId"],))
        result: dict[str, Any] = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "candidateId": proposal["candidateId"],
            "candidateDigest": proposal["candidateDigest"],
            "decisionDigest": dossier["decision"]["decisionDigest"] if dossier["decision"] else None,
            "sourceRevisionCurrent": bool(current and current["current_revision_id"] == proposal["sourceCard"]["cardRevisionId"]),
            "effectiveStatus": dossier["effectiveStatus"],
            "authorityBoundaryIntact": proposal["authority"]["canAlterCardRevision"] is False,
            "problems": problems,
            "deterministic": not problems,
        }
        result["replayDigest"] = _digest(result)
        return result
