from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping, Sequence


SEMANTIC_QUALITY_SUITE_VERSION = "hapa.semantic-quality-suite.v1"
SEMANTIC_QUALITY_OBSERVATION_VERSION = "hapa.semantic-quality-observation.v1"
SEMANTIC_QUALITY_THRESHOLDS_VERSION = "hapa.semantic-quality-thresholds.v1"
SEMANTIC_QUALITY_REPORT_VERSION = "hapa.semantic-quality-report.v1"
SEMANTIC_QUALITY_HARNESS_VERSION = "1.0.0"
SEMANTIC_QUALITY_NORMALIZER_VERSION = "1.0.0"
HEURISTIC_BASELINE_VERSION = "1.0.0"
OFFSET_BASIS = "unicode-code-point"

SUPPORTED_INPUT_CONTRACTS = {
    SEMANTIC_QUALITY_OBSERVATION_VERSION,
    "hapa.semantic-distillation-candidate-batch.v1",
    "hapa.semantic-output-batch.v1",
}
ORACLE_CLAIM_STATUSES = {"supported", "ambiguous", "conflicting"}
OBSERVED_CLAIM_STATUSES = ORACLE_CLAIM_STATUSES | {"insufficient-evidence"}
ANCHOR_ROLES = {"inspection-scope", "evidence", "counterevidence"}
CASE_CATEGORIES = {"golden", "incremental", "adversarial"}
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")

MINIMUM_METRICS = (
    "objectPrecision",
    "objectRecall",
    "relationshipPrecision",
    "relationshipRecall",
    "aliasAccuracy",
    "anchorValidity",
    "confidenceCalibration",
    "claimRecall",
    "incrementalStability",
)
MAXIMUM_METRICS = ("unsupportedClaimRate",)
COVERAGE_METRICS = (
    "caseCount",
    "oracleObjectCount",
    "oracleRelationshipCount",
    "oracleAliasCount",
    "oracleAnchorCount",
    "oracleClaimCount",
    "confidenceSampleCount",
    "incrementalItemCount",
)


class SemanticQualityError(ValueError):
    """A quality fixture, threshold profile, observation, or report failed closed."""

    def __init__(self, message: str, code: str = "semantic_quality_contract_invalid"):
        super().__init__(message)
        self.code = code


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest_value(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticQualityError(f"{path} must be an object")
    return value


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    item = _object(value, path)
    missing = sorted(fields - set(item))
    extra = sorted(set(item) - fields)
    if missing:
        raise SemanticQualityError(f"{path} is missing required fields: {', '.join(missing)}")
    if extra:
        raise SemanticQualityError(f"{path} has unsupported fields: {', '.join(extra)}")
    return item


def _text(value: Any, path: str, *, maximum: int = 100_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SemanticQualityError(f"{path} must be non-empty text")
    if len(value) > maximum:
        raise SemanticQualityError(f"{path} exceeds {maximum} characters")
    return value


def _identifier(value: Any, path: str) -> str:
    result = _text(value, path, maximum=200)
    if not SAFE_ID.fullmatch(result):
        raise SemanticQualityError(f"{path} must be a stable identifier")
    return result


def _digest(value: Any, path: str) -> str:
    result = _text(value, path, maximum=64)
    if not HEX_64.fullmatch(result):
        raise SemanticQualityError(f"{path} must be a lowercase SHA-256 digest")
    return result


def _integer(value: Any, path: str, *, minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise SemanticQualityError(f"{path} must be an integer >= {minimum}")
    if maximum is not None and value > maximum:
        raise SemanticQualityError(f"{path} must be <= {maximum}")
    return value


def _number(value: Any, path: str, *, minimum: float = 0.0, maximum: float = 1.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SemanticQualityError(f"{path} must be numeric")
    result = float(value)
    if not math.isfinite(result) or result < minimum or result > maximum:
        raise SemanticQualityError(f"{path} must be between {minimum} and {maximum}")
    return result


def _bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise SemanticQualityError(f"{path} must be boolean")
    return value


def _text_list(
    value: Any,
    path: str,
    *,
    maximum_items: int = 10_000,
    identifiers: bool = False,
    allow_empty: bool = True,
) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum_items or (not allow_empty and not value):
        requirement = "a non-empty array" if not allow_empty else "an array"
        raise SemanticQualityError(f"{path} must be {requirement} with at most {maximum_items} items")
    validator = _identifier if identifiers else _text
    result = [validator(item, f"{path}[{index}]") for index, item in enumerate(value)]
    normalized = [_normalize(item) for item in result]
    if len(normalized) != len(set(normalized)):
        raise SemanticQualityError(f"{path} must not contain duplicates")
    return result


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _score(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 6)


def _ratio(numerator: int, denominator: int, *, empty: float = 0.0) -> float:
    return _score(numerator / denominator) if denominator else _score(empty)


def _f1(precision: float, recall: float) -> float:
    return _score(2 * precision * recall / (precision + recall)) if precision + recall else 0.0


def _prf(true_positive: int, false_positive: int, false_negative: int) -> dict[str, Any]:
    precision = _ratio(true_positive, true_positive + false_positive)
    recall = _ratio(true_positive, true_positive + false_negative)
    return {
        "truePositive": true_positive,
        "falsePositive": false_positive,
        "falseNegative": false_negative,
        "precision": precision,
        "recall": recall,
        "f1": _f1(precision, recall),
    }


def default_semantic_quality_thresholds() -> dict[str, Any]:
    """Return the strict public gate as a fresh JSON-compatible object."""

    return {
        "schemaVersion": SEMANTIC_QUALITY_THRESHOLDS_VERSION,
        "profileId": "hapa-semantic-quality-gate-v1",
        "metricMinimums": {
            "objectPrecision": 0.90,
            "objectRecall": 0.90,
            "relationshipPrecision": 0.85,
            "relationshipRecall": 0.85,
            "aliasAccuracy": 0.80,
            "anchorValidity": 1.0,
            "confidenceCalibration": 0.85,
            "claimRecall": 0.80,
            "incrementalStability": 0.95,
        },
        "metricMaximums": {"unsupportedClaimRate": 0.05},
        "coverageMinimums": {
            "caseCount": 3,
            "oracleObjectCount": 1,
            "oracleRelationshipCount": 1,
            "oracleAliasCount": 1,
            "oracleAnchorCount": 1,
            "oracleClaimCount": 1,
            "confidenceSampleCount": 1,
            "incrementalItemCount": 1,
        },
    }


def validate_semantic_quality_thresholds(value: Mapping[str, Any]) -> dict[str, Any]:
    thresholds = _copy(value)
    item = _exact(
        thresholds,
        "thresholds",
        {"schemaVersion", "profileId", "metricMinimums", "metricMaximums", "coverageMinimums"},
    )
    if item["schemaVersion"] != SEMANTIC_QUALITY_THRESHOLDS_VERSION:
        raise SemanticQualityError("thresholds.schemaVersion is unsupported", "semantic_quality_thresholds_invalid")
    _identifier(item["profileId"], "thresholds.profileId")
    minimums = _exact(item["metricMinimums"], "thresholds.metricMinimums", set(MINIMUM_METRICS))
    maximums = _exact(item["metricMaximums"], "thresholds.metricMaximums", set(MAXIMUM_METRICS))
    coverage = _exact(item["coverageMinimums"], "thresholds.coverageMinimums", set(COVERAGE_METRICS))
    for name in MINIMUM_METRICS:
        minimums[name] = _number(minimums[name], f"thresholds.metricMinimums.{name}")
    for name in MAXIMUM_METRICS:
        maximums[name] = _number(maximums[name], f"thresholds.metricMaximums.{name}")
    for name in COVERAGE_METRICS:
        coverage[name] = _integer(coverage[name], f"thresholds.coverageMinimums.{name}")
    return thresholds


def _observation_material(observation: Mapping[str, Any]) -> dict[str, Any]:
    material = _copy(observation)
    material.pop("observationDigest", None)
    return material


def _seal_observation(
    *,
    source_digest: str,
    origin: Mapping[str, Any],
    anchors: Sequence[Mapping[str, Any]],
    objects: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    claims: Sequence[Mapping[str, Any]],
    observation_id: str | None = None,
) -> dict[str, Any]:
    arrays = {
        "anchors": sorted((_copy(item) for item in anchors), key=lambda item: item["anchorId"]),
        "objects": sorted((_copy(item) for item in objects), key=lambda item: item["objectId"]),
        "relationships": sorted(
            (_copy(item) for item in relationships), key=lambda item: item["relationshipId"]
        ),
        "claims": sorted((_copy(item) for item in claims), key=lambda item: item["claimId"]),
    }
    identity_material = {"sourceDigest": source_digest, "origin": origin, **arrays}
    result = {
        "schemaVersion": SEMANTIC_QUALITY_OBSERVATION_VERSION,
        "observationId": observation_id or f"semqobs-{_digest_value(identity_material)[:24]}",
        "sourceDigest": source_digest,
        "origin": _copy(origin),
        **arrays,
        "observationDigest": "",
    }
    result["observationDigest"] = _digest_value(_observation_material(result))
    return result


def build_semantic_quality_observation(
    source_text: str,
    *,
    anchors: Sequence[Mapping[str, Any]],
    objects: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    claims: Sequence[Mapping[str, Any]],
    artifact_id: str = "normalized-semantic-observation",
) -> dict[str, Any]:
    """Seal a normalized observation without treating its contents as correct."""

    _text(source_text, "sourceText", maximum=2_000_000)
    artifact_material = {
        "artifactId": _identifier(artifact_id, "artifactId"),
        "sourceDigest": _digest_text(source_text),
        "anchors": list(anchors),
        "objects": list(objects),
        "relationships": list(relationships),
        "claims": list(claims),
    }
    origin = {
        "artifactSchemaVersion": SEMANTIC_QUALITY_OBSERVATION_VERSION,
        "artifactDigest": _digest_value(artifact_material),
        "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
        "heuristic": False,
    }
    result = _seal_observation(
        source_digest=_digest_text(source_text),
        origin=origin,
        anchors=anchors,
        objects=objects,
        relationships=relationships,
        claims=claims,
    )
    return validate_semantic_quality_observation(result)


def _validate_observed_anchor(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {
            "anchorId",
            "role",
            "startOffset",
            "endOffset",
            "quote",
            "quoteDigest",
            "sourceDigest",
            "offsetBasis",
        },
    )
    _identifier(item["anchorId"], f"{path}.anchorId")
    if item["role"] not in ANCHOR_ROLES:
        raise SemanticQualityError(f"{path}.role is unsupported")
    start = _integer(item["startOffset"], f"{path}.startOffset")
    end = _integer(item["endOffset"], f"{path}.endOffset", minimum=1)
    if end <= start:
        raise SemanticQualityError(f"{path} offsets must be ordered")
    _text(item["quote"], f"{path}.quote", maximum=100_000)
    _digest(item["quoteDigest"], f"{path}.quoteDigest")
    _digest(item["sourceDigest"], f"{path}.sourceDigest")
    if item["offsetBasis"] != OFFSET_BASIS:
        raise SemanticQualityError(f"{path}.offsetBasis must be {OFFSET_BASIS}")
    return item


def _validate_observed_object(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"objectId", "kind", "canonicalName", "aliases", "anchorIds", "confidence"})
    _identifier(item["objectId"], f"{path}.objectId")
    _identifier(item["kind"], f"{path}.kind")
    _text(item["canonicalName"], f"{path}.canonicalName", maximum=2_000)
    _text_list(item["aliases"], f"{path}.aliases", maximum_items=256)
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True)
    _number(item["confidence"], f"{path}.confidence")
    return item


def _validate_observed_relationship(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"relationshipId", "sourceRef", "targetRef", "type", "direction", "anchorIds", "confidence"},
    )
    _identifier(item["relationshipId"], f"{path}.relationshipId")
    for key in ("sourceRef", "targetRef", "type"):
        _text(item[key], f"{path}.{key}", maximum=2_000)
    if item["direction"] not in {"directed", "undirected"}:
        raise SemanticQualityError(f"{path}.direction is unsupported")
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True)
    _number(item["confidence"], f"{path}.confidence")
    return item


