from __future__ import annotations

from typing import Any, Mapping

from .blind_evaluation import BlindEvaluationError, BlindEvaluationStore


def _closed(value: Any, fields: set[str], label: str = "request") -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return dict(value)


def assert_blind_project(store: BlindEvaluationStore, project_id: str) -> None:
    if not store.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
        raise BlindEvaluationError(
            "blind_evaluation_project_missing",
            "project does not exist",
            status=404,
        )


def scoped_reader_profile(
    store: BlindEvaluationStore,
    project_id: str,
    profile_id: str,
    *,
    include_history: bool = True,
) -> dict[str, Any]:
    assert_blind_project(store, project_id)
    profile = store.get_profile(
        project_id,
        profile_id,
        include_history=include_history,
    )
    if profile is None:
        raise BlindEvaluationError(
            "blind_evaluation_profile_missing",
            "reader profile does not belong to the project",
            status=404,
        )
    return profile


def scoped_blind_session(
    store: BlindEvaluationStore,
    project_id: str,
    session_id: str,
) -> dict[str, Any]:
    assert_blind_project(store, project_id)
    owner = store.db.one(
        "SELECT project_id FROM blind_evaluation_sessions WHERE id=?",
        (session_id,),
    )
    if owner is None or owner["project_id"] != project_id:
        raise BlindEvaluationError(
            "blind_evaluation_session_missing",
            "blind evaluation session does not belong to the project",
            status=404,
        )
    session = store.get_session(session_id)
    if session is None:
        raise BlindEvaluationError(
            "blind_evaluation_session_missing",
            "blind evaluation session does not belong to the project",
            status=404,
        )
    return session


def scoped_blind_packet(
    store: BlindEvaluationStore,
    project_id: str,
    session_id: str,
) -> dict[str, Any]:
    scoped_blind_session(store, project_id, session_id)
    return store.get_packet(session_id)


def scoped_blind_replay(
    store: BlindEvaluationStore,
    project_id: str,
    session_id: str,
) -> dict[str, Any]:
    scoped_blind_session(store, project_id, session_id)
    return store.replay(session_id)


def list_reader_profiles(
    store: BlindEvaluationStore,
    project_id: str,
) -> dict[str, Any]:
    assert_blind_project(store, project_id)
    items = store.list_profiles(project_id)
    return {"projectId": project_id, "items": items, "count": len(items)}


def list_blind_sessions(
    store: BlindEvaluationStore,
    project_id: str,
) -> dict[str, Any]:
    assert_blind_project(store, project_id)
    items = store.list_sessions(project_id)
    return {"projectId": project_id, "items": items, "count": len(items)}


def create_reader_profile_from_request(
    store: BlindEvaluationStore,
    project_id: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    request = _closed(body, {"profile", "reason", "actorId"})
    assert_blind_project(store, project_id)
    return store.create_profile(
        project_id,
        request["profile"],
        reason=request["reason"],
        actor_id=request["actorId"],
    )


def revise_reader_profile_from_request(
    store: BlindEvaluationStore,
    project_id: str,
    profile_id: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    request = _closed(
        body,
        {"expectedParentRevisionId", "profile", "reason", "actorId"},
    )
    scoped_reader_profile(store, project_id, profile_id, include_history=False)
    return store.revise_profile(
        project_id,
        profile_id,
        request["expectedParentRevisionId"],
        request["profile"],
        reason=request["reason"],
        actor_id=request["actorId"],
    )


def create_blind_session_from_request(
    store: BlindEvaluationStore,
    project_id: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    request = _closed(
        body,
        {
            "baselineVersionId",
            "candidateVersionId",
            "audienceProfileRevisionId",
            "scope",
            "actorId",
        },
    )
    assert_blind_project(store, project_id)
    return store.create_session(
        project_id,
        request["baselineVersionId"],
        request["candidateVersionId"],
        request["audienceProfileRevisionId"],
        scope=request["scope"],
        actor_id=request["actorId"],
    )


def submit_blind_result_from_request(
    store: BlindEvaluationStore,
    session_id: str,
    body: Mapping[str, Any],
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    request = _closed(
        body,
        {
            "role",
            "participant",
            "preferredSample",
            "confidence",
            "assessments",
            "rationale",
            "tradeoffs",
            "evidence",
        },
    )
    if project_id is not None:
        scoped_blind_session(store, project_id, session_id)
    return store.submit_result(
        session_id,
        role=request["role"],
        participant=request["participant"],
        preferred_sample=request["preferredSample"],
        confidence=request["confidence"],
        assessments=request["assessments"],
        rationale=request["rationale"],
        tradeoffs=request["tradeoffs"],
        evidence=request["evidence"],
    )


def seal_blind_session_from_request(
    store: BlindEvaluationStore,
    session_id: str,
    body: Mapping[str, Any],
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    request = _closed(body, {"actorId"})
    if project_id is not None:
        scoped_blind_session(store, project_id, session_id)
    return store.seal(session_id, actor_id=request["actorId"])
