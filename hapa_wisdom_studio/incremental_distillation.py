from __future__ import annotations

import copy
import hashlib
import json
from typing import Any, Mapping, Sequence


INCREMENTAL_PLAN_VERSION = "hapa.semantic-distillation-incremental-plan.v1"
INCREMENTAL_RUN_VERSION = "hapa.semantic-distillation-incremental-run.v1"
INCREMENTAL_PLANNER_VERSION = "hapa-incremental-semantic-distiller/1.0.0"
DEPENDENCY_NEIGHBORHOOD_VERSION = "hapa.semantic-distillation-dependency-neighborhood.v1"
REUSE_LINEAGE_VERSION = "hapa.semantic-distillation-reuse-lineage.v1"
DEPENDENCY_RADIUS = 1


class IncrementalDistillationError(ValueError):
    """An incremental semantic plan or reuse lineage failed closed."""


def canonical_digest(value: Any) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _context_unit(unit: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if unit is None:
        return None
    return {
        "unitType": unit["type"],
        "title": str(unit.get("title") or ""),
        "unitDigest": unit["contentDigest"],
    }


def dependency_neighborhoods(
    eligible_units: Sequence[Mapping[str, Any]],
    all_units: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build ID-independent radius-one semantic dependency neighborhoods.

    Unit IDs and offsets deliberately stay outside the digest so an unchanged
    unit can be matched across immutable manuscript versions. Immediate
    predecessor/successor content and structural ancestor type/title context
    make a changed unit invalidate itself and only its local semantic neighbors.
    """

    ordered = sorted(
        (copy.deepcopy(dict(unit)) for unit in eligible_units),
        key=lambda unit: (int(unit["startOffset"]), int(unit["endOffset"]), str(unit["unitId"])),
    )
    by_id = {
        str(unit["unitId"]): unit
        for unit in (all_units if all_units is not None else eligible_units)
    }
    result: dict[str, dict[str, Any]] = {}
    for index, unit in enumerate(ordered):
        ancestor_context: list[dict[str, str]] = []
        for ancestor_id in list(unit.get("path", []))[:-1]:
            ancestor = by_id.get(str(ancestor_id))
            if ancestor:
                ancestor_context.append({
                    "unitType": str(ancestor["type"]),
                    "title": str(ancestor.get("title") or ""),
                })
        material = {
            "schemaVersion": DEPENDENCY_NEIGHBORHOOD_VERSION,
            "radius": DEPENDENCY_RADIUS,
            "ancestorContext": ancestor_context,
            "predecessor": _context_unit(ordered[index - 1] if index else None),
            "unit": _context_unit(unit),
            "successor": _context_unit(ordered[index + 1] if index + 1 < len(ordered) else None),
        }
        result[str(unit["unitId"])] = {
            **material,
            "neighborhoodDigest": canonical_digest(material),
        }
    return result


def plan_unit_changes(
    base_units: Sequence[Mapping[str, Any]],
    target_units: Sequence[Mapping[str, Any]],
    source_batches_by_unit: Mapping[str, Mapping[str, Any]],
    *,
    base_all_units: Sequence[Mapping[str, Any]] | None = None,
    target_all_units: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Plan exact reuse or bounded recomputation for target hierarchy units."""

    base_neighborhoods = dependency_neighborhoods(base_units, base_all_units)
    target_neighborhoods = dependency_neighborhoods(target_units, target_all_units)
    base_by_content: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for unit in base_units:
        key = (str(unit["type"]), str(unit.get("title") or ""), str(unit["contentDigest"]))
        base_by_content.setdefault(key, []).append(unit)

    planned: list[dict[str, Any]] = []
    for target in sorted(
        target_units,
        key=lambda unit: (int(unit["startOffset"]), int(unit["endOffset"]), str(unit["unitId"])),
    ):
        target_id = str(target["unitId"])
        target_neighborhood = target_neighborhoods[target_id]
        key = (str(target["type"]), str(target.get("title") or ""), str(target["contentDigest"]))
        content_matches = base_by_content.get(key, [])
        neighborhood_matches = [
            unit for unit in content_matches
            if base_neighborhoods[str(unit["unitId"])]["neighborhoodDigest"]
            == target_neighborhood["neighborhoodDigest"]
        ]
        source: dict[str, Any] | None = None
        action = "recompute"
        if len(neighborhood_matches) == 1:
            base_unit = neighborhood_matches[0]
            batch = source_batches_by_unit.get(str(base_unit["unitId"]))
            if batch:
                action = "reuse"
                reason = "exact-unit-and-neighborhood-digest-reuse"
                source = {
                    **copy.deepcopy(dict(batch)),
                    "unitId": str(base_unit["unitId"]),
                    "unitType": str(base_unit["type"]),
                    "unitDigest": str(base_unit["contentDigest"]),
                    "neighborhoodDigest": base_neighborhoods[str(base_unit["unitId"])]["neighborhoodDigest"],
                }
            else:
                reason = "prior-sealed-result-unavailable"
        elif len(neighborhood_matches) > 1:
            reason = "reuse-source-ambiguous"
        elif content_matches:
            reason = "dependency-neighborhood-changed"
        else:
            reason = "unit-content-changed-or-new"
        planned.append({
            "targetUnit": {
                "unitId": target_id,
                "unitType": str(target["type"]),
                "title": str(target.get("title") or ""),
                "startOffset": int(target["startOffset"]),
                "endOffset": int(target["endOffset"]),
                "wordCount": int(target.get("wordCount", 0)),
                "unitDigest": str(target["contentDigest"]),
                "neighborhoodDigest": target_neighborhood["neighborhoodDigest"],
            },
            "action": action,
            "reasonCode": reason,
            "dependencyNeighborhood": target_neighborhood,
            "reuseSource": source,
        })
    return planned


def seal_digest(document: Mapping[str, Any], digest_field: str) -> dict[str, Any]:
    result = copy.deepcopy(dict(document))
    result.pop(digest_field, None)
    result[digest_field] = canonical_digest(result)
    return result


def validate_sealed_digest(document: Mapping[str, Any], digest_field: str) -> dict[str, Any]:
    value = copy.deepcopy(dict(document))
    supplied = value.pop(digest_field, None)
    if not isinstance(supplied, str) or supplied != canonical_digest(value):
        raise IncrementalDistillationError(f"{digest_field} does not match the closed document")
    return {**value, digest_field: supplied}