def _validate_observed_claim(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"claimId", "kind", "subject", "predicate", "object", "status", "anchorIds", "confidence"},
    )
    _identifier(item["claimId"], f"{path}.claimId")
    _identifier(item["kind"], f"{path}.kind")
    for key in ("subject", "predicate", "object"):
        _text(item[key], f"{path}.{key}", maximum=20_000)
    if item["status"] not in OBSERVED_CLAIM_STATUSES:
        raise SemanticQualityError(f"{path}.status is unsupported")
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True)
    _number(item["confidence"], f"{path}.confidence")
    return item


def validate_semantic_quality_observation(value: Mapping[str, Any]) -> dict[str, Any]:
    observation = _copy(value)
    item = _exact(
        observation,
        "observation",
        {
            "schemaVersion",
            "observationId",
            "sourceDigest",
            "origin",
            "anchors",
            "objects",
            "relationships",
            "claims",
            "observationDigest",
        },
    )
    if item["schemaVersion"] != SEMANTIC_QUALITY_OBSERVATION_VERSION:
        raise SemanticQualityError("observation.schemaVersion is unsupported")
    _identifier(item["observationId"], "observation.observationId")
    _digest(item["sourceDigest"], "observation.sourceDigest")
    origin = _exact(
        item["origin"],
        "observation.origin",
        {"artifactSchemaVersion", "artifactDigest", "normalizerVersion", "heuristic"},
    )
    if origin["artifactSchemaVersion"] not in SUPPORTED_INPUT_CONTRACTS:
        raise SemanticQualityError("observation.origin.artifactSchemaVersion is unsupported")
    _digest(origin["artifactDigest"], "observation.origin.artifactDigest")
    if origin["normalizerVersion"] != SEMANTIC_QUALITY_NORMALIZER_VERSION:
        raise SemanticQualityError("observation.origin.normalizerVersion is unsupported")
    _bool(origin["heuristic"], "observation.origin.heuristic")

    validators = (
        ("anchors", _validate_observed_anchor, "anchorId"),
        ("objects", _validate_observed_object, "objectId"),
        ("relationships", _validate_observed_relationship, "relationshipId"),
        ("claims", _validate_observed_claim, "claimId"),
    )
    for field, validator, identity in validators:
        values = item[field]
        if not isinstance(values, list) or len(values) > 10_000:
            raise SemanticQualityError(f"observation.{field} must be an array with at most 10000 items")
        seen: set[str] = set()
        for index, raw in enumerate(values):
            checked = validator(raw, f"observation.{field}[{index}]")
            identity_value = checked[identity]
            if identity_value in seen:
                raise SemanticQualityError(f"observation.{field} repeats {identity_value}")
            seen.add(identity_value)
        if values != sorted(values, key=lambda entry: entry[identity]):
            raise SemanticQualityError(f"observation.{field} must be sorted by {identity}")
    supplied = _digest(item["observationDigest"], "observation.observationDigest")
    if supplied != _digest_value(_observation_material(observation)):
        raise SemanticQualityError("observation digest does not match its sealed content", "semantic_quality_tamper")
    return observation


def _normalized_anchor_from_distillation(anchor: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "anchorId": anchor["anchorId"],
        "role": anchor["role"],
        "startOffset": anchor["manuscriptStartOffset"],
        "endOffset": anchor["manuscriptEndOffset"],
        "quote": anchor["quote"],
        "quoteDigest": anchor["quoteDigest"],
        "sourceDigest": anchor["manuscriptDigest"],
        "offsetBasis": OFFSET_BASIS,
    }


def _normalize_distillation_batch(value: Mapping[str, Any], source_text: str | None) -> dict[str, Any]:
    batch = _copy(value)
    request = _object(_object(_object(batch.get("inputs"), "batch.inputs").get("request"), "batch.inputs.request"), "batch.inputs.request")
    bounded_source = _text(
        _object(request.get("source"), "batch.inputs.request.source").get("text"),
        "batch.inputs.request.source.text",
        maximum=2_000_000,
    )
    try:
        from .semantic_distiller import validate_distillation_batch

        checked = validate_distillation_batch(batch, bounded_source)
    except (ImportError, ValueError, TypeError, KeyError) as exc:
        raise SemanticQualityError(
            f"semantic distillation batch failed its owning contract: {exc}",
            "semantic_quality_input_contract_invalid",
        ) from exc

    manuscript_digest = checked["sourceSnapshot"]["manuscriptDigest"]
    if source_text is None:
        unit = checked["inputs"]["request"]["unit"]
        if unit["startOffset"] != 0 or _digest_text(bounded_source) != manuscript_digest:
            raise SemanticQualityError(
                "full sourceText is required for a bounded semantic distillation batch",
                "semantic_quality_source_required",
            )
        source_text = bounded_source
    if _digest_text(source_text) != manuscript_digest:
        raise SemanticQualityError(
            "sourceText digest does not match the distillation manuscript snapshot",
            "semantic_quality_source_mismatch",
        )

    anchors_by_id: dict[str, dict[str, Any]] = {}
    objects: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    claims: list[dict[str, Any]] = []
    for candidate in checked["candidateLayer"]["candidates"]:
        candidate_anchors = [candidate["scopeAnchor"], *candidate["evidence"], *candidate["counterevidence"]]
        for anchor in candidate_anchors:
            normalized = _normalized_anchor_from_distillation(anchor)
            existing = anchors_by_id.get(normalized["anchorId"])
            if existing is not None and existing != normalized:
                raise SemanticQualityError("distillation anchor identity has conflicting content")
            anchors_by_id[normalized["anchorId"]] = normalized
        support_anchor_ids = [
            anchor["anchorId"]
            for anchor in [*candidate["evidence"], *candidate["counterevidence"]]
        ]
        if not support_anchor_ids:
            support_anchor_ids = [candidate["scopeAnchor"]["anchorId"]]
        if candidate["semanticKind"] == "entity":
            objects.append(
                {
                    "objectId": candidate["candidateId"],
                    "kind": candidate["subject"]["kind"],
                    "canonicalName": candidate["subject"]["label"],
                    "aliases": [],
                    "anchorIds": sorted(set(support_anchor_ids)),
                    "confidence": candidate["confidence"],
                }
            )
        elif candidate["semanticKind"] == "relationship":
            relationships.append(
                {
                    "relationshipId": candidate["candidateId"],
                    "sourceRef": candidate["subject"]["label"],
                    "targetRef": candidate["object"]["label"],
                    "type": candidate["predicate"],
                    "direction": "directed",
                    "anchorIds": sorted(set(support_anchor_ids)),
                    "confidence": candidate["confidence"],
                }
            )
        else:
            status = candidate["status"]
            if status == "conflicting":
                status = "ambiguous"
            claims.append(
                {
                    "claimId": candidate["candidateId"],
                    "kind": candidate["semanticKind"],
                    "subject": candidate["subject"]["label"],
                    "predicate": candidate["predicate"],
                    "object": candidate["object"]["label"] if candidate["object"] else candidate["statement"],
                    "status": status,
                    "anchorIds": sorted(set(support_anchor_ids)),
                    "confidence": candidate["confidence"],
                }
            )
    origin = {
        "artifactSchemaVersion": "hapa.semantic-distillation-candidate-batch.v1",
        "artifactDigest": _digest_value(checked),
        "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
        "heuristic": False,
    }
    return validate_semantic_quality_observation(
        _seal_observation(
            source_digest=manuscript_digest,
            origin=origin,
            anchors=list(anchors_by_id.values()),
            objects=objects,
            relationships=relationships,
            claims=claims,
        )
    )


def _semantic_output_anchor(
    anchor: Mapping[str, Any],
    role: str,
    anchors_by_id: dict[str, dict[str, Any]],
) -> str:
    material = {
        "projectId": anchor["projectId"],
        "manuscriptVersionId": anchor["manuscriptVersionId"],
        "startOffset": anchor["startOffset"],
        "endOffset": anchor["endOffset"],
        "quoteDigest": anchor["quoteDigest"],
        "role": role,
    }
    anchor_id = f"semqanchor-{_digest_value(material)[:24]}"
    normalized = {
        "anchorId": anchor_id,
        "role": role,
        "startOffset": anchor["startOffset"],
        "endOffset": anchor["endOffset"],
        "quote": anchor["quote"],
        "quoteDigest": anchor["quoteDigest"],
        "sourceDigest": anchor["manuscriptDigest"],
        "offsetBasis": OFFSET_BASIS,
    }
    existing = anchors_by_id.get(anchor_id)
    if existing is not None and existing != normalized:
        raise SemanticQualityError("semantic output anchor identity has conflicting content")
    anchors_by_id[anchor_id] = normalized
    return anchor_id


def _normalize_semantic_output_batch(value: Mapping[str, Any], source_text: str | None) -> dict[str, Any]:
    try:
        from .semantic import validate_semantic_batch

        checked = validate_semantic_batch(value)
    except (ImportError, ValueError, TypeError, KeyError) as exc:
        raise SemanticQualityError(
            f"semantic output batch failed its owning contract: {exc}",
            "semantic_quality_input_contract_invalid",
        ) from exc
    source_digests = {
        anchor["manuscriptDigest"]
        for assertion in checked["assertions"]
        for field in ("evidence", "counterevidence")
        for anchor in assertion[field]
    }
    if len(source_digests) != 1:
        raise SemanticQualityError("semantic output batch must bind exactly one manuscript digest")
    source_digest = next(iter(source_digests))
    if source_text is None or _digest_text(source_text) != source_digest:
        raise SemanticQualityError(
            "matching sourceText is required for a semantic output batch",
            "semantic_quality_source_mismatch",
        )

    anchors_by_id: dict[str, dict[str, Any]] = {}
    object_material: dict[str, dict[str, Any]] = {}
    relationships: list[dict[str, Any]] = []
    claims: list[dict[str, Any]] = []
    for assertion in checked["assertions"]:
        anchor_ids = [
            _semantic_output_anchor(anchor, "evidence", anchors_by_id)
            for anchor in assertion["evidence"]
        ] + [
            _semantic_output_anchor(anchor, "counterevidence", anchors_by_id)
            for anchor in assertion["counterevidence"]
        ]
        confidence = assertion["confidence"]
        if assertion["assertionType"] == "relationship":
            details = assertion["details"]
            for endpoint in (details["sourceObjectId"], details["targetObjectId"]):
                entry = object_material.setdefault(
                    endpoint,
                    {
                        "objectId": endpoint,
                        "kind": "story-object",
                        "canonicalName": endpoint,
                        "aliases": [],
                        "anchorIds": [],
                        "confidence": confidence,
                    },
                )
                entry["anchorIds"] = sorted(set([*entry["anchorIds"], *anchor_ids]))
                entry["confidence"] = max(entry["confidence"], confidence)
            relationships.append(
                {
                    "relationshipId": assertion["semanticId"],
                    "sourceRef": details["sourceObjectId"],
                    "targetRef": details["targetObjectId"],
                    "type": details["relationship"],
                    "direction": details["direction"],
                    "anchorIds": sorted(set(anchor_ids)),
                    "confidence": confidence,
                }
            )
            continue
        if assertion["assertionType"] == "claim":
            kind = assertion["details"]["claimType"]
            status = "supported"
            object_value = assertion["statement"]
        else:
            details = assertion["details"]
            kind = "card-answer"
            status = details["status"]
            if status == "conflicting":
                status = "ambiguous"
            object_value = details["answer"]
        claims.append(
            {
                "claimId": assertion["semanticId"],
                "kind": kind,
                "subject": assertion["subject"]["id"],
                "predicate": assertion["predicate"],
                "object": object_value,
                "status": status,
                "anchorIds": sorted(set(anchor_ids)),
                "confidence": confidence,
            }
        )
    origin = {
        "artifactSchemaVersion": "hapa.semantic-output-batch.v1",
        "artifactDigest": _digest_value(checked),
        "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
        "heuristic": False,
    }
    return validate_semantic_quality_observation(
        _seal_observation(
            source_digest=source_digest,
            origin=origin,
            anchors=list(anchors_by_id.values()),
            objects=list(object_material.values()),
            relationships=relationships,
            claims=claims,
        )
    )


