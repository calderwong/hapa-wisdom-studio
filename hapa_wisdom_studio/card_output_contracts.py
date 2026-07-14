from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any


OUTPUT_CONTRACT_SCHEMA_VERSION = "hapa.wisdom-card-output-contract.v1"
CURRENT_OUTPUT_CONTRACT_VERSION = "0.2"
LEGACY_OUTPUT_CONTRACT_VERSION = "0.1"
OUTPUT_CONTRACT_CURATION_VERSION = "hapa.wisdom-card-output-contract-curation.v1"
OUTPUT_CONTRACT_CURATOR_ID = "hapa-wisdom-studio:output-contract-curator"
HAPA_SPIRAL_VERSION = "0.1"
HAPA_SPIRAL_SHA256 = "1604e159ffaeb50fc3c5140189a7c2f7559486e8bb39120e6d270d47b272ea87"

REQUIRED_OUTPUT_ARTIFACTS = [
    "Diagnosis",
    "priority score",
    "one recommended action",
    "preserve note",
    "success test",
]

LEGACY_SUCCESS_TEST = (
    "Re-run this card against baseline and candidate; record evidence, quality delta, "
    "and sentinel regressions."
)

_CONTRACT_KEYS = {
    "schemaVersion",
    "contractVersion",
    "contractId",
    "cardId",
    "sourceCatalogVersion",
    "sourceCatalogRowSha256",
    "requiredArtifacts",
    "sourceBindings",
    "preserveNote",
    "successTest",
    "frameworkBinding",
    "curator",
    "truthStatus",
    "truthBoundary",
    "contractDigest",
}
_SOURCE_FIELDS = {
    "advicePattern": "Advice Pattern",
    "guardrails": "Guardrails / Misuse",
    "evaluationProtocol": "Evaluation Protocol",
    "compareAgainst": "Compare Against",
    "quality4Anchor": "Score Anchors (0 / 2 / 4):4",
}


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _source_binding(field: str, text: str) -> dict[str, str]:
    return {
        "field": field,
        "text": text,
        "textSha256": _digest_text(text),
        "truthStatus": "exact-catalog-field",
    }


def _preserve_instruction(card_name: str, quality_4_anchor: str, guardrail_text: str) -> str:
    return (
        f"For {card_name}, cite at least one exact baseline span or declared project invariant that the bounded "
        f"action must retain. Prefer a source-supported strength matching the quality-4 anchor: {quality_4_anchor} "
        f"Check it against this Card's misuse boundary: {guardrail_text} If no strength or invariant is evidenced, "
        'return "not enough evidence" instead of inventing one.'
    )


def _success_method(card_name: str, evaluation_protocol: str, compare_against: str) -> str:
    return (
        f"Evaluate the immutable baseline and the candidate independently with {card_name}. Apply this exact Card "
        f"protocol to both versions: {evaluation_protocol} Compare against: {compare_against} Record exact evidence, "
        "the literal 0/2/4 score, priority, preserve check, every guardrail check, and Sentinel deltas for each version."
    )


def _success_criterion(quality_4_anchor: str) -> str:
    return (
        f"Pass only when the candidate moves toward the Card's quality-4 anchor ({quality_4_anchor}) by at least one "
        "quality band or lowers priority by at least 20 points; the preserve note remains true; every Card guardrail "
        "passes; no constitutional invariant, canon fact, or continuity fact is violated; no critical defect is "
        "introduced; and no Sentinel regresses by more than 0.5 without an explicit human-approved tradeoff. "
        "Use confidence at least 0.65 for a normal cycle and 0.75 for a macro change."
    )


