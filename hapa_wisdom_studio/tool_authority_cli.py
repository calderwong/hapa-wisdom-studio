from __future__ import annotations

import argparse
from typing import Any

from .db import Database
from .tool_authority import ToolAuthorityError, ToolAuthorityStore, tool_authority_policy
from .tool_authority_surfaces import handle_tool_authority_get


def add_tool_authority_parser(commands: argparse._SubParsersAction) -> None:
    authority = commands.add_parser(
        "tool-authority",
        help="Inspect the fail-closed Tool Authority policy and body-free audit ledger",
    )
    authority.add_argument(
        "--actor-id",
        default="requester:local-cli",
        help="Authenticated local requester recorded for read-authority audit",
    )
    sub = authority.add_subparsers(dest="tool_authority_command", required=True)
    sub.add_parser("policy", help="Show the closed role/action/scope policy")

    listing = sub.add_parser("list", help="List project-scoped authority decisions")
    listing.add_argument("project_id")
    listing.add_argument("--actor")
    listing.add_argument("--role")
    listing.add_argument("--action")
    listing.add_argument("--decision", choices=["allow", "deny"])
    listing.add_argument("--limit", type=int, default=100)

    show = sub.add_parser("show", help="Inspect one body-free audit record")
    show.add_argument("project_id")
    show.add_argument("record_id")

    replay = sub.add_parser("replay", help="Verify one record and its hash-chain parent")
    replay.add_argument("project_id")
    replay.add_argument("record_id")

    recover = sub.add_parser("recover", help="Audit project records without rewriting history")
    recover.add_argument("project_id")


def execute_tool_authority_command(args: argparse.Namespace, db: Database) -> dict[str, Any]:
    store = ToolAuthorityStore(db)
    command = args.tool_authority_command
    actor_id = args.actor_id
    if command == "policy":
        result = handle_tool_authority_get(
            store,
            "/v1/tool-authority/policy",
            {},
            actor_id=actor_id,
        )
    elif command == "list":
        query: dict[str, list[str]] = {"limit": [str(args.limit)]}
        if args.actor:
            query["actorId"] = [args.actor]
        if args.role:
            query["role"] = [args.role]
        if args.action:
            query["action"] = [args.action]
        if args.decision:
            query["decision"] = [args.decision]
        result = handle_tool_authority_get(
            store,
            f"/v1/projects/{args.project_id}/tool-authority/audit",
            query,
            actor_id=actor_id,
        )
    elif command == "show":
        result = handle_tool_authority_get(
            store,
            f"/v1/projects/{args.project_id}/tool-authority/audit/{args.record_id}",
            {},
            actor_id=actor_id,
        )
    elif command == "replay":
        result = handle_tool_authority_get(
            store,
            f"/v1/projects/{args.project_id}/tool-authority/audit/{args.record_id}/replay",
            {},
            actor_id=actor_id,
        )
    elif command == "recover":
        result = handle_tool_authority_get(
            store,
            f"/v1/projects/{args.project_id}/tool-authority/audit/recover",
            {},
            actor_id=actor_id,
        )
    else:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid", "unknown Tool Authority CLI command", status=400
        )
    if result is None:
        raise ToolAuthorityError(
            "tool_authority_route_unknown", "Tool Authority CLI route was not resolved", status=404
        )
    return result.document
