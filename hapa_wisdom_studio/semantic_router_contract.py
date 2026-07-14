from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Mapping

from .cards import digest_text
from .db import json_dump


ROUTER_REQUEST_VERSION = "hapa.semantic-card-router-request.v1"
ROUTER_RESULT_VERSION = "hapa.semantic-card-router-result.v1"
ROUTER_PROVIDER_RESPONSE_VERSION = "hapa.semantic-card-router-provider-response.v1"
ROUTER_VERSION = "1.1.0"
ROUTER_PROMPT_VERSION = "2.0.0"
ROUTER_ACTOR_ID = "system:hapa-wisdom-semantic-router"
MAX_ROUTING_SOURCE_CHARS = 24_000
MAX_MODEL_REJECTIONS = 0
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
ROLES = ("primary", "companion", "sentinel")
REJECTION_CODES = (
    "irrelevant-to-evidence",
    "insufficient-evidence",
    "lower-priority",
    "scope-mismatch",
    "stage-mismatch",
    "dependency-gated",
    "sentinel-role-invalid",
    "not-nominated-by-provider",
)


class SemanticRouterContractError(ValueError):
    pass


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticRouterContractError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise SemanticRouterContractError(f"{path} does not match its closed contract")
    return value


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SemanticRouterContractError(f"{path} must be non-empty text")
    return value


def _digest(value: Any, path: str) -> str:
    text = _text(value, path)
    if not HEX_64.fullmatch(text):
        raise SemanticRouterContractError(f"{path} must be a lowercase SHA-256 digest")
    return text