def build_card_output_contract(
    *,
    card_id: str,
    card_name: str,
    source_catalog_version: str,
    source_catalog_row_sha256: str,
    advice_pattern: str,
    guardrail_text: str,
    evaluation_protocol: str,
    compare_against: str,
    quality_4_anchor: str,
    required_artifacts: Sequence[str],
) -> dict[str, Any]:
    """Materialize the v0.2 Studio policy without changing source custody.

    Exact catalog text remains exact catalog text in ``sourceBindings``.  The
    preserve and success-test templates are explicitly Studio-authored policy;
    they are not represented as recovered fields from catalog v0.1.
    """

    fields = {
        "card_id": card_id,
        "card_name": card_name,
        "source_catalog_version": source_catalog_version,
        "advice_pattern": advice_pattern,
        "guardrail_text": guardrail_text,
        "evaluation_protocol": evaluation_protocol,
        "compare_against": compare_against,
        "quality_4_anchor": quality_4_anchor,
    }
    missing = [name for name, value in fields.items() if not isinstance(value, str) or not value.strip()]
    if missing:
        raise ValueError(f"output contract inputs are empty: {', '.join(missing)}")
    if len(source_catalog_row_sha256) != 64 or any(char not in "0123456789abcdef" for char in source_catalog_row_sha256):
        raise ValueError("source_catalog_row_sha256 must be a lowercase SHA-256 digest")
    if list(required_artifacts) != REQUIRED_OUTPUT_ARTIFACTS:
        raise ValueError("catalog output artifacts do not match the v0.2 Wisdom Card output contract")

    contract: dict[str, Any] = {
        "schemaVersion": OUTPUT_CONTRACT_SCHEMA_VERSION,
        "contractVersion": CURRENT_OUTPUT_CONTRACT_VERSION,
        "contractId": f"wisdom-card-output:{card_id}:{CURRENT_OUTPUT_CONTRACT_VERSION}",
        "cardId": card_id,
        "sourceCatalogVersion": source_catalog_version,
        "sourceCatalogRowSha256": source_catalog_row_sha256,
        "requiredArtifacts": list(REQUIRED_OUTPUT_ARTIFACTS),
        "sourceBindings": {
            "advicePattern": _source_binding(_SOURCE_FIELDS["advicePattern"], advice_pattern),
            "guardrails": _source_binding(_SOURCE_FIELDS["guardrails"], guardrail_text),
            "evaluationProtocol": _source_binding(_SOURCE_FIELDS["evaluationProtocol"], evaluation_protocol),
            "compareAgainst": _source_binding(_SOURCE_FIELDS["compareAgainst"], compare_against),
            "quality4Anchor": _source_binding(_SOURCE_FIELDS["quality4Anchor"], quality_4_anchor),
        },
        "preserveNote": {
            "required": True,
            "instruction": _preserve_instruction(card_name, quality_4_anchor, guardrail_text),
            "mustContain": [
                "exact baseline evidence anchor or declared project invariant",
                "named strength or invariant",
                "post-change protection check",
            ],
            "noEvidencePolicy": "Return not enough evidence; do not invent a strength or invariant.",
        },
        "successTest": {
            "required": True,
            "method": _success_method(card_name, evaluation_protocol, compare_against),
            "criterion": _success_criterion(quality_4_anchor),
            "baselineRequired": True,
            "candidateRequired": True,
            "blindComparisonPreferred": True,
            "sentinelRegressionCheckRequired": True,
            "normalMinimumEvidenceConfidence": 0.65,
            "macroMinimumEvidenceConfidence": 0.75,
            "minimumQualityBandGain": 1,
            "alternativePriorityPointReduction": 20,
            "maximumUnapprovedSentinelRegression": 0.5,
        },
        "frameworkBinding": {
            "frameworkId": "hapa-spiral",
            "frameworkVersion": HAPA_SPIRAL_VERSION,
            "sourceFileName": "hapa_continuous_improvement_framework.md",
            "sourceSha256": HAPA_SPIRAL_SHA256,
            "sections": [
                "7 Independent Card Run Protocol",
                "8.4 Select one intervention hypothesis",
                "9 Patch execution",
                "10 Blind evaluation",
            ],
            "truthStatus": "pinned-workflow-policy-source",
        },
        "curator": {
            "actorId": OUTPUT_CONTRACT_CURATOR_ID,
            "role": "output-contract-curator",
            "authority": "origin-custody-operational-curation",
            "curationVersion": OUTPUT_CONTRACT_CURATION_VERSION,
        },
        "truthStatus": "studio-authored-operational-contract",
        "truthBoundary": (
            "The templates operationalize exact catalog fields and pinned HAPA Spiral v0.1 policy. They are not "
            "recovered catalog text, Card utility or progression, Experience, canon, or a literary verdict."
        ),
    }
    contract["contractDigest"] = _digest_text(_json_dump(contract))
    return contract


def output_contract_success_text(contract: Mapping[str, Any]) -> str:
    success = contract.get("successTest") if isinstance(contract, Mapping) else None
    if not isinstance(success, Mapping):
        return ""
    method = success.get("method")
    criterion = success.get("criterion")
    if not isinstance(method, str) or not isinstance(criterion, str):
        return ""
    return f"{method} Success criterion: {criterion}"


