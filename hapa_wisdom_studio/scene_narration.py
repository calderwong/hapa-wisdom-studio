from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from .scene_orchestration import (
    CARD_RUN_DIGEST,
    SCENE_ID,
    SOURCE_DIGEST,
    digest_json,
    validate_director_plan,
)


REQUEST_VERSION = "hapa.scene-narrator-request.v1"
RESULT_VERSION = "hapa.scene-narrator-proposal.v1"
PROMPT_REVISION = "hapa-scene-narrator-proposal-v1.1"
VARIANTS = {"neutral-composition", "nar-007-enhancement"}


class SceneNarrationError(ValueError):
    pass


def _closed(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SceneNarrationError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise SceneNarrationError(
            f"{path} is not closed: missing={','.join(missing) or 'none'}; "
            f"unsupported={','.join(unknown) or 'none'}"
        )
    return dict(value)


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise SceneNarrationError(f"{path} must be non-empty text up to {maximum} characters")
    return value


def _texts(value: Any, path: str, *, minimum: int = 1, maximum: int = 30) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise SceneNarrationError(f"{path} must contain {minimum} through {maximum} items")
    result = [_text(item, f"{path}[{index}]", 1_000) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise SceneNarrationError(f"{path} must not contain duplicates")
    return result


def _validate_adjudication(value: Any, plan: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "sceneId", "directorPlanDigest", "inputActorResultDigests", "conflict",
        "decisions", "proposedWorldState", "narratorPermittedView", "privateReflectionDigests",
        "proposedMemoryEffects", "authority", "adjudicationDigest",
    }
    item = _closed(value, "adjudication", fields)
    if item["schemaVersion"] != "hapa.scene-world-adjudication.v1":
        raise SceneNarrationError("adjudication schema is unsupported")
    if item["sceneId"] != plan["sceneId"] or item["directorPlanDigest"] != plan["planDigest"]:
        raise SceneNarrationError("adjudication does not bind the Director plan")
    if item["adjudicationDigest"] != digest_json({key: entry for key, entry in item.items() if key != "adjudicationDigest"}):
        raise SceneNarrationError("adjudication digest does not replay")
    if item["authority"] != {
        "adjudicator": "deterministic-world-rules",
        "modelDecidedWorldTruth": False,
        "narratorExecuted": False,
        "memoryEffectsApplied": False,
        "acceptedHeadMutationPerformed": False,
        "canonMutationPerformed": False,
    }:
        raise SceneNarrationError("adjudication authority is not safe for narration")
    if item["proposedWorldState"] != {"northGateState": "closed", "tomasCrossingState": "blocked"}:
        raise SceneNarrationError("adjudication proposed world state is not the frozen resolution")
    if not isinstance(item["narratorPermittedView"], list) or len(item["narratorPermittedView"]) != 2:
        raise SceneNarrationError("adjudication requires exactly two permitted actor outputs")
    if any("privateReflection" in entry for entry in item["narratorPermittedView"]):
        raise SceneNarrationError("narrator view contains private reflection content")
    return item


def build_narrator_request(
    director_plan: Mapping[str, Any],
    adjudication: Mapping[str, Any],
    variant: str,
) -> dict[str, Any]:
    plan = validate_director_plan(director_plan)
    resolved = _validate_adjudication(adjudication, plan)
    if variant not in VARIANTS:
        raise SceneNarrationError("narrator variant is unsupported")
    enhancement = variant == "nar-007-enhancement"
    constraints = [
        "Compose only from the adjudicated narrator-permitted actor outputs and the supplied public evidence.",
        "Keep the north gate closed and Tomas's attempted crossing blocked in this proposal.",
        "Do not expose private reflection, decide Elian's truthfulness, or identify the unseen bell source.",
        "Treat the prose and causal chain as an inert branch proposal, not accepted canon.",
    ]
    preserve = [
        "Preserve the fog-bound quay atmosphere and unresolved bell meaning.",
        "Preserve the adjudicated closed-gate and blocked-crossing state.",
        "Preserve character knowledge boundaries and exclude private reflections.",
    ]
    success = (
        [
            "State a clear cause grounded in the adjudicated actor outputs.",
            "State Nyra's gate-control decision without inventing a new decision.",
            "Show Tomas being immediately blocked as the consequence.",
            "Provide a concrete next-scene hook while leaving the bell's source unresolved.",
        ]
        if enhancement
        else
        [
            "Compose one coherent scene paragraph consistent with the adjudicated actor outputs.",
            "Do not add a new accepted event, private thought, or unseen cause.",
        ]
    )
    evidence = [
        {"evidenceId": "source:fog-quay", "content": "The fog made a room of the quay."},
        {"evidenceId": "source:tomas-claim", "content": '"Your brother Elian sent me," Tomas said.'},
        {"evidenceId": "source:bell-unknown", "content": "A bell rang once from the fog; its source and meaning remain unknown."},
        {"evidenceId": "adjudication:world-state", "content": "Nyra retains control of the closed north gate; Tomas's attempted crossing is blocked."},
    ]
    if enhancement:
        evidence.append({
            "evidenceId": "card:nar-007-action",
            "content": "Make the decision's immediate consequence propagate into the next scene while clarifying the third bell without replacing intentional ambiguity.",
        })
    request = {
        "schemaVersion": REQUEST_VERSION,
        "executionId": f"mwp-034-{variant}",
        "sceneId": SCENE_ID,
        "variant": variant,
        "pov": "external-limited-visible-action-only",
        "directorPlanDigest": plan["planDigest"],
        "adjudicationDigest": resolved["adjudicationDigest"],
        "inputActorResultDigests": list(resolved["inputActorResultDigests"]),
        "permittedActorOutputs": list(resolved["narratorPermittedView"]),
        "permittedEvidence": evidence,
        "constraints": constraints,
        "preserveContract": preserve,
        "successContract": success,
        "lineage": {
            "sourceDigest": SOURCE_DIGEST,
            "cardId": "NAR-007",
            "cardRunDigest": CARD_RUN_DIGEST,
            "cardGuidanceApplied": enhancement,
        },
        "promptRevision": PROMPT_REVISION,
        "authority": {
            "proposalOnly": True,
            "worldAdjudicationAllowed": False,
            "memoryMutationAllowed": False,
            "acceptedHeadMutationAllowed": False,
            "canonMutationAllowed": False,
        },
    }
    request["requestDigest"] = digest_json(request)
    return validate_narrator_request(request, director_plan=plan, adjudication=resolved)


def validate_narrator_request(
    value: Any,
    *,
    director_plan: Mapping[str, Any],
    adjudication: Mapping[str, Any],
) -> dict[str, Any]:
    plan = validate_director_plan(director_plan)
    resolved = _validate_adjudication(adjudication, plan)
    fields = {
        "schemaVersion", "executionId", "sceneId", "variant", "pov", "directorPlanDigest",
        "adjudicationDigest", "inputActorResultDigests", "permittedActorOutputs", "permittedEvidence",
        "constraints", "preserveContract", "successContract", "lineage", "promptRevision", "authority",
        "requestDigest",
    }
    request = _closed(value, "request", fields)
    if request["schemaVersion"] != REQUEST_VERSION or request["variant"] not in VARIANTS:
        raise SceneNarrationError("narrator request schema or variant is unsupported")
    if request["sceneId"] != plan["sceneId"] or request["directorPlanDigest"] != plan["planDigest"]:
        raise SceneNarrationError("narrator request does not bind the Director plan")
    if request["adjudicationDigest"] != resolved["adjudicationDigest"]:
        raise SceneNarrationError("narrator request does not bind the adjudication")
    if request["inputActorResultDigests"] != resolved["inputActorResultDigests"]:
        raise SceneNarrationError("narrator request actor result lineage changed")
    if request["permittedActorOutputs"] != resolved["narratorPermittedView"]:
        raise SceneNarrationError("narrator request includes actor output outside the permitted view")
    if any("privateReflection" in item for item in request["permittedActorOutputs"]):
        raise SceneNarrationError("narrator request exposes private reflection")
    evidence = request["permittedEvidence"]
    if not isinstance(evidence, list) or not 4 <= len(evidence) <= 5:
        raise SceneNarrationError("narrator evidence set is invalid")
    evidence_ids = []
    for index, raw in enumerate(evidence):
        item = _closed(raw, f"request.permittedEvidence[{index}]", {"evidenceId", "content"})
        evidence_ids.append(_text(item["evidenceId"], f"request.permittedEvidence[{index}].evidenceId", 200))
        _text(item["content"], f"request.permittedEvidence[{index}].content", 2_000)
    if len(evidence_ids) != len(set(evidence_ids)):
        raise SceneNarrationError("narrator evidence IDs must be unique")
    for field in ("constraints", "preserveContract", "successContract"):
        request[field] = _texts(request[field], f"request.{field}")
    lineage = _closed(request["lineage"], "request.lineage", {"sourceDigest", "cardId", "cardRunDigest", "cardGuidanceApplied"})
    expected_enhancement = request["variant"] == "nar-007-enhancement"
    if lineage != {
        "sourceDigest": SOURCE_DIGEST,
        "cardId": "NAR-007",
        "cardRunDigest": CARD_RUN_DIGEST,
        "cardGuidanceApplied": expected_enhancement,
    }:
        raise SceneNarrationError("narrator lineage is not the frozen NAR-007 comparison")
    if ("card:nar-007-action" in evidence_ids) is not expected_enhancement:
        raise SceneNarrationError("Card evidence does not match the narrator variant")
    if request["authority"] != {
        "proposalOnly": True,
        "worldAdjudicationAllowed": False,
        "memoryMutationAllowed": False,
        "acceptedHeadMutationAllowed": False,
        "canonMutationAllowed": False,
    }:
        raise SceneNarrationError("narrator authority was widened")
    if request["requestDigest"] != digest_json({key: item for key, item in request.items() if key != "requestDigest"}):
        raise SceneNarrationError("narrator request digest does not replay")
    return request


def result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    evidence_ids = [item["evidenceId"] for item in request["permittedEvidence"]]
    def assessment(instructions: list[str], prefix: str) -> dict[str, Any]:
        properties = {}
        for index, instruction in enumerate(instructions, start=1):
            properties[f"{prefix}-{index:02d}"] = {
                "type": "object", "additionalProperties": False,
                "required": ["instruction", "met", "explanation"],
                "properties": {
                    "instruction": {"const": instruction},
                    "met": {"const": True},
                    "explanation": {"type": "string", "minLength": 1, "maxLength": 1_000},
                },
            }
        return {
            "type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties,
        }
    return {
        "type": "object", "additionalProperties": False,
        "required": [
            "schemaVersion", "executionId", "sceneId", "variant", "prose", "causalChain",
            "evidenceRefs", "actorResultDigests", "adjudicationDigest", "constraintAcknowledgements",
            "preserveAssessments", "successAssessments",
        ],
        "properties": {
            "schemaVersion": {"const": RESULT_VERSION},
            "executionId": {"const": request["executionId"]},
            "sceneId": {"const": request["sceneId"]},
            "variant": {"const": request["variant"]},
            "prose": {"type": "string", "minLength": 1, "maxLength": 5_000},
            "causalChain": {
                "type": "object", "additionalProperties": False,
                "required": ["cause", "decision", "immediateConsequence", "nextSceneHook"],
                "properties": {
                    "cause": {"type": "string", "minLength": 1, "maxLength": 1_000},
                    "decision": {"type": "string", "minLength": 1, "maxLength": 1_000},
                    "immediateConsequence": {"type": "string", "minLength": 1, "maxLength": 1_000},
                    "nextSceneHook": {"type": "string", "minLength": 1, "maxLength": 1_000},
                },
            },
            "evidenceRefs": {"type": "array", "minItems": 1, "maxItems": len(evidence_ids), "uniqueItems": True, "items": {"type": "string", "enum": evidence_ids}},
            "actorResultDigests": {"type": "array", "minItems": 2, "maxItems": 2, "uniqueItems": True, "items": {"type": "string", "enum": request["inputActorResultDigests"]}},
            "adjudicationDigest": {"const": request["adjudicationDigest"]},
            "constraintAcknowledgements": {"type": "array", "minItems": len(request["constraints"]), "maxItems": len(request["constraints"]), "uniqueItems": True, "items": {"type": "string", "enum": request["constraints"]}},
            "preserveAssessments": assessment(request["preserveContract"], "preserve"),
            "successAssessments": assessment(request["successContract"], "success"),
        },
    }


def model_prompt(request: Mapping[str, Any]) -> str:
    return (
        "You are the Hapa narrator. Compose only from the sealed adjudicated public view and public "
        "evidence. Never use private-reflection digests as content. Return one proposed scene paragraph "
        "and a structured causal chain. For the enhancement variant, apply NAR-007 exactly: make the "
        "existing decision's immediate consequence lead toward the next scene while preserving the bell's "
        "ambiguity. Do not invent new world outcomes or claim canon, approval, memory mutation, or accepted "
        "prose. Copy actor digests, adjudication digest, and all constraints exactly. Return only JSON "
        "matching the supplied schema. In preserveAssessments and successAssessments, fill every required "
        "numbered property exactly once, copy its supplied instruction verbatim, and never duplicate or "
        "paraphrase an instruction.\nREQUEST:\n"
        + json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )


def _validate_assessments(value: Any, instructions: list[str], path: str, prefix: str) -> dict[str, dict[str, Any]]:
    keys = [f"{prefix}-{index:02d}" for index in range(1, len(instructions) + 1)]
    checked_object = _closed(value, path, set(keys))
    checked: dict[str, dict[str, Any]] = {}
    for key, instruction in zip(keys, instructions):
        item = _closed(checked_object[key], f"{path}.{key}", {"instruction", "met", "explanation"})
        if item["instruction"] != instruction or item["met"] is not True:
            raise SceneNarrationError(f"{path}.{key} does not match its exact contract instruction")
        item["explanation"] = _text(item["explanation"], f"{path}.{key}.explanation", 1_000)
        checked[key] = item
    return checked


def validate_result(value: Any, request: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "executionId", "sceneId", "variant", "prose", "causalChain",
        "evidenceRefs", "actorResultDigests", "adjudicationDigest", "constraintAcknowledgements",
        "preserveAssessments", "successAssessments",
    }
    result = _closed(value, "result", fields)
    exact = {
        "schemaVersion": RESULT_VERSION,
        "executionId": request["executionId"],
        "sceneId": request["sceneId"],
        "variant": request["variant"],
        "adjudicationDigest": request["adjudicationDigest"],
    }
    if any(result[key] != expected for key, expected in exact.items()):
        raise SceneNarrationError("narrator result identity or adjudication binding changed")
    result["prose"] = _text(result["prose"], "result.prose", 5_000)
    chain = _closed(result["causalChain"], "result.causalChain", {"cause", "decision", "immediateConsequence", "nextSceneHook"})
    for field in chain:
        chain[field] = _text(chain[field], f"result.causalChain.{field}", 1_000)
    result["causalChain"] = chain
    allowed_evidence = {item["evidenceId"] for item in request["permittedEvidence"]}
    result["evidenceRefs"] = _texts(result["evidenceRefs"], "result.evidenceRefs")
    if not set(result["evidenceRefs"]) <= allowed_evidence:
        raise SceneNarrationError("narrator result cited evidence outside its permitted view")
    result["actorResultDigests"] = _texts(result["actorResultDigests"], "result.actorResultDigests", minimum=2, maximum=2)
    if set(result["actorResultDigests"]) != set(request["inputActorResultDigests"]):
        raise SceneNarrationError("narrator result did not bind both exact actor results")
    result["constraintAcknowledgements"] = _texts(result["constraintAcknowledgements"], "result.constraintAcknowledgements")
    if set(result["constraintAcknowledgements"]) != set(request["constraints"]):
        raise SceneNarrationError("narrator result did not acknowledge every exact constraint")
    result["preserveAssessments"] = _validate_assessments(result["preserveAssessments"], request["preserveContract"], "result.preserveAssessments", "preserve")
    result["successAssessments"] = _validate_assessments(result["successAssessments"], request["successContract"], "result.successAssessments", "success")
    if request["variant"] == "nar-007-enhancement" and "card:nar-007-action" not in result["evidenceRefs"]:
        raise SceneNarrationError("enhancement did not cite the exact NAR-007 action evidence")
    forbidden_digests = request.get("privateReflectionDigests", {})
    serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
    if any(value in serialized for value in forbidden_digests.values() if isinstance(value, str)):
        raise SceneNarrationError("narrator result exposed a private-reflection digest")
    return result


__all__ = [
    "PROMPT_REVISION", "REQUEST_VERSION", "RESULT_VERSION", "SceneNarrationError", "VARIANTS",
    "build_narrator_request", "digest_json", "model_prompt", "result_schema", "validate_narrator_request",
    "validate_result",
]
