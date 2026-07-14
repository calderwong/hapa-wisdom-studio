from __future__ import annotations

import argparse
from typing import Any

from .avatar_council_recovery import (
    RETRY_REQUEST_SCHEMA_VERSION,
    AvatarCouncilRecoveryStore,
)
from .avatar_councils import AvatarCouncilError
from .avatar_councils import AvatarCouncilStore
from .db import Database


def add_avatar_council_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "avatar-council",
        help="Inspect and seal one-to-three independently executed Avatar seats",
    )
    subcommands = parser.add_subparsers(dest="avatar_council_command", required=True)
    listing = subcommands.add_parser("list")
    listing.add_argument("--project-id")
    listing.add_argument("--limit", type=int, default=100)
    create = subcommands.add_parser("create")
    create.add_argument("job_ids", nargs="+")
    show = subcommands.add_parser("show")
    show.add_argument("council_id")
    seal = subcommands.add_parser("seal")
    seal.add_argument("council_id")
    replay = subcommands.add_parser("replay")
    replay.add_argument("council_id")
    recovery = subcommands.add_parser("recovery")
    recovery.add_argument("council_id")
    retry = subcommands.add_parser("retry")
    retry.add_argument("council_id")
    retry.add_argument("--expected-parent-projection-digest", required=True)
    retry.add_argument("--idempotency-key", required=True)
    retry.add_argument(
        "--replacement",
        action="append",
        required=True,
        help="Exact incomplete seat and already-recorded replacement job as SEAT_ID=JOB_ID",
    )
    recovery_replay = subcommands.add_parser("recovery-replay")
    recovery_replay.add_argument("council_id")
    recover = subcommands.add_parser("recover")
    recover.add_argument("council_id")


def _parse_replacements(values: list[str]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for value in values:
        if "=" not in value:
            raise AvatarCouncilError(
                "avatar_council_recovery_contract_invalid",
                "Each --replacement must use SEAT_ID=JOB_ID.",
                status=400,
            )
        seat_id, job_id = value.split("=", 1)
        result.append({"seatId": seat_id, "jobId": job_id})
    return result


def execute_avatar_council_command(
    db: Database,
    args: argparse.Namespace,
) -> dict[str, Any]:
    store = AvatarCouncilStore(db)
    command = args.avatar_council_command
    if command == "list":
        return store.list(project_id=args.project_id, limit=args.limit)
    if command == "create":
        return store.create(args.job_ids, actor_id="requester:local-cli")
    if command == "show":
        return store.get(args.council_id)
    if command == "seal":
        return store.seal(args.council_id, actor_id="requester:local-cli")
    if command == "replay":
        return store.replay(args.council_id)
    recovery = AvatarCouncilRecoveryStore(db, councils=store)
    if command == "recovery":
        return recovery.get(args.council_id)
    if command == "retry":
        return recovery.request_retry(
            args.council_id,
            {
                "schemaVersion": RETRY_REQUEST_SCHEMA_VERSION,
                "idempotencyKey": args.idempotency_key,
                "expectedParentProjectionDigest": args.expected_parent_projection_digest,
                "replacements": _parse_replacements(args.replacement),
            },
            actor_id="requester:local-cli",
        )
    if command == "recovery-replay":
        return recovery.replay(args.council_id)
    return recovery.recover(args.council_id, actor_id="requester:local-cli")


__all__ = ["add_avatar_council_parser", "execute_avatar_council_command"]