def validate_card_output_contract(
    value: Any,
    *,
    card: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return closed-contract integrity problems without mutating the Card."""

    if not isinstance(value, Mapping):
        return ["missing or invalid v0.2 output contract"]
    problems: list[str] = []
    if set(value) != _CONTRACT_KEYS:
        problems.append("output contract fields are incomplete or contain unknown fields")
    if value.get("schemaVersion") != OUTPUT_CONTRACT_SCHEMA_VERSION:
        problems.append("output contract schema version is invalid")
    if value.get("contractVersion") != CURRENT_OUTPUT_CONTRACT_VERSION:
        problems.append("output contract version is not current")
    card_id = value.get("cardId")
    if value.get("contractId") != f"wisdom-card-output:{card_id}:{CURRENT_OUTPUT_CONTRACT_VERSION}":
        problems.append("output contract ID is not bound to its Card/version")
    if value.get("requiredArtifacts") != REQUIRED_OUTPUT_ARTIFACTS:
        problems.append("required output artifacts differ from the catalog contract")
    row_digest = value.get("sourceCatalogRowSha256")
    if not isinstance(row_digest, str) or len(row_digest) != 64 or any(char not in "0123456789abcdef" for char in row_digest):
        problems.append("output contract catalog-row digest is invalid")

    bindings = value.get("sourceBindings")
    if not isinstance(bindings, Mapping) or set(bindings) != set(_SOURCE_FIELDS):
        problems.append("output contract source bindings are incomplete")
        bindings = {}
    for key, expected_field in _SOURCE_FIELDS.items():
        binding = bindings.get(key)
        if not isinstance(binding, Mapping) or set(binding) != {"field", "text", "textSha256", "truthStatus"}:
            problems.append(f"output contract {key} binding is invalid")
            continue
        text = binding.get("text")
        if (
            binding.get("field") != expected_field
            or binding.get("truthStatus") != "exact-catalog-field"
            or not isinstance(text, str)
            or not text
            or binding.get("textSha256") != _digest_text(text)
        ):
            problems.append(f"output contract {key} binding failed exact-source integrity")

    preserve = value.get("preserveNote")
    expected_preserve_keys = {"required", "instruction", "mustContain", "noEvidencePolicy"}
    if not isinstance(preserve, Mapping) or set(preserve) != expected_preserve_keys:
        problems.append("preserve-note contract is incomplete")
        preserve = {}
    success = value.get("successTest")
    expected_success_keys = {
        "required",
        "method",
        "criterion",
        "baselineRequired",
        "candidateRequired",
        "blindComparisonPreferred",
        "sentinelRegressionCheckRequired",
        "normalMinimumEvidenceConfidence",
        "macroMinimumEvidenceConfidence",
        "minimumQualityBandGain",
        "alternativePriorityPointReduction",
        "maximumUnapprovedSentinelRegression",
    }
    if not isinstance(success, Mapping) or set(success) != expected_success_keys:
        problems.append("success-test contract is incomplete")
        success = {}
    card_name = card.get("name") if card else None
    quality_4 = bindings.get("quality4Anchor", {}).get("text") if isinstance(bindings.get("quality4Anchor"), Mapping) else None
    guardrail = bindings.get("guardrails", {}).get("text") if isinstance(bindings.get("guardrails"), Mapping) else None
    protocol = bindings.get("evaluationProtocol", {}).get("text") if isinstance(bindings.get("evaluationProtocol"), Mapping) else None
    compare = bindings.get("compareAgainst", {}).get("text") if isinstance(bindings.get("compareAgainst"), Mapping) else None
    if all(isinstance(item, str) and item for item in (card_name, quality_4, guardrail)):
        if preserve.get("instruction") != _preserve_instruction(card_name, quality_4, guardrail):
            problems.append("preserve-note instruction differs from its exact Card inputs")
    if all(isinstance(item, str) and item for item in (card_name, protocol, compare)):
        if success.get("method") != _success_method(card_name, protocol, compare):
            problems.append("success-test method differs from its exact Card inputs")
    if isinstance(quality_4, str) and quality_4 and success.get("criterion") != _success_criterion(quality_4):
        problems.append("success-test criterion differs from its exact Card inputs")
    if preserve.get("required") is not True or preserve.get("mustContain") != [
        "exact baseline evidence anchor or declared project invariant",
        "named strength or invariant",
        "post-change protection check",
    ] or preserve.get("noEvidencePolicy") != "Return not enough evidence; do not invent a strength or invariant.":
        problems.append("preserve-note policy is invalid")
    expected_success_policy = {
        "required": True,
        "baselineRequired": True,
        "candidateRequired": True,
        "blindComparisonPreferred": True,
        "sentinelRegressionCheckRequired": True,
        "normalMinimumEvidenceConfidence": 0.65,
        "macroMinimumEvidenceConfidence": 0.75,
        "minimumQualityBandGain": 1,
        "alternativePriorityPointReduction": 20,
        "maximumUnapprovedSentinelRegression": 0.5,
    }
    if any(success.get(key) != expected for key, expected in expected_success_policy.items()):
        problems.append("success-test acceptance policy is invalid")

    framework = value.get("frameworkBinding")
    if not isinstance(framework, Mapping) or framework != {
        "frameworkId": "hapa-spiral",
        "frameworkVersion": HAPA_SPIRAL_VERSION,
        "sourceFileName": "hapa_continuous_improvement_framework.md",
        "sourceSha256": HAPA_SPIRAL_SHA256,
        "sections": [
            "7 Independent Card Run Protocol",
            "8.4 Select one intervention hypothesis",
            "9 Patch execution",
            "10 Blind evaluation",
        ],
        "truthStatus": "pinned-workflow-policy-source",
    }:
        problems.append("output contract framework binding is invalid")
    curator = value.get("curator")
    if not isinstance(curator, Mapping) or curator != {
        "actorId": OUTPUT_CONTRACT_CURATOR_ID,
        "role": "output-contract-curator",
        "authority": "origin-custody-operational-curation",
        "curationVersion": OUTPUT_CONTRACT_CURATION_VERSION,
    }:
        problems.append("output contract curator binding is invalid")
    if value.get("truthStatus") != "studio-authored-operational-contract":
        problems.append("output contract truth status is invalid")
    boundary = value.get("truthBoundary")
    if not isinstance(boundary, str) or "not recovered catalog text" not in boundary or "not" not in boundary:
        problems.append("output contract truth boundary is missing")

    digest = value.get("contractDigest")
    without_digest = {key: item for key, item in value.items() if key != "contractDigest"}
    if digest != _digest_text(_json_dump(without_digest)):
        problems.append("output contract digest mismatch")

    if card is not None:
        evaluation = card.get("evaluation") if isinstance(card.get("evaluation"), Mapping) else {}
        advice = card.get("advice") if isinstance(card.get("advice"), Mapping) else {}
        provenance = card.get("provenance") if isinstance(card.get("provenance"), Mapping) else {}
        expected_bindings = {
            "advicePattern": advice.get("pattern"),
            "guardrails": "; ".join(card.get("guardrails", [])) if isinstance(card.get("guardrails"), list) else None,
            "evaluationProtocol": evaluation.get("protocol"),
            "compareAgainst": evaluation.get("compareAgainst"),
            "quality4Anchor": evaluation.get("scoreAnchors", {}).get("4") if isinstance(evaluation.get("scoreAnchors"), Mapping) else None,
        }
        if value.get("cardId") != card.get("cardId"):
            problems.append("output contract Card binding mismatch")
        if value.get("sourceCatalogVersion") != provenance.get("catalogVersion"):
            problems.append("output contract catalog version differs from Card provenance")
        if value.get("sourceCatalogRowSha256") != provenance.get("catalogRowDigest"):
            problems.append("output contract catalog-row digest differs from Card provenance")
        for key, expected_text in expected_bindings.items():
            binding = bindings.get(key)
            actual = binding.get("text") if isinstance(binding, Mapping) else None
            if actual != expected_text:
                problems.append(f"output contract {key} text differs from Card payload")
        if evaluation.get("outputArtifacts") != REQUIRED_OUTPUT_ARTIFACTS:
            problems.append("Card output artifacts differ from output contract")
        if advice.get("preserve") != preserve.get("instruction"):
            problems.append("Card preserve advice differs from output contract")
        if advice.get("successTest") != output_contract_success_text(value):
            problems.append("Card success-test advice differs from output contract")
        if provenance.get("outputContractVersion") != CURRENT_OUTPUT_CONTRACT_VERSION:
            problems.append("Card provenance output contract version is invalid")
        if provenance.get("outputContractDigest") != digest:
            problems.append("Card provenance output contract digest mismatch")
        expected_materialization_digest = _digest_text(_json_dump({
            "sourceDigest": provenance.get("sourceDigest"),
            "outputContractVersion": CURRENT_OUTPUT_CONTRACT_VERSION,
            "outputContractDigest": digest,
        }))
        if provenance.get("materializationDigest") != expected_materialization_digest:
            problems.append("Card materialization digest mismatch")
        if provenance.get("materializationTruthStatus") != "derived-equality-key-not-source-custody":
            problems.append("Card materialization digest truth boundary is invalid")
    if "/Users/" in _json_dump(value) or "file://" in _json_dump(value):
        problems.append("output contract leaks a custody path")
    return problems
