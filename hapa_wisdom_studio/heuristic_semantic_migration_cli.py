from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .db import Database
from .heuristic_semantic_migration import (
    HeuristicSemanticMigrationError,
    HeuristicSemanticMigrationStore,
)


COMMAND = "semantic-migration"


def add_heuristic_semantic_migration_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    parser = commands.add_parser(
        COMMAND,
        help="Append, inspect, replay, recover, or roll back exact legacy-to-semantic mappings",
    )
    sub = parser.add_subparsers(dest="semantic_migration_command", required=True)

    template = sub.add_parser("template", help="Inspect eligible exact legacy and semantic revisions")
    template.add_argument("project_id")

    projection = sub.add_parser("projection", help="Read the mixed legacy/provider projection")
    projection.add_argument("project_id")

    listing = sub.add_parser("list", help="List append-only migration histories")
    listing.add_argument("project_id")

    show = sub.add_parser("show", help="Inspect one migration, its mappings, and history")
    show.add_argument("project_id")
    show.add_argument("migration_id")

    apply = sub.add_parser("apply", help="Append one explicit exact migration command")
    apply.add_argument("project_id")
    apply.add_argument("request", help="Closed migration command JSON string or path")
    apply.add_argument("--actor", default="human:local-cli")

    rollback = sub.add_parser("rollback", help="Append a rollback revision without deleting history")
    rollback.add_argument("project_id")
    rollback.add_argument("migration_id")
    rollback.add_argument("request", help="Closed rollback command JSON string or path")
    rollback.add_argument("--actor", default="human:local-cli")

    replay = sub.add_parser("replay", help="Replay one immutable migration chain")
    replay.add_argument("project_id")
    replay.add_argument("migration_id")

    recover = sub.add_parser("recover", help="Verify every migration and the current mixed projection")
    recover.add_argument("project_id")


def _load_json(value: str) -> dict[str, Any]:
    path = Path(value).expanduser()
    raw = path.read_text(encoding="utf-8") if path.exists() else value
    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError as error:
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            f"migration request is not valid JSON: {error.msg}",
            status=400,
        ) from error
    if not isinstance(loaded, dict):
        raise HeuristicSemanticMigrationError(
            "heuristic_semantic_migration_contract_invalid",
            "migration request must be one JSON object",
            status=400,
        )
    return loaded


def execute_heuristic_semantic_migration_command(
    db: Database,
    args: argparse.Namespace,
) -> tuple[bool, dict[str, Any] | None]:
    if getattr(args, "command", None) != COMMAND:
        return False, None
    store = HeuristicSemanticMigrationStore(db)
    action = args.semantic_migration_command
    if action == "template":
        return True, store.template(args.project_id)
    if action == "projection":
        return True, store.projection(args.project_id)
    if action == "list":
        return True, store.list(args.project_id)
    if action == "show":
        result = store.get(args.project_id, args.migration_id)
        if result is None:
            raise HeuristicSemanticMigrationError(
                "heuristic_semantic_migration_unknown",
                "migration was not found",
                status=404,
            )
        return True, result
    if action == "apply":
        return True, store.apply(
            args.project_id,
            _load_json(args.request),
            actor_id=args.actor,
        )
    if action == "rollback":
        return True, store.rollback(
            args.project_id,
            args.migration_id,
            _load_json(args.request),
            actor_id=args.actor,
        )
    if action == "replay":
        return True, store.replay(args.project_id, args.migration_id)
    if action == "recover":
        return True, store.recover(args.project_id)
    raise HeuristicSemanticMigrationError(
        "heuristic_semantic_migration_route_unknown",
        "unknown semantic migration command",
        status=400,
    )


__all__ = [
    "COMMAND",
    "add_heuristic_semantic_migration_parser",
    "execute_heuristic_semantic_migration_command",
]
