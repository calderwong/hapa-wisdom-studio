from __future__ import annotations

import argparse
from typing import Any, Callable

from .db import Database
from .storyboard_workbench import (
    StoryboardWorkbenchError,
    StoryboardWorkbenchStore,
)


def add_storyboard_workbench_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "storyboard-workbench",
        help="Append and recover proposal-only Storyboard edit, split, and merge commands",
    )
    subcommands = parser.add_subparsers(
        dest="storyboard_workbench_command",
        required=True,
    )
    template = subcommands.add_parser("template")
    template.add_argument("project_id")
    listing = subcommands.add_parser("list")
    listing.add_argument("project_id")
    submit = subcommands.add_parser("submit")
    submit.add_argument("project_id")
    submit.add_argument("request", help="Closed workbench command JSON string or path")
    show = subcommands.add_parser("show")
    show.add_argument("project_id")
    show.add_argument("command_id")
    replay = subcommands.add_parser("replay")
    replay.add_argument("project_id")
    replay.add_argument("command_id")
    recover = subcommands.add_parser("recover")
    recover.add_argument("project_id")


def execute_storyboard_workbench_command(
    db: Database,
    args: argparse.Namespace,
    load_json_arg: Callable[..., Any],
) -> dict[str, Any]:
    store = StoryboardWorkbenchStore(db)
    command = args.storyboard_workbench_command
    if command == "template":
        return store.template(args.project_id)
    if command == "list":
        return store.list(args.project_id)
    if command == "submit":
        request = load_json_arg(args.request)
        if not isinstance(request, dict):
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "workbench submit requires one closed command JSON object",
                status=400,
            )
        return store.submit(
            args.project_id,
            request,
            actor_id="requester:local-cli",
        )
    if command == "show":
        return store.get(args.project_id, args.command_id)
    if command == "replay":
        return store.replay(args.project_id, args.command_id)
    if command == "recover":
        return store.recover(args.project_id)
    raise StoryboardWorkbenchError(
        "storyboard_workbench_route_unknown",
        "unknown Storyboard Workbench command",
        status=400,
    )


__all__ = [
    "add_storyboard_workbench_parser",
    "execute_storyboard_workbench_command",
]