def _string_list(value: Any, path: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise SemanticRouterContractError(f"{path} must be an array of non-empty strings")
    return value


def _datetime(value: Any, path: str) -> datetime:
    text = _text(value, path)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise SemanticRouterContractError(f"{path} must be an ISO date-time") from error
    if parsed.tzinfo is None:
        raise SemanticRouterContractError(f"{path} must include a timezone")
    return parsed


def compact_card(card: Mapping[str, Any]) -> dict[str, Any]:
    activation = card.get("activation", {})
    evaluation = card.get("evaluation", {})
    return {
        "cardId": card["cardId"],
        "cardRevisionId": card["revision"]["revisionId"],
        "name": card["name"],
        "deck": card["deck"],
        "subdeck": card.get("subdeck", ""),
        "claim": card.get("claim", "")[:600],
        "activationWhen": activation.get("when", "")[:600],
        "tags": list(activation.get("tags", [])),
        "unitTypes": list(activation.get("unitTypes", [])),
        "stages": list(activation.get("stages", [])),
        "evidenceToExtract": [str(item)[:300] for item in evaluation.get("evidenceToExtract", [])],
        "relationships": [
            {
                "targetCardId": edge["targetCardId"],
                "relation": edge["relation"],
                "hardGate": bool(edge["hardGate"]),
            }
            for edge in activation.get("dependencyEdges", [])
        ],
    }


def build_router_request(
    context_packet: Mapping[str, Any],
    cards: list[Mapping[str, Any]],
    *,
    route_id: str,
    catalog_digest: str,
    relationship_manifest_digest: str,
) -> dict[str, Any]:
    source = str(context_packet.get("writing", ""))
    routing_source = source[:MAX_ROUTING_SOURCE_CHARS]
    request = {
        "schemaVersion": ROUTER_REQUEST_VERSION,
        "routeId": route_id,
        "context": {
            "evaluationUnitId": context_packet["evaluationUnitId"],
            "writing": routing_source,
            "writingDigest": digest_text(routing_source),
            "sourceUnitDigest": context_packet.get("writingDigest") or digest_text(source),
            "sourceUnitCharacterCount": len(source),
            "routingCharacterCount": len(routing_source),
            "routingTruncated": len(routing_source) < len(source),
            "boundaryContext": str(context_packet.get("boundaryContext", ""))[:8_000],
            "intentStatement": str(context_packet.get("intentStatement", "")),
            "genreContract": str(context_packet.get("genreContract", "")),
            "protectedInvariants": list(context_packet.get("protectedInvariants", [])),
            "observedSymptoms": list(context_packet.get("observedSymptoms", [])),
            "unitType": context_packet["unitType"],
            "developmentStage": context_packet["developmentStage"],
        },
        "catalog": {
            "catalogDigest": catalog_digest,
            "relationshipManifestDigest": relationship_manifest_digest,
            "cardCount": len(cards),
            "cards": [compact_card(card) for card in cards],
        },
        "constraints": {
            "maximumSelectedCards": 3,
            "roles": list(ROLES),
            "noCardAllowed": True,
            "selectedEvidenceRequired": True,
            "modelRejectionDetailLimit": MAX_MODEL_REJECTIONS,
        },
        "authority": {
            "outputDisposition": "route-proposal-only",
            "acceptedHeadWrite": False,
            "externalMutation": False,
            "avatarParticipation": "not-invoked",
        },
    }
    return validate_router_request(request)


def validate_router_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(value)
    _exact(request, "request", {"schemaVersion", "routeId", "context", "catalog", "constraints", "authority"})
    if request["schemaVersion"] != ROUTER_REQUEST_VERSION:
        raise SemanticRouterContractError("request schemaVersion is unsupported")
    _text(request["routeId"], "request.routeId")
    context = _exact(request["context"], "request.context", {
        "evaluationUnitId", "writing", "writingDigest", "sourceUnitDigest", "sourceUnitCharacterCount",
        "routingCharacterCount", "routingTruncated", "boundaryContext", "intentStatement", "genreContract",
        "protectedInvariants", "observedSymptoms", "unitType", "developmentStage",
    })
    _text(context["evaluationUnitId"], "request.context.evaluationUnitId")
    if not isinstance(context["writing"], str) or not context["writing"].strip():
        raise SemanticRouterContractError("request.context.writing must contain source text")
    if len(context["writing"]) > MAX_ROUTING_SOURCE_CHARS:
        raise SemanticRouterContractError("request.context.writing exceeds the routing source limit")
    if digest_text(context["writing"]) != _digest(context["writingDigest"], "request.context.writingDigest"):
        raise SemanticRouterContractError("request.context.writingDigest does not match writing")
    _digest(context["sourceUnitDigest"], "request.context.sourceUnitDigest")
    for key in ("sourceUnitCharacterCount", "routingCharacterCount"):
        if isinstance(context[key], bool) or not isinstance(context[key], int) or context[key] < 1:
            raise SemanticRouterContractError(f"request.context.{key} must be a positive integer")
    if context["routingCharacterCount"] != len(context["writing"]):
        raise SemanticRouterContractError("request.context.routingCharacterCount does not match writing")
    if not isinstance(context["routingTruncated"], bool):
        raise SemanticRouterContractError("request.context.routingTruncated must be boolean")
    for key in ("boundaryContext", "intentStatement", "genreContract", "unitType", "developmentStage"):
        if not isinstance(context[key], str):
            raise SemanticRouterContractError(f"request.context.{key} must be text")
    _string_list(context["protectedInvariants"], "request.context.protectedInvariants")
    _string_list(context["observedSymptoms"], "request.context.observedSymptoms")

    catalog = _exact(request["catalog"], "request.catalog", {
        "catalogDigest", "relationshipManifestDigest", "cardCount", "cards",
    })
    _digest(catalog["catalogDigest"], "request.catalog.catalogDigest")
    _digest(catalog["relationshipManifestDigest"], "request.catalog.relationshipManifestDigest")
    if catalog["cardCount"] != 160 or not isinstance(catalog["cards"], list) or len(catalog["cards"]) != 160:
        raise SemanticRouterContractError("request.catalog must contain exactly 160 Cards")
    card_fields = {
        "cardId", "cardRevisionId", "name", "deck", "subdeck", "claim", "activationWhen", "tags",
        "unitTypes", "stages", "evidenceToExtract", "relationships",
    }
    seen_cards: set[str] = set()
    seen_revisions: set[str] = set()
    for index, raw in enumerate(catalog["cards"]):
        card = _exact(raw, f"request.catalog.cards[{index}]", card_fields)
        card_id = _text(card["cardId"], f"request.catalog.cards[{index}].cardId")
        revision_id = _text(card["cardRevisionId"], f"request.catalog.cards[{index}].cardRevisionId")
        if card_id in seen_cards or revision_id in seen_revisions:
            raise SemanticRouterContractError("request.catalog contains duplicate Card identities")
        seen_cards.add(card_id)
        seen_revisions.add(revision_id)
        for key in ("name", "deck", "subdeck", "claim", "activationWhen"):
            if not isinstance(card[key], str):
                raise SemanticRouterContractError(f"request.catalog.cards[{index}].{key} must be text")
        for key in ("tags", "unitTypes", "stages", "evidenceToExtract"):
            if not isinstance(card[key], list) or any(not isinstance(item, str) for item in card[key]):
                raise SemanticRouterContractError(f"request.catalog.cards[{index}].{key} must be text array")
        if not isinstance(card["relationships"], list):
            raise SemanticRouterContractError(f"request.catalog.cards[{index}].relationships must be an array")

    constraints = _exact(request["constraints"], "request.constraints", {
        "maximumSelectedCards", "roles", "noCardAllowed", "selectedEvidenceRequired", "modelRejectionDetailLimit",
    })
    if constraints != {
        "maximumSelectedCards": 3,
        "roles": list(ROLES),
        "noCardAllowed": True,
        "selectedEvidenceRequired": True,
        "modelRejectionDetailLimit": MAX_MODEL_REJECTIONS,
    }:
        raise SemanticRouterContractError("request.constraints must match the router safety policy")
    authority = _exact(request["authority"], "request.authority", {
        "outputDisposition", "acceptedHeadWrite", "externalMutation", "avatarParticipation",
    })
    if authority != {
        "outputDisposition": "route-proposal-only",
        "acceptedHeadWrite": False,
        "externalMutation": False,
        "avatarParticipation": "not-invoked",
    }:
        raise SemanticRouterContractError("request.authority must be proposal-only with no Avatar or mutation authority")
    return request


def router_model_result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    checked = validate_router_request(request)
    card_ids = [card["cardId"] for card in checked["catalog"]["cards"]]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["selected", "noCardReason"],
        "properties": {
            "selected": {
                "type": "array",
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["cardId", "role", "rationale", "quote", "confidence"],
                    "properties": {
                        "cardId": {"enum": card_ids},
                        "role": {"enum": list(ROLES)},
                        "rationale": {"type": "string", "minLength": 1},
                        "quote": {"type": "string", "minLength": 1},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                },
            },
            "noCardReason": {"type": "string"},
        },
    }


