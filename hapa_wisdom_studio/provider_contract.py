from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Mapping

from .cards import digest_text
from .db import new_id, utc_now
from .readiness import ALL_MODES


REQUEST_SCHEMA_VERSION = "hapa.avatar-provider-request.v1"
RESPONSE_SCHEMA_VERSION = "hapa.avatar-provider-response.v1"
CONTRACT_VERSION = "hapa.avatar-provider-contract.v1"
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
PLACEHOLDER_VERSIONS = {"unknown", "latest", "unversioned", "n/a", "none"}


class ProviderContractError(ValueError):
    """Raised when provider data fails the closed contract boundary."""


def _copy(value: Mapping[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProviderContractError(f"{path} must be an object")
    return value


def _exact(value: Any, path: str, *, required: set[str], allowed: set[str] | None = None) -> dict[str, Any]:
    item = _object(value, path)
    missing = sorted(required - set(item))
    if missing:
        raise ProviderContractError(f"{path} is missing required fields: {', '.join(missing)}")
    permitted = allowed or required
    unknown = sorted(set(item) - permitted)
    if unknown:
        raise ProviderContractError(f"{path} contains unsupported fields: {', '.join(unknown)}")
    return item


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProviderContractError(f"{path} must be a non-empty string")
    return value


def _version(value: Any, path: str) -> str:
    version = _text(value, path)
    if version.strip().lower() in PLACEHOLDER_VERSIONS:
        raise ProviderContractError(f"{path} must be a concrete version, not {version!r}")
    return version


def _datetime(value: Any, path: str) -> datetime:
    text = _text(value, path)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ProviderContractError(f"{path} must be an ISO date-time") from error
    if parsed.tzinfo is None:
        raise ProviderContractError(f"{path} must include a timezone")
    return parsed


def _string_list(value: Any, path: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ProviderContractError(f"{path} must be an array of non-empty strings")
    return value


def _versioned_digest(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, required={"id", "version", "digest"})
    _text(item["id"], f"{path}.id")
    _version(item["version"], f"{path}.version")
    digest = _text(item["digest"], f"{path}.digest")
    if not HEX_64.fullmatch(digest):
        raise ProviderContractError(f"{path}.digest must be a lowercase SHA-256 digest")
    return item


def _base_state(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, required={"projectId", "baseVersionId", "acceptedHeadDigest", "evaluationUnitDigest"})
    if item["projectId"] is not None:
        _text(item["projectId"], f"{path}.projectId")
    if item["baseVersionId"] is not None:
        _text(item["baseVersionId"], f"{path}.baseVersionId")
    for key in ("acceptedHeadDigest", "evaluationUnitDigest"):
        digest = _text(item[key], f"{path}.{key}")
        if not HEX_64.fullmatch(digest):
            raise ProviderContractError(f"{path}.{key} must be a lowercase SHA-256 digest")
    return item


def _registry_binding(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, required={"nodeId", "eventSequence", "recordDigest", "capability"})
    _text(item["nodeId"], f"{path}.nodeId")
    if isinstance(item["eventSequence"], bool) or not isinstance(item["eventSequence"], int) or item["eventSequence"] < 0:
        raise ProviderContractError(f"{path}.eventSequence must be a non-negative integer")
    digest = _text(item["recordDigest"], f"{path}.recordDigest")
    if not HEX_64.fullmatch(digest):
        raise ProviderContractError(f"{path}.recordDigest must be a lowercase SHA-256 digest")
    capability = _exact(item["capability"], f"{path}.capability", required={"id", "version"})
    _text(capability["id"], f"{path}.capability.id")
    _version(capability["version"], f"{path}.capability.version")
    return item


def _identity(value: Any, path: str, *, response: bool = False) -> dict[str, Any]:
    required = {"registryAgentId", "registryBinding", "role", "executorProfileId"}
    if response:
        required.add("executorSessionId")
    allowed = required | ({"executorSessionId"} if response else {"displayName"})
    item = _exact(value, path, required=required, allowed=allowed)
    registry_id = _text(item["registryAgentId"], f"{path}.registryAgentId")
    if registry_id.startswith("role-template:"):
        raise ProviderContractError(f"{path}.registryAgentId must be a resolved Agent Registry identity, not a role template")
    _registry_binding(item["registryBinding"], f"{path}.registryBinding")
    _text(item["role"], f"{path}.role")
    _text(item["executorProfileId"], f"{path}.executorProfileId")
    if response:
        _text(item.get("executorSessionId"), f"{path}.executorSessionId")
    elif item.get("displayName") is not None:
        _text(item["displayName"], f"{path}.displayName")
    return item


def _card(value: Any) -> dict[str, Any]:
    required = {
        "cardId", "cardRevisionId", "role", "claim", "activationWhen", "evaluationProtocol",
        "evidenceToExtract", "scoreAnchors", "compareAgainst", "boundedAdvice", "successTest", "guardrails",
    }
    item = _exact(value, "request.card", required=required)
    for key in ("cardId", "cardRevisionId", "claim", "activationWhen", "evaluationProtocol", "compareAgainst", "boundedAdvice", "successTest"):
        _text(item[key], f"request.card.{key}")
    if item["role"] not in {"primary", "companion", "sentinel"}:
        raise ProviderContractError("request.card.role must be primary, companion, or sentinel")
    _string_list(item["evidenceToExtract"], "request.card.evidenceToExtract")
    anchors = _exact(item["scoreAnchors"], "request.card.scoreAnchors", required={"0", "2", "4"})
    for key in ("0", "2", "4"):
        _text(anchors[key], f"request.card.scoreAnchors.{key}")
    _string_list(item["guardrails"], "request.card.guardrails")
    return item


def build_provider_request(
    *,
    mode: str,
    context_packet: Mapping[str, Any],
    card: Mapping[str, Any],
    registry_agent_id: str,
    role: str,
    executor_profile_id: str,
    registry_binding: Mapping[str, Any],
    accepted_head_digest: str,
    prompt_template: Mapping[str, str],
    tool_policy: Mapping[str, str],
    requester_actor_id: str,
    allowed_tools: list[Mapping[str, Any]] | None = None,
    invocation_id: str | None = None,
) -> dict[str, Any]:
    writing_digest = context_packet.get("writingDigest") or digest_text(str(context_packet.get("writing", "")))
    request = {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "invocationId": invocation_id or new_id("invocation"),
        "mode": mode,
        "identity": {
            "registryAgentId": registry_agent_id,
            "registryBinding": _copy(registry_binding),
            "role": role,
            "executorProfileId": executor_profile_id,
        },
        "baseState": {
            "projectId": context_packet.get("projectId"),
            "baseVersionId": context_packet.get("manuscriptVersionId"),
            "acceptedHeadDigest": accepted_head_digest,
            "evaluationUnitDigest": writing_digest,
        },
        "contextPacket": _copy(context_packet),
        "card": _copy(card),
        "authority": {
            "outputDisposition": "proposal-only",
            "acceptedHeadWrite": False,
            "externalMutation": False,
            "allowedTools": list(allowed_tools or []),
            "forbiddenOperations": ["accepted-head-write", "canon-promotion", "external-mutation"],
        },
        "provenance": {
            "contractVersion": CONTRACT_VERSION,
            "requesterActorId": requester_actor_id,
            "promptTemplate": dict(prompt_template),
            "toolPolicy": dict(tool_policy),
            "createdAt": utc_now(),
        },
    }
    return validate_provider_request(request)


def validate_provider_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(value)
    required = {"schemaVersion", "invocationId", "mode", "identity", "baseState", "contextPacket", "card", "authority", "provenance"}
    _exact(request, "request", required=required)
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise ProviderContractError(f"request.schemaVersion must be {REQUEST_SCHEMA_VERSION}")
    _text(request["invocationId"], "request.invocationId")
    if request["mode"] not in ALL_MODES:
        raise ProviderContractError(f"request.mode is unsupported: {request['mode']}")
    _identity(request["identity"], "request.identity")
    _base_state(request["baseState"], "request.baseState")
    context = _object(request["contextPacket"], "request.contextPacket")
    if context.get("schemaVersion") != "hapa.writing-context-packet.v1":
        raise ProviderContractError("request.contextPacket must use hapa.writing-context-packet.v1")
    context_required = {
        "projectId", "evaluationUnitId", "unitType", "developmentStage", "writing",
        "intentStatement", "protectedInvariants", "changeBudget", "truthLabels",
    }
    missing_context = sorted(context_required - set(context))
    if missing_context:
        raise ProviderContractError(f"request.contextPacket is missing required fields: {', '.join(missing_context)}")
    writing = context.get("writing")
    if not isinstance(writing, str):
        raise ProviderContractError("request.contextPacket.writing must be a string")
    if digest_text(writing) != request["baseState"]["evaluationUnitDigest"]:
        raise ProviderContractError("request.baseState.evaluationUnitDigest must match contextPacket.writing")
    _card(request["card"])
    authority = _exact(
        request["authority"], "request.authority",
        required={"outputDisposition", "acceptedHeadWrite", "externalMutation", "allowedTools", "forbiddenOperations"},
    )
    if authority["outputDisposition"] != "proposal-only" or authority["acceptedHeadWrite"] is not False or authority["externalMutation"] is not False:
        raise ProviderContractError("request.authority must be proposal-only with accepted-head and external mutation disabled")
    if not isinstance(authority["allowedTools"], list):
        raise ProviderContractError("request.authority.allowedTools must be an array")
    seen_tools: set[tuple[str, str]] = set()
    for index, tool in enumerate(authority["allowedTools"]):
        checked = _exact(tool, f"request.authority.allowedTools[{index}]", required={"id", "version", "sideEffects"})
        tool_id = _text(checked["id"], f"request.authority.allowedTools[{index}].id")
        version = _version(checked["version"], f"request.authority.allowedTools[{index}].version")
        if checked["sideEffects"] != "none":
            raise ProviderContractError(f"request.authority.allowedTools[{index}].sideEffects must be none")
        if (tool_id, version) in seen_tools:
            raise ProviderContractError("request.authority.allowedTools must not contain duplicate tool versions")
        seen_tools.add((tool_id, version))
    forbidden = _string_list(authority["forbiddenOperations"], "request.authority.forbiddenOperations")
    if not {"accepted-head-write", "canon-promotion", "external-mutation"}.issubset(forbidden):
        raise ProviderContractError("request.authority.forbiddenOperations must protect accepted head, canon, and external state")
    provenance = _exact(
        request["provenance"], "request.provenance",
        required={"contractVersion", "requesterActorId", "promptTemplate", "toolPolicy", "createdAt"},
    )
    if provenance["contractVersion"] != CONTRACT_VERSION:
        raise ProviderContractError(f"request.provenance.contractVersion must be {CONTRACT_VERSION}")
    _text(provenance["requesterActorId"], "request.provenance.requesterActorId")
    _text(provenance["createdAt"], "request.provenance.createdAt")
    _versioned_digest(provenance["promptTemplate"], "request.provenance.promptTemplate")
    _versioned_digest(provenance["toolPolicy"], "request.provenance.toolPolicy")
    return request


def _evidence(value: Any, path: str, request: Mapping[str, Any] | None) -> dict[str, Any]:
    item = _exact(
        value, path,
        required={"quote", "quoteDigest", "startOffset", "endOffset", "sourceDigest", "truthStatus"},
    )
    quote = _text(item["quote"], f"{path}.quote")
    quote_digest = _text(item["quoteDigest"], f"{path}.quoteDigest")
    source_digest = _text(item["sourceDigest"], f"{path}.sourceDigest")
    if digest_text(quote) != quote_digest:
        raise ProviderContractError(f"{path}.quoteDigest does not match quote")
    if not HEX_64.fullmatch(source_digest):
        raise ProviderContractError(f"{path}.sourceDigest must be a lowercase SHA-256 digest")
    start, end = item["startOffset"], item["endOffset"]
    if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start:
        raise ProviderContractError(f"{path} offsets must be ordered non-negative integers")
    if item["truthStatus"] != "source-text":
        raise ProviderContractError(f"{path}.truthStatus must be source-text")
    if request is not None:
        writing = request["contextPacket"]["writing"]
        if source_digest != request["baseState"]["evaluationUnitDigest"]:
            raise ProviderContractError(f"{path}.sourceDigest does not match the requested evaluation unit")
        if end > len(writing) or writing[start:end] != quote:
            raise ProviderContractError(f"{path} quote does not match the requested source offsets")
    return item


def validate_provider_response(value: Mapping[str, Any], request: Mapping[str, Any] | None = None) -> dict[str, Any]:
    response = _copy(value)
    checked_request = validate_provider_request(request) if request is not None else None
    required = {"schemaVersion", "invocationId", "status", "identity", "baseState", "executionProvenance", "result", "authority"}
    _exact(response, "response", required=required)
    if response["schemaVersion"] != RESPONSE_SCHEMA_VERSION:
        raise ProviderContractError(f"response.schemaVersion must be {RESPONSE_SCHEMA_VERSION}")
    _text(response["invocationId"], "response.invocationId")
    if response["status"] != "completed":
        raise ProviderContractError("response.status must be completed; failures use the provider job error contract")
    identity = _identity(response["identity"], "response.identity", response=True)
    base_state = _base_state(response["baseState"], "response.baseState")
    execution = _exact(
        response["executionProvenance"], "response.executionProvenance",
        required={"providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion", "promptTemplate", "toolPolicy", "tools", "startedAt", "completedAt"},
    )
    for key in ("providerId", "adapterId", "modelId"):
        _text(execution[key], f"response.executionProvenance.{key}")
    for key in ("providerVersion", "adapterVersion", "modelVersion"):
        _version(execution[key], f"response.executionProvenance.{key}")
    started_at = _datetime(execution["startedAt"], "response.executionProvenance.startedAt")
    completed_at = _datetime(execution["completedAt"], "response.executionProvenance.completedAt")
    if completed_at < started_at:
        raise ProviderContractError("response.executionProvenance.completedAt must not precede startedAt")
    _versioned_digest(execution["promptTemplate"], "response.executionProvenance.promptTemplate")
    _versioned_digest(execution["toolPolicy"], "response.executionProvenance.toolPolicy")
    if not isinstance(execution["tools"], list):
        raise ProviderContractError("response.executionProvenance.tools must be an array")
    for index, tool in enumerate(execution["tools"]):
        checked = _exact(tool, f"response.executionProvenance.tools[{index}]", required={"id", "version", "invocations", "sideEffects"})
        _text(checked["id"], f"response.executionProvenance.tools[{index}].id")
        _version(checked["version"], f"response.executionProvenance.tools[{index}].version")
        if isinstance(checked["invocations"], bool) or not isinstance(checked["invocations"], int) or checked["invocations"] < 0:
            raise ProviderContractError(f"response.executionProvenance.tools[{index}].invocations must be a non-negative integer")
        if checked["sideEffects"] != "none":
            raise ProviderContractError(f"response.executionProvenance.tools[{index}].sideEffects must be none")
    result = _exact(
        response["result"], "response.result",
        required={"applicable", "applicabilityRationale", "evidence", "counterevidence", "score", "confidence", "diagnosis", "alternativeExplanations", "action", "preserve", "preserveNote", "successTest", "guardrailChecks"},
    )
    if not isinstance(result["applicable"], bool):
        raise ProviderContractError("response.result.applicable must be boolean")
    _text(result["applicabilityRationale"], "response.result.applicabilityRationale")
    if not isinstance(result["evidence"], list) or not result["evidence"]:
        raise ProviderContractError("response.result.evidence must contain at least one source anchor")
    if not isinstance(result["counterevidence"], list):
        raise ProviderContractError("response.result.counterevidence must be an array")
    for index, item in enumerate(result["evidence"]):
        _evidence(item, f"response.result.evidence[{index}]", checked_request)
    for index, item in enumerate(result["counterevidence"]):
        _evidence(item, f"response.result.counterevidence[{index}]", checked_request)
    score = _exact(result["score"], "response.result.score", required={"value", "anchorText", "rationale", "comparison"})
    if isinstance(score["value"], bool) or score["value"] not in {0, 2, 4}:
        raise ProviderContractError("response.result.score.value must be a Card anchor: 0, 2, or 4")
    _text(score["rationale"], "response.result.score.rationale")
    _text(score["anchorText"], "response.result.score.anchorText")
    _text(score["comparison"], "response.result.score.comparison")
    confidence = result["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise ProviderContractError("response.result.confidence must be between 0 and 1")
    _text(result["diagnosis"], "response.result.diagnosis")
    _string_list(result["alternativeExplanations"], "response.result.alternativeExplanations")
    action = _exact(result["action"], "response.result.action", required={"kind", "summary", "target", "bounded"})
    if action["kind"] not in {"recommendation", "revision-proposal", "story-state-proposal", "storyboard-proposal"}:
        raise ProviderContractError("response.result.action.kind is unsupported")
    _text(action["summary"], "response.result.action.summary")
    _text(action["target"], "response.result.action.target")
    if action["bounded"] is not True:
        raise ProviderContractError("response.result.action.bounded must be true")
    _string_list(result["preserve"], "response.result.preserve")
    _text(result["preserveNote"], "response.result.preserveNote")
    success = _exact(result["successTest"], "response.result.successTest", required={"method", "criterion"})
    _text(success["method"], "response.result.successTest.method")
    _text(success["criterion"], "response.result.successTest.criterion")
    if not isinstance(result["guardrailChecks"], list):
        raise ProviderContractError("response.result.guardrailChecks must be an array")
    guardrail_checks = []
    for index, raw in enumerate(result["guardrailChecks"]):
        check = _exact(raw, f"response.result.guardrailChecks[{index}]", required={"guardrail", "status", "rationale"})
        _text(check["guardrail"], f"response.result.guardrailChecks[{index}].guardrail")
        if check["status"] not in {"pass", "risk", "not-applicable"}:
            raise ProviderContractError(f"response.result.guardrailChecks[{index}].status is unsupported")
        _text(check["rationale"], f"response.result.guardrailChecks[{index}].rationale")
        guardrail_checks.append(check["guardrail"])
    authority = _exact(
        response["authority"], "response.authority",
        required={"outputDisposition", "acceptedHeadWritePerformed", "externalMutationPerformed"},
    )
    if authority != {
        "outputDisposition": "proposal-only",
        "acceptedHeadWritePerformed": False,
        "externalMutationPerformed": False,
    }:
        raise ProviderContractError("response.authority must prove proposal-only output with no accepted-head or external mutation")
    if checked_request is not None:
        if response["invocationId"] != checked_request["invocationId"]:
            raise ProviderContractError("response.invocationId does not match request")
        if any(identity[key] != checked_request["identity"][key] for key in ("registryAgentId", "registryBinding", "role", "executorProfileId")):
            raise ProviderContractError("response identity does not match the resolved request identity")
        if base_state != checked_request["baseState"]:
            raise ProviderContractError("response baseState does not match request; accepted-head drift is forbidden")
        anchor_key = str(score["value"])
        if score["anchorText"] != checked_request["card"]["scoreAnchors"][anchor_key]:
            raise ProviderContractError("response.result.score.anchorText does not match the selected Card anchor")
        if action["target"] != checked_request["contextPacket"]["evaluationUnitId"]:
            raise ProviderContractError("response.result.action.target must equal the requested evaluationUnitId")
        if guardrail_checks != checked_request["card"]["guardrails"]:
            raise ProviderContractError("response.result.guardrailChecks must cover each Card guardrail exactly once and in order")
        for key in ("promptTemplate", "toolPolicy"):
            if execution[key] != checked_request["provenance"][key]:
                raise ProviderContractError(f"response.executionProvenance.{key} does not match request")
        allowed_tools = {(tool["id"], tool["version"]) for tool in checked_request["authority"]["allowedTools"]}
        used_tools = {(tool["id"], tool["version"]) for tool in execution["tools"] if tool["invocations"] > 0}
        if not used_tools.issubset(allowed_tools):
            raise ProviderContractError("response records tool use outside the request allowlist")
    return response


def provider_contract_document() -> dict[str, Any]:
    return {
        "schemaVersion": CONTRACT_VERSION,
        "owner": "hapa-wisdom-studio",
        "identityOwner": "Hapa Agent Registry for Avatars; Hapa Wisdom Studio for its origin-owned system Card executor",
        "plannedExecutorAdapters": ["hermes", "ollama", "hapa-local-inference", "fake-test-provider"],
        "runtimeState": "adapter-runtime-available",
        "requestSchema": "schemas/avatar-provider-request.schema.json",
        "responseSchema": "schemas/avatar-provider-response.schema.json",
        "requiredResultFields": ["evidence", "counterevidence", "score", "confidence", "action", "preserve", "successTest"],
        "requiredProvenance": ["providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion", "promptTemplate", "toolPolicy", "tools"],
        "provenanceAuthority": "The model supplies semantic judgments and exact source quotes only. The trusted adapter verifies unique quote matches and stamps offsets, hashes, Card anchor text, guardrail text, bounded target fields, execution provenance, and no-mutation authority before final validation.",
        "verificationBinding": "A sealed Card run rechecks the still-current canary after inference and requires exact provider, model, adapter, artifact-version, probe, digest, eligibility, and expiry continuity before any write.",
        "authority": {
            "providerMayMutateAcceptedHead": False,
            "providerMayPromoteCanon": False,
            "providerMayMutateExternalState": False,
            "outputDisposition": "proposal-only",
        },
        "runtimeIsolation": "Provider adapters receive immutable request snapshots and outbound provider credentials only; they receive no Studio database path, browser session, or Studio write credential.",
        "truthBoundary": "This contract alone is not proof of writing-run participation. Participation is claimed only by a sealed Card protocol run; an origin-owned system executor remains distinct from a resolved Avatar.",
    }
