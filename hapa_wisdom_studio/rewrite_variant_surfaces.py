from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping

from .rewrite_review import RewriteReviewError, RewriteReviewService
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore


@dataclass(frozen=True)
class RewriteVariantSurfaceResult:
    status: int
    document: dict[str, Any]


def _parts(path: str) -> list[str]:
    return [
        urllib.parse.unquote(item)
        for item in path.strip("/").split("/")
        if item
    ]


def _closed_query(
    query: Mapping[str, list[str]],
    allowed: set[str],
    label: str,
) -> dict[str, str]:
    unknown = sorted(set(query) - allowed)
    repeated = sorted(key for key, values in query.items() if len(values) != 1)
    if unknown or repeated:
        raise RewriteVariantError(
            "rewrite_variant_contract_invalid",
            f"{label} query is not closed",
            status=400,
            details={"unsupportedFields": unknown, "repeatedFields": repeated},
        )
    return {key: values[0] for key, values in query.items()}


def _closed_review_query(
    query: Mapping[str, list[str]],
) -> dict[str, str]:
    allowed = {"revisionId"}
    unknown = sorted(set(query) - allowed)
    repeated = sorted(key for key, values in query.items() if len(values) != 1)
    blank = sorted(
        key
        for key, values in query.items()
        if len(values) == 1 and not values[0].strip()
    )
    if unknown or repeated or blank:
        raise RewriteReviewError(
            "rewrite_review_contract_invalid",
            "rewrite review query is not closed",
            status=400,
            details={
                "unsupportedFields": unknown,
                "repeatedFields": repeated,
                "blankFields": blank,
            },
        )
    return {key: values[0] for key, values in query.items()}


def _prefix(parts: list[str]) -> bool:
    return len(parts) >= 4 and parts[:2] == ["v1", "projects"]


def handle_rewrite_variant_get(
    store: RewriteVariantStore,
    path: str,
    query: Mapping[str, list[str]],
    *,
    review_service: RewriteReviewService | None = None,
) -> RewriteVariantSurfaceResult | None:
    parts = _parts(path)
    if not _prefix(parts):
        return None
    project_id = parts[2]
    resource = parts[3]
    if resource == "rewrite-variant-template":
        if len(parts) != 4:
            raise RewriteVariantError(
                "rewrite_variant_route_unknown",
                "rewrite variant template read route does not exist",
                status=404,
            )
        _closed_query(query, set(), "rewrite variant template")
        return RewriteVariantSurfaceResult(200, store.template(project_id))
    if resource != "rewrite-variants":
        return None
    if len(parts) >= 6 and parts[5] == "review":
        if len(parts) != 6:
            raise RewriteReviewError(
                "rewrite_review_route_unknown",
                "rewrite review read route does not exist",
                status=404,
            )
        values = _closed_review_query(query)
        if review_service is None:
            raise RewriteReviewError(
                "rewrite_review_unavailable",
                "rewrite review service is not configured",
                status=503,
            )
        return RewriteVariantSurfaceResult(
            200,
            review_service.get(
                project_id,
                parts[4],
                revision_id=values.get("revisionId"),
            ),
        )
    _closed_query(query, set(), "rewrite variant read")
    if len(parts) == 4:
        return RewriteVariantSurfaceResult(200, store.list(project_id))
    if len(parts) == 5 and parts[4] == "recover":
        return RewriteVariantSurfaceResult(200, store.recover(project_id))
    rewrite_variant_id = parts[4]
    if len(parts) == 5:
        item = store.get(project_id, rewrite_variant_id)
        if item is None:
            raise RewriteVariantError(
                "rewrite_variant_unknown", "rewrite variant was not found", status=404
            )
        return RewriteVariantSurfaceResult(200, item)
    if len(parts) == 6 and parts[5] == "replay":
        return RewriteVariantSurfaceResult(
            200, store.replay(project_id, rewrite_variant_id)
        )
    if len(parts) == 7 and parts[5] == "revisions":
        item = store.get_revision(project_id, rewrite_variant_id, parts[6])
        if item is None:
            raise RewriteVariantError(
                "rewrite_variant_revision_unknown",
                "rewrite variant revision was not found",
                status=404,
            )
        return RewriteVariantSurfaceResult(200, item)
    raise RewriteVariantError(
        "rewrite_variant_route_unknown",
        "rewrite variant read route does not exist",
        status=404,
    )


def handle_rewrite_variant_post(
    store: RewriteVariantStore,
    path: str,
    query: Mapping[str, list[str]],
    body: Mapping[str, Any],
    *,
    actor_id: str,
) -> RewriteVariantSurfaceResult | None:
    parts = _parts(path)
    if (
        not _prefix(parts)
        or parts[3] != "rewrite-variants"
    ):
        return None
    _closed_query(query, set(), "rewrite variant mutation")
    if "actorId" in body:
        raise RewriteVariantError(
            "rewrite_variant_actor_truth_invalid",
            "rewrite variant actor identity comes from authenticated surface authority",
            status=403,
        )
    project_id = parts[2]
    if len(parts) == 4:
        result = store.capture(project_id, body, actor_id=actor_id)
        return RewriteVariantSurfaceResult(
            200 if result["idempotentReplay"] else 201,
            result,
        )
    if len(parts) == 6 and parts[5] == "revisions":
        result = store.revise(project_id, parts[4], body, actor_id=actor_id)
        return RewriteVariantSurfaceResult(
            200 if result["idempotentReplay"] else 201,
            result,
        )
    raise RewriteVariantError(
        "rewrite_variant_route_unknown",
        "rewrite variant mutation route does not exist",
        status=404,
    )
