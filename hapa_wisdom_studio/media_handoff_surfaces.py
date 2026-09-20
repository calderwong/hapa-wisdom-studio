from __future__ import annotations

import urllib.parse
from typing import Any, Mapping, Sequence

from .db import Database
from .media_handoffs import (
    MediaHandoffError,
    MediaHandoffStore,
    media_owner_catalog,
    probe_media_owners,
)


def handle_media_handoff_get(
    db: Database,
    parts: Sequence[str],
) -> dict[str, Any]:
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "media-handoffs":
        raise MediaHandoffError(
            "media_handoff_route_unknown", "media handoff read route does not exist", status=404
        )
    project_id = parts[2]
    store = MediaHandoffStore(db)
    if len(parts) == 5 and parts[4] == "owners":
        return media_owner_catalog()
    if len(parts) == 5 and parts[4] == "owner-readiness":
        return probe_media_owners()
    if len(parts) == 4:
        return store.list(project_id)
    if len(parts) == 5:
        return store.get(project_id, urllib.parse.unquote(parts[4]))
    if len(parts) == 6 and parts[5] == "replay":
        return store.replay(project_id, urllib.parse.unquote(parts[4]))
    raise MediaHandoffError(
        "media_handoff_route_unknown", "media handoff read route does not exist", status=404
    )


def handle_media_handoff_post(
    db: Database,
    parts: Sequence[str],
    body: Mapping[str, Any],
    *,
    actor_id: str = "requester:authenticated-api",
) -> dict[str, Any]:
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "media-handoffs":
        raise MediaHandoffError(
            "media_handoff_route_unknown", "media handoff mutation route does not exist", status=404
        )
    if not isinstance(body, Mapping):
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "media handoff mutation requires one JSON object", status=400
        )
    if "actorId" in body:
        raise MediaHandoffError(
            "media_handoff_authority_invalid",
            "media handoff requester identity comes from authenticated authority",
            status=403,
        )
    project_id = parts[2]
    store = MediaHandoffStore(db)
    if len(parts) == 4:
        return store.create(project_id, body, actor_id=actor_id)
    if len(parts) == 5 and parts[4] == "recover":
        if body:
            raise MediaHandoffError(
                "media_handoff_contract_invalid",
                "media handoff recovery does not accept request fields",
                status=400,
                details={"unsupportedFields": sorted(body)},
            )
        return store.recover(project_id)
    if len(parts) == 6 and parts[5] == "receipts":
        return store.append_receipt(
            project_id, urllib.parse.unquote(parts[4]), body, actor_id=actor_id
        )
    if len(parts) == 6 and parts[5] == "cancel":
        return store.request_cancel(
            project_id, urllib.parse.unquote(parts[4]), body, actor_id=actor_id
        )
    if len(parts) == 6 and parts[5] == "rollback":
        return store.rollback(
            project_id, urllib.parse.unquote(parts[4]), body, actor_id=actor_id
        )
    raise MediaHandoffError(
        "media_handoff_route_unknown", "media handoff mutation route does not exist", status=404
    )


__all__ = ["handle_media_handoff_get", "handle_media_handoff_post"]
