from __future__ import annotations

import copy
import sqlite3
from typing import Any, Mapping

from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .dialogue_analysis import _digest, _exact, _id, _id_list, _sha, _text


COMMAND_VERSION = "hapa.entity-review-command.v1"
RECORD_VERSION = "hapa.entity-review-record.v1"
PROJECTION_VERSION = "hapa.entity-review-projection.v1"
CANON_COMMAND_VERSION = "hapa.entity-canon-promotion-command.v1"
CANON_RECORD_VERSION = "hapa.entity-canon-promotion-record.v1"

AUTHORITY = {
    "layer": "entity-identity-review",
    "sourceTruthPreserved": True,
    "uncertainCandidatesPreserved": True,
    "storyObjectsMutated": False,
    "coreferenceMutated": False,
    "manuscriptHeadMutated": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
}
TRUTH_BOUNDARY = (
    "Entity review appends human accept, reject, merge, and split decisions over immutable semantic candidate "
    "revisions and source spans. Every candidate remains visible. Review never creates or mutates Story Objects, "
    "coreference, manuscript heads, or canon; canon promotion is a separate explicitly authorized stream."
)


class EntityReviewError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise EntityReviewError("entity_review_contract_invalid", f"{path} must be between zero and one", status=400)
    return float(value)


def _human(value: Any, path: str) -> str:
    actor = str(_id(value, path))
    if not actor.startswith("human:"):
        raise EntityReviewError("entity_review_authority_invalid", "entity decisions require a human actor", status=403)
    return actor


def _candidate(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"candidateId", "entityType", "label", "confidence", "semanticId", "semanticRevisionId", "semanticRevisionDigest", "sourceAnchorDigests", "coreferenceBinding"}, path)
    for key in ("candidateId", "semanticId", "semanticRevisionId"):
        _id(item[key], f"{path}.{key}")
    if item["entityType"] not in {"character", "place", "organization", "object", "event", "concept", "other"}:
        raise EntityReviewError("entity_review_contract_invalid", "unsupported entity type", status=400)
    _text(item["label"], f"{path}.label", 240)
    _confidence(item["confidence"], f"{path}.confidence")
    _sha(item["semanticRevisionDigest"], f"{path}.semanticRevisionDigest")
    if not isinstance(item["sourceAnchorDigests"], list) or not item["sourceAnchorDigests"]:
        raise EntityReviewError("entity_review_evidence_missing", "every entity candidate requires source anchors", status=400)
    for digest in item["sourceAnchorDigests"]:
        _sha(digest, f"{path}.sourceAnchorDigests[]")
    binding = item["coreferenceBinding"]
    if binding is not None:
        binding = _exact(binding, {"aliasId", "aliasDigest", "headResolutionId", "headRecordDigest", "projectionDigest"}, f"{path}.coreferenceBinding")
        _id(binding["aliasId"], f"{path}.coreferenceBinding.aliasId")
        for key in ("aliasDigest", "headRecordDigest", "projectionDigest"):
            _sha(binding[key], f"{path}.coreferenceBinding.{key}")
        _id(binding["headResolutionId"], f"{path}.coreferenceBinding.headResolutionId")
    return item


