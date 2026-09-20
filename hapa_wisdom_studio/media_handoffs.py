from __future__ import annotations

import copy
import hashlib
import os
import re
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now


REQUEST_VERSION = "hapa.media-handoff-request.v1"
RECEIPT_REQUEST_VERSION = "hapa.media-handoff-receipt-request.v1"
CANCEL_REQUEST_VERSION = "hapa.media-handoff-cancel-request.v1"
ROLLBACK_REQUEST_VERSION = "hapa.media-handoff-rollback-request.v1"
HANDOFF_VERSION = "hapa.media-handoff.v1"
EVENT_VERSION = "hapa.media-handoff-event.v1"
PROJECTION_VERSION = "hapa.media-handoff-projection.v1"
LIST_VERSION = "hapa.media-handoff-list.v1"
OWNER_CATALOG_VERSION = "hapa.media-owner-catalog.v1"
REPLAY_VERSION = "hapa.media-handoff-replay.v1"
RECOVERY_VERSION = "hapa.media-handoff-recovery.v1"
STORE_VERSION = "hapa-media-handoffs/1.0.0"

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_DIGEST = re.compile(r"^[a-f0-9]{64}$")
_KINDS = {"image", "audio", "video"}
_RECEIPT_TYPES = {
    "owner-ready",
    "owner-unavailable",
    "submission-acknowledged",
    "progress-observed",
    "draft-artifact-received",
    "cancellation-acknowledged",
}


def _endpoint(name: str, default: str) -> str:
    value = os.environ.get(name, default).rstrip("/")
    if not (value.startswith("http://127.0.0.1:") or value.startswith("http://localhost:")):
        return default
    return value


def media_owner_catalog() -> dict[str, Any]:
    owners = [
        {
            "mediaKind": "image",
            "ownerNodeId": "hapa-media-node",
            "stationId": "hapa-mlx-station",
            "endpoint": _endpoint("HAPA_MEDIA_NODE_BASE_URL", "http://127.0.0.1:8723"),
            "submitRoute": "/v1/images/generations",
            "maturity": "active-prototype",
            "contractStatus": "implemented-owner-contract",
            "runtimeClaim": "requires-live-readiness-and-authenticated-submit",
        },
        {
            "mediaKind": "audio",
            "ownerNodeId": "hapa-media-node:h3",
            "stationId": "hapa-mlx-station",
            "endpoint": _endpoint("HAPA_MEDIA_NODE_BASE_URL", "http://127.0.0.1:8723"),
            "submitRoute": "/v1/h3/jobs",
            "maturity": "prototype-shared-h3-contract",
            "contractStatus": "implemented-owner-contract",
            "runtimeClaim": "backend-readiness-does-not-prove-generation-quality",
        },
        {
            "mediaKind": "video",
            "ownerNodeId": "hapa-video-generation-node",
            "stationId": "hapa-video-generation-node",
            "endpoint": _endpoint("HAPA_VIDEO_NODE_BASE_URL", "http://127.0.0.1:8742"),
            "submitRoute": "/v1/generations",
            "maturity": "phase-1-scaffold",
            "contractStatus": "implemented-real-and-explicit-stub-paths",
            "runtimeClaim": "stub-output-must-never-be-reported-as-model-generation",
        },
    ]
    document = {
        "schemaVersion": OWNER_CATALOG_VERSION,
        "owners": owners,
        "count": len(owners),
        "subscriberNodes": [
            {
                "nodeId": "hapa-luminastem-station",
                "role": "embodiment-visualization-subscriber",
                "generationAuthority": False,
            }
        ],
        "authority": _authority(),
    }
    document["catalogDigest"] = _digest(document)
    return document


def _authority() -> dict[str, Any]:
    return {
        "proposalOnly": True,
        "generatedMediaDecisionState": "draft",
        "canonMutationPerformed": False,
        "acceptedHeadMutationPerformed": False,
        "storyStateMutationPerformed": False,
        "sourceMutationPerformed": False,
        "remoteCancellationClaimRequiresOwnerAcknowledgement": True,
        "promotionAuthority": "owning-workflow-explicit-promotion-required",
    }


