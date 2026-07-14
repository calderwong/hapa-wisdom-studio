from __future__ import annotations

import copy
from typing import Any, Mapping

from .db import Database
from .evidence_anchor_rebase import EvidenceAnchorError, EvidenceAnchorRebaseStore


EVIDENCE_ANCHOR_SYSTEM_ACTOR = "system:evidence-anchor"
EVIDENCE_REBASE_SYSTEM_ACTOR = "system:evidence-anchor-rebase"
EVIDENCE_REVIEW_HUMAN_ACTOR = "human:authenticated-operator"

CREATE_FIELDS = {
    "anchorId",
    "anchorKey",
    "ownerType",
    "ownerId",
    "ownerRevisionId",
    "manuscriptVersionId",
    "expectedManuscriptDigest",
    "hierarchyUnitId",
    "expectedUnitDigest",
    "sourceSnapshotReferenceId",
    "expectedSnapshotDigest",
    "manuscriptStartOffset",
    "manuscriptEndOffset",
    "quote",
    "expectedQuoteDigest",
}

REBASE_FIELDS = {
    "rebaseId",
    "transitionKind",
    "transitionId",
    "transitionRecordDigest",
    "expectedParentRebaseId",
    "expectedSourceAnchorDigest",
}

REVIEW_FIELDS = {
    "reviewId",
    "decision",
    "expectedRebaseRecordDigest",
    "expectedParentReviewId",
    "selectedCandidateId",
    "correction",
    "rationale",
}


def closed_evidence_request(
    value: Mapping[str, Any],
    fields: set[str],
    label: str,
) -> dict[str, Any]:
    """Require one exact public mutation shape and reject actor assertions."""

    if not isinstance(value, Mapping):
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} must be a JSON object",
            status=400,
        )
    if "actorId" in value:
        raise EvidenceAnchorError(
            "evidence_anchor_actor_spoofed",
            "evidence anchor actor identity is derived from the trusted surface",
            status=403,
        )
    unknown = sorted(set(value) - fields)
    missing = sorted(fields - set(value))
    if unknown or missing:
        issue = (
            "unsupported fields: " + ", ".join(unknown)
            if unknown
            else "missing fields: " + ", ".join(missing)
        )
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            f"{label} has {issue}",
            status=400,
        )
    return copy.deepcopy(dict(value))


def assert_evidence_project(db: Database, project_id: str) -> None:
    if db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
        raise EvidenceAnchorError(
            "evidence_anchor_project_unknown",
            "project does not exist",
            status=404,
        )


def scoped_anchor(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    anchor_id: str,
) -> dict[str, Any]:
    assert_evidence_project(store.db, project_id)
    anchor = store.get_anchor(project_id, anchor_id)
    if anchor is None:
        raise EvidenceAnchorError(
            "evidence_anchor_unknown",
            "anchor does not belong to the project",
            status=404,
        )
    return anchor


def scoped_rebase(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    anchor_id: str,
    rebase_id: str,
) -> dict[str, Any]:
    scoped_anchor(store, project_id, anchor_id)
    rebase = store.get_rebase(project_id, rebase_id)
    if rebase is None or rebase["anchorId"] != anchor_id:
        raise EvidenceAnchorError(
            "evidence_anchor_rebase_unknown",
            "anchor rebase does not belong to the project",
            status=404,
        )
    return rebase


def scoped_review(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    anchor_id: str,
    rebase_id: str,
    review_id: str,
) -> dict[str, Any]:
    scoped_rebase(store, project_id, anchor_id, rebase_id)
    review = store.get_review(project_id, review_id)
    if (
        review is None
        or review["anchorId"] != anchor_id
        or review["rebaseId"] != rebase_id
    ):
        raise EvidenceAnchorError(
            "evidence_anchor_review_unknown",
            "evidence anchor review does not belong to the project rebase",
            status=404,
        )
    return review