def _action(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"actionId", "actionType", "items", "targetIdentityIds", "lowConfidenceOverrideIds", "rationale"}, path)
    _id(item["actionId"], f"{path}.actionId")
    if item["actionType"] not in {"accept", "reject", "merge", "split"}:
        raise EntityReviewError("entity_review_action_invalid", "unsupported review action", status=400)
    if not isinstance(item["items"], list) or not item["items"]:
        raise EntityReviewError("entity_review_items_missing", "every affected item must be enumerated", status=400)
    decisions = []
    for index, raw in enumerate(item["items"]):
        decision = _exact(raw, {"candidateId", "decision", "rationale"}, f"{path}.items[{index}]")
        _id(decision["candidateId"], f"{path}.items[{index}].candidateId")
        if decision["decision"] not in {"accept", "reject", "merge-member", "split-source"}:
            raise EntityReviewError("entity_review_action_invalid", "unsupported per-item decision", status=400)
        _text(decision["rationale"], f"{path}.items[{index}].rationale", 1000)
        decisions.append(decision)
    ids = [item["candidateId"] for item in decisions]
    if ids != sorted(set(ids)):
        raise EntityReviewError("entity_review_items_invalid", "affected candidates must be unique and ordered", status=400)
    expected = {"accept": "accept", "reject": "reject", "merge": "merge-member", "split": "split-source"}[item["actionType"]]
    if any(decision["decision"] != expected for decision in decisions):
        raise EntityReviewError("entity_review_action_invalid", "per-item decisions must match their action", status=400)
    targets = _id_list(item["targetIdentityIds"], f"{path}.targetIdentityIds", maximum=64)
    overrides = _id_list(item["lowConfidenceOverrideIds"], f"{path}.lowConfidenceOverrideIds", maximum=64)
    if (item["actionType"] in {"accept", "reject"} and (len(ids) != 1 or targets)) or (item["actionType"] == "merge" and (len(ids) < 2 or len(targets) != 1)) or (item["actionType"] == "split" and (len(ids) != 1 or len(targets) < 2)):
        raise EntityReviewError("entity_review_action_scope_invalid", "action cardinality or targets are invalid", status=400)
    if not set(overrides).issubset(ids):
        raise EntityReviewError("entity_review_override_invalid", "low-confidence overrides must name affected candidates", status=400)
    _text(item["rationale"], f"{path}.rationale", 2000)
    return item


def validate_entity_review_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _exact(value, {"schemaVersion", "reviewId", "expectedParentReviewId", "expectedParentRecordDigest", "bulkMode", "candidates", "actions", "actorId", "rationale"}, "entityReviewCommand")
    if command["schemaVersion"] != COMMAND_VERSION:
        raise EntityReviewError("entity_review_contract_invalid", "unsupported review command version", status=400)
    _id(command["reviewId"], "entityReviewCommand.reviewId")
    _id(command["expectedParentReviewId"], "entityReviewCommand.expectedParentReviewId", nullable=True)
    _sha(command["expectedParentRecordDigest"], "entityReviewCommand.expectedParentRecordDigest", nullable=True)
    if (command["expectedParentReviewId"] is None) is not (command["expectedParentRecordDigest"] is None):
        raise EntityReviewError("entity_review_parent_invalid", "review parent ID and digest must be paired", status=400)
    if command["bulkMode"] not in {"single", "uniform", "explicit-per-item"}:
        raise EntityReviewError("entity_review_bulk_invalid", "unsupported bulk review mode", status=400)
    if not isinstance(command["candidates"], list) or not command["candidates"]:
        raise EntityReviewError("entity_review_candidates_missing", "review candidates are required", status=400)
    candidates = [_candidate(raw, f"entityReviewCommand.candidates[{i}]") for i, raw in enumerate(command["candidates"])]
    candidate_ids = [item["candidateId"] for item in candidates]
    if candidate_ids != sorted(set(candidate_ids)):
        raise EntityReviewError("entity_review_candidates_invalid", "candidate IDs must be unique and ordered", status=400)
    if not isinstance(command["actions"], list) or not command["actions"]:
        raise EntityReviewError("entity_review_actions_missing", "explicit actions are required", status=400)
    actions = [_action(raw, f"entityReviewCommand.actions[{i}]") for i, raw in enumerate(command["actions"])]
    affected = [decision["candidateId"] for action in actions for decision in action["items"]]
    if sorted(affected) != candidate_ids or len(affected) != len(set(affected)):
        raise EntityReviewError("entity_review_enumeration_incomplete", "every and only supplied candidate must receive one explicit decision", status=400)
    by_id = {item["candidateId"]: item for item in candidates}
    bands = {by_id[item]["confidence"] >= 0.8 for item in affected}
    low = {item for item in affected if by_id[item]["confidence"] < 0.8}
    overrides = {item for action in actions for item in action["lowConfidenceOverrideIds"]}
    promotions = {item for action in actions if action["actionType"] in {"accept", "merge", "split"} for item in (decision["candidateId"] for decision in action["items"])}
    if (len(bands) > 1 or low) and command["bulkMode"] != "explicit-per-item":
        raise EntityReviewError("entity_review_mixed_confidence", "mixed or low confidence review requires explicit per-item mode", status=409)
    if low.intersection(promotions) != overrides:
        raise EntityReviewError("entity_review_low_confidence_hidden", "every low-confidence promotion requires its own named override", status=409)
    _human(command["actorId"], "entityReviewCommand.actorId")
    _text(command["rationale"], "entityReviewCommand.rationale", 2000)
    if "/Users/" in json_dump(command) or "file://" in json_dump(command):
        raise EntityReviewError("entity_review_private_path_rejected", "review contracts cannot expose private paths", status=400)
    return command


