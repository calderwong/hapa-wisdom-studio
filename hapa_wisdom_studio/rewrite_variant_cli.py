from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .artifact_store import ContentArtifactStore
from .branch_diff import BranchDiffStore
from .db import Database
from .patch_preview import PatchPreviewStore
from .providers import ProviderRegistry
from .rewrite_review import build_rewrite_review_service
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore
from .writer_generation import WriterGenerationStore


def _json_argument(value: str) -> Any:
    stripped = value.lstrip()
    if stripped.startswith(("{", "[")):
        return json.loads(value)
    path = Path(value).expanduser()
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return json.loads(value)


def add_rewrite_variant_parser(commands: argparse._SubParsersAction) -> None:
    rewrite = commands.add_parser(
        "rewrite-variant",
        help="Keep Writer prose alternatives as editable, append-only, proposal-only branch patches",
    )
    sub = rewrite.add_subparsers(dest="rewrite_variant_command", required=True)

    template = sub.add_parser(
        "template", help="List sealed Writer variants available for exact capture"
    )
    template.add_argument("project_id")

    capture = sub.add_parser(
        "capture", help="Capture one exact Writer variant without moving the manuscript head"
    )
    capture.add_argument("project_id")
    capture.add_argument("request", help="Closed capture request JSON object or JSON file")

    listing = sub.add_parser("list", help="List append-only rewrite proposal histories")
    listing.add_argument("project_id")

    show = sub.add_parser("show", help="Inspect one proposal history or exact revision")
    show.add_argument("project_id")
    show.add_argument("rewrite_variant_id")
    show.add_argument("--revision", dest="revision_id")

    review = sub.add_parser(
        "review",
        help="Assemble one trusted read-only rewrite review without accepting or applying it",
    )
    review.add_argument("project_id")
    review.add_argument("rewrite_variant_id")
    review.add_argument("--revision", dest="revision_id")

    revise = sub.add_parser(
        "revise", help="Append an exact-span edit or explicit rollback proposal"
    )
    revise.add_argument("project_id")
    revise.add_argument("rewrite_variant_id")
    revise.add_argument("request", help="Closed revision request JSON object or JSON file")

    replay = sub.add_parser("replay", help="Replay lineage and peer branches without repair")
    replay.add_argument("project_id")
    replay.add_argument("rewrite_variant_id")

    recover = sub.add_parser(
        "recover", help="Audit invalid, stale, and orphaned proposal materializations"
    )
    recover.add_argument("project_id")


def build_rewrite_variant_store(
    db: Database,
    providers: ProviderRegistry,
) -> RewriteVariantStore:
    artifacts = ContentArtifactStore(db)
    branches = BranchDiffStore(db, artifacts)
    writer = WriterGenerationStore(
        db,
        providers,
        artifact_store=artifacts,
        branch_store=branches,
        preview_store=PatchPreviewStore(db, branches),
    )
    return RewriteVariantStore(
        db,
        writer,
        artifact_store=artifacts,
        branch_store=branches,
    )


def execute_rewrite_variant_command(
    args: argparse.Namespace,
    db: Database,
    providers: ProviderRegistry,
) -> dict[str, Any]:
    command = args.rewrite_variant_command
    if command == "review":
        return build_rewrite_review_service(db, providers).get(
            args.project_id,
            args.rewrite_variant_id,
            revision_id=args.revision_id,
        )
    store = build_rewrite_variant_store(db, providers)
    if command == "template":
        return store.template(args.project_id)
    if command in {"capture", "revise"}:
        try:
            request = _json_argument(args.request)
        except (OSError, json.JSONDecodeError) as error:
            raise RewriteVariantError(
                "rewrite_variant_contract_invalid",
                "rewrite variant request must resolve to one JSON object",
                status=400,
            ) from error
        if not isinstance(request, dict):
            raise RewriteVariantError(
                "rewrite_variant_contract_invalid",
                "rewrite variant request must resolve to one JSON object",
                status=400,
            )
        if "actorId" in request:
            raise RewriteVariantError(
                "rewrite_variant_actor_truth_invalid",
                "rewrite variant actor identity comes from local CLI authority",
                status=403,
            )
        if command == "capture":
            return store.capture(
                args.project_id, request, actor_id="requester:cli"
            )
        return store.revise(
            args.project_id,
            args.rewrite_variant_id,
            request,
            actor_id="requester:cli",
        )
    if command == "list":
        return store.list(args.project_id)
    if command == "show":
        if args.revision_id:
            result = store.get_revision(
                args.project_id, args.rewrite_variant_id, args.revision_id
            )
            label = "rewrite variant revision"
            code = "rewrite_variant_revision_unknown"
        else:
            result = store.get(args.project_id, args.rewrite_variant_id)
            label = "rewrite variant"
            code = "rewrite_variant_unknown"
        if result is None:
            raise RewriteVariantError(code, f"{label} was not found", status=404)
        return result
    if command == "replay":
        return store.replay(args.project_id, args.rewrite_variant_id)
    if command == "recover":
        return store.recover(args.project_id)
    raise RewriteVariantError(
        "rewrite_variant_contract_invalid",
        "unknown rewrite variant CLI command",
        status=400,
    )
