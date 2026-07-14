from __future__ import annotations

import urllib.parse
from typing import Any, Mapping, Sequence

from .db import Database
from .storyboard_workbench import (
    StoryboardWorkbenchError,
    StoryboardWorkbenchStore,
)


def handle_storyboard_workbench_get(
    db: Database,
    parts: Sequence[str],
) -> dict[str, Any]:
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "storyboard-workbench":
        raise StoryboardWorkbenchError(
            "storyboard_workbench_route_unknown",
            "Storyboard Workbench read route does not exist",
            status=404,
        )
    project_id = parts[2]
    store = StoryboardWorkbenchStore(db)
    if len(parts) == 5 and parts[4] == "template":
        return store.template(project_id)
    if len(parts) == 5 and parts[4] == "commands":
        return store.list(project_id)
    if len(parts) == 6 and parts[4] == "commands":
        return store.get(project_id, urllib.parse.unquote(parts[5]))
    if len(parts) == 7 and parts[4] == "commands" and parts[6] == "replay":
        return store.replay(project_id, urllib.parse.unquote(parts[5]))
    raise StoryboardWorkbenchError(
        "storyboard_workbench_route_unknown",
        "Storyboard Workbench read route does not exist",
        status=404,
    )


def handle_storyboard_workbench_post(
    db: Database,
    parts: Sequence[str],
    body: Mapping[str, Any],
    *,
    actor_id: str = "requester:authenticated-api",
) -> dict[str, Any]:
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "storyboard-workbench":
        raise StoryboardWorkbenchError(
            "storyboard_workbench_route_unknown",
            "Storyboard Workbench mutation route does not exist",
            status=404,
        )
    if not isinstance(body, Mapping):
        raise StoryboardWorkbenchError(
            "storyboard_workbench_contract_invalid",
            "Storyboard Workbench mutation requires one JSON object",
            status=400,
        )
    if "actorId" in body:
        raise StoryboardWorkbenchError(
            "storyboard_workbench_authority_invalid",
            "Workbench requester identity is derived from authenticated API authority",
            status=403,
        )
    project_id = parts[2]
    store = StoryboardWorkbenchStore(db)
    if len(parts) == 5 and parts[4] == "commands":
        return store.submit(project_id, body, actor_id=actor_id)
    if len(parts) == 5 and parts[4] == "recover":
        if body:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "Storyboard Workbench recovery does not accept request fields",
                status=400,
                details={"unsupportedFields": sorted(body)},
            )
        return store.recover(project_id)
    raise StoryboardWorkbenchError(
        "storyboard_workbench_route_unknown",
        "Storyboard Workbench mutation route does not exist",
        status=404,
    )


__all__ = [
    "handle_storyboard_workbench_get",
    "handle_storyboard_workbench_post",
]