def normalize_semantic_quality_observation(
    value: Mapping[str, Any],
    *,
    source_text: str | None = None,
) -> dict[str, Any]:
    """Normalize one supported semantic contract into the quality observation contract."""

    artifact = _object(value, "artifact")
    schema_version = artifact.get("schemaVersion")
    if schema_version == SEMANTIC_QUALITY_OBSERVATION_VERSION:
        checked = validate_semantic_quality_observation(artifact)
        if source_text is not None and _digest_text(source_text) != checked["sourceDigest"]:
            raise SemanticQualityError("sourceText does not match the normalized observation")
        return checked
    if schema_version == "hapa.semantic-distillation-candidate-batch.v1":
        return _normalize_distillation_batch(artifact, source_text)
    if schema_version == "hapa.semantic-output-batch.v1":
        return _normalize_semantic_output_batch(artifact, source_text)
    raise SemanticQualityError(
        f"unsupported semantic quality input contract: {schema_version}",
        "semantic_quality_input_contract_unsupported",
    )


def _golden_expected_source(expected: Mapping[str, Any], source_text: str) -> None:
    if expected.get("schemaVersion") != "hapa.golden-narrative-expected.v1":
        raise SemanticQualityError("golden expected schemaVersion is unsupported")
    source = _object(expected.get("source"), "golden.source")
    if source.get("sha256") != _digest_text(source_text):
        raise SemanticQualityError("golden source digest does not match sourceText", "semantic_quality_fixture_invalid")
    if source.get("characterLength") != len(source_text):
        raise SemanticQualityError("golden character length does not match sourceText")


def golden_semantic_quality_oracle(expected: Mapping[str, Any], source_text: str) -> dict[str, Any]:
    """Adapt an approved golden narrative oracle without copying prose into reports."""

    _golden_expected_source(expected, source_text)
    anchors_raw = _object(expected.get("anchors"), "golden.anchors")
    anchors: list[dict[str, Any]] = []
    for anchor_id, raw in anchors_raw.items():
        anchor = _object(raw, f"golden.anchors.{anchor_id}")
        anchors.append(
            {
                "anchorId": _identifier(anchor_id, f"golden.anchors.{anchor_id}.anchorId"),
                "startOffset": anchor.get("start"),
                "endOffset": anchor.get("end"),
                "quote": anchor.get("quote"),
                "quoteDigest": anchor.get("quoteSha256"),
                "expectedOccurrences": anchor.get("expectedOccurrences"),
            }
        )
    objects = [
        {
            "objectId": item["id"],
            "kind": item["type"],
            "canonicalName": item["canonicalName"],
            "aliases": list(item["aliases"]),
            "anchorIds": list(item["anchorIds"]),
        }
        for item in expected.get("identities", [])
    ]
    relationships: list[dict[str, Any]] = []
    for raw in expected.get("relationships", []):
        signature = {
            "sourceObjectId": raw["sourceId"],
            "targetObjectId": raw["targetId"],
            "type": raw["type"],
            "direction": "directed",
        }
        relationships.append(
            {
                "relationshipId": f"goldrel-{_digest_value(signature)[:24]}",
                **signature,
                "anchorIds": list(raw["anchorIds"]),
            }
        )
    claims: list[dict[str, Any]] = []
    for raw in expected.get("causality", []):
        status_text = _normalize(str(raw.get("status", "supported")))
        status = "ambiguous" if "ambiguous" in status_text else "supported"
        claims.append(
            {
                "claimId": raw["id"],
                "kind": "causal",
                "subject": raw["cause"],
                "predicate": "causes",
                "object": raw["effect"],
                "status": status,
                "anchorIds": list(raw["anchorIds"]),
            }
        )
    for raw in expected.get("chronology", []):
        claims.append(
            {
                "claimId": f"chronology:{raw['eventId']}",
                "kind": "chronology",
                "subject": raw["eventId"],
                "predicate": "occurs-at",
                "object": raw["relativeTime"],
                "status": "supported",
                "anchorIds": list(raw["anchorIds"]),
            }
        )
    oracle = {
        "anchors": sorted(anchors, key=lambda item: item["anchorId"]),
        "objects": sorted(objects, key=lambda item: item["objectId"]),
        "relationships": sorted(relationships, key=lambda item: item["relationshipId"]),
        "claims": sorted(claims, key=lambda item: item["claimId"]),
    }
    _validate_oracle(oracle, {"digest": _digest_text(source_text), "text": source_text, "offsetBasis": OFFSET_BASIS}, "oracle")
    return oracle


def _validate_source(value: Any, path: str) -> dict[str, Any]:
    source = _exact(value, path, {"digest", "text", "offsetBasis"})
    digest = _digest(source["digest"], f"{path}.digest")
    text = _text(source["text"], f"{path}.text", maximum=2_000_000)
    if source["offsetBasis"] != OFFSET_BASIS:
        raise SemanticQualityError(f"{path}.offsetBasis must be {OFFSET_BASIS}")
    if digest != _digest_text(text):
        raise SemanticQualityError(f"{path}.digest does not match text", "semantic_quality_fixture_invalid")
    return source


def _validate_oracle_anchor(value: Any, source: Mapping[str, Any], path: str) -> dict[str, Any]:
    anchor = _exact(
        value,
        path,
        {"anchorId", "startOffset", "endOffset", "quote", "quoteDigest", "expectedOccurrences"},
    )
    _identifier(anchor["anchorId"], f"{path}.anchorId")
    start = _integer(anchor["startOffset"], f"{path}.startOffset")
    end = _integer(anchor["endOffset"], f"{path}.endOffset", minimum=1)
    quote = _text(anchor["quote"], f"{path}.quote", maximum=100_000)
    quote_digest = _digest(anchor["quoteDigest"], f"{path}.quoteDigest")
    expected_occurrences = _integer(
        anchor["expectedOccurrences"], f"{path}.expectedOccurrences", minimum=1
    )
    if end <= start or source["text"][start:end] != quote:
        raise SemanticQualityError(f"{path} offsets do not bind its exact quote", "semantic_quality_fixture_invalid")
    if quote_digest != _digest_text(quote):
        raise SemanticQualityError(f"{path}.quoteDigest does not match quote", "semantic_quality_fixture_invalid")
    occurrences = 0
    cursor = 0
    while True:
        found = source["text"].find(quote, cursor)
        if found < 0:
            break
        occurrences += 1
        cursor = found + max(1, len(quote))
    if occurrences != expected_occurrences:
        raise SemanticQualityError(f"{path}.expectedOccurrences is false", "semantic_quality_fixture_invalid")
    return anchor


def _validate_oracle_object(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"objectId", "kind", "canonicalName", "aliases", "anchorIds"})
    _identifier(item["objectId"], f"{path}.objectId")
    _identifier(item["kind"], f"{path}.kind")
    canonical = _text(item["canonicalName"], f"{path}.canonicalName", maximum=2_000)
    aliases = _text_list(item["aliases"], f"{path}.aliases", maximum_items=256)
    if _normalize(canonical) in {_normalize(alias) for alias in aliases}:
        raise SemanticQualityError(f"{path}.aliases must not repeat canonicalName")
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True, allow_empty=False)
    return item


def _validate_oracle_relationship(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"relationshipId", "sourceObjectId", "targetObjectId", "type", "direction", "anchorIds"},
    )
    for key in ("relationshipId", "sourceObjectId", "targetObjectId", "type"):
        _identifier(item[key], f"{path}.{key}")
    if item["direction"] not in {"directed", "undirected"}:
        raise SemanticQualityError(f"{path}.direction is unsupported")
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True, allow_empty=False)
    return item


def _validate_oracle_claim(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"claimId", "kind", "subject", "predicate", "object", "status", "anchorIds"},
    )
    _identifier(item["claimId"], f"{path}.claimId")
    _identifier(item["kind"], f"{path}.kind")
    for key in ("subject", "predicate", "object"):
        _text(item[key], f"{path}.{key}", maximum=20_000)
    if item["status"] not in ORACLE_CLAIM_STATUSES:
        raise SemanticQualityError(f"{path}.status is unsupported")
    _text_list(item["anchorIds"], f"{path}.anchorIds", maximum_items=256, identifiers=True, allow_empty=False)
    return item


def _validate_oracle(value: Any, source: Mapping[str, Any], path: str) -> dict[str, Any]:
    oracle = _exact(value, path, {"anchors", "objects", "relationships", "claims"})
    validators = (
        ("anchors", lambda raw, item_path: _validate_oracle_anchor(raw, source, item_path), "anchorId"),
        ("objects", _validate_oracle_object, "objectId"),
        ("relationships", _validate_oracle_relationship, "relationshipId"),
        ("claims", _validate_oracle_claim, "claimId"),
    )
    ids_by_field: dict[str, set[str]] = {}
    for field, validator, identity in validators:
        values = oracle[field]
        if not isinstance(values, list) or not values or len(values) > 10_000:
            raise SemanticQualityError(f"{path}.{field} must be a non-empty array with at most 10000 items")
        seen: set[str] = set()
        for index, raw in enumerate(values):
            item = validator(raw, f"{path}.{field}[{index}]")
            value_id = item[identity]
            if value_id in seen:
                raise SemanticQualityError(f"{path}.{field} repeats {value_id}")
            seen.add(value_id)
        if values != sorted(values, key=lambda entry: entry[identity]):
            raise SemanticQualityError(f"{path}.{field} must be sorted by {identity}")
        ids_by_field[field] = seen
    anchor_ids = ids_by_field["anchors"]
    object_ids = ids_by_field["objects"]
    for index, item in enumerate(oracle["objects"]):
        if not set(item["anchorIds"]).issubset(anchor_ids):
            raise SemanticQualityError(f"{path}.objects[{index}] references an unknown anchor")
    for field in ("relationships", "claims"):
        for index, item in enumerate(oracle[field]):
            if not set(item["anchorIds"]).issubset(anchor_ids):
                raise SemanticQualityError(f"{path}.{field}[{index}] references an unknown anchor")
    for index, item in enumerate(oracle["relationships"]):
        if item["sourceObjectId"] not in object_ids or item["targetObjectId"] not in object_ids:
            raise SemanticQualityError(f"{path}.relationships[{index}] references an unknown object")
    return oracle


