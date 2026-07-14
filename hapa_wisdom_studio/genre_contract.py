from __future__ import annotations

import copy
import hashlib
import re
from collections import Counter
from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from .db import Database, json_dump, json_load


STORE_VERSION = "hapa-genre-contract-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.genre-contract-append-request.v1"
CONTRACT_SCHEMA_VERSION = "hapa.genre-contract.v1"
REPLAY_SCHEMA_VERSION = "hapa.genre-contract-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.genre-contract-recovery.v1"
GENRE_SCHEMA_VERSION = "hapa.genre-descriptor.v1"
EXPECTATION_SCHEMA_VERSION = "hapa.genre-reader-expectation.v1"
DANGER_SCHEMA_VERSION = "hapa.genre-contract-danger.v1"
SUBVERSION_SCHEMA_VERSION = "hapa.genre-intentional-subversion.v1"
EVIDENCE_SCHEMA_VERSION = "hapa.genre-expectation-evidence.v1"
SOURCE_BINDING_SCHEMA_VERSION = "hapa.genre-expectation-source-binding.v1"
PROVENANCE_BINDING_SCHEMA_VERSION = "hapa.genre-expectation-provenance-binding.v1"
PROVIDER_ATTESTATION_SCHEMA_VERSION = "hapa.genre-evidence-provider-attestation.v1"

EXPECTATION_CATEGORIES = (
    "structural",
    "emotional",
    "tonal",
    "thematic",
    "pacing",
    "closure",
    "content",
    "relationship",
    "world-logic",
    "other",
)
EXPECTATION_IMPORTANCE = ("core", "supporting", "optional")
EXPECTATION_TREATMENTS = ("fulfill", "transform", "subvert", "defer", "unknown")
EVIDENCE_STATES = ("supported", "conflicting", "insufficient-evidence")
DANGER_SEVERITIES = ("low", "medium", "high")
PARTICIPANT_TYPES = ("human", "provider-model")

MAX_GENRES = 9
MAX_EXPECTATIONS = 64
MAX_DANGERS = 64
MAX_SUBVERSIONS = 64
MAX_EVIDENCE = 256
MAX_REFERENCES = 32
MAX_QUOTE_CHARACTERS = 12_000

AUTHORITY = {
    "layer": "genre-contract-proposal",
    "decisionState": "proposed",
    "canonStatus": "not-canon",
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "manuscriptMutationRequested": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "promotionAllowed": False,
    "humanReviewRequired": True,
}

SUBVERSION_POLICY = (
    "intentional-subversion-is-a-distinct-treatment-evaluated-against-its-"
    "alternative-promise-never-an-automatic-failure"
)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")


