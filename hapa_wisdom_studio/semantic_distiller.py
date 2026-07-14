from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any, Mapping

from .cards import digest_text


DISTILLATION_REQUEST_VERSION = "hapa.semantic-distillation-request.v1"
DISTILLATION_PROVIDER_RESULT_VERSION = "hapa.semantic-distillation-provider-result.v1"
DISTILLATION_BATCH_VERSION = "hapa.semantic-distillation-candidate-batch.v1"
DISTILLATION_REPLAY_VERSION = "hapa.semantic-distillation-replay.v1"
DISTILLATION_FIXTURE_VERSION = "hapa.semantic-distillation-fixture.v1"
DISTILLER_ID = "hapa-semantic-distiller"
DISTILLER_VERSION = "1.0.0"
DISTILLATION_QUARANTINE_POLICY_VERSION = "hapa.semantic-distillation-candidate-quarantine.v1"
MAX_DISTILLATION_SOURCE_CHARS = 24_000
MAX_DISTILLATION_CANDIDATES = 64
SEMANTIC_KINDS = (
    "entity",
    "relationship",
    "causal",
    "chronology",
    "reader-effect",
    "world-system",
)
EVIDENCE_STATUSES = ("supported", "conflicting", "insufficient-evidence")
REFERENCE_KINDS = (
    "entity",
    "event",
    "location",
    "artifact",
    "system",
    "reader",
    "hierarchy-unit",
    "concept",
)
PLACEHOLDER_VERSIONS = {"unknown", "latest", "unversioned", "n/a", "none"}
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
CANDIDATE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,199}$")


class SemanticDistillationError(ValueError):
    """An untrusted distillation value failed the evidence boundary."""

    def __init__(self, message: str, code: str = "semantic_distillation_invalid"):
        super().__init__(message)
        self.code = code


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _canonical_digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticDistillationError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        details: list[str] = []
        if missing:
            details.append(f"missing {', '.join(missing)}")
        if extra:
            details.append(f"unsupported {', '.join(extra)}")
        raise SemanticDistillationError(f"{path} does not match its closed contract ({'; '.join(details)})")
    return value


def _text(value: Any, path: str, *, maximum: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SemanticDistillationError(f"{path} must be non-empty text")
    if len(value) > maximum:
        raise SemanticDistillationError(f"{path} exceeds {maximum} characters")
    return value


def _nullable_text(value: Any, path: str, *, maximum: int = 20_000) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum=maximum)


def _identifier(value: Any, path: str) -> str:
    return _text(value, path, maximum=200)


def _digest(value: Any, path: str) -> str:
    result = _text(value, path, maximum=64)
    if not HEX_64.fullmatch(result):
        raise SemanticDistillationError(f"{path} must be a lowercase SHA-256 digest")
    return result


def _version(value: Any, path: str) -> str:
    result = _identifier(value, path)
    if result.strip().lower() in PLACEHOLDER_VERSIONS:
        raise SemanticDistillationError(f"{path} must be a concrete version")
    return result