def _quote_redacted(value: Any) -> Any:
    """Return a digest-preserving public projection without quote text."""

    if isinstance(value, list):
        return [_quote_redacted(item) for item in value]
    if not isinstance(value, Mapping):
        return copy.deepcopy(value)
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key == "quote":
            if isinstance(item, Mapping):
                result[key] = {
                    nested_key: _quote_redacted(nested_value)
                    for nested_key, nested_value in item.items()
                    if nested_key != "text"
                }
                result[key]["contentInline"] = False
            else:
                # Correction records already carry expectedQuoteDigest beside
                # this field. Keep the closed field visible but never echo the
                # submitted source text outside anchor create/get.
                result[key] = None
            continue
        result[key] = _quote_redacted(item)
    return result


def quote_redacted_public_document(value: Mapping[str, Any]) -> dict[str, Any]:
    document = _quote_redacted(value)
    document["contentInline"] = False
    return document


def create_anchor_from_request(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    assert_evidence_project(store.db, project_id)
    request = closed_evidence_request(value, CREATE_FIELDS, "evidence anchor creation")
    return store.create_anchor(
        project_id,
        request["anchorId"],
        request["anchorKey"],
        owner_type=request["ownerType"],
        owner_id=request["ownerId"],
        owner_revision_id=request["ownerRevisionId"],
        manuscript_version_id=request["manuscriptVersionId"],
        expected_manuscript_digest=request["expectedManuscriptDigest"],
        hierarchy_unit_id=request["hierarchyUnitId"],
        expected_unit_digest=request["expectedUnitDigest"],
        source_snapshot_reference_id=request["sourceSnapshotReferenceId"],
        expected_snapshot_digest=request["expectedSnapshotDigest"],
        manuscript_start_offset=request["manuscriptStartOffset"],
        manuscript_end_offset=request["manuscriptEndOffset"],
        quote=request["quote"],
        expected_quote_digest=request["expectedQuoteDigest"],
        actor_id=EVIDENCE_ANCHOR_SYSTEM_ACTOR,
    )


def propose_rebase_from_request(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    anchor_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    scoped_anchor(store, project_id, anchor_id)
    request = closed_evidence_request(value, REBASE_FIELDS, "evidence anchor rebase")
    result = store.propose_rebase(
        project_id,
        anchor_id,
        request["rebaseId"],
        transition_kind=request["transitionKind"],
        transition_id=request["transitionId"],
        transition_record_digest=request["transitionRecordDigest"],
        expected_parent_rebase_id=request["expectedParentRebaseId"],
        expected_source_anchor_digest=request["expectedSourceAnchorDigest"],
        actor_id=EVIDENCE_REBASE_SYSTEM_ACTOR,
    )
    return quote_redacted_public_document(result)


def review_rebase_from_request(
    store: EvidenceAnchorRebaseStore,
    project_id: str,
    anchor_id: str,
    rebase_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    scoped_rebase(store, project_id, anchor_id, rebase_id)
    request = closed_evidence_request(value, REVIEW_FIELDS, "evidence anchor review")
    result = store.review_rebase(
        project_id,
        anchor_id,
        rebase_id,
        request["reviewId"],
        request["decision"],
        expected_rebase_record_digest=request["expectedRebaseRecordDigest"],
        expected_parent_review_id=request["expectedParentReviewId"],
        selected_candidate_id=request["selectedCandidateId"],
        correction=request["correction"],
        rationale=request["rationale"],
        actor_id=EVIDENCE_REVIEW_HUMAN_ACTOR,
    )
    return quote_redacted_public_document(result)


__all__ = [
    "CREATE_FIELDS",
    "EVIDENCE_ANCHOR_SYSTEM_ACTOR",
    "EVIDENCE_REBASE_SYSTEM_ACTOR",
    "EVIDENCE_REVIEW_HUMAN_ACTOR",
    "REBASE_FIELDS",
    "REVIEW_FIELDS",
    "assert_evidence_project",
    "closed_evidence_request",
    "create_anchor_from_request",
    "propose_rebase_from_request",
    "quote_redacted_public_document",
    "review_rebase_from_request",
    "scoped_anchor",
    "scoped_rebase",
    "scoped_review",
]
