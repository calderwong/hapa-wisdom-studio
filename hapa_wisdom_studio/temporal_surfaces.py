from __future__ import annotations

from typing import Any

from .temporal_model import TemporalModelError, TemporalModelStore


def _not_found(identifier: str) -> TemporalModelError:
    return TemporalModelError(
        "temporal_model_unknown",
        "temporal model, revision, or ticket does not exist in this project",
        status=404,
        details={"identifier": identifier},
    )


def scoped_temporal_model(
    store: TemporalModelStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.get(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error


def scoped_temporal_history(
    store: TemporalModelStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.history(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error


def scoped_temporal_tickets(
    store: TemporalModelStore,
    project_id: str,
    model_id: str,
    *,
    revision_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    try:
        return store.list_tickets(
            project_id,
            model_id,
            revision_id=revision_id,
            status=status,
        )
    except KeyError as error:
        identifier = revision_id or model_id
        raise _not_found(identifier) from error


def scoped_temporal_replay(
    store: TemporalModelStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.replay(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error