def router_model_prompt(request: Mapping[str, Any]) -> str:
    checked = validate_router_request(request)
    catalog_lines: list[str] = []
    for card in checked["catalog"]["cards"]:
        typed = [
            f"{edge['relation']}:{edge['targetCardId']}"
            for edge in card["relationships"]
            if edge["relation"] in {"requires", "protects"}
        ]
        catalog_lines.append(
            f"[{card['cardId']}] {card['name']} | {card['deck']}/{card['subdeck']}\n"
            f"CLAIM {card['claim']}\n"
            f"WHEN {card['activationWhen']}\n"
            f"TAGS {','.join(card['tags']) or '-'}\n"
            f"DECLARED unit={','.join(card['unitTypes']) or '-'} stage={','.join(card['stages']) or '-'}\n"
            f"TYPED {','.join(typed) or '-'}"
        )
    model_context = {
        "routeId": checked["routeId"],
        "context": checked["context"],
        "catalogDigest": checked["catalog"]["catalogDigest"],
        "relationshipManifestDigest": checked["catalog"]["relationshipManifestDigest"],
        "cardCount": checked["catalog"]["cardCount"],
    }
    catalog_text = "\n".join(catalog_lines)
    return (
        "You are routing one bounded writing unit through the complete Hapa Wisdom Card catalog. "
        "Return only one raw JSON object matching RESULT_SCHEMA, with exactly the two top-level keys selected and noCardReason. "
        "Do not wrap the JSON in Markdown or code fences. "
        "Select zero to three Cards. Zero is correct when no Card has specific source evidence. For every selected Card, cite one "
        "exact, uniquely occurring quote copied verbatim from "
        "context.writing and explain why the Card's activation/claim fits that evidence. Use primary for the central mechanism, "
        "companion for a distinct supporting mechanism, and sentinel only for a protection/regression check. Do not choose a Card "
        "from tag overlap alone. Do not quote intentStatement, boundaryContext, symptoms, or Card text. Do not invent source text, "
        "offsets, hashes, IDs, authority, or Avatar participation. Use each role at most once and include exactly one primary when "
        "selecting Cards. Set noCardReason to an empty string when Cards are selected; when none are selected, make it a specific "
        "non-empty explanation. The trusted adapter accounts for every Card not nominated.\n"
        "SELECTED_EXAMPLE:\n"
        '{"selected":[{"cardId":"NAR-007","role":"primary","rationale":"The scene turns on a consequential choice.",'
        '"quote":"At the third bell, Nyra opened the floodgate.","confidence":0.82}],"noCardReason":""}\n'
        "NO_CARD_EXAMPLE:\n"
        '{"selected":[],"noCardReason":"No Card has specific support in context.writing."}\n'
        f"ROUTE_CONTEXT:\n{json.dumps(model_context, ensure_ascii=False, sort_keys=True)}\n"
        "COMPLETE_CARD_ACTIVATION_INDEX (all 160 Cards; '-' means source applicability is undeclared):\n"
        f"{catalog_text}\n"
        f"RESULT_SCHEMA:\n{json.dumps(router_model_result_schema(checked), ensure_ascii=False, sort_keys=True)}"
    )