def _validate_stability(value: Any, oracle: Mapping[str, Any], path: str) -> dict[str, Any]:
    stability = _exact(value, path, {"objectIds", "relationshipIds", "claimIds"})
    field_map = {
        "objectIds": ("objects", "objectId"),
        "relationshipIds": ("relationships", "relationshipId"),
        "claimIds": ("claims", "claimId"),
    }
    for field, (oracle_field, identity) in field_map.items():
        values = _text_list(stability[field], f"{path}.{field}", maximum_items=10_000, identifiers=True)
        known = {item[identity] for item in oracle[oracle_field]}
        if not set(values).issubset(known):
            raise SemanticQualityError(f"{path}.{field} references an unknown oracle item")
        if values != sorted(values):
            raise SemanticQualityError(f"{path}.{field} must be sorted")
    return stability


def _validate_case(value: Any, path: str) -> dict[str, Any]:
    case = _exact(
        value,
        path,
        {"caseId", "category", "source", "oracle", "observation", "previous", "stability"},
    )
    _identifier(case["caseId"], f"{path}.caseId")
    if case["category"] not in CASE_CATEGORIES:
        raise SemanticQualityError(f"{path}.category is unsupported")
    source = _validate_source(case["source"], f"{path}.source")
    oracle = _validate_oracle(case["oracle"], source, f"{path}.oracle")
    observation = validate_semantic_quality_observation(case["observation"])
    if observation["sourceDigest"] != source["digest"]:
        raise SemanticQualityError(f"{path}.observation binds the wrong source digest")
    stability = _validate_stability(case["stability"], oracle, f"{path}.stability")
    stable_count = sum(len(stability[field]) for field in stability)
    if case["previous"] is None:
        if stable_count:
            raise SemanticQualityError(f"{path}.stability requires a previous source and observation")
    else:
        previous = _exact(case["previous"], f"{path}.previous", {"source", "observation"})
        previous_source = _validate_source(previous["source"], f"{path}.previous.source")
        previous_observation = validate_semantic_quality_observation(previous["observation"])
        if previous_observation["sourceDigest"] != previous_source["digest"]:
            raise SemanticQualityError(f"{path}.previous.observation binds the wrong source digest")
        if stable_count and previous_source["digest"] == source["digest"]:
            raise SemanticQualityError(
                f"{path}.stability must compare distinct source versions",
                "semantic_quality_incremental_fixture_invalid",
            )
    return case


def validate_semantic_quality_suite(value: Mapping[str, Any]) -> dict[str, Any]:
    suite = _copy(value)
    item = _exact(suite, "suite", {"schemaVersion", "suiteId", "provenance", "cases"})
    if item["schemaVersion"] != SEMANTIC_QUALITY_SUITE_VERSION:
        raise SemanticQualityError("suite.schemaVersion is unsupported")
    _identifier(item["suiteId"], "suite.suiteId")
    provenance = _exact(
        item["provenance"],
        "suite.provenance",
        {"classification", "origin", "license", "dependsOnNonpublicMaterial"},
    )
    if provenance["classification"] != "SYNTHETIC_PUBLIC" or provenance["dependsOnNonpublicMaterial"] is not False:
        raise SemanticQualityError(
            "semantic quality suites must be synthetic public and independent of nonpublic material",
            "semantic_quality_fixture_invalid",
        )
    _text(provenance["origin"], "suite.provenance.origin", maximum=2_000)
    _text(provenance["license"], "suite.provenance.license", maximum=200)
    if not isinstance(item["cases"], list) or not item["cases"] or len(item["cases"]) > 1_000:
        raise SemanticQualityError("suite.cases must be a non-empty array with at most 1000 cases")
    seen: set[str] = set()
    for index, raw in enumerate(item["cases"]):
        case = _validate_case(raw, f"suite.cases[{index}]")
        if case["caseId"] in seen:
            raise SemanticQualityError(f"suite.cases repeats {case['caseId']}")
        seen.add(case["caseId"])
    if item["cases"] != sorted(item["cases"], key=lambda case: case["caseId"]):
        raise SemanticQualityError("suite.cases must be sorted by caseId")
    return suite


