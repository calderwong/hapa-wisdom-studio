from __future__ import annotations

import copy
import hashlib
from functools import lru_cache
from typing import Any, Mapping

from .semantic_quality import (
    OFFSET_BASIS,
    SEMANTIC_QUALITY_SUITE_VERSION,
    SemanticQualityError,
    build_semantic_quality_case_from_golden,
    build_semantic_quality_observation,
    evaluate_semantic_quality,
    golden_semantic_quality_oracle,
    replay_semantic_quality_report,
    validate_semantic_quality_report,
    validate_semantic_quality_suite,
)


SEMANTIC_QUALITY_REFERENCE_ID = "hapa-semantic-quality-reference-self-check-v1"
SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION = "hapa.semantic-quality-reference-replay.v1"
SEMANTIC_QUALITY_REFERENCE_SCOPE = "repository-owned-synthetic-self-check-only"

# These pins are filled from the deterministic, repository-owned builder below.
# A code or contract change must deliberately update both values and their tests.
EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST = (
    "fe3563a7832bdcc5a7cf8e6dedf989990b2fa3cf67e0a0a9822d7cf9dae8d51d"
)
EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST = (
    "081d3f6c30ff831e22e9c09de34db07cf73183ae37eb2b1d3db4eb7544dc5a9f"
)


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _golden_expected(
    fixture_id: str,
    source_text: str,
    *,
    anchor_id: str,
    first_id: str,
    first_name: str,
    first_alias: str,
    second_id: str,
    second_name: str,
    relationship_type: str,
    cause: str,
    effect: str,
) -> dict[str, Any]:
    return {
        "schemaVersion": "hapa.golden-narrative-expected.v1",
        "fixtureId": fixture_id,
        "source": {
            "sha256": _digest_text(source_text),
            "characterLength": len(source_text),
        },
        "anchors": {
            anchor_id: {
                "quote": source_text,
                "expectedOccurrences": 1,
                "start": 0,
                "end": len(source_text),
                "quoteSha256": _digest_text(source_text),
            }
        },
        "identities": [
            {
                "id": first_id,
                "type": "character",
                "canonicalName": first_name,
                "aliases": [first_alias],
                "anchorIds": [anchor_id],
            },
            {
                "id": second_id,
                "type": "character",
                "canonicalName": second_name,
                "aliases": [],
                "anchorIds": [anchor_id],
            },
        ],
        "relationships": [
            {
                "sourceId": first_id,
                "targetId": second_id,
                "type": relationship_type,
                "anchorIds": [anchor_id],
            }
        ],
        "causality": [
            {
                "id": f"cause:{fixture_id}",
                "cause": cause,
                "effect": effect,
                "status": "explicit",
                "anchorIds": [anchor_id],
            }
        ],
        "chronology": [],
    }


def _perfect_observation(
    source_text: str,
    oracle: Mapping[str, Any],
    *,
    artifact_id: str,
) -> dict[str, Any]:
    source_digest = _digest_text(source_text)
    return build_semantic_quality_observation(
        source_text,
        anchors=[
            {
                "anchorId": item["anchorId"],
                "role": "evidence",
                "startOffset": item["startOffset"],
                "endOffset": item["endOffset"],
                "quote": item["quote"],
                "quoteDigest": item["quoteDigest"],
                "sourceDigest": source_digest,
                "offsetBasis": OFFSET_BASIS,
            }
            for item in oracle["anchors"]
        ],
        objects=[
            {
                "objectId": item["objectId"],
                "kind": item["kind"],
                "canonicalName": item["canonicalName"],
                "aliases": list(item["aliases"]),
                "anchorIds": list(item["anchorIds"]),
                "confidence": 1.0,
            }
            for item in oracle["objects"]
        ],
        relationships=[
            {
                "relationshipId": item["relationshipId"],
                "sourceRef": item["sourceObjectId"],
                "targetRef": item["targetObjectId"],
                "type": item["type"],
                "direction": item["direction"],
                "anchorIds": list(item["anchorIds"]),
                "confidence": 1.0,
            }
            for item in oracle["relationships"]
        ],
        claims=[
            {
                "claimId": item["claimId"],
                "kind": item["kind"],
                "subject": item["subject"],
                "predicate": item["predicate"],
                "object": item["object"],
                "status": item["status"],
                "anchorIds": list(item["anchorIds"]),
                "confidence": 1.0,
            }
            for item in oracle["claims"]
        ],
        artifact_id=artifact_id,
    )