def _unique_quote_offsets(writing: str, quote: str, path: str) -> tuple[int, int]:
    starts: list[int] = []
    cursor = 0
    while True:
        found = writing.find(quote, cursor)
        if found < 0:
            break
        starts.append(found)
        if len(starts) > 1:
            raise SemanticRouterContractError(f"{path} must occur exactly once in routing source")
        cursor = found + 1
    if not starts:
        raise SemanticRouterContractError(f"{path} is not an exact routing-source quote")
    return starts[0], starts[0] + len(quote)


def normalize_router_model_result(raw: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    checked = validate_router_request(request)
    value = _copy(raw)
    _exact(value, "modelResult", {"selected", "noCardReason"})
    if not isinstance(value["selected"], list) or len(value["selected"]) > 3:
        raise SemanticRouterContractError("modelResult.selected must contain zero to three Cards")
    cards = {card["cardId"]: card for card in checked["catalog"]["cards"]}
    writing = checked["context"]["writing"]
    source_digest = checked["context"]["writingDigest"]
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    roles: set[str] = set()
    for index, raw_item in enumerate(value["selected"]):
        item = _exact(raw_item, f"modelResult.selected[{index}]", {"cardId", "role", "rationale", "quote", "confidence"})
        card_id = _text(item["cardId"], f"modelResult.selected[{index}].cardId")
        if card_id not in cards or card_id in selected_ids:
            raise SemanticRouterContractError("modelResult.selected contains an unknown or duplicate Card")
        if item["role"] not in ROLES or item["role"] in roles:
            raise SemanticRouterContractError("modelResult.selected roles must be valid and unique")
        selected_ids.add(card_id)
        roles.add(item["role"])
        rationale = _text(item["rationale"], f"modelResult.selected[{index}].rationale")
        confidence = item["confidence"]
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise SemanticRouterContractError("modelResult.selected confidence must be between 0 and 1")
        quote = _text(item["quote"], f"modelResult.selected[{index}].quote")
        start, end = _unique_quote_offsets(writing, quote, f"modelResult.selected[{index}].quote")
        evidence = [{
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "startOffset": start,
            "endOffset": end,
            "sourceDigest": source_digest,
            "truthStatus": "source-text",
        }]
        selected.append({
            "cardId": card_id,
            "cardRevisionId": cards[card_id]["cardRevisionId"],
            "role": item["role"],
            "rationale": rationale,
            "evidence": evidence,
            "confidence": float(confidence),
            "decisionSource": "verified-provider-semantic-nomination",
        })
    if selected and "primary" not in roles:
        raise SemanticRouterContractError("a nonempty semantic route must contain one primary Card")
    if selected:
        if value["noCardReason"] != "":
            raise SemanticRouterContractError("noCardReason must be an empty string when Cards are selected")
        no_card_reason = None
    else:
        no_card_reason = _text(value["noCardReason"], "modelResult.noCardReason")

    rejected = []
    for card_id, card in cards.items():
        if card_id in selected_ids:
            continue
        rejected.append({
            "cardId": card_id,
            "cardRevisionId": card["cardRevisionId"],
            "reasonCode": "not-nominated-by-provider",
            "rationale": (
                "The provider did not nominate this Card within the bounded top-three route; this route decision "
                "does not claim that the Card is globally irrelevant."
            ),
            "decisionSource": "trusted-adapter-complete-catalog-accounting",
        })
    result = {
        "schemaVersion": ROUTER_RESULT_VERSION,
        "routeId": checked["routeId"],
        "selected": selected,
        "rejected": rejected,
        "noCardReason": no_card_reason,
        "catalogDecisionCount": len(selected) + len(rejected),
        "sourceValidation": {
            "evaluationUnitId": checked["context"]["evaluationUnitId"],
            "routingSourceDigest": source_digest,
            "sourceUnitDigest": checked["context"]["sourceUnitDigest"],
            "routingTruncated": checked["context"]["routingTruncated"],
            "selectedEvidenceCount": sum(len(item["evidence"]) for item in selected),
        },
    }
    result["resultDigest"] = digest_text(json_dump(result))
    return validate_router_result(result, checked)


def validate_router_result(value: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    checked = validate_router_request(request)
    result = _copy(value)
    _exact(result, "result", {
        "schemaVersion", "routeId", "selected", "rejected", "noCardReason", "catalogDecisionCount",
        "sourceValidation", "resultDigest",
    })
    if result["schemaVersion"] != ROUTER_RESULT_VERSION or result["routeId"] != checked["routeId"]:
        raise SemanticRouterContractError("result identity does not match request")
    if not isinstance(result["selected"], list) or not isinstance(result["rejected"], list):
        raise SemanticRouterContractError("result decisions must be arrays")
    cards = {card["cardId"]: card for card in checked["catalog"]["cards"]}
    decisions = result["selected"] + result["rejected"]
    ids = [item.get("cardId") for item in decisions if isinstance(item, dict)]
    if result["catalogDecisionCount"] != 160 or len(decisions) != 160 or set(ids) != set(cards) or len(ids) != len(set(ids)):
        raise SemanticRouterContractError("result must account for every Card exactly once")
    if len(result["selected"]) > 3:
        raise SemanticRouterContractError("result selects more than three Cards")
    writing = checked["context"]["writing"]
    selected_roles: set[str] = set()
    for index, item in enumerate(result["selected"]):
        _exact(item, f"result.selected[{index}]", {
            "cardId", "cardRevisionId", "role", "rationale", "evidence", "confidence", "decisionSource",
        })
        if item["cardId"] not in cards:
            raise SemanticRouterContractError("selected result contains an unknown Card")
        if item["cardRevisionId"] != cards[item["cardId"]]["cardRevisionId"]:
            raise SemanticRouterContractError("selected Card revision drifted")
        if item["role"] not in ROLES or item["role"] in selected_roles:
            raise SemanticRouterContractError("selected result roles must be valid and unique")
        selected_roles.add(item["role"])
        _text(item["rationale"], f"result.selected[{index}].rationale")
        if item["decisionSource"] != "verified-provider-semantic-nomination":
            raise SemanticRouterContractError("selected result decisionSource is invalid")
        if isinstance(item["confidence"], bool) or not isinstance(item["confidence"], (int, float)) or not 0 <= item["confidence"] <= 1:
            raise SemanticRouterContractError("selected result confidence is invalid")
        if not isinstance(item["evidence"], list) or not 1 <= len(item["evidence"]) <= 3:
            raise SemanticRouterContractError("selected result evidence must contain one to three anchors")
        for evidence_index, anchor in enumerate(item["evidence"]):
            _exact(anchor, f"result.selected[{index}].evidence[{evidence_index}]", {
                "quote", "quoteDigest", "startOffset", "endOffset", "sourceDigest", "truthStatus",
            })
            if anchor["sourceDigest"] != checked["context"]["writingDigest"] or anchor["truthStatus"] != "source-text":
                raise SemanticRouterContractError("selected evidence source binding is invalid")
            if digest_text(anchor["quote"]) != anchor["quoteDigest"]:
                raise SemanticRouterContractError("selected evidence quote digest is invalid")
            expected_start, expected_end = _unique_quote_offsets(
                writing,
                anchor["quote"],
                f"result.selected[{index}].evidence[{evidence_index}].quote",
            )
            if (
                anchor["startOffset"] != expected_start
                or anchor["endOffset"] != expected_end
                or writing[anchor["startOffset"]:anchor["endOffset"]] != anchor["quote"]
            ):
                raise SemanticRouterContractError("selected evidence offsets are invalid")
    if result["selected"] and "primary" not in selected_roles:
        raise SemanticRouterContractError("selected result must contain one primary Card")
    for index, item in enumerate(result["rejected"]):
        _exact(item, f"result.rejected[{index}]", {
            "cardId", "cardRevisionId", "reasonCode", "rationale", "decisionSource",
        })
        if item["cardId"] not in cards or item["cardRevisionId"] != cards[item["cardId"]]["cardRevisionId"]:
            raise SemanticRouterContractError("rejected Card identity or revision is invalid")
        if item["reasonCode"] not in REJECTION_CODES:
            raise SemanticRouterContractError("rejected Card reasonCode is invalid")
        _text(item["rationale"], f"result.rejected[{index}].rationale")
        if item["decisionSource"] not in {
            "verified-provider-near-miss", "trusted-adapter-complete-catalog-accounting",
        }:
            raise SemanticRouterContractError("rejected Card decisionSource is invalid")
    if result["selected"] and result["noCardReason"] is not None:
        raise SemanticRouterContractError("selected result cannot contain noCardReason")
    if not result["selected"]:
        _text(result["noCardReason"], "result.noCardReason")
    validation = _exact(result["sourceValidation"], "result.sourceValidation", {
        "evaluationUnitId", "routingSourceDigest", "sourceUnitDigest", "routingTruncated", "selectedEvidenceCount",
    })
    if validation["evaluationUnitId"] != checked["context"]["evaluationUnitId"]:
        raise SemanticRouterContractError("result source evaluation unit is invalid")
    if validation["routingSourceDigest"] != checked["context"]["writingDigest"] or validation["sourceUnitDigest"] != checked["context"]["sourceUnitDigest"]:
        raise SemanticRouterContractError("result source digests are invalid")
    if validation["routingTruncated"] is not checked["context"]["routingTruncated"]:
        raise SemanticRouterContractError("result routingTruncated does not match the request")
    if validation["selectedEvidenceCount"] != sum(len(item["evidence"]) for item in result["selected"]):
        raise SemanticRouterContractError("result selected evidence count is invalid")
    supplied_digest = result.pop("resultDigest")
    if supplied_digest != digest_text(json_dump(result)):
        raise SemanticRouterContractError("resultDigest is invalid")
    result["resultDigest"] = supplied_digest
    return result


def validate_router_provider_response(value: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    checked = validate_router_request(request)
    response = _copy(value)
    _exact(response, "response", {
        "schemaVersion", "routeId", "status", "result", "executionProvenance", "authority",
    })
    if response["schemaVersion"] != ROUTER_PROVIDER_RESPONSE_VERSION or response["routeId"] != checked["routeId"] or response["status"] != "completed":
        raise SemanticRouterContractError("provider route response identity/status is invalid")
    response["result"] = validate_router_result(response["result"], checked)
    execution = _exact(response["executionProvenance"], "response.executionProvenance", {
        "providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion",
        "promptVersion", "promptDigest", "startedAt", "completedAt",
    })
    for key in ("providerId", "adapterId", "modelId"):
        _text(execution[key], f"response.executionProvenance.{key}")
    for key in ("providerVersion", "adapterVersion", "modelVersion", "promptVersion"):
        _text(execution[key], f"response.executionProvenance.{key}")
    _digest(execution["promptDigest"], "response.executionProvenance.promptDigest")
    if _datetime(execution["completedAt"], "response.executionProvenance.completedAt") < _datetime(execution["startedAt"], "response.executionProvenance.startedAt"):
        raise SemanticRouterContractError("provider route execution timestamps are reversed")
    authority = _exact(response["authority"], "response.authority", {
        "outputDisposition", "acceptedHeadWritePerformed", "externalMutationPerformed", "avatarParticipation",
    })
    if authority != {
        "outputDisposition": "route-proposal-only",
        "acceptedHeadWritePerformed": False,
        "externalMutationPerformed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise SemanticRouterContractError("provider route response exceeded authority")
    return response


def synthetic_router_model_result(request: Mapping[str, Any], card_ids: list[str] | None = None) -> dict[str, Any]:
    checked = validate_router_request(request)
    selected_ids = list(card_ids or [])
    if not selected_ids:
        return {
            "selected": [],
            "noCardReason": "The synthetic route was configured to return an honest No Card result.",
        }
    writing = checked["context"]["writing"]
    quote = writing
    roles = list(ROLES)
    return {
        "selected": [
            {
                "cardId": card_id,
                "role": roles[index],
                "rationale": f"Synthetic fixture nomination for {card_id} exercises the grounded route contract.",
                "quote": quote,
                "confidence": 0.75,
            }
            for index, card_id in enumerate(selected_ids[:3])
        ],
        "noCardReason": "",
    }
