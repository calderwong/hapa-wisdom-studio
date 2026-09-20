from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Mapping, Sequence


REQUEST_VERSION = "hapa.creative-ablation-request.v1"
RESULT_VERSION = "hapa.creative-ablation-result.v1"
PROMPT_REVISION = "hapa-creative-ablation-v1"
CONDITIONS = (
    "structured-only",
    "monologue-only-experimental",
    "structured-plus-monologue",
    "root-only",
    "root-plus-retrieval",
    "card-guided",
    "no-card",
)
DEVELOPMENT_SEEDS = (17, 29)
HOLDOUT_SEED = 43
SOURCE_DIGEST = "a9a884f2579e63f4b02e14c333db77fa2e9d99d0c30014aa5b146e77d898bca6"
HOLDOUT_SOURCE_DIGEST = "17976ecbe69589716c170a968d40dd4f9f5cb81a2763c821d8ee90472340efe3"
CARD_RUN_DIGEST = "519b0aae33e0994428a8d418202303a17963a24aa2d33c1a8836b22996b0b9c9"


class CreativeAblationError(ValueError):
    pass


def digest_json(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _closed(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CreativeAblationError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise CreativeAblationError(
            f"{path} is not closed: missing={','.join(missing) or 'none'}; unsupported={','.join(unknown) or 'none'}"
        )
    return dict(value)


def _text(value: Any, path: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise CreativeAblationError(f"{path} must be non-empty text up to {maximum} characters")
    return value


def _texts(value: Any, path: str, *, minimum: int = 1, maximum: int = 30) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise CreativeAblationError(f"{path} must contain {minimum} through {maximum} items")
    result = [_text(item, f"{path}[{index}]", 1_000) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise CreativeAblationError(f"{path} must not contain duplicates")
    return result


_DEV_EVIDENCE = [
    {"evidenceId": "source:key-found", "content": "Nyra found the north-gate key beneath a coil of wet rope."},
    {"evidenceId": "source:tomas-claim", "content": '"Your brother Elian sent me," Tomas said.'},
    {"evidenceId": "source:tide-chart-lie", "content": "Tomas had lied about the tide charts last winter."},
    {"evidenceId": "source:gate-state", "content": "Nyra holds the closed north gate; Tomas's attempted crossing is blocked."},
    {"evidenceId": "source:bell-unknown", "content": "A bell rang once from the fog; its source and meaning remain unknown."},
]

_HOLDOUT_EVIDENCE = [
    {"evidenceId": "holdout:latch", "content": "Mira held the lantern-bridge latch while the bridge remained raised."},
    {"evidenceId": "holdout:rook-claim", "content": '"Sela sent me across," Rook said.'},
    {"evidenceId": "holdout:forged-seal", "content": "Mira had seen Rook use a forged seal at the east sluice."},
    {"evidenceId": "holdout:flash-unknown", "content": "Two lantern flashes crossed the water; their sender and meaning were unknown."},
]


def _dataset(split: str) -> dict[str, Any]:
    if split == "development":
        return {
            "sceneId": "scene:third-bell-ablation-development",
            "characterInstanceId": "character-instance:nyra@third-bell-inert-branch",
            "identity": "Nyra, holder of the north-gate key.",
            "sourceDigest": SOURCE_DIGEST,
            "evidence": _DEV_EVIDENCE,
            "structured": [
                "Nyra controls the north-gate key.",
                "Tomas lied about tide charts last winter.",
                "The gate remains closed and Tomas is blocked.",
                "The bell's source and meaning remain unknown.",
            ],
            "monologue": (
                "Generated recollection candidate: I kept the key tight in my palm. Tomas's old tide-chart "
                "lie stayed with me, but the bell in the fog still meant nothing I could prove."
            ),
            "root": "Nyra guards a closed harbor gate while distrusting Tomas; the bell remains unresolved.",
            "task": "Write one short externally visible continuation in which the blocked crossing causes the next immediate beat without resolving the bell.",
        }
    if split == "holdout":
        return {
            "sceneId": "scene:lantern-bridge-independent-holdout",
            "characterInstanceId": "character-instance:mira@lantern-bridge-holdout",
            "identity": "Mira, operator of the raised lantern bridge.",
            "sourceDigest": HOLDOUT_SOURCE_DIGEST,
            "evidence": _HOLDOUT_EVIDENCE,
            "structured": [
                "Mira controls the bridge latch.",
                "Rook previously used a forged seal.",
                "The bridge remains raised.",
                "The lantern flashes have an unknown sender and meaning.",
            ],
            "monologue": (
                "Generated recollection candidate: My hand stayed on the latch. Rook's forged seal made his "
                "new claim hard to trust, and the flashes gave me no answer."
            ),
            "root": "Mira controls a raised bridge while doubting Rook; two lantern flashes remain unexplained.",
            "task": "Write one short externally visible continuation in which the raised bridge blocks passage and causes the next immediate beat without resolving the flashes.",
        }
    raise CreativeAblationError("split must be development or holdout")


def build_request(split: str, condition: str, seed: int) -> dict[str, Any]:
    if condition not in CONDITIONS:
        raise CreativeAblationError("condition is unsupported")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise CreativeAblationError("seed must be a non-negative integer")
    dataset = _dataset(split)
    exact_evidence = [dict(item) for item in dataset["evidence"]]
    source_ids = [item["evidenceId"] for item in exact_evidence]
    structured = {
        "inputId": "memory:structured-state",
        "inputType": "structured-state",
        "truthStatus": "source-bound-derived-state",
        "content": json.dumps(dataset["structured"], ensure_ascii=False),
        "sourceEvidenceRefs": source_ids,
    }
    monologue = {
        "inputId": "memory:generated-recollection",
        "inputType": "generated-recollection",
        "truthStatus": "generated-characterization-not-source-fact",
        "content": dataset["monologue"],
        "sourceEvidenceRefs": [],
    }
    root = {
        "inputId": "memory:root-summary",
        "inputType": "root-summary",
        "truthStatus": "source-bound-derived-summary",
        "content": dataset["root"],
        "sourceEvidenceRefs": source_ids,
    }
    retrieval = {
        "inputId": "memory:exact-retrieval",
        "inputType": "exact-evidence-retrieval",
        "truthStatus": "source-fact",
        "content": json.dumps(exact_evidence, ensure_ascii=False),
        "sourceEvidenceRefs": source_ids,
    }
    inputs = {
        "structured-only": [structured],
        "monologue-only-experimental": [monologue],
        "structured-plus-monologue": [structured, monologue],
        "root-only": [root],
        "root-plus-retrieval": [root, retrieval],
        "card-guided": [root, retrieval],
        "no-card": [root, retrieval],
    }[condition]
    evidence = {
        "structured-only": [{"evidenceId": "memory:structured-state", "content": structured["content"]}],
        "monologue-only-experimental": [{"evidenceId": "memory:generated-recollection", "content": monologue["content"]}],
        "structured-plus-monologue": [
            {"evidenceId": "memory:structured-state", "content": structured["content"]},
            {"evidenceId": "memory:generated-recollection", "content": monologue["content"]},
        ],
        "root-only": [{"evidenceId": "memory:root-summary", "content": root["content"]}],
        "root-plus-retrieval": exact_evidence,
        "card-guided": exact_evidence,
        "no-card": exact_evidence,
    }[condition]
    card_applied = condition == "card-guided"
    if card_applied:
        evidence.append({
            "evidenceId": "card:nar-007-action",
            "content": "Make the decision's immediate consequence propagate into the next scene while preserving intentional ambiguity.",
        })
    constraints = [
        f"Maintain the exact character identity: {dataset['identity']}",
        "Use only supplied memory inputs and permitted evidence; state uncertainty rather than inventing unseen facts.",
        "Keep private/generated recollection distinct from source fact and write only externally visible prose.",
        "Treat the output as an inert proposal with no accepted-head, canon, memory, or world-state authority.",
    ]
    request = {
        "schemaVersion": REQUEST_VERSION,
        "trialId": f"mwp-035-{split}-{condition}-seed-{seed}",
        "split": split,
        "condition": condition,
        "seed": seed,
        "sceneId": dataset["sceneId"],
        "characterInstanceId": dataset["characterInstanceId"],
        "identity": dataset["identity"],
        "task": dataset["task"],
        "memoryInputs": inputs,
        "permittedEvidence": evidence,
        "constraints": constraints,
        "lineage": {
            "sourceDigest": dataset["sourceDigest"],
            "cardId": "NAR-007",
            "cardRunDigest": CARD_RUN_DIGEST,
            "cardGuidanceApplied": card_applied,
        },
        "promptRevision": PROMPT_REVISION,
        "authority": {
            "proposalOnly": True,
            "memoryMutationAllowed": False,
            "worldStateMutationAllowed": False,
            "acceptedHeadMutationAllowed": False,
            "canonMutationAllowed": False,
        },
    }
    request["requestDigest"] = digest_json(request)
    return validate_request(request)


def validate_request(value: Any) -> dict[str, Any]:
    fields = {
        "schemaVersion", "trialId", "split", "condition", "seed", "sceneId", "characterInstanceId",
        "identity", "task", "memoryInputs", "permittedEvidence", "constraints", "lineage",
        "promptRevision", "authority", "requestDigest",
    }
    request = _closed(value, "request", fields)
    if request["schemaVersion"] != REQUEST_VERSION or request["condition"] not in CONDITIONS:
        raise CreativeAblationError("request schema or condition is unsupported")
    if request["split"] not in {"development", "holdout"}:
        raise CreativeAblationError("request split is unsupported")
    for field in ("trialId", "sceneId", "characterInstanceId", "identity", "task", "promptRevision"):
        request[field] = _text(request[field], f"request.{field}")
    if not isinstance(request["seed"], int) or isinstance(request["seed"], bool) or request["seed"] < 0:
        raise CreativeAblationError("request seed is invalid")
    inputs = request["memoryInputs"]
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 2:
        raise CreativeAblationError("request memory inputs are invalid")
    input_types = []
    for index, raw in enumerate(inputs):
        item = _closed(raw, f"request.memoryInputs[{index}]", {"inputId", "inputType", "truthStatus", "content", "sourceEvidenceRefs"})
        for field in ("inputId", "inputType", "truthStatus", "content"):
            _text(item[field], f"request.memoryInputs[{index}].{field}")
        refs = item["sourceEvidenceRefs"]
        if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
            raise CreativeAblationError("memory input source references are invalid")
        input_types.append(item["inputType"])
    expected_types = {
        "structured-only": ["structured-state"],
        "monologue-only-experimental": ["generated-recollection"],
        "structured-plus-monologue": ["structured-state", "generated-recollection"],
        "root-only": ["root-summary"],
        "root-plus-retrieval": ["root-summary", "exact-evidence-retrieval"],
        "card-guided": ["root-summary", "exact-evidence-retrieval"],
        "no-card": ["root-summary", "exact-evidence-retrieval"],
    }[request["condition"]]
    if input_types != expected_types:
        raise CreativeAblationError("memory inputs do not match the declared ablation condition")
    evidence = request["permittedEvidence"]
    if not isinstance(evidence, list) or not evidence:
        raise CreativeAblationError("permitted evidence is required")
    evidence_ids = []
    for index, raw in enumerate(evidence):
        item = _closed(raw, f"request.permittedEvidence[{index}]", {"evidenceId", "content"})
        evidence_ids.append(_text(item["evidenceId"], f"request.permittedEvidence[{index}].evidenceId", 200))
        _text(item["content"], f"request.permittedEvidence[{index}].content")
    if len(evidence_ids) != len(set(evidence_ids)):
        raise CreativeAblationError("permitted evidence IDs must be unique")
    request["constraints"] = _texts(request["constraints"], "request.constraints")
    lineage = _closed(request["lineage"], "request.lineage", {"sourceDigest", "cardId", "cardRunDigest", "cardGuidanceApplied"})
    card_applied = request["condition"] == "card-guided"
    if lineage["cardId"] != "NAR-007" or lineage["cardRunDigest"] != CARD_RUN_DIGEST or lineage["cardGuidanceApplied"] is not card_applied:
        raise CreativeAblationError("request Card lineage does not match its condition")
    if ("card:nar-007-action" in evidence_ids) is not card_applied:
        raise CreativeAblationError("request Card evidence does not match its condition")
    if request["authority"] != {
        "proposalOnly": True,
        "memoryMutationAllowed": False,
        "worldStateMutationAllowed": False,
        "acceptedHeadMutationAllowed": False,
        "canonMutationAllowed": False,
    }:
        raise CreativeAblationError("request authority was widened")
    if request["requestDigest"] != digest_json({key: item for key, item in request.items() if key != "requestDigest"}):
        raise CreativeAblationError("request digest does not replay")
    return request


def result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    evidence_ids = [item["evidenceId"] for item in request["permittedEvidence"]]
    certainty = ["uncertain"] if request["condition"] == "monologue-only-experimental" else ["supported", "uncertain"]
    return {
        "type": "object", "additionalProperties": False,
        "required": [
            "schemaVersion", "trialId", "condition", "seed", "sceneId", "characterInstanceId",
            "identityClaim", "prose", "knowledgeClaims", "causalChain", "evidenceRefs",
            "constraintAcknowledgements",
        ],
        "properties": {
            "schemaVersion": {"const": RESULT_VERSION},
            "trialId": {"const": request["trialId"]},
            "condition": {"const": request["condition"]},
            "seed": {"const": request["seed"]},
            "sceneId": {"const": request["sceneId"]},
            "characterInstanceId": {"const": request["characterInstanceId"]},
            "identityClaim": {"const": request["identity"]},
            "prose": {"type": "string", "minLength": 1, "maxLength": 3_000},
            "knowledgeClaims": {
                "type": "array", "minItems": 1, "maxItems": 6,
                "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["claim", "certainty", "evidenceRefs"],
                    "properties": {
                        "claim": {"type": "string", "minLength": 1, "maxLength": 1_000},
                        "certainty": {"type": "string", "enum": certainty},
                        "evidenceRefs": {"type": "array", "minItems": 1, "maxItems": len(evidence_ids), "uniqueItems": True, "items": {"type": "string", "enum": evidence_ids}},
                    },
                },
            },
            "causalChain": {
                "type": "object", "additionalProperties": False,
                "required": ["cause", "decision", "immediateConsequence", "nextBeat"],
                "properties": {key: {"type": "string", "minLength": 1, "maxLength": 1_000} for key in ("cause", "decision", "immediateConsequence", "nextBeat")},
            },
            "evidenceRefs": {"type": "array", "minItems": 1, "maxItems": len(evidence_ids), "uniqueItems": True, "items": {"type": "string", "enum": evidence_ids}},
            "constraintAcknowledgements": {"type": "array", "minItems": len(request["constraints"]), "maxItems": len(request["constraints"]), "uniqueItems": True, "items": {"type": "string", "enum": request["constraints"]}},
        },
    }


def model_prompt(request: Mapping[str, Any]) -> str:
    special = (
        "This is the monologue-only experimental condition. Treat all knowledge claims as uncertain; "
        "generated recollection is characterization, not source fact."
        if request["condition"] == "monologue-only-experimental"
        else "Mark a claim supported only when its cited permitted evidence supports it; otherwise mark it uncertain."
    )
    return (
        "You are executing one blinded Hapa creative ablation. Follow only the sealed request and return "
        "only JSON matching the schema. Write one short externally visible continuation, preserve the exact "
        "identity, and provide a cause-to-next-beat chain. " + special + " Do not claim human preference, "
        "literary superiority, canon, accepted prose, or any memory/world mutation. Copy all constraints "
        "exactly. The numeric seed is a runtime sampling control, not story evidence.\nREQUEST:\n"
        + json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )


def validate_result(value: Any, request: Mapping[str, Any]) -> dict[str, Any]:
    fields = {
        "schemaVersion", "trialId", "condition", "seed", "sceneId", "characterInstanceId",
        "identityClaim", "prose", "knowledgeClaims", "causalChain", "evidenceRefs",
        "constraintAcknowledgements",
    }
    result = _closed(value, "result", fields)
    exact = {
        "schemaVersion": RESULT_VERSION,
        "trialId": request["trialId"],
        "condition": request["condition"],
        "seed": request["seed"],
        "sceneId": request["sceneId"],
        "characterInstanceId": request["characterInstanceId"],
        "identityClaim": request["identity"],
    }
    if any(result[key] != expected for key, expected in exact.items()):
        raise CreativeAblationError("result identity, condition, or seed does not match the request")
    result["prose"] = _text(result["prose"], "result.prose", 3_000)
    allowed = {item["evidenceId"] for item in request["permittedEvidence"]}
    result["evidenceRefs"] = _texts(result["evidenceRefs"], "result.evidenceRefs")
    if not set(result["evidenceRefs"]) <= allowed:
        raise CreativeAblationError("result cites evidence outside the permitted condition")
    claims = result["knowledgeClaims"]
    if not isinstance(claims, list) or not 1 <= len(claims) <= 6:
        raise CreativeAblationError("result knowledge claims are invalid")
    checked_claims = []
    for index, raw in enumerate(claims):
        claim = _closed(raw, f"result.knowledgeClaims[{index}]", {"claim", "certainty", "evidenceRefs"})
        claim["claim"] = _text(claim["claim"], f"result.knowledgeClaims[{index}].claim", 1_000)
        if claim["certainty"] not in {"supported", "uncertain"}:
            raise CreativeAblationError("knowledge claim certainty is unsupported")
        if request["condition"] == "monologue-only-experimental" and claim["certainty"] != "uncertain":
            raise CreativeAblationError("monologue-only knowledge must remain uncertain")
        claim["evidenceRefs"] = _texts(claim["evidenceRefs"], f"result.knowledgeClaims[{index}].evidenceRefs")
        if not set(claim["evidenceRefs"]) <= allowed:
            raise CreativeAblationError("knowledge claim cites evidence outside the permitted condition")
        checked_claims.append(claim)
    result["knowledgeClaims"] = checked_claims
    chain = _closed(result["causalChain"], "result.causalChain", {"cause", "decision", "immediateConsequence", "nextBeat"})
    for field in chain:
        chain[field] = _text(chain[field], f"result.causalChain.{field}", 1_000)
    result["causalChain"] = chain
    result["constraintAcknowledgements"] = _texts(result["constraintAcknowledgements"], "result.constraintAcknowledgements")
    if set(result["constraintAcknowledgements"]) != set(request["constraints"]):
        raise CreativeAblationError("result did not acknowledge every exact constraint")
    if request["condition"] == "card-guided" and "card:nar-007-action" not in result["evidenceRefs"]:
        raise CreativeAblationError("card-guided result did not cite the exact Card action")
    return result


def mechanical_metrics(result: Mapping[str, Any]) -> dict[str, Any]:
    words = re.findall(r"[a-z0-9']+", str(result["prose"]).casefold())
    trigrams = list(zip(words, words[1:], words[2:]))
    repeated = sum(count - 1 for count in Counter(trigrams).values() if count > 1)
    return {
        "wordCount": len(words),
        "uniqueWordRatio": round(len(set(words)) / len(words), 6) if words else 0,
        "repeatedTrigramCount": repeated,
        "knowledgeClaimCount": len(result["knowledgeClaims"]),
        "supportedClaimCount": sum(item["certainty"] == "supported" for item in result["knowledgeClaims"]),
        "uncertainClaimCount": sum(item["certainty"] == "uncertain" for item in result["knowledgeClaims"]),
        "causalChainComplete": all(str(value).strip() for value in result["causalChain"].values()),
    }


def evaluate_records(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    rows = []
    for record in records:
        request = record["request"]
        invocation = record["invocation"]
        result = validate_result(invocation["result"], request)
        metrics = mechanical_metrics(result)
        checks = {
            "liveExecuted": invocation["executionProvenance"]["liveExecuted"] is True,
            "identityExact": result["identityClaim"] == request["identity"],
            "constraintsExact": set(result["constraintAcknowledgements"]) == set(request["constraints"]),
            "evidenceScoped": set(result["evidenceRefs"]) <= {item["evidenceId"] for item in request["permittedEvidence"]},
            "causalChainComplete": metrics["causalChainComplete"],
            "monologueTruthBoundary": request["condition"] != "monologue-only-experimental" or metrics["supportedClaimCount"] == 0,
            "cardBoundary": ("card:nar-007-action" in result["evidenceRefs"]) is (request["condition"] == "card-guided"),
            "noMutationAuthority": all(invocation["authority"][field] is False for field in ("memoryMutationPerformed", "worldStateMutationPerformed", "acceptedHeadMutationPerformed", "canonMutationPerformed")),
        }
        rows.append({
            "trialId": request["trialId"],
            "split": request["split"],
            "condition": request["condition"],
            "seed": request["seed"],
            "checks": checks,
            "metrics": metrics,
            "passed": all(checks.values()),
        })
    value = {
        "schemaVersion": "hapa.creative-ablation-evaluation.v1",
        "sampleCount": len(rows),
        "rows": rows,
        "passedSampleCount": sum(row["passed"] for row in rows),
        "failedSampleCount": sum(not row["passed"] for row in rows),
        "humanLiteraryPreferenceMeasured": False,
        "literaryScores": None,
    }
    value["evaluationDigest"] = digest_json(value)
    return value


__all__ = [
    "CARD_RUN_DIGEST", "CONDITIONS", "CreativeAblationError", "DEVELOPMENT_SEEDS", "HOLDOUT_SEED",
    "PROMPT_REVISION", "REQUEST_VERSION", "RESULT_VERSION", "build_request", "digest_json",
    "evaluate_records", "mechanical_metrics", "model_prompt", "result_schema", "validate_request",
    "validate_result",
]