class GenreContractError(ValueError):
    """A genre-contract input, source binding, or immutable record failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class StaleGenreContractError(GenreContractError):
    def __init__(self, message: str = "genre contract parent binding is stale"):
        super().__init__("genre_contract_stale_parent", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _without(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = _copy(dict(value))
    result.pop(field, None)
    return result


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    return _digest_document(_without(value, field))


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _nullable_digest(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _digest(value, label)


def _text(value: Any, label: str, *, maximum: int = 2_000) -> str:
    if not isinstance(value, str):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be text",
            status=400,
        )
    normalized = value.strip()
    if not normalized or len(normalized) > maximum:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must contain 1-{maximum} characters",
            status=400,
        )
    return normalized


def _nullable_text(value: Any, label: str, *, maximum: int = 2_000) -> str | None:
    if value is None:
        return None
    return _text(value, label, maximum=maximum)


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be an ISO-8601 timestamp with a timezone",
            status=400,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be an ISO-8601 timestamp with a timezone",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return value


def _enum(value: Any, allowed: Sequence[str], label: str) -> str:
    if value not in allowed:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} is outside its closed vocabulary",
            status=400,
            details={"allowed": list(allowed)},
        )
    return str(value)


def _bounded_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int,
) -> list[Any]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must contain {minimum}-{maximum} items",
            status=400,
        )
    return _copy(value)


def _sorted_identifiers(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = MAX_REFERENCES,
) -> list[str]:
    items = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_identifier(item, f"{label}[]") for item in items]
    if len(checked) != len(set(checked)):
        raise GenreContractError(
            "genre_contract_duplicate_id",
            f"{label} contains duplicate IDs",
            status=400,
        )
    if checked != sorted(checked):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be sorted for deterministic sealing",
            status=400,
        )
    return checked


def _text_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = 16,
    item_maximum: int = 500,
) -> list[str]:
    items = _bounded_list(value, label, minimum=minimum, maximum=maximum)
    checked = [_text(item, f"{label}[]", maximum=item_maximum) for item in items]
    if len(checked) != len(set(checked)):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must not repeat text",
            status=400,
        )
    return checked


def validate_genre_descriptor(value: Mapping[str, Any], label: str = "genre") -> dict[str, Any]:
    item = _closed(value, {"schemaVersion", "genreId", "label"}, label)
    if item["schemaVersion"] != GENRE_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label}.schemaVersion is unsupported",
            status=400,
        )
    item["genreId"] = _identifier(item["genreId"], f"{label}.genreId")
    item["label"] = _text(item["label"], f"{label}.label", maximum=200)
    return item


def validate_genres(value: Mapping[str, Any]) -> dict[str, Any]:
    genres = _closed(value, {"primary", "secondary", "blendRationale"}, "genres")
    genres["primary"] = validate_genre_descriptor(genres["primary"], "genres.primary")
    secondary = _bounded_list(
        genres["secondary"],
        "genres.secondary",
        maximum=MAX_GENRES - 1,
    )
    genres["secondary"] = [
        validate_genre_descriptor(item, f"genres.secondary[{index}]")
        for index, item in enumerate(secondary)
    ]
    secondary_ids = [item["genreId"] for item in genres["secondary"]]
    if secondary_ids != sorted(secondary_ids) or len(secondary_ids) != len(set(secondary_ids)):
        raise GenreContractError(
            "genre_contract_input_invalid",
            "genres.secondary must use unique genre IDs in sorted order",
            status=400,
        )
    if genres["primary"]["genreId"] in secondary_ids:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "primary genre cannot also be secondary",
            status=400,
        )
    genres["blendRationale"] = _nullable_text(
        genres["blendRationale"],
        "genres.blendRationale",
    )
    if genres["secondary"] and genres["blendRationale"] is None:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "a blended contract requires an explicit blend rationale",
            status=400,
        )
    return genres


def _validate_evidence_state(
    item: dict[str, Any],
    label: str,
) -> None:
    item["evidenceState"] = _enum(
        item["evidenceState"], EVIDENCE_STATES, f"{label}.evidenceState"
    )
    item["evidenceIds"] = _sorted_identifiers(
        item["evidenceIds"], f"{label}.evidenceIds"
    )
    item["evidenceGap"] = _nullable_text(
        item["evidenceGap"], f"{label}.evidenceGap"
    )
    if item["evidenceState"] in {"supported", "conflicting"} and not item["evidenceIds"]:
        raise GenreContractError(
            "genre_contract_evidence_required",
            f"{label} claims {item['evidenceState']} without exact evidence",
            status=400,
        )
    if item["evidenceState"] == "insufficient-evidence":
        if item["evidenceGap"] is None:
            raise GenreContractError(
                "genre_contract_evidence_gap_required",
                f"{label} must name its evidence gap",
                status=400,
            )
    elif item["evidenceGap"] is not None:
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label}.evidenceGap is only valid for insufficient evidence",
            status=400,
        )


def validate_reader_expectation(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "expectationId",
            "category",
            "statement",
            "importance",
            "treatment",
            "rationale",
            "evidenceState",
            "evidenceIds",
            "evidenceGap",
        },
        "expectation",
    )
    if item["schemaVersion"] != EXPECTATION_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "expectation.schemaVersion is unsupported",
            status=400,
        )
    item["expectationId"] = _identifier(item["expectationId"], "expectation.expectationId")
    item["category"] = _enum(item["category"], EXPECTATION_CATEGORIES, "expectation.category")
    item["statement"] = _text(item["statement"], "expectation.statement")
    item["importance"] = _enum(
        item["importance"], EXPECTATION_IMPORTANCE, "expectation.importance"
    )
    item["treatment"] = _enum(
        item["treatment"], EXPECTATION_TREATMENTS, "expectation.treatment"
    )
    item["rationale"] = _text(item["rationale"], "expectation.rationale")
    _validate_evidence_state(item, "expectation")
    return item


def validate_contract_danger(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "dangerId",
            "statement",
            "severity",
            "trigger",
            "mitigation",
            "evidenceState",
            "evidenceIds",
            "evidenceGap",
        },
        "danger",
    )
    if item["schemaVersion"] != DANGER_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "danger.schemaVersion is unsupported",
            status=400,
        )
    item["dangerId"] = _identifier(item["dangerId"], "danger.dangerId")
    item["statement"] = _text(item["statement"], "danger.statement")
    item["severity"] = _enum(item["severity"], DANGER_SEVERITIES, "danger.severity")
    item["trigger"] = _text(item["trigger"], "danger.trigger")
    item["mitigation"] = _text(item["mitigation"], "danger.mitigation")
    _validate_evidence_state(item, "danger")
    return item


def validate_intentional_subversion(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "subversionId",
            "expectationId",
            "intentStatement",
            "alternativePromise",
            "successSignals",
            "dangerIds",
            "evidenceIds",
        },
        "intentionalSubversion",
    )
    if item["schemaVersion"] != SUBVERSION_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "intentionalSubversion.schemaVersion is unsupported",
            status=400,
        )
    item["subversionId"] = _identifier(
        item["subversionId"], "intentionalSubversion.subversionId"
    )
    item["expectationId"] = _identifier(
        item["expectationId"], "intentionalSubversion.expectationId"
    )
    item["intentStatement"] = _text(
        item["intentStatement"], "intentionalSubversion.intentStatement"
    )
    item["alternativePromise"] = _text(
        item["alternativePromise"], "intentionalSubversion.alternativePromise"
    )
    item["successSignals"] = _text_list(
        item["successSignals"],
        "intentionalSubversion.successSignals",
        minimum=1,
    )
    item["dangerIds"] = _sorted_identifiers(
        item["dangerIds"], "intentionalSubversion.dangerIds"
    )
    item["evidenceIds"] = _sorted_identifiers(
        item["evidenceIds"], "intentionalSubversion.evidenceIds"
    )
    return item


def validate_source_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    source = _closed(
        value,
        {
            "schemaVersion",
            "sourceType",
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "startOffset",
            "endOffset",
            "quote",
            "quoteDigest",
        },
        "sourceBinding",
    )
    if source["schemaVersion"] != SOURCE_BINDING_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "sourceBinding.schemaVersion is unsupported",
            status=400,
        )
    if source["sourceType"] != "manuscript-version":
        raise GenreContractError(
            "genre_contract_input_invalid",
            "v1 evidence sourceType must be manuscript-version",
            status=400,
        )
    source["projectId"] = _identifier(source["projectId"], "sourceBinding.projectId")
    source["manuscriptVersionId"] = _identifier(
        source["manuscriptVersionId"], "sourceBinding.manuscriptVersionId"
    )
    source["manuscriptDigest"] = _digest(
        source["manuscriptDigest"], "sourceBinding.manuscriptDigest"
    )
    if (
        isinstance(source["startOffset"], bool)
        or not isinstance(source["startOffset"], int)
        or source["startOffset"] < 0
        or isinstance(source["endOffset"], bool)
        or not isinstance(source["endOffset"], int)
        or source["endOffset"] <= source["startOffset"]
    ):
        raise GenreContractError(
            "genre_contract_input_invalid",
            "sourceBinding offsets must be a non-empty Unicode range",
            status=400,
        )
    if (
        not isinstance(source["quote"], str)
        or not 1 <= len(source["quote"]) <= MAX_QUOTE_CHARACTERS
        or not source["quote"].strip()
    ):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"sourceBinding.quote must contain 1-{MAX_QUOTE_CHARACTERS} exact characters",
            status=400,
        )
    if len(source["quote"]) != source["endOffset"] - source["startOffset"]:
        raise GenreContractError(
            "genre_contract_evidence_invalid",
            "sourceBinding quote length does not match its Unicode offsets",
            status=400,
        )
    source["quoteDigest"] = _digest(source["quoteDigest"], "sourceBinding.quoteDigest")
    if source["quoteDigest"] != hashlib.sha256(source["quote"].encode("utf-8")).hexdigest():
        raise GenreContractError(
            "genre_contract_digest_drift",
            "sourceBinding quote digest drifted",
        )
    return source


def _validate_execution_provenance(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    provenance = _closed(
        value,
        {
            "providerId",
            "providerVersion",
            "modelId",
            "modelVersion",
            "invocationId",
            "verificationStatus",
        },
        "provenanceBinding.executionProvenance",
    )
    for field in (
        "providerId",
        "providerVersion",
        "modelId",
        "modelVersion",
        "invocationId",
    ):
        provenance[field] = _identifier(
            provenance[field], f"provenanceBinding.executionProvenance.{field}"
        )
    if provenance["verificationStatus"] != "verified":
        raise GenreContractError(
            "genre_contract_provider_unverified",
            "provider evidence provenance must be verified by a trusted integration",
        )
    return provenance


def validate_provenance_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    provenance = _closed(
        value,
        {
            "schemaVersion",
            "observationId",
            "participantType",
            "actorId",
            "method",
            "observedAt",
            "executionProvenance",
        },
        "provenanceBinding",
    )
    if provenance["schemaVersion"] != PROVENANCE_BINDING_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "provenanceBinding.schemaVersion is unsupported",
            status=400,
        )
    provenance["observationId"] = _identifier(
        provenance["observationId"], "provenanceBinding.observationId"
    )
    provenance["participantType"] = _enum(
        provenance["participantType"], PARTICIPANT_TYPES, "provenanceBinding.participantType"
    )
    provenance["actorId"] = _identifier(provenance["actorId"], "provenanceBinding.actorId")
    provenance["method"] = _text(provenance["method"], "provenanceBinding.method", maximum=200)
    provenance["observedAt"] = _timestamp(
        provenance["observedAt"], "provenanceBinding.observedAt"
    )
    provenance["executionProvenance"] = _validate_execution_provenance(
        provenance["executionProvenance"]
    )
    if provenance["participantType"] == "human" and provenance["executionProvenance"] is not None:
        raise GenreContractError(
            "genre_contract_participant_invalid",
            "human evidence provenance cannot claim provider execution",
            status=400,
        )
    if provenance["participantType"] == "provider-model" and provenance["executionProvenance"] is None:
        raise GenreContractError(
            "genre_contract_participant_invalid",
            "provider-model evidence provenance requires concrete execution provenance",
            status=400,
        )
    return provenance


def _validate_evidence_material(value: Mapping[str, Any]) -> dict[str, Any]:
    evidence = _closed(
        value,
        {
            "schemaVersion",
            "evidenceId",
            "expectationIds",
            "dangerIds",
            "subversionIds",
            "sourceBinding",
            "provenanceBinding",
        },
        "evidence",
    )
    if evidence["schemaVersion"] != EVIDENCE_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "evidence.schemaVersion is unsupported",
            status=400,
        )
    evidence["evidenceId"] = _identifier(evidence["evidenceId"], "evidence.evidenceId")
    evidence["expectationIds"] = _sorted_identifiers(
        evidence["expectationIds"], "evidence.expectationIds"
    )
    evidence["dangerIds"] = _sorted_identifiers(evidence["dangerIds"], "evidence.dangerIds")
    evidence["subversionIds"] = _sorted_identifiers(
        evidence["subversionIds"], "evidence.subversionIds"
    )
    if not (
        evidence["expectationIds"]
        or evidence["dangerIds"]
        or evidence["subversionIds"]
    ):
        raise GenreContractError(
            "genre_contract_evidence_orphan",
            "evidence must support an expectation, danger, or intentional subversion",
            status=400,
        )
    evidence["sourceBinding"] = validate_source_binding(evidence["sourceBinding"])
    evidence["provenanceBinding"] = validate_provenance_binding(
        evidence["provenanceBinding"]
    )
    return evidence


def seal_expectation_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    evidence = _validate_evidence_material(value)
    evidence["evidenceDigest"] = _digest_document(evidence)
    return evidence


def validate_expectation_evidence(value: Mapping[str, Any]) -> dict[str, Any]:
    evidence = _closed(
        value,
        {
            "schemaVersion",
            "evidenceId",
            "expectationIds",
            "dangerIds",
            "subversionIds",
            "sourceBinding",
            "provenanceBinding",
            "evidenceDigest",
        },
        "evidence",
    )
    supplied = _digest(evidence.pop("evidenceDigest"), "evidence.evidenceDigest")
    rebuilt = seal_expectation_evidence(evidence)
    if supplied != rebuilt["evidenceDigest"]:
        raise GenreContractError(
            "genre_contract_digest_drift",
            "evidence digest drifted",
        )
    return rebuilt


def _unique_sorted(items: Sequence[Mapping[str, Any]], key: str, label: str) -> None:
    identities = [str(item[key]) for item in items]
    if identities != sorted(identities):
        raise GenreContractError(
            "genre_contract_input_invalid",
            f"{label} must be sorted by {key}",
            status=400,
        )
    if len(identities) != len(set(identities)):
        raise GenreContractError(
            "genre_contract_duplicate_id",
            f"{label} contains duplicate IDs",
            status=400,
        )


def _validate_links(request: Mapping[str, Any]) -> None:
    expectations = {item["expectationId"]: item for item in request["readerExpectations"]}
    dangers = {item["dangerId"]: item for item in request["dangers"]}
    subversions = {
        item["subversionId"]: item for item in request["intentionalSubversions"]
    }
    evidence = {item["evidenceId"]: item for item in request["evidence"]}

    expected_subverted = {
        item["expectationId"]
        for item in request["readerExpectations"]
        if item["treatment"] == "subvert"
    }
    actual_subverted = [item["expectationId"] for item in request["intentionalSubversions"]]
    if len(actual_subverted) != len(set(actual_subverted)):
        raise GenreContractError(
            "genre_contract_subversion_invalid",
            "each subverted expectation may have exactly one intentional-subversion record",
            status=400,
        )
    if set(actual_subverted) != expected_subverted:
        raise GenreContractError(
            "genre_contract_subversion_invalid",
            "subvert treatment and intentionalSubversions must correspond exactly",
            status=400,
            details={
                "subvertExpectationIds": sorted(expected_subverted),
                "subversionExpectationIds": sorted(actual_subverted),
            },
        )

    for subversion in request["intentionalSubversions"]:
        unknown_dangers = sorted(set(subversion["dangerIds"]) - set(dangers))
        if unknown_dangers:
            raise GenreContractError(
                "genre_contract_reference_unknown",
                "intentional subversion references unknown dangers",
                status=400,
                details={"dangerIds": unknown_dangers},
            )

    target_maps = {
        "expectationIds": expectations,
        "dangerIds": dangers,
        "subversionIds": subversions,
    }
    reverse: dict[str, dict[str, list[str]]] = {
        field: {target_id: [] for target_id in targets}
        for field, targets in target_maps.items()
    }
    for item in request["evidence"]:
        for field, targets in target_maps.items():
            unknown = sorted(set(item[field]) - set(targets))
            if unknown:
                raise GenreContractError(
                    "genre_contract_reference_unknown",
                    f"evidence references unknown {field}",
                    status=400,
                    details={field: unknown},
                )
            for target_id in item[field]:
                reverse[field][target_id].append(item["evidenceId"])

    declared = {
        "expectationIds": {
            target_id: item["evidenceIds"] for target_id, item in expectations.items()
        },
        "dangerIds": {target_id: item["evidenceIds"] for target_id, item in dangers.items()},
        "subversionIds": {
            target_id: item["evidenceIds"] for target_id, item in subversions.items()
        },
    }
    for field in target_maps:
        for target_id, evidence_ids in reverse[field].items():
            actual = sorted(evidence_ids)
            expected = declared[field][target_id]
            if actual != expected:
                raise GenreContractError(
                    "genre_contract_evidence_link_mismatch",
                    "evidence links must be explicit and bidirectionally exact",
                    status=400,
                    details={
                        "targetType": field,
                        "targetId": target_id,
                        "declaredEvidenceIds": expected,
                        "sourceBoundEvidenceIds": actual,
                    },
                )
    unknown_declared = sorted(
        {
            evidence_id
            for targets in declared.values()
            for evidence_ids in targets.values()
            for evidence_id in evidence_ids
            if evidence_id not in evidence
        }
    )
    if unknown_declared:
        raise GenreContractError(
            "genre_contract_reference_unknown",
            "contract targets declare unknown evidence IDs",
            status=400,
            details={"evidenceIds": unknown_declared},
        )


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion",
            "requestId",
            "idempotencyKey",
            "contractId",
            "revisionId",
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "expectedParentRevisionId",
            "expectedParentRecordDigest",
            "label",
            "genres",
            "readerExpectations",
            "dangers",
            "intentionalSubversions",
            "evidence",
            "authority",
            "actorId",
            "createdAt",
            "requestDigest",
        },
        "request",
    )
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise GenreContractError(
            "genre_contract_input_invalid",
            "request.schemaVersion is unsupported",
            status=400,
        )
    for field in (
        "requestId",
        "idempotencyKey",
        "contractId",
        "revisionId",
        "projectId",
        "manuscriptVersionId",
        "actorId",
    ):
        request[field] = _identifier(request[field], f"request.{field}")
    request["manuscriptDigest"] = _digest(
        request["manuscriptDigest"], "request.manuscriptDigest"
    )
    request["expectedParentRevisionId"] = _nullable_identifier(
        request["expectedParentRevisionId"], "request.expectedParentRevisionId"
    )
    request["expectedParentRecordDigest"] = _nullable_digest(
        request["expectedParentRecordDigest"], "request.expectedParentRecordDigest"
    )
    if (request["expectedParentRevisionId"] is None) != (
        request["expectedParentRecordDigest"] is None
    ):
        raise GenreContractError(
            "genre_contract_input_invalid",
            "parent revision ID and digest must both be null or both be present",
            status=400,
        )
    request["label"] = _text(request["label"], "request.label", maximum=300)
    request["genres"] = validate_genres(request["genres"])

    expectation_values = _bounded_list(
        request["readerExpectations"],
        "request.readerExpectations",
        minimum=1,
        maximum=MAX_EXPECTATIONS,
    )
    request["readerExpectations"] = [
        validate_reader_expectation(item) for item in expectation_values
    ]
    danger_values = _bounded_list(
        request["dangers"], "request.dangers", maximum=MAX_DANGERS
    )
    request["dangers"] = [validate_contract_danger(item) for item in danger_values]
    subversion_values = _bounded_list(
        request["intentionalSubversions"],
        "request.intentionalSubversions",
        maximum=MAX_SUBVERSIONS,
    )
    request["intentionalSubversions"] = [
        validate_intentional_subversion(item) for item in subversion_values
    ]
    evidence_values = _bounded_list(
        request["evidence"], "request.evidence", maximum=MAX_EVIDENCE
    )
    request["evidence"] = [
        validate_expectation_evidence(item) for item in evidence_values
    ]

    _unique_sorted(request["readerExpectations"], "expectationId", "readerExpectations")
    _unique_sorted(request["dangers"], "dangerId", "dangers")
    _unique_sorted(
        request["intentionalSubversions"], "subversionId", "intentionalSubversions"
    )
    _unique_sorted(request["evidence"], "evidenceId", "evidence")
    _validate_links(request)

    authority = _closed(request["authority"], set(AUTHORITY), "request.authority")
    if authority != AUTHORITY:
        raise GenreContractError(
            "genre_contract_authority_forbidden",
            "genre contracts are proposals and cannot mutate canon, prose, or the accepted head",
            status=403,
        )
    request["authority"] = _copy(AUTHORITY)
    request["createdAt"] = _timestamp(request["createdAt"], "request.createdAt")
    expected_digest = _sealed_digest(request, "requestDigest")
    if _digest(request["requestDigest"], "request.requestDigest") != expected_digest:
        raise GenreContractError(
            "genre_contract_digest_drift",
            "request digest drifted",
        )
    return request


def build_append_request(
    *,
    request_id: str,
    idempotency_key: str,
    contract_id: str,
    revision_id: str,
    project_id: str,
    manuscript_version_id: str,
    manuscript_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    label: str,
    genres: Mapping[str, Any],
    reader_expectations: Sequence[Mapping[str, Any]],
    dangers: Sequence[Mapping[str, Any]],
    intentional_subversions: Sequence[Mapping[str, Any]],
    evidence: Sequence[Mapping[str, Any]],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "contractId": contract_id,
        "revisionId": revision_id,
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "label": label,
        "genres": _copy(dict(genres)),
        "readerExpectations": sorted(
            [_copy(dict(item)) for item in reader_expectations],
            key=lambda item: item.get("expectationId", ""),
        ),
        "dangers": sorted(
            [_copy(dict(item)) for item in dangers],
            key=lambda item: item.get("dangerId", ""),
        ),
        "intentionalSubversions": sorted(
            [_copy(dict(item)) for item in intentional_subversions],
            key=lambda item: item.get("subversionId", ""),
        ),
        "evidence": sorted(
            [_copy(dict(item)) for item in evidence],
            key=lambda item: item.get("evidenceId", ""),
        ),
        "authority": _copy(AUTHORITY),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_append_request(request)


def compute_diagnostics(request: Mapping[str, Any]) -> dict[str, Any]:
    treatments = Counter(item["treatment"] for item in request["readerExpectations"])
    expectation_states = Counter(
        item["evidenceState"] for item in request["readerExpectations"]
    )
    danger_states = Counter(item["evidenceState"] for item in request["dangers"])
    return {
        "expectationCount": len(request["readerExpectations"]),
        "dangerCount": len(request["dangers"]),
        "intentionalSubversionCount": len(request["intentionalSubversions"]),
        "evidenceCount": len(request["evidence"]),
        "treatmentCounts": {
            treatment: treatments.get(treatment, 0)
            for treatment in EXPECTATION_TREATMENTS
        },
        "expectationEvidenceStateCounts": {
            state: expectation_states.get(state, 0) for state in EVIDENCE_STATES
        },
        "dangerEvidenceStateCounts": {
            state: danger_states.get(state, 0) for state in EVIDENCE_STATES
        },
        "explicitEvidenceGapCount": sum(
            1
            for item in [*request["readerExpectations"], *request["dangers"]]
            if item["evidenceState"] == "insufficient-evidence"
        ),
        "subversionPolicy": SUBVERSION_POLICY,
    }


def _request_from_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "contractId": record["contractId"],
        "revisionId": record["revisionId"],
        "projectId": record["projectId"],
        "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "label": record["label"],
        "genres": _copy(record["genres"]),
        "readerExpectations": _copy(record["readerExpectations"]),
        "dangers": _copy(record["dangers"]),
        "intentionalSubversions": _copy(record["intentionalSubversions"]),
        "evidence": _copy(record["evidence"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


def _provider_attestation_expected(evidence: Mapping[str, Any]) -> dict[str, Any]:
    source = evidence["sourceBinding"]
    provenance = evidence["provenanceBinding"]
    execution = provenance["executionProvenance"]
    if not isinstance(execution, Mapping):
        raise GenreContractError(
            "genre_contract_store_tampered",
            "provider attestation has no execution provenance",
        )
    return {
        "schemaVersion": PROVIDER_ATTESTATION_SCHEMA_VERSION,
        "verified": True,
        "sealed": True,
        "purpose": "genre-reader-expectation-evidence",
        "projectId": source["projectId"],
        "manuscriptVersionId": source["manuscriptVersionId"],
        "evidenceId": evidence["evidenceId"],
        "observationId": provenance["observationId"],
        "actorId": provenance["actorId"],
        "providerId": execution["providerId"],
        "providerVersion": execution["providerVersion"],
        "modelId": execution["modelId"],
        "modelVersion": execution["modelVersion"],
        "invocationId": execution["invocationId"],
        "sourceDigest": source["manuscriptDigest"],
        "quoteDigest": source["quoteDigest"],
        "evidenceDigest": evidence["evidenceDigest"],
    }


def _validate_attestations(
    value: Any,
    evidence_items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    attestations = _bounded_list(
        value,
        "provenanceAttestations",
        minimum=len(evidence_items),
        maximum=len(evidence_items),
    )
    checked: list[dict[str, Any]] = []
    evidence_by_id = {item["evidenceId"]: item for item in evidence_items}
    for raw in attestations:
        item = _closed(
            raw,
            {
                "evidenceId",
                "participantType",
                "status",
                "attestation",
                "attestationDigest",
            },
            "provenanceAttestation",
        )
        evidence_id = _identifier(item["evidenceId"], "provenanceAttestation.evidenceId")
        evidence = evidence_by_id.get(evidence_id)
        if evidence is None:
            raise GenreContractError(
                "genre_contract_store_tampered",
                "provenance attestation references unknown evidence",
            )
        participant_type = evidence["provenanceBinding"]["participantType"]
        if item["participantType"] != participant_type:
            raise GenreContractError(
                "genre_contract_store_tampered",
                "provenance attestation participant type drifted",
            )
        if participant_type == "human":
            expected = {
                "evidenceId": evidence_id,
                "participantType": "human",
                "status": "human-attributed-not-independently-verified",
                "attestation": None,
                "attestationDigest": None,
            }
            if item != expected:
                raise GenreContractError(
                    "genre_contract_store_tampered",
                    "human evidence attribution drifted",
                )
        else:
            attestation = _closed(
                item["attestation"],
                set(_provider_attestation_expected(evidence)),
                "provenanceAttestation.attestation",
            )
            expected_attestation = _provider_attestation_expected(evidence)
            if attestation != expected_attestation:
                raise GenreContractError(
                    "genre_contract_provider_verification_failed",
                    "provider attestation is not exactly bound to the evidence source and invocation",
                )
            attestation_digest = _digest(
                item["attestationDigest"],
                "provenanceAttestation.attestationDigest",
            )
            if attestation_digest != _digest_document(attestation):
                raise GenreContractError(
                    "genre_contract_digest_drift",
                    "provider attestation digest drifted",
                )
            expected = {
                "evidenceId": evidence_id,
                "participantType": "provider-model",
                "status": "trusted-sealed-provider-attestation",
                "attestation": attestation,
                "attestationDigest": attestation_digest,
            }
            if item != expected:
                raise GenreContractError(
                    "genre_contract_store_tampered",
                    "provider evidence attribution drifted",
                )
        checked.append(item)
    _unique_sorted(checked, "evidenceId", "provenanceAttestations")
    if {item["evidenceId"] for item in checked} != set(evidence_by_id):
        raise GenreContractError(
            "genre_contract_store_tampered",
            "every evidence record must have exactly one provenance attestation",
        )
    return checked


class GenreContractStore:
    """Append-only, project/version-specific genre contract proposals.

    Reader expectations preserve explicit exact manuscript evidence and
    observation provenance. Intentional subversion is a distinct treatment,
    never an automatic failure. This store has no canon, prose, or accepted-head
    mutation path.
    """

    def __init__(
        self,
        db: Database,
        *,
        provider_provenance_verifier: Callable[
            [Mapping[str, Any]], Mapping[str, Any] | None
        ]
        | None = None,
    ):
        self.db = db
        self._provider_provenance_verifier = provider_provenance_verifier
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS genre_contracts (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(project_id, manuscript_version_id, id)
            );
            CREATE INDEX IF NOT EXISTS idx_genre_contracts_project_version
              ON genre_contracts(project_id, manuscript_version_id, created_at);

            CREATE TABLE IF NOT EXISTS genre_contract_revisions (
              revision_id TEXT PRIMARY KEY,
              contract_id TEXT NOT NULL REFERENCES genre_contracts(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_revision_id TEXT REFERENCES genre_contract_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest)=64),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(contract_id, sequence),
              UNIQUE(contract_id, request_id),
              UNIQUE(contract_id, idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_genre_contract_root
              ON genre_contract_revisions(contract_id)
              WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_genre_contract_tail
              ON genre_contract_revisions(contract_id, sequence DESC);

            CREATE TRIGGER IF NOT EXISTS genre_contracts_no_update
            BEFORE UPDATE ON genre_contracts
            BEGIN SELECT RAISE(ABORT, 'genre contract identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS genre_contracts_no_delete
            BEFORE DELETE ON genre_contracts
            BEGIN SELECT RAISE(ABORT, 'genre contract identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS genre_contract_revisions_no_update
            BEFORE UPDATE ON genre_contract_revisions
            BEGIN SELECT RAISE(ABORT, 'genre contract revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS genre_contract_revisions_no_delete
            BEFORE DELETE ON genre_contract_revisions
            BEGIN SELECT RAISE(ABORT, 'genre contract revisions are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(
        connection: Any,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    def _project_binding(self, request: Mapping[str, Any]) -> dict[str, Any]:
        project = self.db.one(
            "SELECT id FROM projects WHERE id=?",
            (request["projectId"],),
        )
        if not project:
            raise GenreContractError(
                "genre_contract_project_unknown",
                "genre contract project does not exist",
                status=404,
            )
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if not version:
            raise GenreContractError(
                "genre_contract_cross_project_reference",
                "manuscript version does not belong to the contract project",
            )
        calculated = hashlib.sha256(version["content"].encode("utf-8")).hexdigest()
        if (
            version["content_digest"] != calculated
            or request["manuscriptDigest"] != calculated
        ):
            raise GenreContractError(
                "genre_contract_digest_drift",
                "manuscript version digest drifted",
            )
        return version

    def _validate_evidence_sources(
        self,
        request: Mapping[str, Any],
        version: Mapping[str, Any],
    ) -> None:
        for evidence in request["evidence"]:
            source = evidence["sourceBinding"]
            if (
                source["projectId"] != request["projectId"]
                or source["manuscriptVersionId"] != request["manuscriptVersionId"]
                or source["manuscriptDigest"] != request["manuscriptDigest"]
            ):
                raise GenreContractError(
                    "genre_contract_cross_project_reference",
                    "reader-expectation evidence crosses the contract project or manuscript version",
                )
            start = source["startOffset"]
            end = source["endOffset"]
            if end > len(version["content"]) or version["content"][start:end] != source["quote"]:
                raise GenreContractError(
                    "genre_contract_evidence_invalid",
                    "reader-expectation evidence is not an exact source-bound manuscript quote",
                )

    def _build_attestations(
        self,
        request: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        attestations: list[dict[str, Any]] = []
        for evidence in request["evidence"]:
            participant_type = evidence["provenanceBinding"]["participantType"]
            if participant_type == "human":
                attestations.append(
                    {
                        "evidenceId": evidence["evidenceId"],
                        "participantType": "human",
                        "status": "human-attributed-not-independently-verified",
                        "attestation": None,
                        "attestationDigest": None,
                    }
                )
                continue
            if self._provider_provenance_verifier is None:
                raise GenreContractError(
                    "genre_contract_provider_verification_unavailable",
                    "provider-model evidence requires a trusted sealed provenance verifier",
                )
            verification_request = {
                "purpose": "genre-reader-expectation-evidence",
                "projectId": request["projectId"],
                "manuscriptVersionId": request["manuscriptVersionId"],
                "evidence": _copy(evidence),
            }
            try:
                attestation = self._provider_provenance_verifier(verification_request)
            except Exception as error:
                raise GenreContractError(
                    "genre_contract_provider_verification_failed",
                    "trusted provider evidence verification failed",
                ) from error
            expected = _provider_attestation_expected(evidence)
            if not isinstance(attestation, Mapping) or dict(attestation) != expected:
                raise GenreContractError(
                    "genre_contract_provider_verification_failed",
                    "trusted provider attestation was not exactly source- and invocation-bound",
                )
            sealed = _copy(dict(attestation))
            attestations.append(
                {
                    "evidenceId": evidence["evidenceId"],
                    "participantType": "provider-model",
                    "status": "trusted-sealed-provider-attestation",
                    "attestation": sealed,
                    "attestationDigest": _digest_document(sealed),
                }
            )
        attestations.sort(key=lambda item: item["evidenceId"])
        return _validate_attestations(attestations, request["evidence"])

    @staticmethod
    def _record(
        request: Mapping[str, Any],
        sequence: int,
        provenance_attestations: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        record = {
            "schemaVersion": CONTRACT_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "contractId": request["contractId"],
            "revisionId": request["revisionId"],
            "sequence": sequence,
            "parentRevisionId": request["expectedParentRevisionId"],
            "parentRecordDigest": request["expectedParentRecordDigest"],
            "projectId": request["projectId"],
            "manuscriptVersionId": request["manuscriptVersionId"],
            "manuscriptDigest": request["manuscriptDigest"],
            "label": request["label"],
            "genres": _copy(request["genres"]),
            "readerExpectations": _copy(request["readerExpectations"]),
            "dangers": _copy(request["dangers"]),
            "intentionalSubversions": _copy(request["intentionalSubversions"]),
            "evidence": _copy(request["evidence"]),
            "provenanceAttestations": _copy(list(provenance_attestations)),
            "diagnostics": compute_diagnostics(request),
            "decisionState": "proposed",
            "authority": _copy(AUTHORITY),
            "request": {
                "schemaVersion": request["schemaVersion"],
                "requestId": request["requestId"],
                "idempotencyKey": request["idempotencyKey"],
                "requestDigest": request["requestDigest"],
            },
            "actorId": request["actorId"],
            "createdAt": request["createdAt"],
            "recordDigest": "",
        }
        record["recordDigest"] = _sealed_digest(record, "recordDigest")
        return record

    def _stored_record(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        fields = {
            "schemaVersion",
            "storeVersion",
            "contractId",
            "revisionId",
            "sequence",
            "parentRevisionId",
            "parentRecordDigest",
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "label",
            "genres",
            "readerExpectations",
            "dangers",
            "intentionalSubversions",
            "evidence",
            "provenanceAttestations",
            "diagnostics",
            "decisionState",
            "authority",
            "request",
            "actorId",
            "createdAt",
            "recordDigest",
        }
        if not isinstance(record, dict) or set(record) != fields:
            raise GenreContractError(
                "genre_contract_store_tampered",
                "stored genre contract escaped its closed record contract",
            )
        try:
            request = validate_append_request(_request_from_record(record))
            attestations = _validate_attestations(
                record["provenanceAttestations"], request["evidence"]
            )
            expected = self._record(request, int(record["sequence"]), attestations)
            calculated = _sealed_digest(record, "recordDigest")
        except (GenreContractError, KeyError, TypeError, ValueError) as error:
            if isinstance(error, GenreContractError) and error.code == "genre_contract_store_tampered":
                raise
            raise GenreContractError(
                "genre_contract_store_tampered",
                "stored genre contract contains invalid sealed material",
            ) from error
        if (
            record != expected
            or record["recordDigest"] != calculated
            or row["record_digest"] != calculated
            or row["contract_id"] != record["contractId"]
            or row["revision_id"] != record["revisionId"]
            or row["sequence"] != record["sequence"]
            or row["parent_revision_id"] != record["parentRevisionId"]
            or row["parent_record_digest"] != record["parentRecordDigest"]
            or row["project_id"] != record["projectId"]
            or row["manuscript_version_id"] != record["manuscriptVersionId"]
            or row["manuscript_digest"] != record["manuscriptDigest"]
            or row["request_id"] != record["request"]["requestId"]
            or row["idempotency_key"] != record["request"]["idempotencyKey"]
            or row["request_digest"] != record["request"]["requestDigest"]
            or row["actor_id"] != record["actorId"]
            or row["created_at"] != record["createdAt"]
            or record["decisionState"] != "proposed"
            or record["authority"] != AUTHORITY
        ):
            raise GenreContractError(
                "genre_contract_store_tampered",
                "stored genre contract failed closed replay",
            )
        return record

    def _validate_event_binding(
        self,
        row: Mapping[str, Any],
        record: Mapping[str, Any],
    ) -> None:
        event = self.db.one("SELECT * FROM events WHERE id=?", (row["event_id"],))
        if not event:
            raise GenreContractError(
                "genre_contract_store_tampered",
                "genre contract revision event is missing",
            )
        payload = json_load(event["payload_json"], None)
        expected_payload = {
            "projectId": record["projectId"],
            "manuscriptVersionId": record["manuscriptVersionId"],
            "genreContractRevisionId": record["revisionId"],
            "sequence": record["sequence"],
            "parentRevisionId": record["parentRevisionId"],
            "recordDigest": record["recordDigest"],
            "expectationCount": record["diagnostics"]["expectationCount"],
            "dangerCount": record["diagnostics"]["dangerCount"],
            "intentionalSubversionCount": record["diagnostics"][
                "intentionalSubversionCount"
            ],
            "evidenceCount": record["diagnostics"]["evidenceCount"],
            "decisionState": "proposed",
            "canonStatus": "not-canon",
            "canonMutationPerformed": False,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }
        if (
            event["event_type"] != "genre-contract.revision-appended"
            or event["aggregate_type"] != "genre-contract"
            or event["aggregate_id"] != record["contractId"]
            or event["actor_id"] != record["actorId"]
            or event["causation_id"] != record["request"]["requestId"]
            or event["correlation_id"] != record["contractId"]
            or payload != expected_payload
        ):
            raise GenreContractError(
                "genre_contract_store_tampered",
                "genre contract event binding drifted",
            )

    def _verified_record(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = self._stored_record(row)
        request = validate_append_request(_request_from_record(record))
        version = self._project_binding(request)
        self._validate_evidence_sources(request, version)
        self._validate_event_binding(row, record)
        return record

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        version = self._project_binding(request)
        self._validate_evidence_sources(request, version)

        existing = self.db.one(
            "SELECT * FROM genre_contract_revisions WHERE contract_id=? AND idempotency_key=?",
            (request["contractId"], request["idempotencyKey"]),
        )
        if existing:
            if existing["request_digest"] != request["requestDigest"]:
                raise GenreContractError(
                    "genre_contract_idempotency_conflict",
                    "idempotency key already binds a different immutable request",
                )
            record = self._verified_record(existing)
            return {
                "contract": _copy(record),
                "eventId": existing["event_id"],
                "idempotentReplay": True,
            }

        attestations = self._build_attestations(request)
        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM genre_contract_revisions WHERE contract_id=? AND idempotency_key=?",
                (request["contractId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise GenreContractError(
                        "genre_contract_idempotency_conflict",
                        "idempotency key already binds a different immutable request",
                    )
                record = self._verified_record(idempotent)
                return {
                    "contract": _copy(record),
                    "eventId": idempotent["event_id"],
                    "idempotentReplay": True,
                }

            revision_collision = self._one(
                connection,
                "SELECT revision_id FROM genre_contract_revisions WHERE revision_id=?",
                (request["revisionId"],),
            )
            if revision_collision:
                raise GenreContractError(
                    "genre_contract_duplicate_id",
                    "revision ID already belongs to an immutable request",
                )

            identity = self._one(
                connection,
                "SELECT * FROM genre_contracts WHERE id=?",
                (request["contractId"],),
            )
            tail = self._one(
                connection,
                "SELECT * FROM genre_contract_revisions WHERE contract_id=? ORDER BY sequence DESC LIMIT 1",
                (request["contractId"],),
            )
            if identity:
                if (
                    identity["project_id"] != request["projectId"]
                    or identity["manuscript_version_id"] != request["manuscriptVersionId"]
                    or identity["manuscript_digest"] != request["manuscriptDigest"]
                ):
                    raise GenreContractError(
                        "genre_contract_cross_project_reference",
                        "contract identity is permanently bound to another project or manuscript version",
                    )
                if not tail:
                    raise GenreContractError(
                        "genre_contract_store_tampered",
                        "genre contract identity has no immutable root",
                    )
                if (
                    request["expectedParentRevisionId"] != tail["revision_id"]
                    or request["expectedParentRecordDigest"] != tail["record_digest"]
                ):
                    raise StaleGenreContractError()
                sequence = int(tail["sequence"]) + 1
            else:
                if tail:
                    raise GenreContractError(
                        "genre_contract_store_tampered",
                        "genre contract revision exists without an identity",
                    )
                if (
                    request["expectedParentRevisionId"] is not None
                    or request["expectedParentRecordDigest"] is not None
                ):
                    raise StaleGenreContractError(
                        "a new genre contract must bind a null parent"
                    )
                sequence = 1
                connection.execute(
                    "INSERT INTO genre_contracts(id,project_id,manuscript_version_id,manuscript_digest,created_at) VALUES(?,?,?,?,?)",
                    (
                        request["contractId"],
                        request["projectId"],
                        request["manuscriptVersionId"],
                        request["manuscriptDigest"],
                        request["createdAt"],
                    ),
                )

            record = self._record(request, sequence, attestations)
            payload = {
                "projectId": record["projectId"],
                "manuscriptVersionId": record["manuscriptVersionId"],
                "genreContractRevisionId": record["revisionId"],
                "sequence": record["sequence"],
                "parentRevisionId": record["parentRevisionId"],
                "recordDigest": record["recordDigest"],
                "expectationCount": record["diagnostics"]["expectationCount"],
                "dangerCount": record["diagnostics"]["dangerCount"],
                "intentionalSubversionCount": record["diagnostics"][
                    "intentionalSubversionCount"
                ],
                "evidenceCount": record["diagnostics"]["evidenceCount"],
                "decisionState": "proposed",
                "canonStatus": "not-canon",
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
            }
            event_id = self.db.append_event(
                "genre-contract.revision-appended",
                "genre-contract",
                request["contractId"],
                payload,
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["contractId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO genre_contract_revisions(
                   revision_id,contract_id,sequence,parent_revision_id,parent_record_digest,
                   project_id,manuscript_version_id,manuscript_digest,request_id,
                   idempotency_key,request_digest,record_json,record_digest,event_id,
                   actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["revisionId"],
                    request["contractId"],
                    sequence,
                    request["expectedParentRevisionId"],
                    request["expectedParentRecordDigest"],
                    request["projectId"],
                    request["manuscriptVersionId"],
                    request["manuscriptDigest"],
                    request["requestId"],
                    request["idempotencyKey"],
                    request["requestDigest"],
                    json_dump(record),
                    record["recordDigest"],
                    event_id,
                    request["actorId"],
                    request["createdAt"],
                ),
            )
        return {
            "contract": _copy(record),
            "eventId": event_id,
            "idempotentReplay": False,
        }

    def get(
        self,
        project_id: str,
        contract_id: str,
        revision_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(contract_id, "contractId")
        if revision_id is None:
            row = self.db.one(
                "SELECT * FROM genre_contract_revisions WHERE project_id=? AND contract_id=? ORDER BY sequence DESC LIMIT 1",
                (project_id, contract_id),
            )
        else:
            _identifier(revision_id, "revisionId")
            row = self.db.one(
                "SELECT * FROM genre_contract_revisions WHERE project_id=? AND contract_id=? AND revision_id=?",
                (project_id, contract_id, revision_id),
            )
        if not row:
            raise GenreContractError(
                "genre_contract_missing",
                "genre contract does not belong to the project",
                status=404,
            )
        return _copy(self._verified_record(row))

    def history(self, project_id: str, contract_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(contract_id, "contractId")
        rows = self.db.all(
            "SELECT * FROM genre_contract_revisions WHERE project_id=? AND contract_id=? ORDER BY sequence",
            (project_id, contract_id),
        )
        if not rows:
            raise GenreContractError(
                "genre_contract_missing",
                "genre contract does not belong to the project",
                status=404,
            )
        return {
            "projectId": project_id,
            "contractId": contract_id,
            "items": [_copy(self._verified_record(row)) for row in rows],
            "count": len(rows),
        }

    def list(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
    ) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise GenreContractError(
                "genre_contract_project_unknown",
                "genre contract project does not exist",
                status=404,
            )
        params: tuple[Any, ...]
        version_clause = ""
        if manuscript_version_id is None:
            params = (project_id,)
        else:
            _identifier(manuscript_version_id, "manuscriptVersionId")
            if not self.db.one(
                "SELECT id FROM manuscript_versions WHERE id=? AND project_id=?",
                (manuscript_version_id, project_id),
            ):
                raise GenreContractError(
                    "genre_contract_cross_project_reference",
                    "manuscript version does not belong to the contract project",
                )
            version_clause = " AND revision.manuscript_version_id=?"
            params = (project_id, manuscript_version_id)
        rows = self.db.all(
            f"""SELECT revision.*
                FROM genre_contract_revisions revision
                WHERE revision.project_id=?{version_clause}
                  AND revision.sequence=(
                    SELECT MAX(candidate.sequence)
                    FROM genre_contract_revisions candidate
                    WHERE candidate.contract_id=revision.contract_id
                  )
                ORDER BY revision.created_at DESC, revision.contract_id""",
            params,
        )
        return {
            "projectId": project_id,
            "manuscriptVersionId": manuscript_version_id,
            "items": [_copy(self._verified_record(row)) for row in rows],
            "count": len(rows),
        }

    def replay(self, project_id: str, contract_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(contract_id, "contractId")
        identity = self.db.one(
            "SELECT * FROM genre_contracts WHERE id=? AND project_id=?",
            (contract_id, project_id),
        )
        if not identity:
            raise GenreContractError(
                "genre_contract_missing",
                "genre contract does not belong to the project",
                status=404,
            )
        rows = self.db.all(
            "SELECT * FROM genre_contract_revisions WHERE contract_id=? AND project_id=? ORDER BY sequence",
            (contract_id, project_id),
        )
        if not rows:
            raise GenreContractError(
                "genre_contract_store_tampered",
                "genre contract identity has no immutable revisions",
            )
        parent_id: str | None = None
        parent_digest: str | None = None
        revisions: list[dict[str, Any]] = []
        for sequence, row in enumerate(rows, start=1):
            record = self._verified_record(row)
            if (
                record["sequence"] != sequence
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise GenreContractError(
                    "genre_contract_store_tampered",
                    "genre contract parent chain does not replay",
                )
            revisions.append(
                {
                    "revisionId": record["revisionId"],
                    "sequence": sequence,
                    "parentRevisionId": record["parentRevisionId"],
                    "recordDigest": record["recordDigest"],
                }
            )
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        if (
            identity["manuscript_version_id"] != rows[0]["manuscript_version_id"]
            or identity["manuscript_digest"] != rows[0]["manuscript_digest"]
        ):
            raise GenreContractError(
                "genre_contract_store_tampered",
                "genre contract identity binding drifted",
            )
        return {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "contractId": contract_id,
            "manuscriptVersionId": identity["manuscript_version_id"],
            "manuscriptDigest": identity["manuscript_digest"],
            "revisionCount": len(revisions),
            "revisions": revisions,
            "headRevisionId": parent_id,
            "headRecordDigest": parent_digest,
            "healthy": True,
            "authority": _copy(AUTHORITY),
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise GenreContractError(
                "genre_contract_project_unknown",
                "genre contract project does not exist",
                status=404,
            )
        identities = self.db.all(
            "SELECT id FROM genre_contracts WHERE project_id=? ORDER BY id",
            (project_id,),
        )
        reports = [self.replay(project_id, item["id"]) for item in identities]
        return {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "contractCount": len(reports),
            "revisionCount": sum(item["revisionCount"] for item in reports),
            "contractIds": [item["contractId"] for item in reports],
            "healthy": all(item["healthy"] for item in reports),
            "readOnly": True,
            "authority": _copy(AUTHORITY),
        }
