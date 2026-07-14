from __future__ import annotations

import urllib.parse
from typing import Any, Mapping, Sequence

from .avatar_council_recovery import AvatarCouncilRecoveryStore
from .avatar_councils import AvatarCouncilError, AvatarCouncilStore
from .db import Database


def handle_avatar_council_get(
    db: Database,
    parts: Sequence[str],
    query: Mapping[str, Sequence[str]],
) -> dict[str, Any]:
    if len(parts) < 2 or list(parts[:2]) != ["v1", "avatar-councils"]:
        raise AvatarCouncilError(
            "avatar_council_route_unknown",
            "Avatar Council read route does not exist.",
            status=404,
        )
    allowed_query = {"projectId", "limit"} if len(parts) == 2 else set()
    unsupported_query = sorted(set(query) - allowed_query)
    if unsupported_query:
        raise AvatarCouncilError(
            "avatar_council_contract_invalid",
            "Avatar Council read has unsupported query fields.",
            status=400,
            details={"unsupportedQueryFields": unsupported_query},
        )
    repeated_query = sorted(
        key
        for key, values in query.items()
        if isinstance(values, (str, bytes)) or len(values) != 1
    )
    if repeated_query:
        raise AvatarCouncilError(
            "avatar_council_contract_invalid",
            "Avatar Council query fields must occur exactly once.",
            status=400,
            details={"invalidQueryCardinality": repeated_query},
        )
    store = AvatarCouncilStore(db)
    if len(parts) == 2:
        project_id = query.get("projectId", [None])[0]
        raw_limit = query.get("limit", ["100"])[0]
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as error:
            raise AvatarCouncilError(
                "avatar_council_contract_invalid",
                "limit must be an integer between 1 and 500.",
                status=400,
            ) from error
        return store.list(project_id=project_id, limit=limit)
    council_id = urllib.parse.unquote(parts[2])
    if len(parts) == 3:
        return store.get(council_id)
    if len(parts) == 4 and parts[3] == "replay":
        return store.replay(council_id)
    recovery = AvatarCouncilRecoveryStore(db, councils=store)
    if len(parts) == 4 and parts[3] == "recovery":
        return recovery.get(council_id)
    if len(parts) == 5 and list(parts[3:]) == ["recovery", "replay"]:
        return recovery.replay(council_id)
    raise AvatarCouncilError(
        "avatar_council_route_unknown",
        "Avatar Council read route does not exist.",
        status=404,
    )


def handle_avatar_council_post(
    db: Database,
    parts: Sequence[str],
    body: Mapping[str, Any],
    *,
    actor_id: str = "requester:authenticated-api",
) -> dict[str, Any]:
    if len(parts) < 2 or list(parts[:2]) != ["v1", "avatar-councils"]:
        raise AvatarCouncilError(
            "avatar_council_route_unknown",
            "Avatar Council mutation route does not exist.",
            status=404,
        )
    if not isinstance(body, Mapping):
        raise AvatarCouncilError(
            "avatar_council_contract_invalid",
            "Avatar Council mutation requires one JSON object.",
            status=400,
        )
    if "actorId" in body:
        raise AvatarCouncilError(
            "avatar_council_authority_invalid",
            "Avatar Council requester identity comes from authenticated API authority.",
            status=403,
        )
    store = AvatarCouncilStore(db)
    if len(parts) == 2:
        if set(body) != {"jobIds"}:
            raise AvatarCouncilError(
                "avatar_council_contract_invalid",
                "Avatar Council creation accepts only jobIds.",
                status=400,
                details={"unsupportedFields": sorted(set(body) - {"jobIds"})},
            )
        return store.create(body["jobIds"], actor_id=actor_id)
    if len(parts) == 4 and parts[3] == "seal":
        if body:
            raise AvatarCouncilError(
                "avatar_council_contract_invalid",
                "Avatar Council sealing accepts no request fields.",
                status=400,
                details={"unsupportedFields": sorted(body)},
            )
        return store.seal(urllib.parse.unquote(parts[2]), actor_id=actor_id)
    if len(parts) == 5 and list(parts[3:]) == ["recovery", "retry"]:
        return AvatarCouncilRecoveryStore(db, councils=store).request_retry(
            urllib.parse.unquote(parts[2]),
            body,
            actor_id=actor_id,
        )
    if len(parts) == 5 and list(parts[3:]) == ["recovery", "recover"]:
        if body:
            raise AvatarCouncilError(
                "avatar_council_recovery_contract_invalid",
                "Avatar Council restart recovery accepts no request fields.",
                status=400,
                details={"unsupportedFields": sorted(body)},
            )
        return AvatarCouncilRecoveryStore(db, councils=store).recover(
            urllib.parse.unquote(parts[2]),
            actor_id=actor_id,
        )
    raise AvatarCouncilError(
        "avatar_council_route_unknown",
        "Avatar Council mutation route does not exist.",
        status=404,
    )


__all__ = ["handle_avatar_council_get", "handle_avatar_council_post"]
