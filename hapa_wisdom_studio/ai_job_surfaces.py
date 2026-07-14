from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping

from .ai_job_runtime import AIJobRuntime, prepare_job_action, prepare_job_submission
from .ai_jobs import AIJobError


@dataclass(frozen=True)
class AIJobSurfaceResult:
    status: int
    document: dict[str, Any]


def _parts(path: str) -> list[str]:
    return [urllib.parse.unquote(item) for item in path.strip("/").split("/")]


def _closed_query(
    query: Mapping[str, list[str]],
    allowed: set[str],
    label: str,
) -> dict[str, str]:
    unknown = sorted(set(query) - allowed)
    repeated = sorted(key for key, values in query.items() if len(values) != 1)
    if unknown or repeated:
        raise AIJobError(
            "ai_job_contract_invalid",
            f"{label} query is not closed",
            status=400,
            details={"unsupportedFields": unknown, "repeatedFields": repeated},
        )
    return {key: values[0] for key, values in query.items()}


def _scoped_job(
    runtime: AIJobRuntime,
    project_id: str,
    job_id: str,
    *,
    include_events: bool = False,
) -> dict[str, Any]:
    job = runtime.get(job_id, include_events=include_events)
    if job["projectId"] != project_id:
        raise AIJobError("ai_job_missing", "AI job does not exist in this project", status=404)
    return job


def handle_ai_job_get(
    runtime: AIJobRuntime,
    path: str,
    query: Mapping[str, list[str]],
) -> AIJobSurfaceResult | None:
    parts = _parts(path)
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "ai-jobs":
        return None
    project_id = parts[2]
    if len(parts) == 4:
        values = _closed_query(query, {"state", "kind"}, "AI job list")
        return AIJobSurfaceResult(
            200,
            runtime.list(project_id, state=values.get("state"), kind=values.get("kind")),
        )
    job_id = parts[4]
    if len(parts) == 5:
        values = _closed_query(query, {"events"}, "AI job inspection")
        event_flag = values.get("events", "0").lower()
        if event_flag not in {"0", "1", "false", "true", "no", "yes"}:
            raise AIJobError(
                "ai_job_contract_invalid", "events must be a boolean query flag", status=400
            )
        return AIJobSurfaceResult(
            200,
            _scoped_job(
                runtime,
                project_id,
                job_id,
                include_events=event_flag in {"1", "true", "yes"},
            ),
        )
    if len(parts) == 6 and parts[5] == "wait":
        values = _closed_query(query, {"timeout"}, "AI job wait")
        try:
            timeout = float(values.get("timeout", "30"))
        except ValueError as error:
            raise AIJobError(
                "ai_job_contract_invalid", "wait timeout must be numeric", status=400
            ) from error
        _scoped_job(runtime, project_id, job_id)
        return AIJobSurfaceResult(200, runtime.wait(job_id, timeout_seconds=timeout))
    if len(parts) == 6 and parts[5] == "replay":
        _closed_query(query, set(), "AI job replay")
        _scoped_job(runtime, project_id, job_id)
        return AIJobSurfaceResult(200, runtime.replay(job_id))
    raise AIJobError("ai_job_route_unknown", "AI job read route does not exist", status=404)


def handle_ai_job_post(
    runtime: AIJobRuntime,
    path: str,
    query: Mapping[str, list[str]],
    body: Mapping[str, Any],
    *,
    actor_id: str,
) -> AIJobSurfaceResult | None:
    parts = _parts(path)
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "ai-jobs":
        return None
    _closed_query(query, set(), "AI job mutation")
    project_id = parts[2]
    if len(parts) == 4:
        request = prepare_job_submission(project_id, body)
        result = runtime.submit(request, actor_id=actor_id)
        return AIJobSurfaceResult(202, result)
    if len(parts) == 5 and parts[4] == "recover":
        if body:
            raise AIJobError(
                "ai_job_contract_invalid", "AI job recovery requires an empty body", status=400
            )
        return AIJobSurfaceResult(200, runtime.recover(project_id))
    if len(parts) == 6 and parts[5] in {"cancel", "resume"}:
        job_id = parts[4]
        _scoped_job(runtime, project_id, job_id)
        action = parts[5]
        request = prepare_job_action(action, body)
        result = (
            runtime.cancel(job_id, request, actor_id=actor_id)
            if action == "cancel"
            else runtime.resume(job_id, request, actor_id=actor_id)
        )
        return AIJobSurfaceResult(202 if action == "resume" else 200, result)
    raise AIJobError("ai_job_route_unknown", "AI job mutation route does not exist", status=404)
