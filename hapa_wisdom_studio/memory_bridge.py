from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from .db import Database, json_dump, json_load, utc_now


OUTBOX_VERSION = "hapa.memory-bridge-outbox.v1"
RECEIPT_VERSION = "hapa.memory-bridge-receipt.v1"
REVOCATION_VERSION = "hapa.memory-bridge-revocation.v1"
REPLAY_VERSION = "hapa.memory-bridge-replay.v1"
OWNERSHIP_VERSION = "hapa.memory-ownership-map.v1"

STUDIO_NODE = "hapa-wisdom-studio"

BRIDGE_PROFILES: dict[str, dict[str, Any]] = {
    "wisdom-to-second-brain-candidate": {
        "originNodeId": STUDIO_NODE,
        "receiverNodeId": "hapa-second-brain",
        "payloadClass": "memory-candidate-manifest",
        "ownerBoundary": "Second Brain remains authoritative for private raw text, full evidence, source lineage, and source-derived views.",
        "authorityEffect": "A receipt records intake only; it does not promote a candidate, canonize content, or transfer source ownership.",
    },
    "wisdom-to-agent-registry-resolution": {
        "originNodeId": STUDIO_NODE,
        "receiverNodeId": "hapa-agent-registry-node",
        "payloadClass": "agent-identity-resolution-request",
        "ownerBoundary": "Agent Registry remains authoritative for stable agent identity, runtime state, placement, and avatar-job status.",
        "authorityEffect": "A receipt records request intake only; it does not prove a resolved or newly registered Registry identity.",
    },
    "wisdom-to-overwatch-evidence": {
        "originNodeId": STUDIO_NODE,
        "receiverNodeId": "hapa-overwatch-kanban",
        "payloadClass": "board-evidence-reference",
        "ownerBoundary": "Overwatch remains authoritative for task, card, dependency, and board-event history.",
        "authorityEffect": "A receipt records one accepted evidence reference only; it does not change board status unless the owner records that separate event.",
    },
    "wisdom-to-overwind-publication": {
        "originNodeId": STUDIO_NODE,
        "receiverNodeId": "hapa-overwind-node",
        "payloadClass": "portable-publication-manifest",
        "ownerBoundary": "Overwind remains authoritative for acknowledged subscriber history; Redis and Elasticsearch are rebuildable projections.",
        "authorityEffect": "Publication is acknowledged only by an exact receiver receipt; enqueueing never proves delivery or publication.",
    },
}

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_IDEMPOTENCY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_FORBIDDEN_KEY = re.compile(
    r"(?i)(?:^|_)(?:body|content|text|prompt|response|secret|token|password|private_key|absolute_path|source_path)(?:$|_)"
)
_SECRET_VALUE = re.compile(
    r"(?i)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|bearer|password|private[_-]?key)\s*[:=]"
)


class MemoryBridgeError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _identifier(prefix: str, value: Any) -> str:
    return f"{prefix}-{_digest(value)[:24]}"


def _closed(value: Any, path: str, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MemoryBridgeError("memory_bridge_contract_invalid", f"{path} must be an object", status=400)
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - required - (optional or set()))
    if missing or unknown:
        detail: list[str] = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if unknown:
            detail.append("unsupported " + ", ".join(unknown))
        raise MemoryBridgeError(
            "memory_bridge_contract_invalid",
            f"{path} is not closed: {'; '.join(detail)}",
            status=400,
        )
    return dict(value)


