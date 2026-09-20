from __future__ import annotations

import argparse
from typing import Any, Callable

from .db import Database
from .media_handoffs import MediaHandoffError, MediaHandoffStore, media_owner_catalog, probe_media_owners


def add_media_handoff_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "media-handoff",
        help="Create and inspect provenance-complete draft-only media handoffs",
    )
    subcommands = parser.add_subparsers(dest="media_handoff_command", required=True)
    for name in ("list", "owners", "owner-readiness", "recover"):
        subcommands.add_parser(name).add_argument("project_id")
    create = subcommands.add_parser("create")
    create.add_argument("project_id")
    create.add_argument("request", help="Exact media handoff JSON string or path")
    for name in ("show", "replay"):
        operation = subcommands.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("handoff_id")
    for name in ("receipt", "cancel", "rollback"):
        operation = subcommands.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("handoff_id")
        operation.add_argument("request", help=f"Exact media handoff {name} JSON string or path")


def execute_media_handoff_command(
    db: Database,
    args: argparse.Namespace,
    load_json_arg: Callable[..., Any],
) -> dict[str, Any]:
    command = args.media_handoff_command
    if command == "owners":
        return media_owner_catalog()
    if command == "owner-readiness":
        return probe_media_owners()
    store = MediaHandoffStore(db)
    if command == "list":
        return store.list(args.project_id)
    if command == "show":
        return store.get(args.project_id, args.handoff_id)
    if command == "replay":
        return store.replay(args.project_id, args.handoff_id)
    if command == "recover":
        return store.recover(args.project_id)
    request = load_json_arg(args.request)
    if not isinstance(request, dict):
        raise MediaHandoffError(
            "media_handoff_contract_invalid", "media handoff request must resolve to one JSON object", status=400
        )
    if command == "create":
        return store.create(args.project_id, request, actor_id="requester:local-cli")
    if command == "receipt":
        return store.append_receipt(
            args.project_id, args.handoff_id, request, actor_id="requester:local-cli"
        )
    if command == "cancel":
        return store.request_cancel(
            args.project_id, args.handoff_id, request, actor_id="requester:local-cli"
        )
    if command == "rollback":
        return store.rollback(
            args.project_id, args.handoff_id, request, actor_id="requester:local-cli"
        )
    raise MediaHandoffError(
        "media_handoff_route_unknown", "unknown media handoff command", status=400
    )


__all__ = ["add_media_handoff_parser", "execute_media_handoff_command"]
