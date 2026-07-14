from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .analysis import WisdomEngine
from .db import Database
from .mode_orchestrator import (
    MODES,
    ModeOrchestrationError,
    ModeOrchestrator,
    StudioModeBackend,
    prepare_mode_command,
)
from .providers import ProviderRegistry


def _json_argument(value: str) -> Any:
    stripped = value.lstrip()
    if stripped.startswith(("{", "[")):
        return json.loads(value)
    path = Path(value).expanduser()
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(value)


def add_mode_parser(commands: argparse._SubParsersAction) -> None:
    mode = commands.add_parser(
        "mode",
        help="Run one strict Evaluate, Recommend, Enhance, Storyboard, Generate, or Update contract",
    )
    sub = mode.add_subparsers(dest="mode_command", required=True)

    run = sub.add_parser("run", help="Execute one closed mode command and append its receipt")
    run.add_argument("project_id")
    run.add_argument("mode", choices=MODES)
    run.add_argument("idempotency_key")
    run.add_argument("input", help="Mode-specific input JSON object or JSON file")
    run.add_argument("--run-id")
    run.add_argument(
        "--verify-provider",
        action="store_true",
        help="Run the selected provider's canaries before a provider-backed mode",
    )

    listing = sub.add_parser("list", help="List immutable mode receipts")
    listing.add_argument("project_id")
    listing.add_argument("--mode", dest="mode_filter", choices=MODES)

    show = sub.add_parser("show", help="Inspect one immutable mode receipt")
    show.add_argument("project_id")
    show.add_argument("run_id")

    replay = sub.add_parser("replay", help="Verify one mode receipt without mutation")
    replay.add_argument("project_id")
    replay.add_argument("run_id")

    recover = sub.add_parser("recover", help="Audit all mode receipts without rewriting history")
    recover.add_argument("project_id")


def execute_mode_command(
    args: argparse.Namespace,
    db: Database,
    providers: ProviderRegistry,
    *,
    engine: WisdomEngine | None = None,
) -> dict[str, Any]:
    service = ModeOrchestrator(
        db,
        StudioModeBackend(db, providers, engine=engine),
    )
    command = args.mode_command
    if command == "run":
        try:
            mode_input = _json_argument(args.input)
        except (OSError, json.JSONDecodeError) as error:
            raise ModeOrchestrationError(
                "mode_contract_invalid",
                "mode input must resolve to one JSON object",
                status=400,
            ) from error
        if not isinstance(mode_input, dict):
            raise ModeOrchestrationError(
                "mode_contract_invalid", "mode input must be one JSON object", status=400
            )
        if args.verify_provider:
            if args.mode in {"recommend", "update"}:
                raise ModeOrchestrationError(
                    "mode_provider_not_applicable",
                    f"{args.mode.title()} does not invoke a provider",
                    status=400,
                )
            selection = providers.selection()
            if not selection:
                raise ModeOrchestrationError(
                    "mode_provider_unverified",
                    "Select a provider and model before using --verify-provider",
                )
            providers.probe(
                selection["providerId"],
                depth="canary",
                model_id=selection["modelId"],
            )
        request: dict[str, Any] = {
            "mode": args.mode,
            "idempotencyKey": args.idempotency_key,
            "input": mode_input,
        }
        if args.run_id:
            request["runId"] = args.run_id
        return service.execute(
            prepare_mode_command(args.project_id, request),
            actor_id="requester:cli",
        )
    if command == "list":
        return service.list(args.project_id, mode=args.mode_filter)
    if command == "show":
        item = service.get(args.project_id, args.run_id)
        if item is None:
            raise ModeOrchestrationError(
                "mode_run_unknown", "mode run was not found", status=404
            )
        return item
    if command == "replay":
        return service.replay(args.project_id, args.run_id)
    if command == "recover":
        return service.recover(args.project_id)
    raise ModeOrchestrationError(
        "mode_contract_invalid", "unknown mode CLI command", status=400
    )
