from __future__ import annotations

import urllib.parse
from typing import Any, Mapping

from .db import Database
from .heuristic_semantic_migration import (
    HeuristicSemanticMigrationError,
    HeuristicSemanticMigrationStore,
)


def _require_no_query(query: Mapping[str, list[str]], route: str) -> None:
    if query:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"{route} does not accept query parameters",
            status=400,
            details={"unsupportedQueryParameters": sorted(query)},
        )


def handle_heuristic_semantic_migration_get(
    db: Database,
    parts: list[str],
    query: Mapping[str, list[str]],
) -> tuple[bool, dict[str, Any] | None]:
    if len(parts) < 4 or parts[:2] != ["v1", "projects"]:
        return False, None
    project_id = urllib.parse.unquote(parts[2])
    route = parts[3]
    if route not in {
        "heuristic-semantic-migration-template",
        "heuristic-semantic-projection",
        "heuristic-semantic-migrations",
    }:
        return False, None
    store = HeuristicSemanticMigrationStore(db)
    if len(parts) == 4 and route == "heuristic-semantic-migration-template":
        _require_no_query(query, route)
        return True, store.template(project_id)
    if len(parts) == 4 and route == "heuristic-semantic-projection":
        _require_no_query(query, route)
        return True, store.projection(project_id)
    _require_no_query(query, route)
    if len(parts) == 4:
        return True, store.list(project_id)
    if len(parts) == 5 and parts[4] == "recover":
        return True, store.recover(project_id)
    if len(parts) == 5:
        migration_id = urllib.parse.unquote(parts[4])
        result = store.get(project_id, migration_id)
        if result is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_unknown",
                "migration was not found",
                status=404,
            )
        return True, result
    if len(parts) == 6 and parts[5] == "replay":
        return True, store.replay(project_id, urllib.parse.unquote(parts[4]))
    raise HeuristicSemanticMigrationError(
        "heuristic_semantic_migration_route_unknown",
        "unknown heuristic-to-semantic migration read route",
        status=404,
    )


def handle_heuristic_semantic_migration_post(
    db: Database,
    parts: list[str],
    query: Mapping[str, list[str]],
    body: Mapping[str, Any],
    *,
    actor_id: str,
) -> tuple[bool, dict[str, Any] | None]:
    if (
        len(parts) < 4
        or parts[:2] != ["v1", "projects"]
        or parts[3] != "heuristic-semantic-migrations"
    ):
        return False, None
    _require_no_query(query, "heuristic-semantic-migrations")
    if not isinstance(body, Mapping):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            "migration request body must be one JSON object",
            status=400,
        )
    project_id = urllib.parse.unquote(parts[2])
    store = HeuristicSemanticMigrationStore(db)
    if len(parts) == 4:
        return True, store.apply(project_id, body, actor_id=actor_id)
    if len(parts) == 6 and parts[5] == "rollback":
        migration_id = urllib.parse.unquote(parts[4])
        return True, store.rollback(
            project_id,
            migration_id,
            body,
            actor_id=actor_id,
        )
    raise HeuristicSemanticMigrationError(
        "heuristic_semantic_migration_route_unknown",
        "unknown heuristic-to-semantic migration write route",
        status=404,
    )


__all__ = [
    "handle_heuristic_semantic_migration_get",
    "handle_heuristic_semantic_migration_post",
]