def build_semantic_quality_case_from_golden(
    expected: Mapping[str, Any],
    source_text: str,
    observation: Mapping[str, Any],
    *,
    category: str = "golden",
    previous_source_text: str | None = None,
    previous_observation: Mapping[str, Any] | None = None,
    stable_object_ids: Sequence[str] = (),
    stable_relationship_ids: Sequence[str] = (),
    stable_claim_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Build one strict suite case from the repository's golden narrative contract."""

    oracle = golden_semantic_quality_oracle(expected, source_text)
    normalized = normalize_semantic_quality_observation(observation, source_text=source_text)
    previous: dict[str, Any] | None = None
    if (previous_source_text is None) != (previous_observation is None):
        raise SemanticQualityError("previous source and observation must be supplied together")
    if previous_source_text is not None and previous_observation is not None:
        previous = {
            "source": {
                "digest": _digest_text(previous_source_text),
                "text": previous_source_text,
                "offsetBasis": OFFSET_BASIS,
            },
            "observation": normalize_semantic_quality_observation(
                previous_observation, source_text=previous_source_text
            ),
        }
    case = {
        "caseId": expected["fixtureId"],
        "category": category,
        "source": {"digest": _digest_text(source_text), "text": source_text, "offsetBasis": OFFSET_BASIS},
        "oracle": oracle,
        "observation": normalized,
        "previous": previous,
        "stability": {
            "objectIds": sorted(stable_object_ids),
            "relationshipIds": sorted(stable_relationship_ids),
            "claimIds": sorted(stable_claim_ids),
        },
    }
    return _validate_case(case, "case")


def _issue(code: str, item_type: str, item_id: str, severity: str = "error") -> dict[str, str]:
    return {"code": code, "itemType": item_type, "itemId": item_id, "severity": severity}


def _anchor_signature(anchor: Mapping[str, Any]) -> tuple[int, int, str]:
    return (anchor["startOffset"], anchor["endOffset"], anchor["quoteDigest"])


def _anchor_analysis(
    source: Mapping[str, Any],
    oracle: Mapping[str, Any],
    observation: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, set[str]], set[str], list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    observed_by_id = {item["anchorId"]: item for item in observation["anchors"]}
    referenced = {
        anchor_id
        for field, identity in (("objects", "objectId"), ("relationships", "relationshipId"), ("claims", "claimId"))
        for item in observation[field]
        for anchor_id in item["anchorIds"]
    }
    valid_ids: set[str] = set()
    mapped_oracle: dict[str, set[str]] = defaultdict(set)
    oracle_by_signature: dict[tuple[int, int, str], set[str]] = defaultdict(set)
    for anchor in oracle["anchors"]:
        oracle_by_signature[_anchor_signature(anchor)].add(anchor["anchorId"])
    for anchor_id, anchor in observed_by_id.items():
        code: str | None = None
        if anchor["sourceDigest"] != source["digest"]:
            code = "anchor-source-digest-mismatch"
        elif anchor["quoteDigest"] != _digest_text(anchor["quote"]):
            code = "anchor-quote-digest-mismatch"
        elif anchor["endOffset"] > len(source["text"]):
            code = "anchor-offset-out-of-range"
        elif source["text"][anchor["startOffset"] : anchor["endOffset"]] != anchor["quote"]:
            code = "anchor-quote-offset-mismatch"
        if code is None:
            valid_ids.add(anchor_id)
            mapped_oracle[anchor_id].update(oracle_by_signature.get(_anchor_signature(anchor), set()))
        else:
            issues.append(_issue(code, "anchor", anchor_id))
    missing = sorted(referenced - set(observed_by_id))
    for anchor_id in missing:
        issues.append(_issue("anchor-reference-missing", "anchor", anchor_id))
    total = len(observed_by_id) + len(missing)
    valid = len(valid_ids)
    metrics = {
        "valid": valid,
        "invalid": total - valid,
        "total": total,
        "validity": _ratio(valid, total),
    }
    return metrics, dict(mapped_oracle), valid_ids, issues


def _kind_compatible(observed: str, expected: str) -> bool:
    observed_name, expected_name = _normalize(observed), _normalize(expected)
    if observed_name == expected_name:
        return True
    families = (
        {"entity", "person", "character"},
        {"location", "place"},
        {"artifact", "object", "item"},
        {"system", "world-system"},
    )
    return any(observed_name in family and expected_name in family for family in families)


def _grounded(
    anchor_ids: Iterable[str],
    expected_anchor_ids: Iterable[str],
    anchor_map: Mapping[str, set[str]],
) -> bool:
    expected = set(expected_anchor_ids)
    return any(anchor_map.get(anchor_id, set()) & expected for anchor_id in anchor_ids)


def _object_edge_score(observed: Mapping[str, Any], expected: Mapping[str, Any]) -> int:
    if not _kind_compatible(observed["kind"], expected["kind"]):
        return 0
    observed_canonical = _normalize(observed["canonicalName"])
    observed_names = {observed_canonical, *(_normalize(alias) for alias in observed["aliases"])}
    expected_canonical = _normalize(expected["canonicalName"])
    expected_names = {expected_canonical, *(_normalize(alias) for alias in expected["aliases"])}
    if not observed_names & expected_names:
        return 0
    score = 1
    if observed_canonical == expected_canonical:
        score = 4
    elif observed_canonical in expected_names:
        score = 3
    elif expected_canonical in observed_names:
        score = 2
    if observed["objectId"] == expected["objectId"]:
        score += 2
    return score


def _match_objects(
    oracle: Mapping[str, Any],
    observation: Mapping[str, Any],
    anchor_map: Mapping[str, set[str]],
    *,
    require_grounding: bool = True,
) -> tuple[dict[str, str], dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    expected_by_id = {item["objectId"]: item for item in oracle["objects"]}
    observed_by_id = {item["objectId"]: item for item in observation["objects"]}
    edges: list[tuple[int, str, str, bool]] = []
    for observed in observation["objects"]:
        for expected in oracle["objects"]:
            score = _object_edge_score(observed, expected)
            if not score:
                continue
            grounded = _grounded(observed["anchorIds"], expected["anchorIds"], anchor_map)
            edges.append((score + (20 if grounded else 0), observed["objectId"], expected["objectId"], grounded))
    edges.sort(key=lambda edge: (-edge[0], edge[1], edge[2]))
    matched_observed: set[str] = set()
    matched_expected: set[str] = set()
    matches: dict[str, str] = {}
    issues: list[dict[str, str]] = []
    ungrounded_candidates: set[str] = set()
    for _, observed_id, expected_id, grounded in edges:
        if observed_id in matched_observed or expected_id in matched_expected:
            continue
        if require_grounding and not grounded:
            ungrounded_candidates.add(observed_id)
            continue
        matches[observed_id] = expected_id
        matched_observed.add(observed_id)
        matched_expected.add(expected_id)
    for observed_id in sorted(ungrounded_candidates - matched_observed):
        issues.append(_issue("object-anchor-mismatch", "object", observed_id))
    for observed_id in sorted(set(observed_by_id) - matched_observed):
        issues.append(_issue("object-unmatched-or-duplicate", "object", observed_id))
    for expected_id in sorted(set(expected_by_id) - matched_expected):
        issues.append(_issue("object-missed", "oracle-object", expected_id))

    object_metrics = _prf(
        len(matches),
        len(observed_by_id) - len(matches),
        len(expected_by_id) - len(matches),
    )
    alias_true = alias_false = alias_missed = 0
    for observed_id, expected_id in matches.items():
        predicted = {_normalize(alias) for alias in observed_by_id[observed_id]["aliases"]}
        wanted = {_normalize(alias) for alias in expected_by_id[expected_id]["aliases"]}
        alias_true += len(predicted & wanted)
        alias_false += len(predicted - wanted)
        alias_missed += len(wanted - predicted)
    for observed_id in set(observed_by_id) - set(matches):
        alias_false += len({_normalize(alias) for alias in observed_by_id[observed_id]["aliases"]})
    for expected_id in set(expected_by_id) - set(matches.values()):
        alias_missed += len({_normalize(alias) for alias in expected_by_id[expected_id]["aliases"]})
    alias_metrics = _prf(alias_true, alias_false, alias_missed)
    alias_metrics["accuracy"] = alias_metrics["f1"]
    return matches, object_metrics, alias_metrics, issues


def _name_resolution(oracle: Mapping[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for item in oracle["objects"]:
        for name in [item["canonicalName"], *item["aliases"], item["objectId"]]:
            result[_normalize(name)].add(item["objectId"])
    return dict(result)


def _resolve_object_ref(
    reference: str,
    object_matches: Mapping[str, str],
    oracle_ids: set[str],
    name_resolution: Mapping[str, set[str]],
) -> str | None:
    if reference in object_matches:
        return object_matches[reference]
    if reference in oracle_ids:
        return reference
    candidates = name_resolution.get(_normalize(reference), set())
    return next(iter(candidates)) if len(candidates) == 1 else None


def _relationship_signature(
    source_id: str,
    target_id: str,
    relationship_type: str,
    direction: str,
) -> tuple[str, str, str, str]:
    if direction == "undirected" and target_id < source_id:
        source_id, target_id = target_id, source_id
    return (source_id, _normalize(relationship_type), target_id, direction)


def _match_relationships(
    oracle: Mapping[str, Any],
    observation: Mapping[str, Any],
    anchor_map: Mapping[str, set[str]],
    object_matches: Mapping[str, str],
    *,
    require_grounding: bool = True,
) -> tuple[dict[str, str], dict[str, Any], list[dict[str, str]]]:
    expected_by_id = {item["relationshipId"]: item for item in oracle["relationships"]}
    expected_by_signature: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in oracle["relationships"]:
        expected_by_signature[
            _relationship_signature(
                item["sourceObjectId"], item["targetObjectId"], item["type"], item["direction"]
            )
        ].append(item)
    oracle_ids = {item["objectId"] for item in oracle["objects"]}
    names = _name_resolution(oracle)
    candidates: list[tuple[int, str, str, bool]] = []
    unresolved: set[str] = set()
    for observed in observation["relationships"]:
        source_id = _resolve_object_ref(observed["sourceRef"], object_matches, oracle_ids, names)
        target_id = _resolve_object_ref(observed["targetRef"], object_matches, oracle_ids, names)
        if source_id is None or target_id is None:
            unresolved.add(observed["relationshipId"])
            continue
        signature = _relationship_signature(source_id, target_id, observed["type"], observed["direction"])
        for expected in expected_by_signature.get(signature, []):
            grounded = _grounded(observed["anchorIds"], expected["anchorIds"], anchor_map)
            score = 2 if observed["relationshipId"] == expected["relationshipId"] else 1
            candidates.append((score + (20 if grounded else 0), observed["relationshipId"], expected["relationshipId"], grounded))
    candidates.sort(key=lambda edge: (-edge[0], edge[1], edge[2]))
    matches: dict[str, str] = {}
    matched_expected: set[str] = set()
    ungrounded: set[str] = set()
    for _, observed_id, expected_id, grounded in candidates:
        if observed_id in matches or expected_id in matched_expected:
            continue
        if require_grounding and not grounded:
            ungrounded.add(observed_id)
            continue
        matches[observed_id] = expected_id
        matched_expected.add(expected_id)
    issues: list[dict[str, str]] = []
    for observed_id in sorted(ungrounded - set(matches)):
        issues.append(_issue("relationship-anchor-mismatch", "relationship", observed_id))
    for observed_id in sorted(set(item["relationshipId"] for item in observation["relationships"]) - set(matches)):
        code = "relationship-endpoint-unresolved" if observed_id in unresolved else "relationship-unmatched-or-duplicate"
        issues.append(_issue(code, "relationship", observed_id))
    for expected_id in sorted(set(expected_by_id) - matched_expected):
        issues.append(_issue("relationship-missed", "oracle-relationship", expected_id))
    metrics = _prf(
        len(matches),
        len(observation["relationships"]) - len(matches),
        len(oracle["relationships"]) - len(matches),
    )
    return matches, metrics, issues


def _claim_signature(item: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        _normalize(item["kind"]),
        _normalize(item["subject"]),
        _normalize(item["predicate"]),
        _normalize(item["object"]),
    )


def _claim_status_compatible(observed: str, expected: str) -> bool:
    if expected == "ambiguous":
        return observed in {"ambiguous", "conflicting"}
    return observed == expected


def _match_claims(
    oracle: Mapping[str, Any],
    observation: Mapping[str, Any],
    anchor_map: Mapping[str, set[str]],
    *,
    require_grounding: bool = True,
) -> tuple[dict[str, str], dict[str, Any], list[dict[str, str]]]:
    expected_by_id = {item["claimId"]: item for item in oracle["claims"]}
    expected_by_signature: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in oracle["claims"]:
        expected_by_signature[_claim_signature(item)].append(item)
    asserted = [item for item in observation["claims"] if item["status"] != "insufficient-evidence"]
    abstained = len(observation["claims"]) - len(asserted)
    candidates: list[tuple[int, str, str, bool, bool]] = []
    flattened: set[str] = set()
    for observed in asserted:
        for expected in expected_by_signature.get(_claim_signature(observed), []):
            status_ok = _claim_status_compatible(observed["status"], expected["status"])
            if expected["status"] == "ambiguous" and not status_ok:
                flattened.add(observed["claimId"])
            grounded = _grounded(observed["anchorIds"], expected["anchorIds"], anchor_map)
            score = 2 if observed["claimId"] == expected["claimId"] else 1
            candidates.append((score + (20 if grounded else 0), observed["claimId"], expected["claimId"], grounded, status_ok))
    candidates.sort(key=lambda edge: (-edge[0], edge[1], edge[2]))
    matches: dict[str, str] = {}
    matched_expected: set[str] = set()
    ungrounded: set[str] = set()
    for _, observed_id, expected_id, grounded, status_ok in candidates:
        if observed_id in matches or expected_id in matched_expected or not status_ok:
            continue
        if require_grounding and not grounded:
            ungrounded.add(observed_id)
            continue
        matches[observed_id] = expected_id
        matched_expected.add(expected_id)
    issues: list[dict[str, str]] = []
    for observed_id in sorted(flattened - set(matches)):
        issues.append(_issue("claim-ambiguity-flattened", "claim", observed_id))
    for observed_id in sorted(ungrounded - set(matches)):
        issues.append(_issue("claim-anchor-mismatch", "claim", observed_id))
    for observed_id in sorted(set(item["claimId"] for item in asserted) - set(matches)):
        issues.append(_issue("claim-unsupported-or-duplicate", "claim", observed_id))
    for expected_id in sorted(set(expected_by_id) - matched_expected):
        issues.append(_issue("claim-missed", "oracle-claim", expected_id))
    supported = len(matches)
    unsupported = len(asserted) - supported
    missed = len(expected_by_id) - supported
    metrics = {
        "supported": supported,
        "unsupported": unsupported,
        "missed": missed,
        "abstained": abstained,
        "totalAsserted": len(asserted),
        "recall": _ratio(supported, len(expected_by_id)),
        "unsupportedRate": _ratio(unsupported, len(asserted), empty=0.0),
    }
    return matches, metrics, issues


def _calibration(samples: Sequence[tuple[float, int]]) -> dict[str, Any]:
    bins: list[list[tuple[float, int]]] = [[] for _ in range(10)]
    squared_error = 0.0
    for confidence, label in samples:
        squared_error += (confidence - label) ** 2
        bins[min(9, int(confidence * 10))].append((confidence, label))
    details: list[dict[str, Any]] = []
    ece = 0.0
    total = len(samples)
    for index, values in enumerate(bins):
        if values:
            mean_confidence = sum(item[0] for item in values) / len(values)
            accuracy = sum(item[1] for item in values) / len(values)
            gap = abs(mean_confidence - accuracy)
            if total:
                ece += len(values) / total * gap
        else:
            mean_confidence = accuracy = gap = 0.0
        details.append(
            {
                "bin": index,
                "lowerInclusive": _score(index / 10),
                "upperInclusive": _score((index + 1) / 10),
                "count": len(values),
                "meanConfidence": _score(mean_confidence),
                "accuracy": _score(accuracy),
                "absoluteGap": _score(gap),
            }
        )
    brier = squared_error / total if total else 1.0
    return {
        "sampleCount": total,
        "brierScore": _score(brier),
        "expectedCalibrationError": _score(ece if total else 1.0),
        "calibrationScore": _score(1.0 - brier),
        "bins": details,
    }


def _semantic_object_matches(
    oracle: Mapping[str, Any], observation: Mapping[str, Any]
) -> dict[str, str]:
    empty_map: dict[str, set[str]] = {}
    matches, _, _, _ = _match_objects(
        oracle, observation, empty_map, require_grounding=False
    )
    return matches


def _semantic_relationship_matches(
    oracle: Mapping[str, Any], observation: Mapping[str, Any], object_matches: Mapping[str, str]
) -> dict[str, str]:
    matches, _, _ = _match_relationships(
        oracle, observation, {}, object_matches, require_grounding=False
    )
    return matches


def _semantic_claim_matches(
    oracle: Mapping[str, Any], observation: Mapping[str, Any]
) -> dict[str, str]:
    matches, _, _ = _match_claims(oracle, observation, {}, require_grounding=False)
    return matches


def _incremental_metrics(
    case: Mapping[str, Any],
    current_object_matches: Mapping[str, str],
    current_relationship_matches: Mapping[str, str],
    current_claim_matches: Mapping[str, str],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    stability = case["stability"]
    total = sum(len(stability[field]) for field in stability)
    if not total:
        return {"stable": 0, "unstable": 0, "total": 0, "stability": 0.0}, []
    previous = case["previous"]
    if previous is None:  # validated suites cannot reach this branch
        raise SemanticQualityError("incremental stability requires a previous observation")
    previous_observation = previous["observation"]
    previous_objects = _semantic_object_matches(case["oracle"], previous_observation)
    previous_relationships = _semantic_relationship_matches(
        case["oracle"], previous_observation, previous_objects
    )
    previous_claims = _semantic_claim_matches(case["oracle"], previous_observation)
    pairs = (
        ("objectIds", "object", current_object_matches, previous_objects),
        ("relationshipIds", "relationship", current_relationship_matches, previous_relationships),
        ("claimIds", "claim", current_claim_matches, previous_claims),
    )
    stable = 0
    issues: list[dict[str, str]] = []
    for field, item_type, current, prior in pairs:
        current_by_oracle = {oracle_id: observed_id for observed_id, oracle_id in current.items()}
        prior_by_oracle = {oracle_id: observed_id for observed_id, oracle_id in prior.items()}
        for oracle_id in stability[field]:
            if current_by_oracle.get(oracle_id) and current_by_oracle.get(oracle_id) == prior_by_oracle.get(oracle_id):
                stable += 1
            else:
                issues.append(_issue("incremental-identity-churn-or-missing", f"oracle-{item_type}", oracle_id))
    return {
        "stable": stable,
        "unstable": total - stable,
        "total": total,
        "stability": _ratio(stable, total),
    }, issues


def _empty_internal_counts() -> dict[str, Any]:
    return {
        "object": Counter(),
        "relationship": Counter(),
        "aliases": Counter(),
        "anchors": Counter(),
        "claims": Counter(),
        "incremental": Counter(),
        "calibrationSamples": [],
        "coverage": Counter(),
    }


def _evaluate_case(
    case: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    anchor_metrics, anchor_map, _, anchor_issues = _anchor_analysis(
        case["source"], case["oracle"], case["observation"]
    )
    object_matches, object_metrics, alias_metrics, object_issues = _match_objects(
        case["oracle"], case["observation"], anchor_map
    )
    relationship_matches, relationship_metrics, relationship_issues = _match_relationships(
        case["oracle"], case["observation"], anchor_map, object_matches
    )
    claim_matches, claim_metrics, claim_issues = _match_claims(
        case["oracle"], case["observation"], anchor_map
    )
    incremental_metrics, incremental_issues = _incremental_metrics(
        case, object_matches, relationship_matches, claim_matches
    )

    samples: list[tuple[float, int]] = []
    for item in case["observation"]["objects"]:
        samples.append((float(item["confidence"]), int(item["objectId"] in object_matches)))
    for item in case["observation"]["relationships"]:
        samples.append((float(item["confidence"]), int(item["relationshipId"] in relationship_matches)))
    for item in case["observation"]["claims"]:
        if item["status"] != "insufficient-evidence":
            samples.append((float(item["confidence"]), int(item["claimId"] in claim_matches)))
    calibration = _calibration(samples)

    metrics = {
        "objects": object_metrics,
        "relationships": relationship_metrics,
        "aliases": alias_metrics,
        "anchors": anchor_metrics,
        "claims": claim_metrics,
        "confidence": calibration,
        "incremental": incremental_metrics,
    }
    issue_values = sorted(
        [*anchor_issues, *object_issues, *relationship_issues, *claim_issues, *incremental_issues],
        key=lambda item: (item["severity"], item["code"], item["itemType"], item["itemId"]),
    )
    report_case = {
        "caseId": case["caseId"],
        "category": case["category"],
        "caseDigest": _digest_value(case),
        "sourceDigest": case["source"]["digest"],
        "observationDigest": case["observation"]["observationDigest"],
        "inputContract": case["observation"]["origin"]["artifactSchemaVersion"],
        "metrics": metrics,
        "issues": issue_values,
    }

    internal = _empty_internal_counts()
    for key in ("truePositive", "falsePositive", "falseNegative"):
        internal["object"][key] += object_metrics[key]
        internal["relationship"][key] += relationship_metrics[key]
        internal["aliases"][key] += alias_metrics[key]
    for key in ("valid", "invalid", "total"):
        internal["anchors"][key] += anchor_metrics[key]
    for key in ("supported", "unsupported", "missed", "abstained", "totalAsserted"):
        internal["claims"][key] += claim_metrics[key]
    for key in ("stable", "unstable", "total"):
        internal["incremental"][key] += incremental_metrics[key]
    internal["calibrationSamples"].extend(samples)
    internal["coverage"].update(
        {
            "caseCount": 1,
            "oracleObjectCount": len(case["oracle"]["objects"]),
            "oracleRelationshipCount": len(case["oracle"]["relationships"]),
            "oracleAliasCount": sum(len(item["aliases"]) for item in case["oracle"]["objects"]),
            "oracleAnchorCount": len(case["oracle"]["anchors"]),
            "oracleClaimCount": len(case["oracle"]["claims"]),
            "confidenceSampleCount": len(samples),
            "incrementalItemCount": incremental_metrics["total"],
        }
    )
    return report_case, internal


def _merge_internal(target: dict[str, Any], source: Mapping[str, Any]) -> None:
    for field in ("object", "relationship", "aliases", "anchors", "claims", "incremental", "coverage"):
        target[field].update(source[field])
    target["calibrationSamples"].extend(source["calibrationSamples"])


def _metrics_from_internal(internal: Mapping[str, Any]) -> dict[str, Any]:
    objects = _prf(
        internal["object"]["truePositive"],
        internal["object"]["falsePositive"],
        internal["object"]["falseNegative"],
    )
    relationships = _prf(
        internal["relationship"]["truePositive"],
        internal["relationship"]["falsePositive"],
        internal["relationship"]["falseNegative"],
    )
    aliases = _prf(
        internal["aliases"]["truePositive"],
        internal["aliases"]["falsePositive"],
        internal["aliases"]["falseNegative"],
    )
    aliases["accuracy"] = aliases["f1"]
    anchors = {
        "valid": internal["anchors"]["valid"],
        "invalid": internal["anchors"]["invalid"],
        "total": internal["anchors"]["total"],
        "validity": _ratio(internal["anchors"]["valid"], internal["anchors"]["total"]),
    }
    claims = {
        "supported": internal["claims"]["supported"],
        "unsupported": internal["claims"]["unsupported"],
        "missed": internal["claims"]["missed"],
        "abstained": internal["claims"]["abstained"],
        "totalAsserted": internal["claims"]["totalAsserted"],
        "recall": _ratio(
            internal["claims"]["supported"],
            internal["claims"]["supported"] + internal["claims"]["missed"],
        ),
        "unsupportedRate": _ratio(
            internal["claims"]["unsupported"], internal["claims"]["totalAsserted"], empty=0.0
        ),
    }
    incremental = {
        "stable": internal["incremental"]["stable"],
        "unstable": internal["incremental"]["unstable"],
        "total": internal["incremental"]["total"],
        "stability": _ratio(internal["incremental"]["stable"], internal["incremental"]["total"]),
    }
    return {
        "objects": objects,
        "relationships": relationships,
        "aliases": aliases,
        "anchors": anchors,
        "claims": claims,
        "confidence": _calibration(internal["calibrationSamples"]),
        "incremental": incremental,
    }


def _heuristic_observation(source: Mapping[str, Any], oracle: Mapping[str, Any]) -> dict[str, Any]:
    """Oracle-name lexicon baseline; deliberately performs no semantic inference."""

    source_normalized = _normalize(source["text"])
    oracle_anchors = {item["anchorId"]: item for item in oracle["anchors"]}
    selected_anchor_ids: set[str] = set()
    objects: list[dict[str, Any]] = []
    for item in oracle["objects"]:
        if _normalize(item["canonicalName"]) not in source_normalized:
            continue
        selected_anchor_ids.update(item["anchorIds"])
        objects.append(
            {
                "objectId": f"heuristic-object-{_digest_text(item['objectId'])[:20]}",
                "kind": item["kind"],
                "canonicalName": item["canonicalName"],
                "aliases": [],
                "anchorIds": sorted(item["anchorIds"]),
                "confidence": 0.5,
            }
        )
    anchors = [
        {
            "anchorId": anchor_id,
            "role": "evidence",
            "startOffset": oracle_anchors[anchor_id]["startOffset"],
            "endOffset": oracle_anchors[anchor_id]["endOffset"],
            "quote": oracle_anchors[anchor_id]["quote"],
            "quoteDigest": oracle_anchors[anchor_id]["quoteDigest"],
            "sourceDigest": source["digest"],
            "offsetBasis": OFFSET_BASIS,
        }
        for anchor_id in sorted(selected_anchor_ids)
    ]
    origin = {
        "artifactSchemaVersion": SEMANTIC_QUALITY_OBSERVATION_VERSION,
        "artifactDigest": _digest_value(
            {
                "baselineVersion": HEURISTIC_BASELINE_VERSION,
                "sourceDigest": source["digest"],
                "oracleDigest": _digest_value(oracle),
            }
        ),
        "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
        "heuristic": True,
    }
    return validate_semantic_quality_observation(
        _seal_observation(
            source_digest=source["digest"],
            origin=origin,
            anchors=anchors,
            objects=objects,
            relationships=[],
            claims=[],
        )
    )


def _heuristic_case(case: Mapping[str, Any]) -> dict[str, Any]:
    result = _copy(case)
    result["observation"] = _heuristic_observation(case["source"], case["oracle"])
    if case["previous"] is not None:
        result["previous"]["observation"] = _heuristic_observation(
            case["previous"]["source"], case["oracle"]
        )
    return result


def _metric_values(metrics: Mapping[str, Any]) -> dict[str, float]:
    return {
        "objectPrecision": metrics["objects"]["precision"],
        "objectRecall": metrics["objects"]["recall"],
        "relationshipPrecision": metrics["relationships"]["precision"],
        "relationshipRecall": metrics["relationships"]["recall"],
        "aliasAccuracy": metrics["aliases"]["accuracy"],
        "anchorValidity": metrics["anchors"]["validity"],
        "confidenceCalibration": metrics["confidence"]["calibrationScore"],
        "claimRecall": metrics["claims"]["recall"],
        "incrementalStability": metrics["incremental"]["stability"],
        "unsupportedClaimRate": metrics["claims"]["unsupportedRate"],
    }


def _gates(
    metric_values: Mapping[str, float],
    coverage: Mapping[str, int],
    thresholds: Mapping[str, Any],
) -> list[dict[str, Any]]:
    gates: list[dict[str, Any]] = []
    for name in MINIMUM_METRICS:
        threshold = thresholds["metricMinimums"][name]
        actual = metric_values[name]
        gates.append(
            {
                "name": f"minimum:{name}",
                "kind": "quality",
                "metric": name,
                "comparator": "greater-than-or-equal",
                "threshold": threshold,
                "actual": actual,
                "passed": actual >= threshold,
            }
        )
    for name in MAXIMUM_METRICS:
        threshold = thresholds["metricMaximums"][name]
        actual = metric_values[name]
        gates.append(
            {
                "name": f"maximum:{name}",
                "kind": "quality",
                "metric": name,
                "comparator": "less-than-or-equal",
                "threshold": threshold,
                "actual": actual,
                "passed": actual <= threshold,
            }
        )
    for name in COVERAGE_METRICS:
        threshold = thresholds["coverageMinimums"][name]
        actual = int(coverage[name])
        gates.append(
            {
                "name": f"coverage:{name}",
                "kind": "coverage",
                "metric": name,
                "comparator": "greater-than-or-equal",
                "threshold": threshold,
                "actual": actual,
                "passed": actual >= threshold,
            }
        )
    return gates


def _sensitive_strings(suite: Mapping[str, Any]) -> set[str]:
    values: set[str] = set()
    for case in suite["cases"]:
        values.add(case["source"]["text"])
        if case["previous"] is not None:
            values.add(case["previous"]["source"]["text"])
        for anchor in case["oracle"]["anchors"]:
            values.add(anchor["quote"])
        for claim in case["oracle"]["claims"]:
            values.update(value for value in (claim["subject"], claim["object"]) if any(char.isspace() for char in value))
        for anchor in case["observation"]["anchors"]:
            values.add(anchor["quote"])
        for claim in case["observation"]["claims"]:
            values.update(value for value in (claim["subject"], claim["object"]) if any(char.isspace() for char in value))
    return {value for value in values if len(value) >= 8}


def _assert_report_body_free(report: Mapping[str, Any], suite: Mapping[str, Any]) -> None:
    serialized = _canonical_json(report)
    for sensitive in _sensitive_strings(suite):
        if sensitive in serialized:
            raise SemanticQualityError(
                "semantic quality report leaked manuscript or semantic body text",
                "semantic_quality_body_leak",
            )


def evaluate_semantic_quality(
    suite: Mapping[str, Any],
    thresholds: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate a synthetic suite deterministically and emit a body-free sealed report."""

    checked_suite = validate_semantic_quality_suite(suite)
    checked_thresholds = validate_semantic_quality_thresholds(
        thresholds if thresholds is not None else default_semantic_quality_thresholds()
    )
    case_reports: list[dict[str, Any]] = []
    aggregate_internal = _empty_internal_counts()
    baseline_internal = _empty_internal_counts()
    for case in checked_suite["cases"]:
        case_report, internal = _evaluate_case(case)
        case_reports.append(case_report)
        _merge_internal(aggregate_internal, internal)
        _, baseline_counts = _evaluate_case(_heuristic_case(case))
        _merge_internal(baseline_internal, baseline_counts)
    aggregate_metrics = _metrics_from_internal(aggregate_internal)
    baseline_metrics = _metrics_from_internal(baseline_internal)
    values = _metric_values(aggregate_metrics)
    baseline_values = _metric_values(baseline_metrics)
    coverage = {name: int(aggregate_internal["coverage"][name]) for name in COVERAGE_METRICS}
    gates = _gates(values, coverage, checked_thresholds)
    report: dict[str, Any] = {
        "schemaVersion": SEMANTIC_QUALITY_REPORT_VERSION,
        "harness": {
            "id": "hapa-semantic-quality-harness",
            "version": SEMANTIC_QUALITY_HARNESS_VERSION,
            "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
            "deterministic": True,
            "failClosed": True,
            "offsetBasis": OFFSET_BASIS,
            "manuscriptBodiesIncluded": False,
        },
        "suite": {
            "suiteId": checked_suite["suiteId"],
            "suiteDigest": _digest_value(checked_suite),
            "caseCount": len(checked_suite["cases"]),
            "inputContracts": sorted(
                {case["observation"]["origin"]["artifactSchemaVersion"] for case in checked_suite["cases"]}
            ),
        },
        "thresholds": {
            "profileId": checked_thresholds["profileId"],
            "thresholdsDigest": _digest_value(checked_thresholds),
        },
        "cases": case_reports,
        "aggregate": {"metrics": aggregate_metrics, "coverage": coverage},
        "heuristicBaseline": {
            "classification": "HEURISTIC_NON_SEMANTIC_BASELINE",
            "label": "Oracle-name exact-match lexical baseline",
            "version": HEURISTIC_BASELINE_VERSION,
            "limitations": [
                "oracle-name-lexicon-assisted",
                "no-alias-discovery",
                "no-relationship-reasoning",
                "no-claim-reasoning",
                "not-a-provider-quality-claim",
            ],
            "metrics": baseline_metrics,
            "deltas": {
                name: round(values[name] - baseline_values[name], 6)
                for name in (*MINIMUM_METRICS, *MAXIMUM_METRICS)
            },
        },
        "gates": gates,
        "passed": all(gate["passed"] for gate in gates),
        "reportDigest": "",
    }
    report["reportDigest"] = _digest_value({key: value for key, value in report.items() if key != "reportDigest"})
    _assert_report_body_free(report, checked_suite)
    return validate_semantic_quality_report(report)


def _validate_prf(value: Any, path: str, *, alias: bool = False) -> dict[str, Any]:
    fields = {"truePositive", "falsePositive", "falseNegative", "precision", "recall", "f1"}
    if alias:
        fields.add("accuracy")
    item = _exact(value, path, fields)
    for key in ("truePositive", "falsePositive", "falseNegative"):
        _integer(item[key], f"{path}.{key}")
    for key in ("precision", "recall", "f1"):
        _number(item[key], f"{path}.{key}")
    expected = _prf(item["truePositive"], item["falsePositive"], item["falseNegative"])
    if any(item[key] != expected[key] for key in expected):
        raise SemanticQualityError(f"{path} derived values are inconsistent", "semantic_quality_tamper")
    if alias:
        _number(item["accuracy"], f"{path}.accuracy")
        if item["accuracy"] != item["f1"]:
            raise SemanticQualityError(f"{path}.accuracy must equal micro F1")
    return item


def _validate_anchor_metrics(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"valid", "invalid", "total", "validity"})
    for key in ("valid", "invalid", "total"):
        _integer(item[key], f"{path}.{key}")
    _number(item["validity"], f"{path}.validity")
    if item["valid"] + item["invalid"] != item["total"] or item["validity"] != _ratio(item["valid"], item["total"]):
        raise SemanticQualityError(f"{path} derived values are inconsistent", "semantic_quality_tamper")
    return item


def _validate_claim_metrics(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"supported", "unsupported", "missed", "abstained", "totalAsserted", "recall", "unsupportedRate"},
    )
    for key in ("supported", "unsupported", "missed", "abstained", "totalAsserted"):
        _integer(item[key], f"{path}.{key}")
    for key in ("recall", "unsupportedRate"):
        _number(item[key], f"{path}.{key}")
    if item["totalAsserted"] != item["supported"] + item["unsupported"]:
        raise SemanticQualityError(f"{path}.totalAsserted is inconsistent")
    expected_recall = _ratio(item["supported"], item["supported"] + item["missed"])
    expected_rate = _ratio(item["unsupported"], item["totalAsserted"], empty=0.0)
    if item["recall"] != expected_recall or item["unsupportedRate"] != expected_rate:
        raise SemanticQualityError(f"{path} derived rates are inconsistent", "semantic_quality_tamper")
    return item


def _validate_incremental_metrics(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"stable", "unstable", "total", "stability"})
    for key in ("stable", "unstable", "total"):
        _integer(item[key], f"{path}.{key}")
    _number(item["stability"], f"{path}.stability")
    if item["stable"] + item["unstable"] != item["total"] or item["stability"] != _ratio(item["stable"], item["total"]):
        raise SemanticQualityError(f"{path} derived values are inconsistent", "semantic_quality_tamper")
    return item


def _validate_confidence_metrics(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"sampleCount", "brierScore", "expectedCalibrationError", "calibrationScore", "bins"},
    )
    sample_count = _integer(item["sampleCount"], f"{path}.sampleCount")
    for key in ("brierScore", "expectedCalibrationError", "calibrationScore"):
        _number(item[key], f"{path}.{key}")
    if item["calibrationScore"] != _score(1.0 - item["brierScore"]):
        raise SemanticQualityError(f"{path}.calibrationScore is inconsistent", "semantic_quality_tamper")
    if not isinstance(item["bins"], list) or len(item["bins"]) != 10:
        raise SemanticQualityError(f"{path}.bins must contain exactly ten bins")
    total = 0
    for index, raw in enumerate(item["bins"]):
        bin_item = _exact(
            raw,
            f"{path}.bins[{index}]",
            {"bin", "lowerInclusive", "upperInclusive", "count", "meanConfidence", "accuracy", "absoluteGap"},
        )
        if _integer(bin_item["bin"], f"{path}.bins[{index}].bin", maximum=9) != index:
            raise SemanticQualityError(f"{path}.bins must be ordered")
        for key in ("lowerInclusive", "upperInclusive", "meanConfidence", "accuracy", "absoluteGap"):
            _number(bin_item[key], f"{path}.bins[{index}].{key}")
        count = _integer(bin_item["count"], f"{path}.bins[{index}].count")
        total += count
        if bin_item["lowerInclusive"] != _score(index / 10) or bin_item["upperInclusive"] != _score((index + 1) / 10):
            raise SemanticQualityError(f"{path}.bins[{index}] has invalid bounds")
        if bin_item["absoluteGap"] != _score(abs(bin_item["meanConfidence"] - bin_item["accuracy"])):
            raise SemanticQualityError(f"{path}.bins[{index}].absoluteGap is inconsistent")
    if total != sample_count:
        raise SemanticQualityError(f"{path}.sampleCount does not match bins")
    return item


def _validate_metrics(value: Any, path: str) -> dict[str, Any]:
    metrics = _exact(value, path, {"objects", "relationships", "aliases", "anchors", "claims", "confidence", "incremental"})
    _validate_prf(metrics["objects"], f"{path}.objects")
    _validate_prf(metrics["relationships"], f"{path}.relationships")
    _validate_prf(metrics["aliases"], f"{path}.aliases", alias=True)
    _validate_anchor_metrics(metrics["anchors"], f"{path}.anchors")
    _validate_claim_metrics(metrics["claims"], f"{path}.claims")
    _validate_confidence_metrics(metrics["confidence"], f"{path}.confidence")
    _validate_incremental_metrics(metrics["incremental"], f"{path}.incremental")
    return metrics


def validate_semantic_quality_report(value: Mapping[str, Any]) -> dict[str, Any]:
    report = _copy(value)
    item = _exact(
        report,
        "report",
        {
            "schemaVersion",
            "harness",
            "suite",
            "thresholds",
            "cases",
            "aggregate",
            "heuristicBaseline",
            "gates",
            "passed",
            "reportDigest",
        },
    )
    if item["schemaVersion"] != SEMANTIC_QUALITY_REPORT_VERSION:
        raise SemanticQualityError("report.schemaVersion is unsupported")
    harness = _exact(
        item["harness"],
        "report.harness",
        {"id", "version", "normalizerVersion", "deterministic", "failClosed", "offsetBasis", "manuscriptBodiesIncluded"},
    )
    if harness != {
        "id": "hapa-semantic-quality-harness",
        "version": SEMANTIC_QUALITY_HARNESS_VERSION,
        "normalizerVersion": SEMANTIC_QUALITY_NORMALIZER_VERSION,
        "deterministic": True,
        "failClosed": True,
        "offsetBasis": OFFSET_BASIS,
        "manuscriptBodiesIncluded": False,
    }:
        raise SemanticQualityError("report.harness contract is invalid")
    suite = _exact(item["suite"], "report.suite", {"suiteId", "suiteDigest", "caseCount", "inputContracts"})
    _identifier(suite["suiteId"], "report.suite.suiteId")
    _digest(suite["suiteDigest"], "report.suite.suiteDigest")
    case_count = _integer(suite["caseCount"], "report.suite.caseCount", minimum=1)
    contracts = _text_list(suite["inputContracts"], "report.suite.inputContracts", maximum_items=8, allow_empty=False)
    if contracts != sorted(contracts) or not set(contracts).issubset(SUPPORTED_INPUT_CONTRACTS):
        raise SemanticQualityError("report.suite.inputContracts are invalid")
    thresholds = _exact(item["thresholds"], "report.thresholds", {"profileId", "thresholdsDigest"})
    _identifier(thresholds["profileId"], "report.thresholds.profileId")
    _digest(thresholds["thresholdsDigest"], "report.thresholds.thresholdsDigest")

    if not isinstance(item["cases"], list) or len(item["cases"]) != case_count:
        raise SemanticQualityError("report.cases must match suite.caseCount")
    case_ids: list[str] = []
    for index, raw in enumerate(item["cases"]):
        case = _exact(
            raw,
            f"report.cases[{index}]",
            {"caseId", "category", "caseDigest", "sourceDigest", "observationDigest", "inputContract", "metrics", "issues"},
        )
        case_ids.append(_identifier(case["caseId"], f"report.cases[{index}].caseId"))
        if case["category"] not in CASE_CATEGORIES:
            raise SemanticQualityError(f"report.cases[{index}].category is unsupported")
        for key in ("caseDigest", "sourceDigest", "observationDigest"):
            _digest(case[key], f"report.cases[{index}].{key}")
        if case["inputContract"] not in SUPPORTED_INPUT_CONTRACTS:
            raise SemanticQualityError(f"report.cases[{index}].inputContract is unsupported")
        _validate_metrics(case["metrics"], f"report.cases[{index}].metrics")
        if not isinstance(case["issues"], list) or len(case["issues"]) > 100_000:
            raise SemanticQualityError(f"report.cases[{index}].issues must be an array")
        for issue_index, issue_raw in enumerate(case["issues"]):
            issue = _exact(
                issue_raw,
                f"report.cases[{index}].issues[{issue_index}]",
                {"code", "itemType", "itemId", "severity"},
            )
            for key in ("code", "itemType", "itemId"):
                _identifier(issue[key], f"report.cases[{index}].issues[{issue_index}].{key}")
            if issue["severity"] not in {"error", "warning"}:
                raise SemanticQualityError(f"report.cases[{index}].issues[{issue_index}].severity is unsupported")
        sorted_issues = sorted(
            case["issues"], key=lambda issue: (issue["severity"], issue["code"], issue["itemType"], issue["itemId"])
        )
        if case["issues"] != sorted_issues:
            raise SemanticQualityError(f"report.cases[{index}].issues must be sorted")
    if len(case_ids) != len(set(case_ids)) or case_ids != sorted(case_ids):
        raise SemanticQualityError("report.cases must have unique sorted case IDs")
    if set(contracts) != {case["inputContract"] for case in item["cases"]}:
        raise SemanticQualityError("report.suite.inputContracts do not match report cases")

    aggregate = _exact(item["aggregate"], "report.aggregate", {"metrics", "coverage"})
    _validate_metrics(aggregate["metrics"], "report.aggregate.metrics")
    coverage = _exact(aggregate["coverage"], "report.aggregate.coverage", set(COVERAGE_METRICS))
    for name in COVERAGE_METRICS:
        _integer(coverage[name], f"report.aggregate.coverage.{name}")
    if coverage["caseCount"] != case_count:
        raise SemanticQualityError("report.aggregate.coverage.caseCount is inconsistent")
    count_fields = {
        "objects": ("truePositive", "falsePositive", "falseNegative"),
        "relationships": ("truePositive", "falsePositive", "falseNegative"),
        "aliases": ("truePositive", "falsePositive", "falseNegative"),
        "anchors": ("valid", "invalid", "total"),
        "claims": ("supported", "unsupported", "missed", "abstained", "totalAsserted"),
        "incremental": ("stable", "unstable", "total"),
    }
    for metric_group, fields in count_fields.items():
        for field in fields:
            expected_total = sum(case["metrics"][metric_group][field] for case in item["cases"])
            if aggregate["metrics"][metric_group][field] != expected_total:
                raise SemanticQualityError(
                    f"report.aggregate.metrics.{metric_group}.{field} does not equal case totals",
                    "semantic_quality_tamper",
                )
    if aggregate["metrics"]["confidence"]["sampleCount"] != sum(
        case["metrics"]["confidence"]["sampleCount"] for case in item["cases"]
    ):
        raise SemanticQualityError(
            "report.aggregate.metrics.confidence.sampleCount does not equal case totals",
            "semantic_quality_tamper",
        )

    baseline = _exact(
        item["heuristicBaseline"],
        "report.heuristicBaseline",
        {"classification", "label", "version", "limitations", "metrics", "deltas"},
    )
    if baseline["classification"] != "HEURISTIC_NON_SEMANTIC_BASELINE":
        raise SemanticQualityError("report.heuristicBaseline must be explicitly classified")
    _text(baseline["label"], "report.heuristicBaseline.label", maximum=200)
    if baseline["version"] != HEURISTIC_BASELINE_VERSION:
        raise SemanticQualityError("report.heuristicBaseline.version is unsupported")
    _text_list(baseline["limitations"], "report.heuristicBaseline.limitations", maximum_items=16, allow_empty=False)
    _validate_metrics(baseline["metrics"], "report.heuristicBaseline.metrics")
    deltas = _exact(
        baseline["deltas"], "report.heuristicBaseline.deltas", set((*MINIMUM_METRICS, *MAXIMUM_METRICS))
    )
    for name, delta in deltas.items():
        if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not math.isfinite(float(delta)) or not -1 <= float(delta) <= 1:
            raise SemanticQualityError(f"report.heuristicBaseline.deltas.{name} must be between -1 and 1")
    aggregate_values = _metric_values(aggregate["metrics"])
    baseline_values = _metric_values(baseline["metrics"])
    for name in (*MINIMUM_METRICS, *MAXIMUM_METRICS):
        if deltas[name] != round(aggregate_values[name] - baseline_values[name], 6):
            raise SemanticQualityError(
                f"report.heuristicBaseline.deltas.{name} is inconsistent",
                "semantic_quality_tamper",
            )

    if not isinstance(item["gates"], list) or len(item["gates"]) != len(MINIMUM_METRICS) + len(MAXIMUM_METRICS) + len(COVERAGE_METRICS):
        raise SemanticQualityError("report.gates has the wrong gate count")
    gate_names: list[str] = []
    reconstructed_minimums: dict[str, float] = {}
    reconstructed_maximums: dict[str, float] = {}
    reconstructed_coverage: dict[str, int] = {}
    for index, raw in enumerate(item["gates"]):
        gate = _exact(
            raw,
            f"report.gates[{index}]",
            {"name", "kind", "metric", "comparator", "threshold", "actual", "passed"},
        )
        gate_names.append(_identifier(gate["name"], f"report.gates[{index}].name"))
        if gate["kind"] not in {"quality", "coverage"}:
            raise SemanticQualityError(f"report.gates[{index}].kind is unsupported")
        _identifier(gate["metric"], f"report.gates[{index}].metric")
        if gate["comparator"] not in {"greater-than-or-equal", "less-than-or-equal"}:
            raise SemanticQualityError(f"report.gates[{index}].comparator is unsupported")
        if isinstance(gate["threshold"], bool) or not isinstance(gate["threshold"], (int, float)):
            raise SemanticQualityError(f"report.gates[{index}].threshold must be numeric")
        if isinstance(gate["actual"], bool) or not isinstance(gate["actual"], (int, float)):
            raise SemanticQualityError(f"report.gates[{index}].actual must be numeric")
        _bool(gate["passed"], f"report.gates[{index}].passed")
        expected_pass = gate["actual"] >= gate["threshold"] if gate["comparator"] == "greater-than-or-equal" else gate["actual"] <= gate["threshold"]
        if gate["passed"] != expected_pass:
            raise SemanticQualityError(f"report.gates[{index}].passed is inconsistent", "semantic_quality_tamper")
        metric = gate["metric"]
        if gate["name"] == f"minimum:{metric}" and metric in MINIMUM_METRICS:
            if gate["kind"] != "quality" or gate["comparator"] != "greater-than-or-equal":
                raise SemanticQualityError(f"report.gates[{index}] minimum gate contract is invalid")
            _number(gate["threshold"], f"report.gates[{index}].threshold")
            if gate["actual"] != aggregate_values[metric]:
                raise SemanticQualityError(f"report.gates[{index}].actual does not match aggregate metrics")
            reconstructed_minimums[metric] = float(gate["threshold"])
        elif gate["name"] == f"maximum:{metric}" and metric in MAXIMUM_METRICS:
            if gate["kind"] != "quality" or gate["comparator"] != "less-than-or-equal":
                raise SemanticQualityError(f"report.gates[{index}] maximum gate contract is invalid")
            _number(gate["threshold"], f"report.gates[{index}].threshold")
            if gate["actual"] != aggregate_values[metric]:
                raise SemanticQualityError(f"report.gates[{index}].actual does not match aggregate metrics")
            reconstructed_maximums[metric] = float(gate["threshold"])
        elif gate["name"] == f"coverage:{metric}" and metric in COVERAGE_METRICS:
            if gate["kind"] != "coverage" or gate["comparator"] != "greater-than-or-equal":
                raise SemanticQualityError(f"report.gates[{index}] coverage gate contract is invalid")
            threshold_count = _integer(gate["threshold"], f"report.gates[{index}].threshold")
            actual_count = _integer(gate["actual"], f"report.gates[{index}].actual")
            if actual_count != coverage[metric]:
                raise SemanticQualityError(f"report.gates[{index}].actual does not match aggregate coverage")
            reconstructed_coverage[metric] = threshold_count
        else:
            raise SemanticQualityError(f"report.gates[{index}] has an unknown named gate")
    expected_gate_names = {
        *(f"minimum:{name}" for name in MINIMUM_METRICS),
        *(f"maximum:{name}" for name in MAXIMUM_METRICS),
        *(f"coverage:{name}" for name in COVERAGE_METRICS),
    }
    if set(gate_names) != expected_gate_names or len(gate_names) != len(set(gate_names)):
        raise SemanticQualityError("report.gates does not contain the exact named gate set")
    reconstructed_thresholds = {
        "schemaVersion": SEMANTIC_QUALITY_THRESHOLDS_VERSION,
        "profileId": thresholds["profileId"],
        "metricMinimums": reconstructed_minimums,
        "metricMaximums": reconstructed_maximums,
        "coverageMinimums": reconstructed_coverage,
    }
    validate_semantic_quality_thresholds(reconstructed_thresholds)
    if thresholds["thresholdsDigest"] != _digest_value(reconstructed_thresholds):
        raise SemanticQualityError("report.thresholdsDigest does not match named gates", "semantic_quality_tamper")
    _bool(item["passed"], "report.passed")
    if item["passed"] != all(gate["passed"] for gate in item["gates"]):
        raise SemanticQualityError("report.passed is inconsistent", "semantic_quality_tamper")
    supplied_digest = _digest(item["reportDigest"], "report.reportDigest")
    expected_digest = _digest_value({key: value for key, value in report.items() if key != "reportDigest"})
    if supplied_digest != expected_digest:
        raise SemanticQualityError("report digest does not match report content", "semantic_quality_tamper")
    serialized_keys = set()

    def collect_keys(value: Any) -> None:
        if isinstance(value, dict):
            serialized_keys.update(value)
            for nested in value.values():
                collect_keys(nested)
        elif isinstance(value, list):
            for nested in value:
                collect_keys(nested)

    collect_keys(report)
    prohibited = {"sourceText", "text", "quote", "statement", "canonicalName", "subject", "object"}
    if serialized_keys & prohibited:
        raise SemanticQualityError("report contract contains manuscript body fields", "semantic_quality_body_leak")
    return report


def replay_semantic_quality_report(
    suite: Mapping[str, Any],
    report: Mapping[str, Any],
    thresholds: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute the exact report and reject stale, drifted, or tampered artifacts."""

    checked_report = validate_semantic_quality_report(report)
    replayed = evaluate_semantic_quality(suite, thresholds)
    if checked_report != replayed:
        raise SemanticQualityError(
            "semantic quality report does not match deterministic replay",
            "semantic_quality_replay_mismatch",
        )
    return replayed
