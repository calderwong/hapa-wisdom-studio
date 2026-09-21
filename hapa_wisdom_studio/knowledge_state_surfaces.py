from __future__ import annotations

from typing import Any

from .knowledge_belief_state import KnowledgeBeliefStateStore, KnowledgeStateError


def _not_found(identifier: str) -> KnowledgeStateError:
    return KnowledgeStateError(
        "knowledge_state_model_unknown",
        "knowledge-state model, revision, or ticket does not exist in this project",
        status=404,
        details={"identifier": identifier},
    )


def scoped_knowledge_model(
    store: KnowledgeBeliefStateStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.get(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error


def scoped_knowledge_history(
    store: KnowledgeBeliefStateStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.history(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error


def scoped_knowledge_tickets(
    store: KnowledgeBeliefStateStore,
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
        raise _not_found(revision_id or model_id) from error


def scoped_knowledge_state(
    store: KnowledgeBeliefStateStore,
    project_id: str,
    model_id: str,
    *,
    revision_id: str,
    event_id: str | None = None,
    occurrence_id: str | None = None,
    hierarchy_unit_id: str | None = None,
    perspective_kind: str | None = None,
    perspective_id: str | None = None,
    identity_binding_id: str | None = None,
) -> dict[str, Any]:
    try:
        return store.state_at(
            project_id,
            model_id,
            revision_id,
            event_id=event_id,
            occurrence_id=occurrence_id,
            hierarchy_unit_id=hierarchy_unit_id,
            perspective_kind=perspective_kind,
            perspective_id=perspective_id,
            identity_binding_id=identity_binding_id,
        )
    except KeyError as error:
        raise _not_found(revision_id) from error


def scoped_dramatic_irony(
    store: KnowledgeBeliefStateStore,
    project_id: str,
    model_id: str,
    *,
    revision_id: str,
    reader_perspective_id: str,
    focalizer_perspective_id: str,
    occurrence_id: str | None = None,
    hierarchy_unit_id: str | None = None,
) -> dict[str, Any]:
    try:
        return store.dramatic_irony(
            project_id,
            model_id,
            revision_id,
            reader_perspective_id=reader_perspective_id,
            focalizer_perspective_id=focalizer_perspective_id,
            occurrence_id=occurrence_id,
            hierarchy_unit_id=hierarchy_unit_id,
        )
    except KeyError as error:
        raise _not_found(revision_id) from error


def scoped_knowledge_replay(
    store: KnowledgeBeliefStateStore,
    project_id: str,
    model_id: str,
) -> dict[str, Any]:
    try:
        return store.replay(project_id, model_id)
    except KeyError as error:
        raise _not_found(model_id) from error