def _timestamp(value: Any, path: str) -> str:
    result = _text(value, path, maximum=100)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise SemanticDistillationError(f"{path} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise SemanticDistillationError(f"{path} must include a timezone offset")
    return result


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise SemanticDistillationError(f"{path} must be a number between 0 and 1")
    return float(value)


def _string_list(value: Any, path: str, *, maximum_items: int = 256) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum_items:
        raise SemanticDistillationError(f"{path} must be an array with at most {maximum_items} items")
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(_text(item, f"{path}[{index}]", maximum=4_000))
    if len(set(result)) != len(result):
        raise SemanticDistillationError(f"{path} must not repeat a quote")
    return result


def _versioned_digest(value: Any, path: str) -> dict[str, str]:
    item = _exact(value, path, {"id", "version", "digest"})
    return {
        "id": _identifier(item["id"], f"{path}.id"),
        "version": _version(item["version"], f"{path}.version"),
        "digest": _digest(item["digest"], f"{path}.digest"),
    }


def _component(value: Any, path: str) -> dict[str, str]:
    item = _exact(value, path, {"id", "version"})
    return {
        "id": _identifier(item["id"], f"{path}.id"),
        "version": _version(item["version"], f"{path}.version"),
    }


def _normalized_unit(unit: Mapping[str, Any], source_text: str) -> dict[str, Any]:
    unit_type = unit.get("unitType", unit.get("type"))
    unit_digest = unit.get("unitDigest", unit.get("contentDigest"))
    result = {
        "projectId": unit.get("projectId"),
        "manuscriptVersionId": unit.get("manuscriptVersionId"),
        "manuscriptDigest": unit.get("manuscriptDigest"),
        "hierarchyManifestId": unit.get("hierarchyManifestId", unit.get("manifestId")),
        "hierarchyProjectionDigest": unit.get("hierarchyProjectionDigest", unit.get("projectionDigest")),
        "unitId": unit.get("unitId"),
        "unitType": unit_type,
        "startOffset": unit.get("startOffset"),
        "endOffset": unit.get("endOffset"),
        "unitDigest": unit_digest,
        "sourceChunkIds": list(unit.get("sourceChunkIds", [])),
    }
    _validate_unit(result, source_text)
    return result


def _validate_unit(value: Any, source_text: str) -> dict[str, Any]:
    unit = _exact(
        value,
        "request.unit",
        {
            "projectId",
            "manuscriptVersionId",
            "manuscriptDigest",
            "hierarchyManifestId",
            "hierarchyProjectionDigest",
            "unitId",
            "unitType",
            "startOffset",
            "endOffset",
            "unitDigest",
            "sourceChunkIds",
        },
    )
    for field in ("projectId", "manuscriptVersionId", "hierarchyManifestId", "unitId", "unitType"):
        _identifier(unit[field], f"request.unit.{field}")
    for field in ("manuscriptDigest", "hierarchyProjectionDigest", "unitDigest"):
        _digest(unit[field], f"request.unit.{field}")
    start, end = unit["startOffset"], unit["endOffset"]
    if any(isinstance(offset, bool) or not isinstance(offset, int) for offset in (start, end)):
        raise SemanticDistillationError("request.unit offsets must be integers")
    if start < 0 or end <= start or end - start != len(source_text):
        raise SemanticDistillationError("request.unit offsets must exactly bound source.text")
    if digest_text(source_text) != unit["unitDigest"]:
        raise SemanticDistillationError("request.unit.unitDigest does not match source.text", "source_digest_mismatch")
    if not isinstance(unit["sourceChunkIds"], list):
        raise SemanticDistillationError("request.unit.sourceChunkIds must be an array")
    chunk_ids = [_identifier(item, f"request.unit.sourceChunkIds[{index}]") for index, item in enumerate(unit["sourceChunkIds"])]
    if len(set(chunk_ids)) != len(chunk_ids):
        raise SemanticDistillationError("request.unit.sourceChunkIds must be unique")
    return unit


def _normalized_execution(provenance: Mapping[str, Any]) -> dict[str, Any]:
    value = _exact(
        _copy(provenance),
        "provenance",
        {
            "invocationId",
            "providerId",
            "providerVersion",
            "adapterId",
            "adapterVersion",
            "modelId",
            "modelVersion",
            "promptTemplate",
            "requestedAt",
        },
    )
    return {
        "invocationId": _identifier(value["invocationId"], "provenance.invocationId"),
        "provider": {
            "id": _identifier(value["providerId"], "provenance.providerId"),
            "version": _version(value["providerVersion"], "provenance.providerVersion"),
        },
        "adapter": {
            "id": _identifier(value["adapterId"], "provenance.adapterId"),
            "version": _version(value["adapterVersion"], "provenance.adapterVersion"),
        },
        "model": {
            "id": _identifier(value["modelId"], "provenance.modelId"),
            "version": _version(value["modelVersion"], "provenance.modelVersion"),
        },
        "promptTemplate": _versioned_digest(value["promptTemplate"], "provenance.promptTemplate"),
        "requestedAt": _timestamp(value["requestedAt"], "provenance.requestedAt"),
    }


def _validate_execution(value: Any) -> dict[str, Any]:
    execution = _exact(
        value,
        "request.execution",
        {"invocationId", "provider", "adapter", "model", "promptTemplate", "requestedAt"},
    )
    _identifier(execution["invocationId"], "request.execution.invocationId")
    _component(execution["provider"], "request.execution.provider")
    _component(execution["adapter"], "request.execution.adapter")
    _component(execution["model"], "request.execution.model")
    _versioned_digest(execution["promptTemplate"], "request.execution.promptTemplate")
    _timestamp(execution["requestedAt"], "request.execution.requestedAt")
    return execution


def _request_identity_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": request["schemaVersion"],
        "distillerVersion": request["distillerVersion"],
        "unit": request["unit"],
        "sourceDigest": request["source"]["digest"],
        "sourceCharacterCount": request["source"]["characterCount"],
        "execution": request["execution"],
        "constraints": request["constraints"],
        "authority": request["authority"],
    }


def _request_digest_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy(value) for key, value in request.items() if key != "requestDigest"}


