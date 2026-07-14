from __future__ import annotations

import hashlib
import json
import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping

from .db import utc_now
from .tool_authority import (
    POLICY_DIGEST,
    ToolAuthorityError,
    ToolAuthorityStore,
    authority_target,
    tool_authority_policy,
)


@dataclass(frozen=True)
class ToolAuthoritySurfaceResult:
    status: int
    document: dict[str, Any]


def _parts(path: str) -> list[str]:
    return [urllib.parse.unquote(item) for item in path.strip("/").split("/") if item]


def _closed_query(
    query: Mapping[str, list[str]],
    allowed: set[str],
    label: str,
) -> dict[str, str]:
    unknown = sorted(set(query) - allowed)
    repeated = sorted(key for key, values in query.items() if len(values) != 1)
    if unknown or repeated:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"{label} query is not closed",
            status=400,
            details={"unsupportedFields": unknown, "repeatedFields": repeated},
        )
    return {key: values[0] for key, values in query.items()}


def _read_idempotency(actor_id: str, path: str, query: Mapping[str, list[str]]) -> str:
    material = json.dumps(
        {"actorId": actor_id, "path": path, "query": query, "at": utc_now()},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "authority-read-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]


def _authorize_read(
    store: ToolAuthorityStore,
    *,
    actor_id: str,
    path: str,
    query: Mapping[str, list[str]],
    project_id: str | None,
    resource_type: str,
    resource_id: str,
    operation: str,
    subject_id: str | None = None,
) -> None:
    scope = "studio" if project_id is None else "project"
    target = authority_target(
        project_id=project_id,
        resource_type=resource_type,
        resource_id=resource_id,
        subject_id=subject_id,
        operation=operation,
        expected_state_digest=POLICY_DIGEST if resource_type == "authority-policy" else None,
        request_binding={"path": path, "query": query, "subjectId": subject_id},
    )
    store.authorize(
        actor_id=actor_id,
        action="read",
        scope=scope,
        target=target,
        idempotency_key=_read_idempotency(actor_id, path, query),
    )


def handle_tool_authority_get(
    store: ToolAuthorityStore,
    path: str,
    query: Mapping[str, list[str]],
    *,
    actor_id: str,
) -> ToolAuthoritySurfaceResult | None:
    parts = _parts(path)
    if parts == ["v1", "tool-authority", "policy"]:
        _closed_query(query, set(), "tool authority policy")
        _authorize_read(
            store,
            actor_id=actor_id,
            path=path,
            query=query,
            project_id=None,
            resource_type="authority-policy",
            resource_id="current-policy",
            operation="inspect",
        )
        return ToolAuthoritySurfaceResult(200, tool_authority_policy())

    if len(parts) < 5 or parts[:2] != ["v1", "projects"] or parts[3:5] != [
        "tool-authority",
        "audit",
    ]:
        return None
    project_id = parts[2]
    base_resource_id = f"audit-{project_id}"
    if len(parts) == 5:
        values = _closed_query(
            query,
            {"actorId", "role", "action", "decision", "limit"},
            "tool authority audit list",
        )
        try:
            limit = int(values.get("limit", "100"))
        except ValueError as error:
            raise ToolAuthorityError(
                "tool_authority_contract_invalid", "limit must be an integer", status=400
            ) from error
        _authorize_read(
            store,
            actor_id=actor_id,
            path=path,
            query=query,
            project_id=project_id,
            resource_type="authority-audit",
            resource_id=base_resource_id,
            operation="list",
        )
        return ToolAuthoritySurfaceResult(
            200,
            store.list(
                project_id=project_id,
                actor_id=values.get("actorId"),
                role=values.get("role"),
                action=values.get("action"),
                decision=values.get("decision"),
                limit=limit,
            ),
        )
    if len(parts) == 6 and parts[5] == "recover":
        _closed_query(query, set(), "tool authority audit recovery")
        _authorize_read(
            store,
            actor_id=actor_id,
            path=path,
            query=query,
            project_id=project_id,
            resource_type="authority-audit",
            resource_id=base_resource_id,
            operation="recover",
        )
        return ToolAuthoritySurfaceResult(200, store.recover(project_id=project_id))
    if len(parts) == 6:
        _closed_query(query, set(), "tool authority audit inspection")
        record_id = parts[5]
        _authorize_read(
            store,
            actor_id=actor_id,
            path=path,
            query=query,
            project_id=project_id,
            resource_type="authority-audit",
            resource_id=record_id,
            operation="inspect",
        )
        item = store.get(record_id, project_id=project_id)
        if item is None:
            raise ToolAuthorityError(
                "tool_authority_record_unknown", "authority audit record was not found", status=404
            )
        return ToolAuthoritySurfaceResult(200, item)
    if len(parts) == 7 and parts[6] == "replay":
        _closed_query(query, set(), "tool authority audit replay")
        record_id = parts[5]
        _authorize_read(
            store,
            actor_id=actor_id,
            path=path,
            query=query,
            project_id=project_id,
            resource_type="authority-audit",
            resource_id=record_id,
            operation="replay",
        )
        return ToolAuthoritySurfaceResult(
            200, store.replay(record_id, project_id=project_id)
        )
    raise ToolAuthorityError(
        "tool_authority_route_unknown",
        "tool authority read route does not exist",
        status=404,
    )