class MediaHandoffError(ValueError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _record_digest(value: Mapping[str, Any]) -> str:
    return _digest({key: item for key, item in value.items() if key != "recordDigest"})


def _event_digest(value: Mapping[str, Any]) -> str:
    return _digest({key: item for key, item in value.items() if key != "eventDigest"})


def _exact(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise MediaHandoffError(
            "media_handoff_contract_invalid", f"{label} must be an object", status=400
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _optional_identifier(value: Any, label: str) -> str | None:
    return None if value is None else _identifier(value, label)


def _optional_sha(value: Any, label: str) -> str | None:
    return None if value is None else _sha(value, label)


def _ref(value: Any, label: str, type_field: str, id_field: str) -> dict[str, Any]:
    item = _exact(value, {type_field, id_field, "recordDigest"}, label)
    _identifier(item[type_field], f"{label}.{type_field}")
    _identifier(item[id_field], f"{label}.{id_field}")
    _sha(item["recordDigest"], f"{label}.recordDigest")
    return item


def _nonempty_refs(
    value: Any,
    label: str,
    validator: Callable[[Any, str], dict[str, Any]],
    *,
    maximum: int = 64,
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value or len(value) > maximum:
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            f"{label} must contain one to {maximum} exact references",
            status=400,
        )
    result = [validator(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len({json_dump(item) for item in result}) != len(result):
        raise MediaHandoffError(
            "media_handoff_contract_invalid", f"{label} must not contain duplicates", status=400
        )
    return result


def _validate_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _exact(
        value,
        {
            "schemaVersion",
            "handoffId",
            "mediaKind",
            "ownerNodeId",
            "scene",
            "cardRefs",
            "styleRefs",
            "identityRefs",
            "timeline",
            "canonSnapshot",
            "generation",
        },
        "media handoff request",
    )
    if request["schemaVersion"] != REQUEST_VERSION:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "unsupported media handoff schema version", status=400
        )
    _identifier(request["handoffId"], "handoffId")
    if request["mediaKind"] not in _KINDS:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "mediaKind must be image, audio, or video", status=400
        )
    owner = next(
        item for item in media_owner_catalog()["owners"] if item["mediaKind"] == request["mediaKind"]
    )
    if request["ownerNodeId"] != owner["ownerNodeId"]:
        raise MediaHandoffError(
            "media_handoff_owner_mismatch",
            "the requested media kind must route to its registered owner",
            status=409,
            details={"expectedOwnerNodeId": owner["ownerNodeId"]},
        )
    scene = _exact(
        request["scene"],
        {"sceneId", "sceneRevisionId", "sceneDigest", "sourceRefs"},
        "scene",
    )
    _identifier(scene["sceneId"], "scene.sceneId")
    _identifier(scene["sceneRevisionId"], "scene.sceneRevisionId")
    _sha(scene["sceneDigest"], "scene.sceneDigest")
    scene["sourceRefs"] = _nonempty_refs(
        scene["sourceRefs"],
        "scene.sourceRefs",
        lambda item, label: _ref(item, label, "sourceType", "sourceId"),
    )
    request["scene"] = scene
    request["cardRefs"] = _nonempty_refs(
        request["cardRefs"],
        "cardRefs",
        lambda item, label: _ref(item, label, "cardId", "cardRevisionId"),
    )
    request["styleRefs"] = _nonempty_refs(
        request["styleRefs"],
        "styleRefs",
        lambda item, label: _ref(item, label, "styleId", "styleRevisionId"),
    )

    def identity_ref(item: Any, label: str) -> dict[str, Any]:
        result = _exact(
            item,
            {"identityId", "identityRevisionId", "consentStatus", "recordDigest"},
            label,
        )
        _identifier(result["identityId"], f"{label}.identityId")
        _identifier(result["identityRevisionId"], f"{label}.identityRevisionId")
        if result["consentStatus"] not in {"authorized", "not-applicable"}:
            raise MediaHandoffError(
                "media_handoff_identity_consent_invalid",
                "identity references require authorized or not-applicable consent status",
                status=409,
            )
        _sha(result["recordDigest"], f"{label}.recordDigest")
        return result

    request["identityRefs"] = _nonempty_refs(
        request["identityRefs"], "identityRefs", identity_ref
    )
    timeline = _exact(
        request["timeline"],
        {"timelineModelId", "timelineRevisionId", "recordDigest"},
        "timeline",
    )
    _identifier(timeline["timelineModelId"], "timeline.timelineModelId")
    _identifier(timeline["timelineRevisionId"], "timeline.timelineRevisionId")
    _sha(timeline["recordDigest"], "timeline.recordDigest")
    request["timeline"] = timeline
    canon = _exact(
        request["canonSnapshot"],
        {"snapshotId", "status", "recordDigest"},
        "canonSnapshot",
    )
    _identifier(canon["snapshotId"], "canonSnapshot.snapshotId")
    if canon["status"] not in {"accepted-snapshot", "not-canon"}:
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            "canonSnapshot.status must be accepted-snapshot or not-canon",
            status=400,
        )
    _sha(canon["recordDigest"], "canonSnapshot.recordDigest")
    request["canonSnapshot"] = canon
    generation = _exact(
        request["generation"],
        {"promptReferenceId", "promptDigest", "parametersDigest"},
        "generation",
    )
    _identifier(generation["promptReferenceId"], "generation.promptReferenceId")
    _sha(generation["promptDigest"], "generation.promptDigest")
    _sha(generation["parametersDigest"], "generation.parametersDigest")
    request["generation"] = generation
    return request


def _validate_receipt(value: Mapping[str, Any]) -> dict[str, Any]:
    receipt = _exact(
        value,
        {
            "schemaVersion",
            "receiptId",
            "receiptType",
            "ownerNodeId",
            "observedAt",
            "remoteJobId",
            "progressPercent",
            "assetRefs",
            "errorCode",
            "sourceReceiptDigest",
        },
        "media owner receipt",
    )
    if receipt["schemaVersion"] != RECEIPT_REQUEST_VERSION or receipt["receiptType"] not in _RECEIPT_TYPES:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "unsupported media owner receipt", status=400
        )
    _identifier(receipt["receiptId"], "receiptId")
    _identifier(receipt["ownerNodeId"], "ownerNodeId")
    _identifier(receipt["observedAt"], "observedAt")
    _optional_identifier(receipt["remoteJobId"], "remoteJobId")
    _optional_identifier(receipt["errorCode"], "errorCode")
    _sha(receipt["sourceReceiptDigest"], "sourceReceiptDigest")
    progress = receipt["progressPercent"]
    if progress is not None and (isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 100):
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "progressPercent must be null or an integer from 0 to 100", status=400
        )
    if not isinstance(receipt["assetRefs"], list) or len(receipt["assetRefs"]) > 32:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "assetRefs must be a bounded array", status=400
        )
    assets: list[dict[str, Any]] = []
    for index, raw in enumerate(receipt["assetRefs"]):
        item = _exact(
            raw,
            {"assetId", "assetDigest", "mediaType", "custodyRef", "decisionState"},
            f"assetRefs[{index}]",
        )
        _identifier(item["assetId"], f"assetRefs[{index}].assetId")
        _sha(item["assetDigest"], f"assetRefs[{index}].assetDigest")
        _identifier(item["mediaType"], f"assetRefs[{index}].mediaType")
        _identifier(item["custodyRef"], f"assetRefs[{index}].custodyRef")
        if item["decisionState"] != "draft":
            raise MediaHandoffError(
                "media_handoff_promotion_forbidden",
                "media handoff receipts may contain draft assets only",
                status=409,
            )
        assets.append(item)
    receipt["assetRefs"] = assets
    expected_assets = receipt["receiptType"] == "draft-artifact-received"
    if expected_assets != bool(assets):
        raise MediaHandoffError(
            "media_handoff_contract_invalid",
            "only draft-artifact-received receipts may carry one or more assetRefs",
            status=400,
        )
    if receipt["receiptType"] == "owner-unavailable" and receipt["errorCode"] is None:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "owner-unavailable requires errorCode", status=400
        )
    return receipt