def validate_canon_promotion_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _exact(value, {"schemaVersion", "promotionId", "expectedParentPromotionId", "expectedParentRecordDigest", "reviewRecordIds", "identityIds", "authorization", "actorId", "rationale"}, "canonPromotionCommand")
    if command["schemaVersion"] != CANON_COMMAND_VERSION:
        raise EntityReviewError("entity_review_contract_invalid", "unsupported canon promotion version", status=400)
    _id(command["promotionId"], "canonPromotionCommand.promotionId")
    _id(command["expectedParentPromotionId"], "canonPromotionCommand.expectedParentPromotionId", nullable=True)
    _sha(command["expectedParentRecordDigest"], "canonPromotionCommand.expectedParentRecordDigest", nullable=True)
    if (command["expectedParentPromotionId"] is None) is not (command["expectedParentRecordDigest"] is None):
        raise EntityReviewError("entity_review_parent_invalid", "canon parent ID and digest must be paired", status=400)
    _id_list(command["reviewRecordIds"], "canonPromotionCommand.reviewRecordIds", minimum=1)
    _id_list(command["identityIds"], "canonPromotionCommand.identityIds", minimum=1)
    auth = _exact(command["authorization"], {"authorizationId", "authorityType", "authorizedBy", "scopeDigest", "decisionDigest"}, "canonPromotionCommand.authorization")
    _id(auth["authorizationId"], "canonPromotionCommand.authorization.authorizationId")
    if auth["authorityType"] != "consul-human-approval":
        raise EntityReviewError("entity_canon_authorization_invalid", "canon promotion requires separate Consul human approval", status=403)
    _human(auth["authorizedBy"], "canonPromotionCommand.authorization.authorizedBy")
    _sha(auth["scopeDigest"], "canonPromotionCommand.authorization.scopeDigest")
    _sha(auth["decisionDigest"], "canonPromotionCommand.authorization.decisionDigest")
    _human(command["actorId"], "canonPromotionCommand.actorId")
    _text(command["rationale"], "canonPromotionCommand.rationale", 2000)
    expected_scope = _digest({"reviewRecordIds": command["reviewRecordIds"], "identityIds": command["identityIds"]})
    if auth["scopeDigest"] != expected_scope:
        raise EntityReviewError("entity_canon_authorization_invalid", "authorization scope does not match promotion targets", status=403)
    return command