def build_distillation_request(
    unit: Mapping[str, Any],
    source_text: str,
    provenance: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the bounded trusted request sent to a semantic provider."""

    if not isinstance(source_text, str) or not source_text.strip():
        raise SemanticDistillationError("source_text must contain source text")
    if len(source_text) > MAX_DISTILLATION_SOURCE_CHARS:
        raise SemanticDistillationError(
            f"source_text exceeds the bounded {MAX_DISTILLATION_SOURCE_CHARS}-character unit limit"
        )
    request: dict[str, Any] = {
        "schemaVersion": DISTILLATION_REQUEST_VERSION,
        "requestId": "",
        "distillerVersion": DISTILLER_VERSION,
        "unit": _normalized_unit(unit, source_text),
        "source": {
            "text": source_text,
            "digest": digest_text(source_text),
            "characterCount": len(source_text),
            "offsetBasis": "hierarchy-unit",
        },
        "execution": _normalized_execution(provenance),
        "constraints": {
            "semanticKinds": list(SEMANTIC_KINDS),
            "statuses": list(EVIDENCE_STATUSES),
            "maximumCandidates": MAX_DISTILLATION_CANDIDATES,
            "scopeCitationRequired": True,
            "exactUniqueQuotesRequired": True,
            "candidateOnly": True,
        },
        "authority": {
            "outputDisposition": "immutable-candidates-for-review",
            "canonMutation": False,
            "acceptedHeadWrite": False,
            "externalMutation": False,
            "avatarParticipation": "not-claimed",
        },
        "requestDigest": "",
    }
    request["requestId"] = f"distillreq-{_canonical_digest(_request_identity_material(request))[:24]}"
    request["requestDigest"] = _canonical_digest(_request_digest_material(request))
    return validate_distillation_request(request)


def validate_distillation_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(value)
    _exact(
        request,
        "request",
        {
            "schemaVersion",
            "requestId",
            "distillerVersion",
            "unit",
            "source",
            "execution",
            "constraints",
            "authority",
            "requestDigest",
        },
    )
    if request["schemaVersion"] != DISTILLATION_REQUEST_VERSION:
        raise SemanticDistillationError("request.schemaVersion is unsupported")
    if request["distillerVersion"] != DISTILLER_VERSION:
        raise SemanticDistillationError("request.distillerVersion is unsupported")
    _identifier(request["requestId"], "request.requestId")
    source = _exact(request["source"], "request.source", {"text", "digest", "characterCount", "offsetBasis"})
    if not isinstance(source["text"], str) or not source["text"].strip():
        raise SemanticDistillationError("request.source.text must contain source text")
    if len(source["text"]) > MAX_DISTILLATION_SOURCE_CHARS:
        raise SemanticDistillationError("request.source.text exceeds the bounded unit limit")
    if source["offsetBasis"] != "hierarchy-unit":
        raise SemanticDistillationError("request.source.offsetBasis must be hierarchy-unit")
    if isinstance(source["characterCount"], bool) or not isinstance(source["characterCount"], int):
        raise SemanticDistillationError("request.source.characterCount must be an integer")
    if source["characterCount"] != len(source["text"]):
        raise SemanticDistillationError("request.source.characterCount does not match source.text")
    if _digest(source["digest"], "request.source.digest") != digest_text(source["text"]):
        raise SemanticDistillationError("request.source.digest does not match source.text", "source_digest_mismatch")
    _validate_unit(request["unit"], source["text"])
    _validate_execution(request["execution"])
    constraints = _exact(
        request["constraints"],
        "request.constraints",
        {
            "semanticKinds",
            "statuses",
            "maximumCandidates",
            "scopeCitationRequired",
            "exactUniqueQuotesRequired",
            "candidateOnly",
        },
    )
    if constraints != {
        "semanticKinds": list(SEMANTIC_KINDS),
        "statuses": list(EVIDENCE_STATUSES),
        "maximumCandidates": MAX_DISTILLATION_CANDIDATES,
        "scopeCitationRequired": True,
        "exactUniqueQuotesRequired": True,
        "candidateOnly": True,
    }:
        raise SemanticDistillationError("request.constraints do not match the evidence policy")
    authority = _exact(
        request["authority"],
        "request.authority",
        {"outputDisposition", "canonMutation", "acceptedHeadWrite", "externalMutation", "avatarParticipation"},
    )
    if authority != {
        "outputDisposition": "immutable-candidates-for-review",
        "canonMutation": False,
        "acceptedHeadWrite": False,
        "externalMutation": False,
        "avatarParticipation": "not-claimed",
    }:
        raise SemanticDistillationError("request.authority must remain candidate-only and mutation-free")
    expected_id = f"distillreq-{_canonical_digest(_request_identity_material(request))[:24]}"
    if request["requestId"] != expected_id:
        raise SemanticDistillationError("request.requestId is not the deterministic request identity")
    expected_digest = _canonical_digest(_request_digest_material(request))
    if _digest(request["requestDigest"], "request.requestDigest") != expected_digest:
        raise SemanticDistillationError("request.requestDigest does not match the request")
    return request


def _reference(value: Any, path: str) -> dict[str, str]:
    item = _exact(value, path, {"kind", "label"})
    if item["kind"] not in REFERENCE_KINDS:
        raise SemanticDistillationError(f"{path}.kind is unsupported")
    _text(item["label"], f"{path}.label", maximum=500)
    return item


def _alternative(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"statement", "confidence"})
    _text(item["statement"], f"{path}.statement")
    _confidence(item["confidence"], f"{path}.confidence")
    return item


def _validate_provider_candidate(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {
            "candidateKey",
            "semanticKind",
            "statement",
            "status",
            "confidence",
            "subject",
            "predicate",
            "object",
            "scopeQuote",
            "evidenceQuotes",
            "counterevidenceQuotes",
            "evidenceGap",
            "alternatives",
        },
    )
    candidate_key = _identifier(item["candidateKey"], f"{path}.candidateKey")
    if not CANDIDATE_KEY.fullmatch(candidate_key):
        raise SemanticDistillationError(f"{path}.candidateKey has an invalid stable-key format")
    if item["semanticKind"] not in SEMANTIC_KINDS:
        raise SemanticDistillationError(f"{path}.semanticKind is unsupported")
    _text(item["statement"], f"{path}.statement")
    if item["status"] not in EVIDENCE_STATUSES:
        raise SemanticDistillationError(f"{path}.status is unsupported")
    _confidence(item["confidence"], f"{path}.confidence")
    _reference(item["subject"], f"{path}.subject")
    _text(item["predicate"], f"{path}.predicate", maximum=500)
    if item["object"] is not None:
        _reference(item["object"], f"{path}.object")
    if item["semanticKind"] in {"relationship", "causal", "chronology"} and item["object"] is None:
        raise SemanticDistillationError(f"{path}.object is required for {item['semanticKind']} claims")
    _text(item["scopeQuote"], f"{path}.scopeQuote", maximum=4_000)
    evidence = _string_list(item["evidenceQuotes"], f"{path}.evidenceQuotes", maximum_items=16)
    counterevidence = _string_list(item["counterevidenceQuotes"], f"{path}.counterevidenceQuotes", maximum_items=16)
    if set(evidence) & set(counterevidence):
        raise SemanticDistillationError(f"{path} cannot use the same quote as evidence and counterevidence")
    if not isinstance(item["alternatives"], list) or len(item["alternatives"]) > 16:
        raise SemanticDistillationError(f"{path}.alternatives must be an array with at most 16 items")
    for index, alternative in enumerate(item["alternatives"]):
        _alternative(alternative, f"{path}.alternatives[{index}]")
    gap = _nullable_text(item["evidenceGap"], f"{path}.evidenceGap", maximum=2_000)
    if item["status"] == "supported":
        if not evidence or counterevidence or gap is not None:
            raise SemanticDistillationError(
                f"{path} supported claims require evidence and prohibit counterevidence/evidenceGap"
            )
    elif item["status"] == "conflicting":
        if not evidence or not counterevidence or gap is not None:
            raise SemanticDistillationError(
                f"{path} conflicting claims require evidence and counterevidence and prohibit evidenceGap"
            )
    elif evidence or counterevidence or gap is None:
        raise SemanticDistillationError(
            f"{path} insufficient-evidence claims require evidenceGap and no claim-support anchors"
        )
    return item


def validate_provider_distillation_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    result = _copy(value)
    _exact(result, "providerResult", {"schemaVersion", "requestId", "candidates"})
    if result["schemaVersion"] != DISTILLATION_PROVIDER_RESULT_VERSION:
        raise SemanticDistillationError("providerResult.schemaVersion is unsupported")
    _identifier(result["requestId"], "providerResult.requestId")
    if not isinstance(result["candidates"], list):
        raise SemanticDistillationError("providerResult.candidates must be an array")
    if len(result["candidates"]) > MAX_DISTILLATION_CANDIDATES:
        raise SemanticDistillationError("providerResult.candidates exceeds the bounded candidate limit")
    keys: set[str] = set()
    for index, candidate in enumerate(result["candidates"]):
        _validate_provider_candidate(candidate, f"providerResult.candidates[{index}]")
        key = candidate["candidateKey"]
        if key in keys:
            raise SemanticDistillationError(f"providerResult.candidates repeats candidateKey {key}")
        keys.add(key)
    if request is not None:
        checked_request = validate_distillation_request(request)
        if result["requestId"] != checked_request["requestId"]:
            raise SemanticDistillationError("providerResult.requestId does not match the trusted request")
    return result


def distillation_model_result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    checked = validate_distillation_request(request)
    reference = {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "label"],
        "properties": {
            "kind": {"enum": list(REFERENCE_KINDS)},
            "label": {"type": "string", "minLength": 1, "maxLength": 500},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schemaVersion", "requestId", "candidates"],
        "properties": {
            "schemaVersion": {"const": DISTILLATION_PROVIDER_RESULT_VERSION},
            "requestId": {"const": checked["requestId"]},
            "candidates": {
                "type": "array",
                "minItems": 0,
                "maxItems": MAX_DISTILLATION_CANDIDATES,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "candidateKey",
                        "semanticKind",
                        "statement",
                        "status",
                        "confidence",
                        "subject",
                        "predicate",
                        "object",
                        "scopeQuote",
                        "evidenceQuotes",
                        "counterevidenceQuotes",
                        "evidenceGap",
                        "alternatives",
                    ],
                    "properties": {
                        "candidateKey": {"type": "string", "pattern": CANDIDATE_KEY.pattern},
                        "semanticKind": {"enum": list(SEMANTIC_KINDS)},
                        "statement": {"type": "string", "minLength": 1},
                        "status": {"enum": list(EVIDENCE_STATUSES)},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "subject": reference,
                        "predicate": {"type": "string", "minLength": 1},
                        "object": {"oneOf": [reference, {"type": "null"}]},
                        "scopeQuote": {"type": "string", "minLength": 1, "maxLength": 4_000},
                        "evidenceQuotes": {
                            "type": "array",
                            "maxItems": 16,
                            "uniqueItems": True,
                            "items": {"type": "string", "minLength": 1, "maxLength": 4_000},
                        },
                        "counterevidenceQuotes": {
                            "type": "array",
                            "maxItems": 16,
                            "uniqueItems": True,
                            "items": {"type": "string", "minLength": 1, "maxLength": 4_000},
                        },
                        "evidenceGap": {"type": ["string", "null"]},
                        "alternatives": {
                            "type": "array",
                            "maxItems": 16,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["statement", "confidence"],
                                "properties": {
                                    "statement": {"type": "string", "minLength": 1},
                                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def distillation_model_prompt(request: Mapping[str, Any]) -> str:
    checked = validate_distillation_request(request)
    return (
        "Distill semantic candidates from exactly one bounded hierarchy unit. Return only one raw JSON object "
        "matching RESULT_SCHEMA. Return zero candidates when the unit supports no responsible semantic candidate. "
        "The six allowed semanticKind values are entity, relationship, causal, chronology, "
        "reader-effect, and world-system. Every candidate must quote one exact, uniquely occurring scopeQuote copied "
        "verbatim from SOURCE. A quote must be one contiguous SOURCE substring with identical case, punctuation, whitespace, "
        "and Unicode characters; it must never be a summary, candidateKey, label, schema text, or reconstructed formula. "
        "Prefer a short complete plain-text sentence. Avoid tables, formulas, and layout-control characters unless you can "
        "copy them exactly. Before returning, verify SOURCE.find(quote) has exactly one match for every supplied quote; omit "
        "the whole candidate if any quote has zero or multiple matches. For supported claims, include exact evidenceQuotes and no counterevidence. For conflicting "
        "claims, include both exact evidenceQuotes and counterevidenceQuotes. For insufficient-evidence claims, include no "
        "claim-support quotes, explain the evidenceGap, and use scopeQuote only to identify the inspected passage. Never "
        "invent offsets, hashes, internal IDs, canon status, Avatar identity, or manuscript changes. candidateKey is a "
        "stable local semantic key, not a database ID. Candidates are review-only and cannot become canon here.\n"
        f"REQUEST_ID:\n{checked['requestId']}\n"
        f"UNIT_METADATA:\n{_canonical_json(checked['unit'])}\n"
        f"SOURCE:\n{checked['source']['text']}\n"
        f"RESULT_SCHEMA:\n{_canonical_json(distillation_model_result_schema(checked))}"
    )


def _unique_quote_offsets(source: str, quote: str, path: str) -> tuple[int, int]:
    first = source.find(quote)
    if first < 0:
        raise SemanticDistillationError(f"{path} is not an exact source quote", "fabricated_quote")
    if source.find(quote, first + 1) >= 0:
        raise SemanticDistillationError(f"{path} occurs more than once and is ambiguous", "ambiguous_quote")
    return first, first + len(quote)


def _trusted_anchor(
    request: Mapping[str, Any],
    quote: str,
    role: str,
    candidate_key: str,
    index: int,
) -> dict[str, Any]:
    local_start, local_end = _unique_quote_offsets(
        request["source"]["text"], quote, f"candidate {candidate_key} {role}[{index}]"
    )
    unit = request["unit"]
    material = {
        "requestId": request["requestId"],
        "candidateKey": candidate_key,
        "role": role,
        "index": index,
        "quoteDigest": digest_text(quote),
        "startOffset": local_start,
        "endOffset": local_end,
    }
    return {
        "anchorId": f"distanchor-{_canonical_digest(material)[:24]}",
        "role": role,
        "hierarchyUnitId": unit["unitId"],
        "manuscriptVersionId": unit["manuscriptVersionId"],
        "manuscriptDigest": unit["manuscriptDigest"],
        "unitDigest": unit["unitDigest"],
        "offsetBasis": "hierarchy-unit-and-manuscript",
        "unitStartOffset": local_start,
        "unitEndOffset": local_end,
        "manuscriptStartOffset": unit["startOffset"] + local_start,
        "manuscriptEndOffset": unit["startOffset"] + local_end,
        "quote": quote,
        "quoteDigest": digest_text(quote),
        "truthStatus": "source-text",
    }


def _candidate_envelope(
    request: Mapping[str, Any],
    provider_result_digest: str,
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    unit = request["unit"]
    identity_material = {
        "projectId": unit["projectId"],
        "manuscriptVersionId": unit["manuscriptVersionId"],
        "hierarchyUnitId": unit["unitId"],
        "semanticKind": candidate["semanticKind"],
        "candidateKey": candidate["candidateKey"],
    }
    candidate_id = f"distcand-{_canonical_digest(identity_material)[:24]}"
    provenance = {
        "requestId": request["requestId"],
        "requestDigest": request["requestDigest"],
        "providerResultDigest": provider_result_digest,
        "invocationId": request["execution"]["invocationId"],
        "provider": _copy(request["execution"]["provider"]),
        "adapter": _copy(request["execution"]["adapter"]),
        "model": _copy(request["execution"]["model"]),
        "promptTemplate": _copy(request["execution"]["promptTemplate"]),
        "requestedAt": request["execution"]["requestedAt"],
        "distiller": {"id": DISTILLER_ID, "version": DISTILLER_VERSION},
    }
    envelope: dict[str, Any] = {
        "candidateId": candidate_id,
        "revisionId": "",
        "parentRevisionId": None,
        "immutable": True,
        "disposition": "candidate",
        "canonStatus": "not-canon",
        "candidateKey": candidate["candidateKey"],
        "semanticKind": candidate["semanticKind"],
        "statement": candidate["statement"],
        "status": candidate["status"],
        "confidence": float(candidate["confidence"]),
        "subject": _copy(candidate["subject"]),
        "predicate": candidate["predicate"],
        "object": _copy(candidate["object"]),
        "alternatives": _copy(candidate["alternatives"]),
        "evidenceGap": candidate["evidenceGap"],
        "scopeAnchor": _trusted_anchor(request, candidate["scopeQuote"], "inspection-scope", candidate["candidateKey"], 0),
        "evidence": [
            _trusted_anchor(request, quote, "evidence", candidate["candidateKey"], index)
            for index, quote in enumerate(candidate["evidenceQuotes"])
        ],
        "counterevidence": [
            _trusted_anchor(request, quote, "counterevidence", candidate["candidateKey"], index)
            for index, quote in enumerate(candidate["counterevidenceQuotes"])
        ],
        "sourceBinding": {
            "projectId": unit["projectId"],
            "manuscriptVersionId": unit["manuscriptVersionId"],
            "manuscriptDigest": unit["manuscriptDigest"],
            "hierarchyManifestId": unit["hierarchyManifestId"],
            "hierarchyProjectionDigest": unit["hierarchyProjectionDigest"],
            "hierarchyUnitId": unit["unitId"],
            "unitDigest": unit["unitDigest"],
        },
        "provenance": provenance,
        "envelopeDigest": "",
    }
    revision_material = {key: value for key, value in envelope.items() if key not in {"revisionId", "envelopeDigest"}}
    envelope["revisionId"] = f"distcandrev-{_canonical_digest(revision_material)[:24]}"
    envelope["envelopeDigest"] = _canonical_digest(
        {key: value for key, value in envelope.items() if key != "envelopeDigest"}
    )
    return envelope


def _quote_grounding_failures(
    request: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Describe exact-grounding failures without treating or echoing a quote as source truth."""

    source = request["source"]["text"]
    quoted_fields = [
        ("scopeQuote", "inspection-scope", candidate["scopeQuote"]),
        *(
            (f"evidenceQuotes[{index}]", "evidence", quote)
            for index, quote in enumerate(candidate["evidenceQuotes"])
        ),
        *(
            (f"counterevidenceQuotes[{index}]", "counterevidence", quote)
            for index, quote in enumerate(candidate["counterevidenceQuotes"])
        ),
    ]
    failures: list[dict[str, Any]] = []
    for field, role, quote in quoted_fields:
        first = source.find(quote)
        if first < 0:
            reason_code = "fabricated_quote"
            match_state = "absent"
        elif source.find(quote, first + 1) >= 0:
            reason_code = "ambiguous_quote"
            match_state = "ambiguous"
        else:
            continue
        failures.append(
            {
                "field": field,
                "role": role,
                "reasonCode": reason_code,
                "matchState": match_state,
                "quoteDigest": digest_text(quote),
                "rawQuotePromoted": False,
                "trustedAnchorCreated": False,
            }
        )
    return failures


def _candidate_audit(
    request: Mapping[str, Any],
    provider_result_digest: str,
    provider_candidate_count: int,
    sealed_candidate_count: int,
    quarantined_candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    material: dict[str, Any] = {
        "policyVersion": DISTILLATION_QUARANTINE_POLICY_VERSION,
        "disposition": (
            "partial-seal-with-quarantine"
            if sealed_candidate_count
            else "quarantine-only"
        ),
        "providerRetry": "not-performed-quarantine-selected",
        "requestId": request["requestId"],
        "requestDigest": request["requestDigest"],
        "providerResultDigest": provider_result_digest,
        "invocationId": request["execution"]["invocationId"],
        "sourceDigest": request["source"]["digest"],
        "providerCandidateCount": provider_candidate_count,
        "sealedCandidateCount": sealed_candidate_count,
        "quarantinedCandidateCount": len(quarantined_candidates),
        "accountingValid": (
            provider_candidate_count
            == sealed_candidate_count + len(quarantined_candidates)
        ),
        "quarantinedCandidates": quarantined_candidates,
    }
    return {**material, "auditDigest": _canonical_digest(material)}


def _replay_material(batch: Mapping[str, Any]) -> dict[str, Any]:
    result = _copy(batch)
    result["validation"].pop("replayDigest", None)
    return result


def _seal_checked(
    request: Mapping[str, Any],
    provider_result: Mapping[str, Any],
    *,
    quarantine_invalid_quotes: bool = False,
) -> dict[str, Any]:
    provider_result_digest = _canonical_digest(provider_result)
    quarantined: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for index, candidate in enumerate(provider_result["candidates"]):
        if quarantine_invalid_quotes:
            failures = _quote_grounding_failures(request, candidate)
            if failures:
                quarantined.append(
                    {
                        "providerCandidateIndex": index,
                        "candidateKey": candidate["candidateKey"],
                        "candidateDigest": _canonical_digest(candidate),
                        "disposition": "quarantined-untrusted-provider-candidate",
                        "failures": failures,
                    }
                )
                continue
        candidates.append(_candidate_envelope(request, provider_result_digest, candidate))
    candidates.sort(key=lambda item: item["candidateKey"])
    candidate_set_digest = _canonical_digest(candidates)
    batch_material = {
        "requestDigest": request["requestDigest"],
        "providerResultDigest": provider_result_digest,
    }
    batch: dict[str, Any] = {
        "schemaVersion": DISTILLATION_BATCH_VERSION,
        "batchId": f"distillbatch-{_canonical_digest(batch_material)[:24]}",
        "inputs": {
            "request": _copy(request),
            "providerResult": _copy(provider_result),
        },
        "sourceSnapshot": {
            "projectId": request["unit"]["projectId"],
            "manuscriptVersionId": request["unit"]["manuscriptVersionId"],
            "manuscriptDigest": request["unit"]["manuscriptDigest"],
            "hierarchyManifestId": request["unit"]["hierarchyManifestId"],
            "hierarchyProjectionDigest": request["unit"]["hierarchyProjectionDigest"],
            "hierarchyUnitId": request["unit"]["unitId"],
            "unitDigest": request["unit"]["unitDigest"],
            "characterCount": request["source"]["characterCount"],
        },
        "candidateLayer": {
            "layer": "candidate",
            "appendPolicy": "append-only-immutable-revisions",
            "reviewStatus": "pending-human-review",
            "candidates": candidates,
        },
        "canonLayer": {
            "layer": "canon",
            "status": "unchanged",
            "promotedCandidateIds": [],
            "mutationAllowed": False,
        },
        "authority": _copy(request["authority"]),
        "validation": {
            "validatorId": DISTILLER_ID,
            "validatorVersion": DISTILLER_VERSION,
            "requestDigest": request["requestDigest"],
            "providerResultDigest": provider_result_digest,
            "candidateSetDigest": candidate_set_digest,
            "sourceSpanCount": sum(
                1 + len(candidate["evidence"]) + len(candidate["counterevidence"])
                for candidate in candidates
            ),
            "replayDigest": "",
        },
    }
    if quarantined:
        batch["validation"]["candidateAudit"] = _candidate_audit(
            request,
            provider_result_digest,
            len(provider_result["candidates"]),
            len(candidates),
            quarantined,
        )
    batch["validation"]["replayDigest"] = _canonical_digest(_replay_material(batch))
    return batch


def seal_distillation_candidates(
    request: Mapping[str, Any],
    provider_result: Mapping[str, Any],
) -> dict[str, Any]:
    """Turn untrusted judgments/quotes into trusted, append-ready candidates."""

    checked_request = validate_distillation_request(request)
    checked_result = validate_provider_distillation_result(provider_result, checked_request)
    return _seal_checked(checked_request, checked_result)


def seal_distillation_candidates_with_quarantine(
    request: Mapping[str, Any],
    provider_result: Mapping[str, Any],
) -> dict[str, Any]:
    """Seal exact-grounded candidates and audit quote-invalid peers atomically.

    Provider-result structure remains strict. Only candidates whose structurally
    valid quotes fail exact unique-source grounding may enter quarantine, and no
    raw quarantined quote is promoted into the trusted candidate layer.
    """

    checked_request = validate_distillation_request(request)
    checked_result = validate_provider_distillation_result(provider_result, checked_request)
    return _seal_checked(
        checked_request,
        checked_result,
        quarantine_invalid_quotes=True,
    )


def validate_distillation_batch(value: Mapping[str, Any], source_text: str) -> dict[str, Any]:
    batch = _copy(value)
    _exact(
        batch,
        "batch",
        {
            "schemaVersion",
            "batchId",
            "inputs",
            "sourceSnapshot",
            "candidateLayer",
            "canonLayer",
            "authority",
            "validation",
        },
    )
    if batch["schemaVersion"] != DISTILLATION_BATCH_VERSION:
        raise SemanticDistillationError("batch.schemaVersion is unsupported")
    inputs = _exact(batch["inputs"], "batch.inputs", {"request", "providerResult"})
    checked_request = validate_distillation_request(inputs["request"])
    if source_text != checked_request["source"]["text"]:
        raise SemanticDistillationError("replay source_text does not match the sealed request", "source_digest_mismatch")
    checked_result = validate_provider_distillation_result(inputs["providerResult"], checked_request)
    expected = _seal_checked(
        checked_request,
        checked_result,
        quarantine_invalid_quotes="candidateAudit" in batch.get("validation", {}),
    )
    if _canonical_json(batch) != _canonical_json(expected):
        raise SemanticDistillationError(
            "batch does not match deterministic evidence replay",
            "distillation_replay_mismatch",
        )
    return batch


def replay_distillation_batch(value: Mapping[str, Any], source_text: str) -> dict[str, Any]:
    batch = validate_distillation_batch(value, source_text)
    candidates = batch["candidateLayer"]["candidates"]
    by_status = {status: 0 for status in EVIDENCE_STATUSES}
    by_kind = {kind: 0 for kind in SEMANTIC_KINDS}
    for candidate in candidates:
        by_status[candidate["status"]] += 1
        by_kind[candidate["semanticKind"]] += 1
    replay = {
        "schemaVersion": DISTILLATION_REPLAY_VERSION,
        "valid": True,
        "writePerformed": False,
        "batchId": batch["batchId"],
        "requestId": batch["inputs"]["request"]["requestId"],
        "candidateCount": len(candidates),
        "candidateCountsByKind": by_kind,
        "candidateCountsByStatus": by_status,
        "sourceSpanCount": batch["validation"]["sourceSpanCount"],
        "requestDigest": batch["validation"]["requestDigest"],
        "providerResultDigest": batch["validation"]["providerResultDigest"],
        "candidateSetDigest": batch["validation"]["candidateSetDigest"],
        "replayDigest": batch["validation"]["replayDigest"],
        "candidateLayer": "pending-human-review",
        "canonLayer": "unchanged",
    }
    if "candidateAudit" in batch["validation"]:
        replay["candidateAudit"] = _copy(batch["validation"]["candidateAudit"])
    return replay


def default_semantic_distillation_fixture() -> dict[str, Any]:
    """Return an installed-package-safe synthetic oracle with all six claim kinds."""

    source = (
        "Mara, the observatory keeper, unlocked the western door at dawn.\n"
        "Ivo is Mara's brother.\n"
        "Because Mara turned the brass key, the beacon ignited.\n"
        "Ivo insisted that the beacon had already been burning before Mara arrived.\n"
        "The west bell rang before the east gate opened.\n"
        "The corridor narrowed around Mara as the lamps went dark.\n"
        "In this city, doors open only when two witnesses agree.\n"
    )
    unit = {
        "projectId": "project-synthetic-distillation",
        "manuscriptVersionId": "manuscript-synthetic-v1",
        "manuscriptDigest": digest_text(source),
        "hierarchyManifestId": "hierarchy-synthetic-v1",
        "hierarchyProjectionDigest": _canonical_digest({"unit": "scene-synthetic-1", "source": digest_text(source)}),
        "unitId": "scene-synthetic-1",
        "unitType": "scene",
        "startOffset": 0,
        "endOffset": len(source),
        "unitDigest": digest_text(source),
        "sourceChunkIds": ["chunk-synthetic-1"],
    }
    provenance = {
        "invocationId": "invocation-synthetic-distillation-1",
        "providerId": "fixture-provider",
        "providerVersion": "1.0.0",
        "adapterId": "fixture-structured-adapter",
        "adapterVersion": "1.0.0",
        "modelId": "fixture-semantic-model",
        "modelVersion": "2026.07.13",
        "promptTemplate": {
            "id": "wisdom-semantic-distillation",
            "version": "1.0.0",
            "digest": digest_text("synthetic evidence-constrained distillation prompt v1"),
        },
        "requestedAt": "2026-07-13T00:00:00Z",
    }
    request = build_distillation_request(unit, source, provenance)
    provider_result = {
        "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
        "requestId": request["requestId"],
        "candidates": [
            {
                "candidateKey": "entity:mara-observatory-keeper",
                "semanticKind": "entity",
                "statement": "Mara is the observatory keeper.",
                "status": "supported",
                "confidence": 0.99,
                "subject": {"kind": "entity", "label": "Mara"},
                "predicate": "has-role",
                "object": {"kind": "concept", "label": "observatory keeper"},
                "scopeQuote": "Mara, the observatory keeper, unlocked the western door at dawn.",
                "evidenceQuotes": ["Mara, the observatory keeper, unlocked the western door at dawn."],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            },
            {
                "candidateKey": "relationship:ivo-brother-of-mara",
                "semanticKind": "relationship",
                "statement": "Ivo is Mara's brother.",
                "status": "supported",
                "confidence": 1.0,
                "subject": {"kind": "entity", "label": "Ivo"},
                "predicate": "brother-of",
                "object": {"kind": "entity", "label": "Mara"},
                "scopeQuote": "Ivo is Mara's brother.",
                "evidenceQuotes": ["Ivo is Mara's brother."],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            },
            {
                "candidateKey": "causal:key-causes-beacon",
                "semanticKind": "causal",
                "statement": "Mara's turn of the brass key caused the beacon to ignite.",
                "status": "conflicting",
                "confidence": 0.55,
                "subject": {"kind": "event", "label": "Mara turns the brass key"},
                "predicate": "causes",
                "object": {"kind": "event", "label": "the beacon ignites"},
                "scopeQuote": "Because Mara turned the brass key, the beacon ignited.",
                "evidenceQuotes": ["Because Mara turned the brass key, the beacon ignited."],
                "counterevidenceQuotes": ["Ivo insisted that the beacon had already been burning before Mara arrived."],
                "evidenceGap": None,
                "alternatives": [
                    {"statement": "The beacon was already burning before the key turned.", "confidence": 0.45}
                ],
            },
            {
                "candidateKey": "chronology:bell-before-gate",
                "semanticKind": "chronology",
                "statement": "The west bell rings before the east gate opens.",
                "status": "supported",
                "confidence": 1.0,
                "subject": {"kind": "event", "label": "west bell rings"},
                "predicate": "precedes",
                "object": {"kind": "event", "label": "east gate opens"},
                "scopeQuote": "The west bell rang before the east gate opened.",
                "evidenceQuotes": ["The west bell rang before the east gate opened."],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            },
            {
                "candidateKey": "reader-effect:universal-claustrophobia",
                "semanticKind": "reader-effect",
                "statement": "Every reader will feel trapped by the corridor passage.",
                "status": "insufficient-evidence",
                "confidence": 0.2,
                "subject": {"kind": "hierarchy-unit", "label": "scene-synthetic-1"},
                "predicate": "elicits",
                "object": {"kind": "concept", "label": "universal claustrophobia"},
                "scopeQuote": "The corridor narrowed around Mara as the lamps went dark.",
                "evidenceQuotes": [],
                "counterevidenceQuotes": [],
                "evidenceGap": "The source supplies craft cues but no reader-response observation.",
                "alternatives": [
                    {"statement": "The passage may increase spatial tension for some readers.", "confidence": 0.6}
                ],
            },
            {
                "candidateKey": "world-system:two-witness-door-rule",
                "semanticKind": "world-system",
                "statement": "City doors open only when two witnesses agree.",
                "status": "supported",
                "confidence": 1.0,
                "subject": {"kind": "system", "label": "city door system"},
                "predicate": "requires",
                "object": {"kind": "concept", "label": "agreement of two witnesses"},
                "scopeQuote": "In this city, doors open only when two witnesses agree.",
                "evidenceQuotes": ["In this city, doors open only when two witnesses agree."],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            },
        ],
    }
    checked_result = validate_provider_distillation_result(provider_result, request)
    batch = seal_distillation_candidates(request, checked_result)
    return {
        "schemaVersion": DISTILLATION_FIXTURE_VERSION,
        "sourceText": source,
        "unit": unit,
        "provenance": provenance,
        "request": request,
        "providerResult": checked_result,
        "expectedBatch": batch,
        "expectedReplay": replay_distillation_batch(batch, source),
    }
