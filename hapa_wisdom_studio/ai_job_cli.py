from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .ai_job_handlers import build_default_ai_job_handlers
from .ai_jobs import AIJobError, AIJobOrchestrator, AIJobStore
from .ai_job_runtime import prepare_job_action, prepare_job_submission
from .db import Database, new_id
from .providers import ProviderRegistry


def add_ai_job_parser(commands: argparse._SubParsersAction) -> None:
    jobs = commands.add_parser(
        "ai-job",
        help="Run and inspect restart-safe semantic, Card, storyboard, and rewrite jobs",
    )
    sub = jobs.add_subparsers(dest="ai_job_command", required=True)

    submit = sub.add_parser("submit")
    submit.add_argument("project_id")
    submit.add_argument(
        "kind",
        choices=[
            "semantic-distillation",
            "card-answers",
            "card-council",
            "storyboard-generation",
            "rewrite-generation",
        ],
    )
    submit.add_argument("input", help="Closed job input JSON string or path")
    submit.add_argument("--idempotency-key", required=True)
    submit.add_argument("--job-id")
    submit.add_argument(
        "--queue-only",
        action="store_true",
        help="Persist the queued job without running a worker in this CLI process",
    )

    listing = sub.add_parser("list")
    listing.add_argument("project_id")
    listing.add_argument(
        "--state",
        choices=["queued", "running", "partial", "failed", "completed", "cancelled", "retry"],
    )
    listing.add_argument(
        "--kind",
        choices=[
            "semantic-distillation",
            "card-answers",
            "card-council",
            "storyboard-generation",
            "rewrite-generation",
        ],
    )

    show = sub.add_parser("show")
    show.add_argument("project_id")
    show.add_argument("job_id")
    show.add_argument("--events", action="store_true")

    wait = sub.add_parser("wait")
    wait.add_argument("project_id")
    wait.add_argument("job_id")
    wait.add_argument("--timeout", type=float, default=30.0)

    cancel = sub.add_parser("cancel")
    cancel.add_argument("project_id")
    cancel.add_argument("job_id")
    cancel.add_argument("--reason", required=True)
    cancel.add_argument("--idempotency-key", default=None)

    resume = sub.add_parser("resume")
    resume.add_argument("project_id")
    resume.add_argument("job_id")
    resume.add_argument("--reason", required=True)
    resume.add_argument("--idempotency-key", default=None)
    resume.add_argument("--queue-only", action="store_true")

    replay = sub.add_parser("replay")
    replay.add_argument("project_id")
    replay.add_argument("job_id")

    recover = sub.add_parser("recover")
    recover.add_argument("project_id")


def _load_json(value: str) -> dict[str, Any]:
    stripped = value.lstrip()
    if stripped.startswith("{"):
        result = json.loads(value)
    else:
        path = Path(value).expanduser()
        result = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else json.loads(value)
    if not isinstance(result, dict):
        raise AIJobError("ai_job_input_invalid", "AI job input must be one JSON object", status=400)
    return result


def _scoped(store: AIJobStore, project_id: str, job_id: str, *, events: bool = False) -> dict[str, Any]:
    job = store.get(job_id, include_events=events)
    if job["projectId"] != project_id:
        raise AIJobError("ai_job_missing", "AI job does not exist in this project", status=404)
    return job


def execute_ai_job_command(
    args: argparse.Namespace,
    db: Database,
    providers: ProviderRegistry,
) -> dict[str, Any]:
    store = AIJobStore(db)
    command = args.ai_job_command
    if command == "submit":
        request = prepare_job_submission(
            args.project_id,
            {
                "jobId": args.job_id,
                "kind": args.kind,
                "idempotencyKey": args.idempotency_key,
                "input": _load_json(args.input),
            },
        )
        orchestrator = AIJobOrchestrator(db, build_default_ai_job_handlers(db, providers))
        submission = orchestrator.submit(request, actor_id="requester:cli")
        if args.queue_only or submission["job"]["state"] not in {"queued", "retry"}:
            return submission
        return {
            **submission,
            "job": orchestrator.run(submission["job"]["jobId"]),
            "workerMode": "foreground-cli",
        }
    if command == "list":
        return store.list(args.project_id, state=args.state, kind=args.kind)
    if command == "show":
        return _scoped(store, args.project_id, args.job_id, events=args.events)
    if command == "wait":
        _scoped(store, args.project_id, args.job_id)
        return AIJobOrchestrator(db, {}).wait(args.job_id, timeout_seconds=args.timeout)
    if command == "cancel":
        _scoped(store, args.project_id, args.job_id)
        request = prepare_job_action(
            "cancel",
            {
                "idempotencyKey": args.idempotency_key or new_id("ai-job-cancel"),
                "reason": args.reason,
            },
        )
        return store.cancel(args.job_id, request, actor_id="requester:cli")
    if command == "resume":
        _scoped(store, args.project_id, args.job_id)
        request = prepare_job_action(
            "resume",
            {
                "idempotencyKey": args.idempotency_key or new_id("ai-job-resume"),
                "reason": args.reason,
            },
        )
        result = store.resume(args.job_id, request, actor_id="requester:cli")
        if args.queue_only:
            return result
        orchestrator = AIJobOrchestrator(db, build_default_ai_job_handlers(db, providers))
        return {
            **result,
            "job": orchestrator.run(args.job_id),
            "workerMode": "foreground-cli",
        }
    if command == "replay":
        _scoped(store, args.project_id, args.job_id)
        return store.replay(args.job_id)
    if command == "recover":
        return store.recover_interrupted(project_id=args.project_id, actor_id="system:ai-job-cli-recovery")
    raise AIJobError("ai_job_contract_invalid", "unknown AI job CLI command", status=400)