class EntityReviewStore:
    def __init__(self, db: Database, coreference_store: Any | None = None):
        self.db, self.coreference_store = db, coreference_store
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS entity_review_records(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,project_id TEXT NOT NULL REFERENCES projects(id),record_number INTEGER NOT NULL,parent_id TEXT REFERENCES entity_review_records(id),command_digest TEXT NOT NULL,record_json TEXT NOT NULL,record_digest TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(project_id,record_number),UNIQUE(parent_id));
        CREATE TABLE IF NOT EXISTS entity_canon_promotions(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,project_id TEXT NOT NULL REFERENCES projects(id),record_number INTEGER NOT NULL,parent_id TEXT REFERENCES entity_canon_promotions(id),command_digest TEXT NOT NULL,record_json TEXT NOT NULL,record_digest TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(project_id,record_number),UNIQUE(parent_id));
        CREATE TRIGGER IF NOT EXISTS entity_review_no_update BEFORE UPDATE ON entity_review_records BEGIN SELECT RAISE(ABORT,'Entity reviews are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS entity_review_no_delete BEFORE DELETE ON entity_review_records BEGIN SELECT RAISE(ABORT,'Entity reviews are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS entity_canon_no_update BEFORE UPDATE ON entity_canon_promotions BEGIN SELECT RAISE(ABORT,'Canon promotions are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS entity_canon_no_delete BEFORE DELETE ON entity_canon_promotions BEGIN SELECT RAISE(ABORT,'Canon promotions are append-only'); END;
        """)
        self.db.connection.commit()

    def _semantic(self, cx: sqlite3.Connection, project_id: str, candidate: Mapping[str, Any]) -> None:
        row = cx.execute("""SELECT r.*,a.project_id FROM semantic_assertion_revisions r JOIN semantic_assertions a ON a.id=r.semantic_id WHERE r.id=? AND a.id=?""", (candidate["semanticRevisionId"], candidate["semanticId"])).fetchone()
        if row is None or row["project_id"] != project_id or row["payload_digest"] != candidate["semanticRevisionDigest"]:
            raise EntityReviewError("entity_review_semantic_binding_invalid", "semantic candidate revision ID/digest does not replay", status=409)
        payload = json_load(row["payload_json"], {})
        anchors = payload.get("evidence", []) if isinstance(payload, dict) else []
        digests = sorted(digest_text(json_dump(anchor)) for anchor in anchors)
        if sorted(candidate["sourceAnchorDigests"]) != digests or not digests:
            raise EntityReviewError("entity_review_evidence_invalid", "candidate source anchors differ from semantic revision evidence", status=409)

    def _coref(self, project_id: str, candidate: Mapping[str, Any]) -> None:
        binding = candidate["coreferenceBinding"]
        if binding is None:
            return
        if self.coreference_store is None:
            raise EntityReviewError("entity_review_coreference_unavailable", "coreference binding needs the coreference store", status=409)
        history = self.coreference_store.history(project_id)
        head = next((item for item in history if item["resolutionId"] == binding["headResolutionId"]), None)
        alias = next((alias for item in history for alias in item["aliases"] if alias["aliasId"] == binding["aliasId"]), None)
        if head is None or head["recordDigest"] != binding["headRecordDigest"] or alias is None or _digest(alias) != binding["aliasDigest"]:
            raise EntityReviewError("entity_review_coreference_binding_invalid", "coreference identity provenance does not replay", status=409)

    def _append(self, project_id: str, command: dict[str, Any], *, canon: bool) -> dict[str, Any]:
        table = "entity_canon_promotions" if canon else "entity_review_records"
        version = CANON_RECORD_VERSION if canon else RECORD_VERSION
        command_digest = _digest(command)
        existing = self.db.one(f"SELECT * FROM {table} WHERE id=?", (command["promotionId" if canon else "reviewId"],))
        if existing:
            if existing["project_id"] != project_id or existing["command_digest"] != command_digest:
                raise EntityReviewError("entity_review_idempotency_conflict", "record ID belongs to a different command")
            return json_load(existing["record_json"], {})
        with self.db.transaction() as cx:
            if cx.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise EntityReviewError("entity_review_project_unknown", "project does not exist", status=404)
            rows = cx.execute(f"SELECT * FROM {table} WHERE project_id=? ORDER BY record_number", (project_id,)).fetchall()
            head = dict(rows[-1]) if rows else None
            expected_id_key = "expectedParentPromotionId" if canon else "expectedParentReviewId"
            if (command[expected_id_key], command["expectedParentRecordDigest"]) != ((head or {}).get("id"), (head or {}).get("record_digest")):
                raise EntityReviewError("entity_review_parent_conflict", "expected parent is stale")
            if not canon:
                for candidate in command["candidates"]:
                    self._semantic(cx, project_id, candidate)
                    self._coref(project_id, candidate)
            else:
                found = {row["id"] for row in cx.execute("SELECT id FROM entity_review_records WHERE project_id=?", (project_id,)).fetchall()}
                if not set(command["reviewRecordIds"]).issubset(found):
                    raise EntityReviewError("entity_canon_review_unknown", "canon promotion cites an unknown review record", status=409)
            now = utc_now()
            record = {"schemaVersion": version, "projectId": project_id, "recordNumber": len(rows)+1, "parentRecordId": (head or {}).get("id"), "parentRecordDigest": (head or {}).get("record_digest"), "commandDigest": command_digest, "command": copy.deepcopy(command), "authority": copy.deepcopy(AUTHORITY), "createdAt": now}
            if canon:
                record["authority"]["layer"] = "entity-canon-promotion-authorization"
                record["authority"]["canonMutationPerformed"] = True
            record["recordDigest"] = _digest(record)
            record_id = command["promotionId" if canon else "reviewId"]
            cx.execute(f"INSERT INTO {table}(id,project_id,record_number,parent_id,command_digest,record_json,record_digest,created_at) VALUES(?,?,?,?,?,?,?,?)", (record_id, project_id, record["recordNumber"], record["parentRecordId"], command_digest, json_dump(record), record["recordDigest"], now))
            self.db.append_event("entity-canon.promotion-authorized" if canon else "entity-review.appended", "entity-canon" if canon else "entity-review", project_id, {"recordId": record_id, "recordDigest": record["recordDigest"], "commandDigest": command_digest, "canonAuthorized": canon}, actor_id=command["actorId"], correlation_id=project_id, connection=cx)
        return record

    def append_review(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        return self._append(str(_id(project_id, "projectId")), validate_entity_review_command(command), canon=False)

    def append_canon_promotion(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        return self._append(str(_id(project_id, "projectId")), validate_canon_promotion_command(command), canon=True)

    def projection(self, project_id: str) -> dict[str, Any]:
        rows = self.db.all("SELECT record_json FROM entity_review_records WHERE project_id=? ORDER BY record_number", (project_id,))
        records = [json_load(row["record_json"], {}) for row in rows]
        candidates: dict[str, dict[str, Any]] = {}
        decisions: dict[str, dict[str, Any]] = {}
        identities: dict[str, set[str]] = {}
        for record in records:
            command = record["command"]
            for candidate in command["candidates"]:
                candidates.setdefault(candidate["candidateId"], candidate)
            for action in command["actions"]:
                for item in action["items"]:
                    decisions[item["candidateId"]] = {"reviewRecordId": command["reviewId"], "actionId": action["actionId"], "decision": item["decision"], "lowConfidence": candidates[item["candidateId"]]["confidence"] < .8, "overrideExplicit": item["candidateId"] in action["lowConfidenceOverrideIds"]}
                for identity in action["targetIdentityIds"]:
                    identities.setdefault(identity, set()).update(item["candidateId"] for item in action["items"])
        promotions = [json_load(row["record_json"], {}) for row in self.db.all("SELECT record_json FROM entity_canon_promotions WHERE project_id=? ORDER BY record_number", (project_id,))]
        projection = {"schemaVersion": PROJECTION_VERSION, "projectId": project_id, "reviewCount": len(records), "canonPromotionCount": len(promotions), "candidates": [dict(item, currentDecision=decisions.get(item["candidateId"])) for item in sorted(candidates.values(), key=lambda value:value["candidateId"])], "identities": [{"identityId": key, "candidateIds": sorted(value), "truthStatus": "human-reviewed-non-canon"} for key,value in sorted(identities.items())], "canonPromotions": promotions, "authority": copy.deepcopy(AUTHORITY)}
        projection["projectionDigest"] = _digest(projection)
        return projection


__all__ = ["AUTHORITY", "CANON_COMMAND_VERSION", "COMMAND_VERSION", "EntityReviewError", "EntityReviewStore", "PROJECTION_VERSION", "validate_canon_promotion_command", "validate_entity_review_command"]