@lru_cache(maxsize=1)
def _reference_suite_cached() -> dict[str, Any]:
    fixtures = [
        (
            "amber-lantern-signal",
            "At dawn, Mira opened the amber lantern because Rowan raised the storm flag.",
            {
                "anchor_id": "anchor:amber-lantern",
                "first_id": "char:mira",
                "first_name": "Mira",
                "first_alias": "Keeper Mira",
                "second_id": "char:rowan",
                "second_name": "Rowan",
                "relationship_type": "signal-partners",
                "cause": "Rowan raises the storm flag",
                "effect": "Mira opens the amber lantern",
            },
        ),
        (
            "blue-bridge-choice",
            "Iven lowered the blue bridge because Sola showed him the signed harbor order.",
            {
                "anchor_id": "anchor:blue-bridge",
                "first_id": "char:iven",
                "first_name": "Iven",
                "first_alias": "Bridgekeeper Iven",
                "second_id": "char:sola",
                "second_name": "Sola",
                "relationship_type": "harbor-allies",
                "cause": "Sola shows Iven the signed harbor order",
                "effect": "Iven lowers the blue bridge",
            },
        ),
        (
            "copper-bell-revision",
            "Neri rang the copper bell because Olan confirmed the western road was clear.",
            {
                "anchor_id": "anchor:copper-bell",
                "first_id": "char:neri",
                "first_name": "Neri",
                "first_alias": "Warden Neri",
                "second_id": "char:olan",
                "second_name": "Olan",
                "relationship_type": "road-watchers",
                "cause": "Olan confirms the western road is clear",
                "effect": "Neri rings the copper bell",
            },
        ),
    ]
    cases: list[dict[str, Any]] = []
    for fixture_id, source_text, fields in fixtures:
        expected = _golden_expected(fixture_id, source_text, **fields)
        oracle = golden_semantic_quality_oracle(expected, source_text)
        observation = _perfect_observation(
            source_text,
            oracle,
            artifact_id=f"reference-{fixture_id}",
        )
        options: dict[str, Any] = {}
        if fixture_id == "copper-bell-revision":
            previous_source = source_text + " The watch ledger remained open."
            options = {
                "category": "incremental",
                "previous_source_text": previous_source,
                "previous_observation": _perfect_observation(
                    previous_source,
                    oracle,
                    artifact_id="reference-copper-bell-prior",
                ),
                "stable_object_ids": [item["objectId"] for item in oracle["objects"]],
                "stable_relationship_ids": [
                    item["relationshipId"] for item in oracle["relationships"]
                ],
                "stable_claim_ids": [item["claimId"] for item in oracle["claims"]],
            }
        cases.append(
            build_semantic_quality_case_from_golden(
                expected,
                source_text,
                observation,
                **options,
            )
        )
    suite = validate_semantic_quality_suite(
        {
            "schemaVersion": SEMANTIC_QUALITY_SUITE_VERSION,
            "suiteId": SEMANTIC_QUALITY_REFERENCE_ID,
            "provenance": {
                "classification": "SYNTHETIC_PUBLIC",
                "origin": "Repository-owned synthetic semantic extraction self-check",
                "license": "CC0-1.0",
                "dependsOnNonpublicMaterial": False,
            },
            "cases": sorted(cases, key=lambda item: item["caseId"]),
        }
    )
    return suite


def semantic_quality_reference_suite() -> dict[str, Any]:
    """Return a fresh copy of the repository-owned synthetic self-check suite."""

    return copy.deepcopy(_reference_suite_cached())


@lru_cache(maxsize=1)
def _reference_report_cached() -> dict[str, Any]:
    report = evaluate_semantic_quality(_reference_suite_cached())
    if (
        report["suite"]["suiteDigest"]
        != EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST
        or report["reportDigest"]
        != EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST
    ):
        raise SemanticQualityError(
            "repository-owned semantic quality reference drifted from its pinned digest",
            "semantic_quality_reference_drift",
        )
    return validate_semantic_quality_report(report)


def semantic_quality_reference_report() -> dict[str, Any]:
    """Return the body-free reference report; it does not certify any active model."""

    return copy.deepcopy(_reference_report_cached())


def validate_semantic_quality_reference_replay(value: Mapping[str, Any]) -> dict[str, Any]:
    replay = copy.deepcopy(value)
    if not isinstance(replay, dict):
        raise SemanticQualityError(
            "semantic quality reference replay must be an object",
            "semantic_quality_reference_replay_invalid",
        )
    fields = {
        "schemaVersion",
        "valid",
        "scope",
        "activeModelCertified",
        "reportDigest",
        "report",
    }
    missing = sorted(fields - set(replay))
    extra = sorted(set(replay) - fields)
    if missing or extra:
        details = []
        if missing:
            details.append("missing " + ", ".join(missing))
        if extra:
            details.append("unsupported " + ", ".join(extra))
        raise SemanticQualityError(
            "semantic quality reference replay has " + "; ".join(details),
            "semantic_quality_reference_replay_invalid",
        )
    report = validate_semantic_quality_report(replay["report"])
    if replay != {
        "schemaVersion": SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION,
        "valid": True,
        "scope": SEMANTIC_QUALITY_REFERENCE_SCOPE,
        "activeModelCertified": False,
        "reportDigest": report["reportDigest"],
        "report": report,
    }:
        raise SemanticQualityError(
            "semantic quality reference replay envelope is inconsistent",
            "semantic_quality_reference_replay_invalid",
        )
    return replay


def replay_semantic_quality_reference(report: Mapping[str, Any]) -> dict[str, Any]:
    """Replay only the built-in suite and return an explicitly scoped valid envelope."""

    replayed = replay_semantic_quality_report(_reference_suite_cached(), report)
    return validate_semantic_quality_reference_replay(
        {
            "schemaVersion": SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION,
            "valid": True,
            "scope": SEMANTIC_QUALITY_REFERENCE_SCOPE,
            "activeModelCertified": False,
            "reportDigest": replayed["reportDigest"],
            "report": replayed,
        }
    )