def _validate_cancel(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _exact(
        value,
        {"schemaVersion", "requestId", "reasonCode", "expectedEventDigest"},
        "media cancellation request",
    )
    if request["schemaVersion"] != CANCEL_REQUEST_VERSION:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "unsupported cancellation request", status=400
        )
    _identifier(request["requestId"], "requestId")
    _identifier(request["reasonCode"], "reasonCode")
    _sha(request["expectedEventDigest"], "expectedEventDigest")
    return request


def _validate_rollback(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _exact(
        value,
        {"schemaVersion", "rollbackId", "reasonCode", "expectedEventDigest"},
        "media rollback request",
    )
    if request["schemaVersion"] != ROLLBACK_REQUEST_VERSION:
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "unsupported rollback request", status=400
        )
    _identifier(request["rollbackId"], "rollbackId")
    _identifier(request["reasonCode"], "reasonCode")
    _sha(request["expectedEventDigest"], "expectedEventDigest")
    return request


class MediaHandoffStore:
    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS media_handoffs (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              schema_version TEXT NOT NULL,
              request_json TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              owner_node_id TEXT NOT NULL,
              media_kind TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_media_handoffs_project
              ON media_handoffs(project_id,sequence);
            CREATE TABLE IF NOT EXISTS media_handoff_events (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              handoff_id TEXT NOT NULL REFERENCES media_handoffs(id),
              schema_version TEXT NOT NULL,
              event_type TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              previous_event_digest TEXT,
              event_digest TEXT NOT NULL CHECK(length(event_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_media_handoff_events_handoff
              ON media_handoff_events(handoff_id,sequence);
            CREATE TRIGGER IF NOT EXISTS media_handoffs_no_update
            BEFORE UPDATE ON media_handoffs BEGIN SELECT RAISE(ABORT, 'media handoffs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS media_handoffs_no_delete
            BEFORE DELETE ON media_handoffs BEGIN SELECT RAISE(ABORT, 'media handoffs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS media_handoff_events_no_update
            BEFORE UPDATE ON media_handoff_events BEGIN SELECT RAISE(ABORT, 'media handoff events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS media_handoff_events_no_delete
            BEFORE DELETE ON media_handoff_events BEGIN SELECT RAISE(ABORT, 'media handoff events are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _project(self, project_id: str) -> dict[str, Any]:
        project = self.db.one("SELECT id FROM projects WHERE id=?", (project_id,))
        if project is None:
            raise MediaHandoffError(
                "media_handoff_project_unknown", "media handoff project does not exist", status=404
            )
        return project

    def _row(self, project_id: str, handoff_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM media_handoffs WHERE project_id=? AND id=?",
            (project_id, handoff_id),
        )
        if row is None:
            raise MediaHandoffError(
                "media_handoff_unknown", "media handoff does not belong to the project", status=404
            )
        return row

    def _events(self, handoff_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT * FROM media_handoff_events WHERE handoff_id=? ORDER BY sequence",
            (handoff_id,),
        )

    def _append_event(
        self,
        handoff_id: str,
        event_type: str,
        payload: Mapping[str, Any],
        actor_id: str,
        *,
        connection: Any | None = None,
    ) -> dict[str, Any]:
        cx = connection or self.db.connection
        previous_row = cx.execute(
            "SELECT event_digest FROM media_handoff_events WHERE handoff_id=? ORDER BY sequence DESC LIMIT 1",
            (handoff_id,),
        ).fetchone()
        previous = previous_row[0] if previous_row else None
        event = {
            "schemaVersion": EVENT_VERSION,
            "eventId": new_id("media-event"),
            "handoffId": handoff_id,
            "eventType": event_type,
            "payload": _copy(dict(payload)),
            "previousEventDigest": previous,
            "actorId": actor_id,
            "createdAt": utc_now(),
        }
        event["eventDigest"] = _event_digest(event)
        cx.execute(
            """
            INSERT INTO media_handoff_events (
              id,handoff_id,schema_version,event_type,payload_json,
              previous_event_digest,event_digest,actor_id,created_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                event["eventId"], handoff_id, EVENT_VERSION, event_type,
                json_dump(event["payload"]), previous, event["eventDigest"],
                actor_id, event["createdAt"],
            ),
        )
        return event

    def create(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "requester:local-cli",
    ) -> dict[str, Any]:
        self._project(project_id)
        request = _validate_request(value)
        if self.db.one("SELECT id FROM media_handoffs WHERE id=?", (request["handoffId"],)):
            raise MediaHandoffError(
                "media_handoff_exists", "handoffId already exists", status=409
            )
        created_at = utc_now()
        request_digest = _digest(request)
        with self.db.transaction() as cx:
            cx.execute(
                """
                INSERT INTO media_handoffs (
                  id,project_id,schema_version,request_json,request_digest,
                  owner_node_id,media_kind,actor_id,created_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    request["handoffId"], project_id, HANDOFF_VERSION,
                    json_dump(request), request_digest, request["ownerNodeId"],
                    request["mediaKind"], actor_id, created_at,
                ),
            )
            self._append_event(
                request["handoffId"],
                "handoff-created",
                {"requestDigest": request_digest, "decisionState": "draft"},
                actor_id,
                connection=cx,
            )
        return self.get(project_id, request["handoffId"])

    def append_receipt(
        self,
        project_id: str,
        handoff_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "requester:local-cli",
    ) -> dict[str, Any]:
        row = self._row(project_id, handoff_id)
        receipt = _validate_receipt(value)
        if receipt["ownerNodeId"] != row["owner_node_id"]:
            raise MediaHandoffError(
                "media_handoff_owner_mismatch", "receipt owner does not match the routed owner", status=409
            )
        if self.db.one(
            "SELECT id FROM media_handoff_events WHERE handoff_id=? AND json_extract(payload_json,'$.receiptId')=?",
            (handoff_id, receipt["receiptId"]),
        ):
            raise MediaHandoffError(
                "media_handoff_receipt_exists", "receiptId already exists for this handoff", status=409
            )
        current = self.get(project_id, handoff_id)
        receipt_type = receipt["receiptType"]
        if current["status"] in {"rolled-back-inert", "cancelled-confirmed"} and receipt_type not in {"cancellation-acknowledged"}:
            raise MediaHandoffError(
                "media_handoff_terminal", "terminal handoffs cannot accept this receipt", status=409
            )
        with self.db.transaction() as cx:
            self._append_event(
                handoff_id,
                receipt_type,
                receipt,
                actor_id,
                connection=cx,
            )
        return self.get(project_id, handoff_id)

    def request_cancel(
        self,
        project_id: str,
        handoff_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "requester:local-cli",
    ) -> dict[str, Any]:
        self._row(project_id, handoff_id)
        request = _validate_cancel(value)
        current = self.get(project_id, handoff_id)
        if request["expectedEventDigest"] != current["eventTailDigest"]:
            raise MediaHandoffError(
                "media_handoff_stale_event_tail", "cancellation must bind the current event tail", status=409
            )
        if current["status"] in {"cancelled-confirmed", "rolled-back-inert"}:
            raise MediaHandoffError(
                "media_handoff_terminal", "terminal handoffs cannot be cancelled again", status=409
            )
        with self.db.transaction() as cx:
            self._append_event(handoff_id, "cancellation-requested", request, actor_id, connection=cx)
        return self.get(project_id, handoff_id)

    def rollback(
        self,
        project_id: str,
        handoff_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "requester:local-cli",
    ) -> dict[str, Any]:
        self._row(project_id, handoff_id)
        request = _validate_rollback(value)
        current = self.get(project_id, handoff_id)
        if request["expectedEventDigest"] != current["eventTailDigest"]:
            raise MediaHandoffError(
                "media_handoff_stale_event_tail", "rollback must bind the current event tail", status=409
            )
        if current["status"] == "rolled-back-inert":
            raise MediaHandoffError(
                "media_handoff_terminal", "handoff is already rolled back", status=409
            )
        with self.db.transaction() as cx:
            self._append_event(handoff_id, "rollback-recorded", request, actor_id, connection=cx)
        return self.get(project_id, handoff_id)

    def _event_document(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": row["schema_version"],
            "eventId": row["id"],
            "handoffId": row["handoff_id"],
            "eventType": row["event_type"],
            "payload": json_load(row["payload_json"], {}),
            "previousEventDigest": row["previous_event_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "eventDigest": row["event_digest"],
        }

    @staticmethod
    def _status(events: Sequence[Mapping[str, Any]]) -> str:
        status = "prepared-draft"
        mapping = {
            "owner-ready": "owner-ready",
            "owner-unavailable": "blocked-owner-unavailable",
            "submission-acknowledged": "submitted",
            "progress-observed": "partial",
            "draft-artifact-received": "draft-ready",
            "cancellation-requested": "cancellation-requested-unconfirmed",
            "cancellation-acknowledged": "cancelled-confirmed",
            "rollback-recorded": "rolled-back-inert",
        }
        for event in events:
            status = mapping.get(event["eventType"], status)
        return status

    def get(self, project_id: str, handoff_id: str) -> dict[str, Any]:
        row = self._row(project_id, handoff_id)
        events = [self._event_document(item) for item in self._events(handoff_id)]
        request = json_load(row["request_json"], {})
        assets = [
            asset
            for event in events
            if event["eventType"] == "draft-artifact-received"
            for asset in event["payload"].get("assetRefs", [])
        ]
        remote_job_ids = [
            event["payload"].get("remoteJobId")
            for event in events
            if event["payload"].get("remoteJobId")
        ]
        document = {
            "schemaVersion": PROJECTION_VERSION,
            "handoffId": handoff_id,
            "projectId": project_id,
            "mediaKind": row["media_kind"],
            "ownerNodeId": row["owner_node_id"],
            "status": self._status(events),
            "decisionState": "draft",
            "request": request,
            "requestDigest": row["request_digest"],
            "remoteJobIds": list(dict.fromkeys(remote_job_ids)),
            "draftAssetRefs": assets,
            "events": events,
            "eventCount": len(events),
            "eventTailDigest": events[-1]["eventDigest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "authority": _authority(),
        }
        document["projectionDigest"] = _digest(document)
        return document

    def list(self, project_id: str) -> dict[str, Any]:
        self._project(project_id)
        rows = self.db.all(
            "SELECT id FROM media_handoffs WHERE project_id=? ORDER BY sequence DESC",
            (project_id,),
        )
        items = [self.get(project_id, row["id"]) for row in rows]
        document = {
            "schemaVersion": LIST_VERSION,
            "projectId": project_id,
            "items": items,
            "count": len(items),
            "owners": media_owner_catalog(),
            "authority": _authority(),
        }
        document["listDigest"] = _digest(document)
        return document

    def replay(self, project_id: str, handoff_id: str) -> dict[str, Any]:
        projection = self.get(project_id, handoff_id)
        problems: list[dict[str, Any]] = []
        previous: str | None = None
        for index, event in enumerate(projection["events"]):
            if event["previousEventDigest"] != previous:
                problems.append({"eventIndex": index, "code": "event_chain_mismatch"})
            if _event_digest(event) != event["eventDigest"]:
                problems.append({"eventIndex": index, "code": "event_digest_mismatch"})
            previous = event["eventDigest"]
        if _digest(projection["request"]) != projection["requestDigest"]:
            problems.append({"code": "request_digest_mismatch"})
        document = {
            "schemaVersion": REPLAY_VERSION,
            "projectId": project_id,
            "handoffId": handoff_id,
            "ok": not problems,
            "problems": problems,
            "checkedEventCount": projection["eventCount"],
            "eventTailDigest": projection["eventTailDigest"],
            "projectionDigest": projection["projectionDigest"],
            "authority": _authority(),
        }
        document["replayDigest"] = _digest(document)
        return document

    def recover(self, project_id: str) -> dict[str, Any]:
        before = self.db.connection.total_changes
        listing = self.list(project_id)
        replays = [self.replay(project_id, item["handoffId"]) for item in listing["items"]]
        changed = self.db.connection.total_changes - before
        document = {
            "schemaVersion": RECOVERY_VERSION,
            "projectId": project_id,
            "ok": all(item["ok"] for item in replays),
            "handoffCount": len(replays),
            "invalidHandoffIds": [item["handoffId"] for item in replays if not item["ok"]],
            "databaseRowsChanged": changed,
            "projectionRebuildable": True,
            "authority": _authority(),
        }
        document["recoveryDigest"] = _digest(document)
        return document


def probe_media_owners(
    probe: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    catalog = media_owner_catalog()

    def default_probe(owner: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            request = urllib.request.Request(owner["endpoint"] + "/health", method="GET")
            with urllib.request.urlopen(request, timeout=1.5) as response:
                return {"reachable": response.status == 200, "httpStatus": response.status}
        except (OSError, urllib.error.URLError):
            return {"reachable": False, "httpStatus": None}

    probe_fn = probe or default_probe
    results = []
    for owner in catalog["owners"]:
        observed = dict(probe_fn(owner))
        results.append(
            {
                "mediaKind": owner["mediaKind"],
                "ownerNodeId": owner["ownerNodeId"],
                "endpoint": owner["endpoint"],
                "reachable": observed.get("reachable") is True,
                "httpStatus": observed.get("httpStatus"),
                "claim": "read-only-health-probe-not-generation-proof",
            }
        )
    document = {
        "schemaVersion": "hapa.media-owner-readiness.v1",
        "results": results,
        "count": len(results),
        "authority": _authority(),
    }
    document["readinessDigest"] = _digest(document)
    return document


__all__ = [
    "CANCEL_REQUEST_VERSION",
    "MediaHandoffError",
    "MediaHandoffStore",
    "RECEIPT_REQUEST_VERSION",
    "REQUEST_VERSION",
    "ROLLBACK_REQUEST_VERSION",
    "media_owner_catalog",
    "probe_media_owners",
]
