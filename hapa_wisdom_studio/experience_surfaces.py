from __future__ import annotations

import re
from typing import Any, Mapping

from .db import Database
from .experience_store import (
    ExperienceIntegrityError,
    ExperienceStore,
    validate_append_request,
)


EXPERIENCE_HUMAN_ACTOR = "human:authenticated-operator"
OPAQUE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,499}$")


def assert_experience_scope(db: Database, project_id: str, card_id: str) -> None:
    """Validate the public project/Card scope without disclosing other scopes."""

    if db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
        raise ExperienceIntegrityError(
            "experience_project_unknown",
            "Experience project does not exist",
            status=404,
        )
    if db.one("SELECT id FROM cards WHERE id=?", (card_id,)) is None:
        raise ExperienceIntegrityError(
            "experience_card_unknown",
            "Experience Card does not exist",
            status=404,
        )


def scoped_experience_event(
    store: ExperienceStore,
    project_id: str,
    card_id: str,
    event_id: str,
) -> dict[str, Any]:
    indexed = store.db.one(
        "SELECT project_id,card_id FROM card_experiences WHERE id=?",
        (event_id,),
    )
    if indexed is None or (
        indexed["project_id"] != project_id or indexed["card_id"] != card_id
    ):
        raise ExperienceIntegrityError(
            "experience_event_unknown",
            "Experience event does not belong to this project/Card scope",
            status=404,
        )
    event = store.get(event_id)
    if event is None:  # pragma: no cover - the indexed row was read immediately above.
        raise ExperienceIntegrityError(
            "experience_event_unknown",
            "Experience event does not belong to this project/Card scope",
            status=404,
        )
    return event


def validate_human_experience_request(
    value: Mapping[str, Any],
    project_id: str,
    card_id: str,
    *,
    operation: str,
    target_event_id: str | None = None,
) -> dict[str, Any]:
    """Validate an exact store request and bind its actor to local auth truth."""

    request = validate_append_request(value)
    if request["projectId"] != project_id or request["cardId"] != card_id:
        raise ExperienceIntegrityError(
            "experience_scope_mismatch",
            "Experience request projectId/cardId must exactly match the route scope",
            status=409,
        )
    actor = request["provenance"]["actor"]
    if (
        actor["actorId"] != EXPERIENCE_HUMAN_ACTOR
        or actor["actorType"] != "human"
        or actor["providerId"] is not None
        or actor["modelId"] is not None
    ):
        raise ExperienceIntegrityError(
            "experience_actor_truth_mismatch",
            "Public Experience mutations require the authenticated human operator; provider, model, and Avatar participation cannot be asserted here",
            status=403,
        )
    identifier_values = {
        "idempotencyKey": request["idempotencyKey"],
        "provenance.actor.avatarRole": actor["avatarRole"],
        "provenance.source.sourceId": request["provenance"]["source"]["sourceId"],
        "provenance.source.manuscriptVersionId": request["provenance"]["source"]["manuscriptVersionId"],
        "provenance.source.unitId": request["provenance"]["source"]["unitId"],
        "provenance.run.runId": request["provenance"]["run"]["runId"],
        "provenance.run.cardRunRecordId": request["provenance"]["run"]["cardRunRecordId"],
        "provenance.proposal.proposalId": request["provenance"]["proposal"]["proposalId"],
        "provenance.proposal.transactionId": request["provenance"]["proposal"]["transactionId"],
        "provenance.decision.decisionId": request["provenance"]["decision"]["decisionId"],
        "provenance.decision.resultingRevisionId": request["provenance"]["decision"]["resultingRevisionId"],
        "eventData.resultingRevisionId": request["eventData"]["resultingRevisionId"],
    }
    identifier_values.update({
        f"evidenceRefs[{index}].referenceId": reference["referenceId"]
        for index, reference in enumerate(request["evidenceRefs"])
    })
    unsafe = [
        path for path, identifier in identifier_values.items()
        if identifier is not None and not OPAQUE_IDENTIFIER.fullmatch(identifier)
    ]
    if unsafe:
        raise ExperienceIntegrityError(
            "experience_raw_manuscript_forbidden",
            "Experience identifier fields accept opaque IDs only; raw prose is forbidden in: "
            + ", ".join(unsafe),
            status=400,
        )
    if operation == "append":
        valid = (
            request["eventType"] not in {"experience-corrected", "experience-superseded"}
            and request["correctsEventId"] is None
            and request["supersedesEventId"] is None
        )
    elif operation == "correct":
        valid = (
            target_event_id is not None
            and request["eventType"] == "experience-corrected"
            and request["correctsEventId"] == target_event_id
            and request["supersedesEventId"] is None
        )
    elif operation == "supersede":
        valid = (
            target_event_id is not None
            and request["eventType"] == "experience-superseded"
            and request["supersedesEventId"] == target_event_id
            and request["correctsEventId"] is None
        )
    else:  # pragma: no cover - callers use a closed operation set.
        valid = False
    if not valid:
        raise ExperienceIntegrityError(
            "experience_operation_mismatch",
            "Experience request type and correction link must exactly match the selected operation",
            status=400,
        )
    return request


def closed_cursor_body(value: Mapping[str, Any], label: str) -> dict[str, Any] | None:
    unknown = sorted(set(value) - {"cursor"})
    if unknown:
        raise ExperienceIntegrityError(
            "experience_input_invalid",
            f"{label} has unsupported fields: {', '.join(unknown)}",
            status=400,
        )
    cursor = value.get("cursor")
    if cursor is not None and not isinstance(cursor, dict):
        raise ExperienceIntegrityError(
            "experience_input_invalid",
            f"{label}.cursor must be an object or null",
            status=400,
        )
    return cursor


__all__ = [
    "EXPERIENCE_HUMAN_ACTOR",
    "assert_experience_scope",
    "closed_cursor_body",
    "scoped_experience_event",
    "validate_human_experience_request",
]