def _text(value: Any, path: str, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise MemoryBridgeError("memory_bridge_contract_invalid", f"{path} must be non-empty bounded text", status=400)
    return value


def _portable_metadata(value: Any, path: str = "metadata") -> Any:
    if isinstance(value, dict):
        if len(value) > 50:
            raise MemoryBridgeError("memory_bridge_payload_not_portable", f"{path} has too many fields", status=400)
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key or _FORBIDDEN_KEY.search(key):
                raise MemoryBridgeError(
                    "memory_bridge_payload_not_portable",
                    f"{path} contains forbidden field {key!r}",
                    status=400,
                )
            result[key] = _portable_metadata(item, f"{path}.{key}")
        return result
    if isinstance(value, list):
        if len(value) > 100:
            raise MemoryBridgeError("memory_bridge_payload_not_portable", f"{path} has too many items", status=400)
        return [_portable_metadata(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, str):
        if len(value) > 500 or value.startswith(("/", "file://")) or _SECRET_VALUE.search(value):
            raise MemoryBridgeError(
                "memory_bridge_payload_not_portable",
                f"{path} contains private, secret, absolute-path, or oversized material",
                status=400,
            )
        return value
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise MemoryBridgeError("memory_bridge_payload_not_portable", f"{path} has an unsupported value", status=400)


def ownership_map() -> dict[str, Any]:
    return {
        "schemaVersion": OWNERSHIP_VERSION,
        "discoveryBasis": "owner-cli-and-node-map-2026-09-20",
        "nodes": [
            {
                "nodeId": STUDIO_NODE,
                "authoritativeFor": ["memory-occurrences", "evidence-capsules", "candidate-artifacts", "structured-perspective-state", "bridge-origin-outbox"],
                "observedStatus": "implementation-runtime-local",
                "authorityBoundary": "Candidate memory and Wisdom records only; no accepted canon, Registry identity, board history, or subscriber acknowledgement.",
            },
            {
                "nodeId": "hapa-second-brain",
                "authoritativeFor": ["private-raw-text", "full-evidence", "source-lineage", "source-derived-views"],
                "observedStatus": "owner-cli-healthy-http-offline",
                "authorityBoundary": "The 14.97 GB owner database and deep CLI health are verified; HTTP delivery was not available during discovery.",
            },
            {
                "nodeId": "hapa-agent-registry-node",
                "authoritativeFor": ["stable-agent-identity", "agent-runtime-state", "placement", "avatar-job-status"],
                "observedStatus": "installed-owner-runtime-offline",
                "authorityBoundary": "Registry placement and capabilities do not grant mutation authority; unreceipted local IDs remain explicitly non-Registry.",
            },
            {
                "nodeId": "hapa-overwatch-kanban",
                "authoritativeFor": ["tasks", "kanban-cards", "dependencies", "board-events"],
                "observedStatus": "owner-cli-and-append-route-verified",
                "authorityBoundary": "A Studio evidence link cannot itself move a card or rewrite board history.",
            },
            {
                "nodeId": "hapa-overwind-node",
                "authoritativeFor": ["acknowledged-subscriber-history"],
                "observedStatus": "node-map-discovered-service-not-qualified-by-this-card",
                "authorityBoundary": "Redis and Elasticsearch are projections; publication needs an exact durable receiver receipt.",
            },
        ],
        "bridges": [{"bridgeId": key, **copy.deepcopy(value), "deliveryImplemented": False} for key, value in BRIDGE_PROFILES.items()],
        "nodeMapFinding": "The Node Map entry for Second Brain had an unresolved environment path even though the real owner was discovered and verified separately.",
        "transactionBoundary": "Only each Studio ledger append is atomic. Enqueue, remote delivery, receiver commit, and local receipt are separate transactions; no cross-store atomic write is claimed.",
        "rebuildBoundary": "Cursors and delivery projections are derived from immutable outbox, receipt, and revocation ledgers and may be rebuilt without external writes.",
    }


class MemoryBridgeStore:
    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_bridge_outbox (
              outbox_id TEXT PRIMARY KEY,
              bridge_id TEXT NOT NULL,
              origin_sequence INTEGER NOT NULL,
              origin_commit_id TEXT NOT NULL UNIQUE,
              previous_origin_commit_id TEXT,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL,
              payload_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL,
              UNIQUE(bridge_id,origin_sequence),
              UNIQUE(bridge_id,idempotency_key)
            );
            CREATE TABLE IF NOT EXISTS memory_bridge_receipts (
              receipt_id TEXT PRIMARY KEY,
              outbox_id TEXT NOT NULL UNIQUE REFERENCES memory_bridge_outbox(outbox_id),
              receiver_node_id TEXT NOT NULL,
              receiver_commit_id TEXT NOT NULL,
              request_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_bridge_revocations (
              revocation_id TEXT PRIMARY KEY,
              outbox_id TEXT NOT NULL UNIQUE REFERENCES memory_bridge_outbox(outbox_id),
              request_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_bridge_outbox_cursor
              ON memory_bridge_outbox(bridge_id,origin_sequence);
            """
        )
        for table in ("memory_bridge_outbox", "memory_bridge_receipts", "memory_bridge_revocations"):
            self.db.connection.executescript(
                f"""
                CREATE TRIGGER IF NOT EXISTS {table}_no_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS {table}_no_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
                """
            )
        self.db.connection.commit()

    @staticmethod
    def _record(row: dict[str, Any] | None) -> dict[str, Any] | None:
        return json_load(row["record_json"], {}) if row else None

    def enqueue(self, request: dict[str, Any]) -> dict[str, Any]:
        request = _closed(
            request,
            "request",
            {"schemaVersion", "bridgeId", "idempotencyKey", "projectId", "objectRef", "actorId"},
        )
        if request["schemaVersion"] != "hapa.memory-bridge-enqueue-request.v1":
            raise MemoryBridgeError("memory_bridge_contract_invalid", "unsupported enqueue schemaVersion", status=400)
        bridge_id = _text(request["bridgeId"], "bridgeId", 100)
        profile = BRIDGE_PROFILES.get(bridge_id)
        if profile is None:
            raise MemoryBridgeError("memory_bridge_profile_unknown", "bridgeId is not a registered bridge profile", status=400)
        key = _text(request["idempotencyKey"], "idempotencyKey", 128)
        if not _IDEMPOTENCY.fullmatch(key):
            raise MemoryBridgeError("memory_bridge_contract_invalid", "idempotencyKey has invalid characters", status=400)
        project_id = _text(request["projectId"], "projectId", 200)
        actor_id = _text(request["actorId"], "actorId", 200)
        object_ref = _closed(
            request["objectRef"],
            "objectRef",
            {"objectType", "objectId", "objectDigest", "privacyScope", "metadata"},
        )
        object_ref["objectType"] = _text(object_ref["objectType"], "objectRef.objectType", 100)
        object_ref["objectId"] = _text(object_ref["objectId"], "objectRef.objectId", 240)
        if not isinstance(object_ref["objectDigest"], str) or not _DIGEST.fullmatch(object_ref["objectDigest"]):
            raise MemoryBridgeError("memory_bridge_contract_invalid", "objectRef.objectDigest must be one SHA-256 digest", status=400)
        if object_ref["privacyScope"] not in {"private-reference", "project-reference", "publication-reviewed"}:
            raise MemoryBridgeError("memory_bridge_contract_invalid", "objectRef.privacyScope is unsupported", status=400)
        object_ref["metadata"] = _portable_metadata(object_ref["metadata"])
        canonical_request = {
            "schemaVersion": request["schemaVersion"],
            "bridgeId": bridge_id,
            "idempotencyKey": key,
            "projectId": project_id,
            "objectRef": object_ref,
            "actorId": actor_id,
        }
        request_digest = _digest(canonical_request)
        existing = self.db.one(
            "SELECT * FROM memory_bridge_outbox WHERE bridge_id=? AND idempotency_key=?",
            (bridge_id, key),
        )
        if existing:
            if existing["request_digest"] != request_digest:
                raise MemoryBridgeError("memory_bridge_idempotency_conflict", "idempotency key was reused with different input")
            return {"outbox": self._record(existing), "idempotentReplay": True}
        last = self.db.one(
            "SELECT origin_sequence,origin_commit_id FROM memory_bridge_outbox WHERE bridge_id=? ORDER BY origin_sequence DESC LIMIT 1",
            (bridge_id,),
        )
        sequence = int(last["origin_sequence"]) + 1 if last else 1
        previous_commit_id = last["origin_commit_id"] if last else None
        payload = {
            "payloadClass": profile["payloadClass"],
            "projectId": project_id,
            "objectRef": object_ref,
        }
        payload_digest = _digest(payload)
        commit_material = {
            "bridgeId": bridge_id,
            "originSequence": sequence,
            "previousOriginCommitId": previous_commit_id,
            "payloadDigest": payload_digest,
        }
        origin_commit_id = _identifier("bridge-commit", commit_material)
        created_at = utc_now()
        base = {
            "schemaVersion": OUTBOX_VERSION,
            "outboxId": _identifier("bridge-outbox", {**commit_material, "requestDigest": request_digest}),
            "bridgeId": bridge_id,
            "originNodeId": profile["originNodeId"],
            "receiverNodeId": profile["receiverNodeId"],
            "originSequence": sequence,
            "originCommitId": origin_commit_id,
            "previousOriginCommitId": previous_commit_id,
            "idempotencyKey": key,
            "requestDigest": request_digest,
            "payloadDigest": payload_digest,
            "payload": payload,
            "deliveryState": "pending-receiver-receipt",
            "crossStoreAtomicityClaimed": False,
            "externalMutationPerformed": False,
            "authorityEffect": profile["authorityEffect"],
            "createdAt": created_at,
        }
        record = {**base, "recordDigest": _digest(base)}
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    """INSERT INTO memory_bridge_outbox
                       (outbox_id,bridge_id,origin_sequence,origin_commit_id,previous_origin_commit_id,
                        idempotency_key,request_digest,payload_digest,record_json,record_digest,created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["outboxId"], bridge_id, sequence, origin_commit_id, previous_commit_id,
                        key, request_digest, payload_digest, json_dump(record), record["recordDigest"], created_at,
                    ),
                )
                self.db.append_event(
                    "memory.bridge.enqueued",
                    "memory_bridge_outbox",
                    record["outboxId"],
                    {"bridgeId": bridge_id, "originCommitId": origin_commit_id, "payloadDigest": payload_digest},
                    actor_id=actor_id,
                    correlation_id=record["outboxId"],
                    connection=connection,
                )
        except Exception as error:
            concurrent = self.db.one(
                "SELECT * FROM memory_bridge_outbox WHERE bridge_id=? AND idempotency_key=?",
                (bridge_id, key),
            )
            if concurrent and concurrent["request_digest"] == request_digest:
                return {"outbox": self._record(concurrent), "idempotentReplay": True}
            raise error
        return {"outbox": record, "idempotentReplay": False}

    def acknowledge(self, request: dict[str, Any]) -> dict[str, Any]:
        request = _closed(request, "request", {"schemaVersion", "outboxId", "receiverReceipt", "actorId"})
        if request["schemaVersion"] != "hapa.memory-bridge-ack-request.v1":
            raise MemoryBridgeError("memory_bridge_contract_invalid", "unsupported acknowledgement schemaVersion", status=400)
        outbox_id = _text(request["outboxId"], "outboxId", 200)
        actor_id = _text(request["actorId"], "actorId", 200)
        outbox_row = self.db.one("SELECT * FROM memory_bridge_outbox WHERE outbox_id=?", (outbox_id,))
        if not outbox_row:
            raise MemoryBridgeError("memory_bridge_outbox_not_found", "outbox record was not found", status=404)
        outbox = self._record(outbox_row)
        receiver = _closed(
            request["receiverReceipt"],
            "receiverReceipt",
            {"schemaVersion", "receiverReceiptId", "receiverNodeId", "receiverCommitId", "acceptedPayloadDigest", "recordedAt", "proofType"},
        )
        if receiver["schemaVersion"] != "hapa.owner-receiver-receipt.v1":
            raise MemoryBridgeError("memory_bridge_receipt_invalid", "receiver receipt schemaVersion is unsupported", status=400)
        for field in ("receiverReceiptId", "receiverNodeId", "receiverCommitId", "recordedAt"):
            receiver[field] = _text(receiver[field], f"receiverReceipt.{field}", 240)
        if receiver["receiverNodeId"] != outbox["receiverNodeId"]:
            raise MemoryBridgeError("memory_bridge_receipt_invalid", "receiver node does not match the bridge profile", status=400)
        if receiver["acceptedPayloadDigest"] != outbox["payloadDigest"]:
            raise MemoryBridgeError("memory_bridge_receipt_invalid", "receiver receipt does not bind the exact payload digest", status=400)
        if receiver["proofType"] not in {"receiver-api-response", "owner-cli-receipt", "operator-attested-owner-receipt"}:
            raise MemoryBridgeError("memory_bridge_receipt_invalid", "receiver proofType is unsupported", status=400)
        canonical_request = {
            "schemaVersion": request["schemaVersion"],
            "outboxId": outbox_id,
            "receiverReceipt": receiver,
            "actorId": actor_id,
        }
        request_digest = _digest(canonical_request)
        existing = self.db.one("SELECT * FROM memory_bridge_receipts WHERE outbox_id=?", (outbox_id,))
        if existing:
            if existing["request_digest"] != request_digest:
                raise MemoryBridgeError("memory_bridge_receipt_conflict", "outbox already has a different receipt")
            return {"receipt": self._record(existing), "idempotentReplay": True, "cursor": self.cursor(outbox["bridgeId"])}
        created_at = utc_now()
        base = {
            "schemaVersion": RECEIPT_VERSION,
            "receiptId": _identifier("bridge-receipt", {"outboxId": outbox_id, "receiverReceipt": receiver}),
            "outboxId": outbox_id,
            "bridgeId": outbox["bridgeId"],
            "originCommitId": outbox["originCommitId"],
            "payloadDigest": outbox["payloadDigest"],
            "receiverReceipt": receiver,
            "requestDigest": request_digest,
            "acknowledgementScope": "receiver-intake-only",
            "identityResolved": False,
            "publicationAcknowledged": outbox["bridgeId"] == "wisdom-to-overwind-publication",
            "crossStoreAtomicityClaimed": False,
            "createdAt": created_at,
        }
        record = {**base, "recordDigest": _digest(base)}
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO memory_bridge_receipts
                   (receipt_id,outbox_id,receiver_node_id,receiver_commit_id,request_digest,record_json,record_digest,created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    record["receiptId"], outbox_id, receiver["receiverNodeId"], receiver["receiverCommitId"],
                    request_digest, json_dump(record), record["recordDigest"], created_at,
                ),
            )
            self.db.append_event(
                "memory.bridge.receipt-recorded",
                "memory_bridge_receipt",
                record["receiptId"],
                {"outboxId": outbox_id, "receiverCommitId": receiver["receiverCommitId"], "payloadDigest": outbox["payloadDigest"]},
                actor_id=actor_id,
                causation_id=outbox_id,
                correlation_id=outbox_id,
                connection=connection,
            )
        return {"receipt": record, "idempotentReplay": False, "cursor": self.cursor(outbox["bridgeId"])}

    def revoke(self, request: dict[str, Any]) -> dict[str, Any]:
        request = _closed(
            request,
            "request",
            {"schemaVersion", "outboxId", "reason", "authorityRef", "actorId"},
        )
        if request["schemaVersion"] != "hapa.memory-bridge-revoke-request.v1":
            raise MemoryBridgeError("memory_bridge_contract_invalid", "unsupported revocation schemaVersion", status=400)
        outbox_id = _text(request["outboxId"], "outboxId", 200)
        outbox_row = self.db.one("SELECT * FROM memory_bridge_outbox WHERE outbox_id=?", (outbox_id,))
        if not outbox_row:
            raise MemoryBridgeError("memory_bridge_outbox_not_found", "outbox record was not found", status=404)
        outbox = self._record(outbox_row)
        authority_ref = _closed(request["authorityRef"], "authorityRef", {"eventId", "eventDigest"})
        authority_ref["eventId"] = _text(authority_ref["eventId"], "authorityRef.eventId", 240)
        if not isinstance(authority_ref["eventDigest"], str) or not _DIGEST.fullmatch(authority_ref["eventDigest"]):
            raise MemoryBridgeError("memory_bridge_contract_invalid", "authorityRef.eventDigest must be one SHA-256 digest", status=400)
        reason = _text(request["reason"], "reason", 500)
        actor_id = _text(request["actorId"], "actorId", 200)
        canonical_request = {
            "schemaVersion": request["schemaVersion"],
            "outboxId": outbox_id,
            "reason": reason,
            "authorityRef": authority_ref,
            "actorId": actor_id,
        }
        request_digest = _digest(canonical_request)
        existing = self.db.one("SELECT * FROM memory_bridge_revocations WHERE outbox_id=?", (outbox_id,))
        if existing:
            if existing["request_digest"] != request_digest:
                raise MemoryBridgeError("memory_bridge_revocation_conflict", "outbox already has a different revocation")
            return {"revocation": self._record(existing), "idempotentReplay": True, "projection": self.projection(outbox_id)}
        created_at = utc_now()
        base = {
            "schemaVersion": REVOCATION_VERSION,
            "revocationId": _identifier("bridge-revocation", canonical_request),
            "outboxId": outbox_id,
            "bridgeId": outbox["bridgeId"],
            "originCommitId": outbox["originCommitId"],
            "reason": reason,
            "authorityRef": authority_ref,
            "requestDigest": request_digest,
            "remoteRetractionProven": False,
            "effect": "local-delivery-projection-revoked; prior receiver effects require a separate owner receipt",
            "createdAt": created_at,
        }
        record = {**base, "recordDigest": _digest(base)}
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO memory_bridge_revocations
                   (revocation_id,outbox_id,request_digest,record_json,record_digest,created_at)
                   VALUES (?,?,?,?,?,?)""",
                (record["revocationId"], outbox_id, request_digest, json_dump(record), record["recordDigest"], created_at),
            )
            self.db.append_event(
                "memory.bridge.revoked",
                "memory_bridge_revocation",
                record["revocationId"],
                {"outboxId": outbox_id, "authorityEventId": authority_ref["eventId"], "remoteRetractionProven": False},
                actor_id=actor_id,
                causation_id=outbox_id,
                correlation_id=outbox_id,
                connection=connection,
            )
        return {"revocation": record, "idempotentReplay": False, "projection": self.projection(outbox_id)}

    def projection(self, outbox_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM memory_bridge_outbox WHERE outbox_id=?", (outbox_id,))
        if not row:
            raise MemoryBridgeError("memory_bridge_outbox_not_found", "outbox record was not found", status=404)
        outbox = self._record(row)
        receipt = self._record(self.db.one("SELECT * FROM memory_bridge_receipts WHERE outbox_id=?", (outbox_id,)))
        revocation = self._record(self.db.one("SELECT * FROM memory_bridge_revocations WHERE outbox_id=?", (outbox_id,)))
        state = "revoked-local" if revocation else ("receiver-receipted" if receipt else "pending-receiver-receipt")
        return {
            "schemaVersion": "hapa.memory-bridge-projection.v1",
            "outbox": outbox,
            "receipt": receipt,
            "revocation": revocation,
            "derivedState": state,
            "externalMutationPerformedByProjection": False,
        }

    def cursor(self, bridge_id: str) -> dict[str, Any]:
        if bridge_id not in BRIDGE_PROFILES:
            raise MemoryBridgeError("memory_bridge_profile_unknown", "bridgeId is not a registered bridge profile", status=404)
        rows = self.db.all(
            """SELECT o.origin_sequence,o.origin_commit_id,r.receipt_id
               FROM memory_bridge_outbox o
               LEFT JOIN memory_bridge_receipts r ON r.outbox_id=o.outbox_id
               WHERE o.bridge_id=? ORDER BY o.origin_sequence""",
            (bridge_id,),
        )
        sequence = 0
        commit_id = None
        receipt_id = None
        for row in rows:
            if row["origin_sequence"] != sequence + 1 or not row["receipt_id"]:
                break
            sequence = row["origin_sequence"]
            commit_id = row["origin_commit_id"]
            receipt_id = row["receipt_id"]
        return {
            "schemaVersion": "hapa.memory-bridge-cursor.v1",
            "bridgeId": bridge_id,
            "receiverNodeId": BRIDGE_PROFILES[bridge_id]["receiverNodeId"],
            "contiguousAcknowledgedSequence": sequence,
            "originCommitId": commit_id,
            "receiptId": receipt_id,
            "derivedFromImmutableLedgers": True,
        }

    def replay(self) -> dict[str, Any]:
        failures: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for table, identity in (
            ("memory_bridge_outbox", "outbox_id"),
            ("memory_bridge_receipts", "receipt_id"),
            ("memory_bridge_revocations", "revocation_id"),
        ):
            rows = self.db.all(f"SELECT {identity},record_json,record_digest FROM {table}")
            counts[table] = len(rows)
            for row in rows:
                record = json_load(row["record_json"], {})
                digest = record.pop("recordDigest", None)
                if digest != row["record_digest"] or _digest(record) != digest:
                    failures.append({"table": table, "id": row[identity], "reason": "record-digest-drift"})
        for bridge_id in BRIDGE_PROFILES:
            previous = None
            expected = 1
            for row in self.db.all(
                "SELECT * FROM memory_bridge_outbox WHERE bridge_id=? ORDER BY origin_sequence",
                (bridge_id,),
            ):
                record = self._record(row)
                material = {
                    "bridgeId": bridge_id,
                    "originSequence": expected,
                    "previousOriginCommitId": previous,
                    "payloadDigest": record["payloadDigest"],
                }
                if row["origin_sequence"] != expected:
                    failures.append({"table": "memory_bridge_outbox", "id": row["outbox_id"], "reason": "origin-sequence-gap"})
                if row["previous_origin_commit_id"] != previous or row["origin_commit_id"] != _identifier("bridge-commit", material):
                    failures.append({"table": "memory_bridge_outbox", "id": row["outbox_id"], "reason": "origin-commit-chain-drift"})
                if _digest(record["payload"]) != row["payload_digest"]:
                    failures.append({"table": "memory_bridge_outbox", "id": row["outbox_id"], "reason": "payload-digest-drift"})
                if any((
                    record["outboxId"] != row["outbox_id"],
                    record["bridgeId"] != row["bridge_id"],
                    record["originSequence"] != row["origin_sequence"],
                    record["originCommitId"] != row["origin_commit_id"],
                    record["previousOriginCommitId"] != row["previous_origin_commit_id"],
                    record["requestDigest"] != row["request_digest"],
                    record["payloadDigest"] != row["payload_digest"],
                    record["originNodeId"] != BRIDGE_PROFILES[bridge_id]["originNodeId"],
                    record["receiverNodeId"] != BRIDGE_PROFILES[bridge_id]["receiverNodeId"],
                    record["payload"]["payloadClass"] != BRIDGE_PROFILES[bridge_id]["payloadClass"],
                    record["crossStoreAtomicityClaimed"] is not False,
                    record["externalMutationPerformed"] is not False,
                )):
                    failures.append({"table": "memory_bridge_outbox", "id": row["outbox_id"], "reason": "outbox-binding-drift"})
                previous = row["origin_commit_id"]
                expected += 1
        for row in self.db.all("SELECT * FROM memory_bridge_receipts ORDER BY created_at,receipt_id"):
            record = self._record(row)
            outbox_row = self.db.one("SELECT * FROM memory_bridge_outbox WHERE outbox_id=?", (row["outbox_id"],))
            outbox = self._record(outbox_row)
            receiver = record.get("receiverReceipt", {})
            if not outbox or any((
                record.get("receiptId") != row["receipt_id"],
                record.get("outboxId") != row["outbox_id"],
                record.get("bridgeId") != outbox.get("bridgeId"),
                record.get("originCommitId") != outbox.get("originCommitId"),
                record.get("payloadDigest") != outbox.get("payloadDigest"),
                receiver.get("receiverNodeId") != outbox.get("receiverNodeId"),
                receiver.get("acceptedPayloadDigest") != outbox.get("payloadDigest"),
                receiver.get("receiverNodeId") != row["receiver_node_id"],
                receiver.get("receiverCommitId") != row["receiver_commit_id"],
                record.get("requestDigest") != row["request_digest"],
                record.get("acknowledgementScope") != "receiver-intake-only",
                record.get("identityResolved") is not False,
                record.get("publicationAcknowledged") is not (
                    outbox.get("bridgeId") == "wisdom-to-overwind-publication"
                ),
                record.get("crossStoreAtomicityClaimed") is not False,
            )):
                failures.append({"table": "memory_bridge_receipts", "id": row["receipt_id"], "reason": "receiver-receipt-binding-drift"})
        for row in self.db.all("SELECT * FROM memory_bridge_revocations ORDER BY created_at,revocation_id"):
            record = self._record(row)
            outbox_row = self.db.one("SELECT * FROM memory_bridge_outbox WHERE outbox_id=?", (row["outbox_id"],))
            outbox = self._record(outbox_row)
            if not outbox or any((
                record.get("revocationId") != row["revocation_id"],
                record.get("outboxId") != row["outbox_id"],
                record.get("bridgeId") != outbox.get("bridgeId"),
                record.get("originCommitId") != outbox.get("originCommitId"),
                record.get("requestDigest") != row["request_digest"],
                record.get("remoteRetractionProven") is not False,
            )):
                failures.append({"table": "memory_bridge_revocations", "id": row["revocation_id"], "reason": "revocation-binding-drift"})
        return {
            "schemaVersion": REPLAY_VERSION,
            "ok": not failures,
            "counts": counts,
            "failures": failures,
            "cursors": [self.cursor(bridge_id) for bridge_id in BRIDGE_PROFILES],
            "externalMutationPerformed": False,
            "checkedAt": utc_now(),
        }


__all__ = [
    "BRIDGE_PROFILES",
    "MemoryBridgeError",
    "MemoryBridgeStore",
    "ownership_map",
]
