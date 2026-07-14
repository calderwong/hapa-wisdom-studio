from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping

from .mode_orchestrator import (
    MODES,
    ModeOrchestrationError,
    ModeOrchestrator,
    prepare_mode_command,
)


@dataclass(frozen=True)
class ModeSurfaceResult:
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
        raise ModeOrchestrationError(
            "mode_contract_invalid",
            f"{label} query is not closed",
            status=400,
            details={"unsupportedFields": unknown, "repeatedFields": repeated},
        )
    return {key: values[0] for key, values in query.items()}


def handle_mode_get(
    service: ModeOrchestrator,
    path: str,
    query: Mapping[str, list[str]],
) -> ModeSurfaceResult | None:
    parts = _parts(path)
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "mode-runs":
        return None
    project_id = parts[2]
    if len(parts) == 4:
        values = _closed_query(query, {"mode"}, "mode run list")
        mode = values.get("mode")
        if mode is not None and mode not in MODES:
            raise ModeOrchestrationError(
                "mode_contract_invalid", "mode run list filter is unsupported", status=400
            )
        return ModeSurfaceResult(200, service.list(project_id, mode=mode))
    if len(parts) == 5 and parts[4] == "recover":
        _closed_query(query, set(), "mode recovery")
        return ModeSurfaceResult(200, service.recover(project_id))
    run_id = parts[4]
    if len(parts) == 5:
        _closed_query(query, set(), "mode run inspection")
        item = service.get(project_id, run_id)
        if item is None:
            raise ModeOrchestrationError(
                "mode_run_unknown", "mode run was not found", status=404
            )
        return ModeSurfaceResult(200, item)
    if len(parts) == 6 and parts[5] == "replay":
        _closed_query(query, set(), "mode run replay")
        return ModeSurfaceResult(200, service.replay(project_id, run_id))
    raise ModeOrchestrationError(
        "mode_route_unknown", "mode run read route does not exist", status=404
    )


def handle_mode_post(
    service: ModeOrchestrator,
    path: str,
    query: Mapping[str, list[str]],
    body: Mapping[str, Any],
    *,
    actor_id: str,
) -> ModeSurfaceResult | None:
    parts = _parts(path)
    if len(parts) < 4 or parts[:2] != ["v1", "projects"] or parts[3] != "mode-runs":
        return None
    _closed_query(query, set(), "mode run mutation")
    if len(parts) != 4:
        raise ModeOrchestrationError(
            "mode_route_unknown", "mode run mutation route does not exist", status=404
        )
    command = prepare_mode_command(parts[2], body)
    result = service.execute(command, actor_id=actor_id)
    return ModeSurfaceResult(200 if result["idempotentReplay"] else 201, result)
