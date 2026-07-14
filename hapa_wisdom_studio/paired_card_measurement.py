from __future__ import annotations

import copy
from datetime import datetime
import re
from typing import Any, Mapping, Sequence

from .card_output_contracts import (
    CURRENT_OUTPUT_CONTRACT_VERSION,
    OUTPUT_CONTRACT_SCHEMA_VERSION,
    validate_card_output_contract,
)
from .card_protocol import (
    CARD_EXECUTOR_ID,
    CARD_PROTOCOL_SCHEMA_VERSION,
    CARD_PROTOCOL_VERSION,
    MAX_EVALUATION_UNIT_CHARS,
    PROMPT_TEMPLATE_TEXT,
    TOOL_POLICY_TEXT,
    TRUTH_BOUNDARY as CARD_PROTOCOL_TRUTH_BOUNDARY,
    CardProtocolError,
    validate_card_protocol_run,
)
from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now
from .provider_contract import (
    CONTRACT_VERSION,
    RESPONSE_SCHEMA_VERSION,
    build_provider_request,
)
from .providers import ProviderRegistry, ProviderRuntimeError


PAIRED_CARD_MEASUREMENT_SCHEMA_VERSION = "hapa.paired-card-measurement.v1"
PAIRED_CARD_POLICY_SCHEMA_VERSION = "hapa.paired-card-measurement-policy.v1"
PAIRED_CARD_SOURCE_SCHEMA_VERSION = "hapa.paired-card-source-binding.v1"
PAIRED_CARD_BINDING_SCHEMA_VERSION = "hapa.paired-card-revision-binding.v1"
PAIRED_CARD_COMPARISON_SCHEMA_VERSION = "hapa.paired-card-comparison.v1"
PAIRED_CARD_EXECUTOR_VERSION = "1.0.0"
PAIRED_CARD_EXECUTOR_ID = "system:hapa-wisdom-paired-card-executor"
PAIRED_CARD_CAPABILITY_ID = "wisdom.card-protocol.paired-candidate-evaluate"

PAIRED_CARD_AUTHORITY = {
    "scope": "exact-bounded-branch-diff-card-measurement-only",
    "providerInvocationCount": 4,
    "participantType": "provider-model",
    "avatarParticipation": "not-invoked",
    "candidateCapable": True,
    "acceptedHeadOnly": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanDecisionRequired": True,
}

PAIRED_CARD_TRUTH_BOUNDARY = (
    "Four independently invoked provider-model Card protocol runs compare the exact immutable baseline "
    "and inert candidate scopes for one Primary and one Sentinel Card. Every run uses an exact Card "
    "revision, its current v0.2 output contract, trusted exact-source evidence sealing, and proposal-only "
    "authority. The measurement is genuine Card reasoning but remains a provider-model hypothesis: it is "
    "not Avatar participation, literary truth, human acceptance, prose application, canon promotion, Card "
    "Experience, or accepted-head mutation."
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_VERIFICATION_FIELDS = {
    "providerId",
    "modelId",
    "probeId",
    "providerVersion",
    "modelVersion",
    "verifiedAt",
    "verificationExpiresAt",
    "canaryResponseDigest",
    "routeCanaryResponseDigest",
    "verifiedCapabilities",
    "adapter",
    "testOnly",
    "productionEligible",
}
_CONCRETE_VERSION_PLACEHOLDERS = {"unknown", "latest", "unversioned", "n/a", "none"}


class PairedCardMeasurementError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        super().__init__(message)
        self.code = code
        self.status = status

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return digest_text(json_dump(value))


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    return _digest_document({key: item for key, item in value.items() if key != field})


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must match its closed contract",
            status=400,
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be a bounded identifier",
            status=400,
        )
    return value


def _text(value: Any, label: str, maximum: int = 12_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be non-empty and at most {maximum} characters",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _timestamp(value: Any, label: str) -> str:
    text = _text(value, label, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be an ISO date-time with timezone",
            status=400,
        ) from error
    if parsed.tzinfo is None:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must include a timezone",
            status=400,
        )
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", f"{label} must be numeric", status=400
        )
    number = float(value)
    if number < minimum or number > maximum:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be between {minimum} and {maximum}",
            status=400,
        )
    return number


def _concrete_version(value: Any, label: str) -> str:
    version = _text(value, label, 300)
    if version.strip().lower() in _CONCRETE_VERSION_PLACEHOLDERS:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            f"{label} must be a concrete version",
            status=400,
        )
    return version


def protected_invariants_from_constitution(
    constitution_snapshot: Mapping[str, Any],
) -> list[str]:
    constraints = constitution_snapshot.get("constraints")
    if not isinstance(constraints, list):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            "constitution snapshot constraints are unavailable",
            status=400,
        )
    invariants: list[str] = []
    for raw in constraints:
        if not isinstance(raw, Mapping):
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid",
                "constitution snapshot contains an invalid constraint",
                status=400,
            )
        path = _text(raw.get("path"), "constitution constraint path", 1_000)
        value_json = _text(raw.get("valueJson"), "constitution constraint value", 12_000)
        invariants.append(f"{path}={value_json}")
    if not invariants:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            "paired Card reasoning requires at least one exact project invariant",
            status=400,
        )
    return invariants


def _load_card_revision(
    db: Database,
    card_id: str,
    *,
    revision_id: str | None = None,
    require_current: bool,
) -> tuple[dict[str, Any], str]:
    card_id = _identifier(card_id, "cardId")
    if revision_id is None:
        row = db.one(
            """SELECT c.current_revision_id,r.payload_json
               FROM cards c JOIN card_revisions r ON r.id=c.current_revision_id
               WHERE c.id=?""",
            (card_id,),
        )
    else:
        revision_id = _identifier(revision_id, "cardRevisionId")
        row = db.one(
            """SELECT c.current_revision_id,r.payload_json
               FROM cards c JOIN card_revisions r ON r.card_id=c.id
               WHERE c.id=? AND r.id=?""",
            (card_id, revision_id),
        )
    if row is None:
        raise PairedCardMeasurementError(
            "paired_card_revision_missing",
            f"Wisdom Card revision is unavailable for {card_id}",
            status=404,
        )
    payload = json_load(row["payload_json"], {})
    if not isinstance(payload, Mapping):
        raise PairedCardMeasurementError(
            "paired_card_revision_invalid", f"Wisdom Card {card_id} payload is invalid"
        )
    payload = _copy(dict(payload))
    payload_revision_id = payload.get("revision", {}).get("revisionId")
    if revision_id is not None and payload_revision_id != revision_id:
        raise PairedCardMeasurementError(
            "paired_card_revision_invalid", f"Wisdom Card {card_id} revision binding drifted"
        )
    if require_current and row["current_revision_id"] != payload_revision_id:
        raise PairedCardMeasurementError(
            "paired_card_revision_stale",
            f"Wisdom Card {card_id} is not the current revision",
        )
    output_contract = payload.get("outputContract")
    problems = validate_card_output_contract(output_contract, card=payload)
    if problems:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid",
            f"Wisdom Card {card_id} output contract failed: {'; '.join(problems)}",
        )
    return payload, _digest_document(payload)


def _card_binding(card: Mapping[str, Any], payload_digest: str, role: str) -> dict[str, Any]:
    revision = card["revision"]
    contract = card["outputContract"]
    binding = {
        "schemaVersion": PAIRED_CARD_BINDING_SCHEMA_VERSION,
        "role": role,
        "cardId": card["cardId"],
        "cardName": card["name"],
        "cardRevisionId": revision["revisionId"],
        "cardRevisionNumber": int(revision["number"]),
        "cardRevisionPayloadDigest": payload_digest,
        "outputContractSchemaVersion": contract["schemaVersion"],
        "outputContractId": contract["contractId"],
        "outputContractVersion": contract["contractVersion"],
        "outputContractDigest": contract["contractDigest"],
        "outputContract": _copy(contract),
        "bindingDigest": "",
    }
    binding["bindingDigest"] = _sealed_digest(binding, "bindingDigest")
    return _validate_card_binding(binding)


def _validate_card_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "role",
            "cardId",
            "cardName",
            "cardRevisionId",
            "cardRevisionNumber",
            "cardRevisionPayloadDigest",
            "outputContractSchemaVersion",
            "outputContractId",
            "outputContractVersion",
            "outputContractDigest",
            "outputContract",
            "bindingDigest",
        },
        "cardBinding",
    )
    if item["schemaVersion"] != PAIRED_CARD_BINDING_SCHEMA_VERSION:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "cardBinding schema is unsupported", status=400
        )
    if item["role"] not in ("primary", "sentinel"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "cardBinding role is unsupported", status=400
        )
    for field in ("cardId", "cardRevisionId", "outputContractId"):
        item[field] = _identifier(item[field], f"cardBinding.{field}")
    item["cardName"] = _text(item["cardName"], "cardBinding.cardName", 500)
    if (
        isinstance(item["cardRevisionNumber"], bool)
        or not isinstance(item["cardRevisionNumber"], int)
        or item["cardRevisionNumber"] < 1
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            "cardBinding.cardRevisionNumber must be positive",
            status=400,
        )
    for field in ("cardRevisionPayloadDigest", "outputContractDigest", "bindingDigest"):
        item[field] = _digest(item[field], f"cardBinding.{field}")
    if (
        item["outputContractSchemaVersion"] != OUTPUT_CONTRACT_SCHEMA_VERSION
        or item["outputContractVersion"] != CURRENT_OUTPUT_CONTRACT_VERSION
    ):
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid",
            "paired measurement requires the current v0.2 Card output contract",
        )
    contract = item["outputContract"]
    problems = validate_card_output_contract(contract)
    if problems:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid",
            "sealed Card output contract failed: " + "; ".join(problems),
        )
    if (
        contract["cardId"] != item["cardId"]
        or contract["schemaVersion"] != item["outputContractSchemaVersion"]
        or contract["contractId"] != item["outputContractId"]
        or contract["contractVersion"] != item["outputContractVersion"]
        or contract["contractDigest"] != item["outputContractDigest"]
    ):
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid",
            "Card output contract does not match its exact revision binding",
        )
    if item["bindingDigest"] != _sealed_digest(item, "bindingDigest"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card revision binding digest drifted"
        )
    return item


def _validate_source_binding(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "versionRole",
            "manuscriptVersionId",
            "contentDigest",
            "scopeStartOffset",
            "scopeEndOffset",
            "excerptDigest",
            "evaluationUnitId",
            "bindingDigest",
        },
        "sourceBinding",
    )
    if item["schemaVersion"] != PAIRED_CARD_SOURCE_SCHEMA_VERSION:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "sourceBinding schema is unsupported", status=400
        )
    if item["versionRole"] not in ("baseline", "candidate"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "sourceBinding versionRole is unsupported", status=400
        )
    for field in ("manuscriptVersionId", "evaluationUnitId"):
        item[field] = _identifier(item[field], f"sourceBinding.{field}")
    for field in ("contentDigest", "excerptDigest", "bindingDigest"):
        item[field] = _digest(item[field], f"sourceBinding.{field}")
    for field in ("scopeStartOffset", "scopeEndOffset"):
        if isinstance(item[field], bool) or not isinstance(item[field], int) or item[field] < 0:
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid",
                f"sourceBinding.{field} must be nonnegative",
                status=400,
            )
    if item["scopeEndOffset"] <= item["scopeStartOffset"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card source scope must be non-empty", status=400
        )
    if item["bindingDigest"] != _sealed_digest(item, "bindingDigest"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "paired Card source binding drifted"
        )
    return item


def _source_binding(
    *,
    version_role: str,
    version: Mapping[str, Any],
    blind_mapping: Mapping[str, Any],
    measurement_id: str,
) -> dict[str, Any]:
    evaluation_unit_id = "paired-card-source-" + _digest_document(
        {
            "measurementId": measurement_id,
            "versionRole": version_role,
            "manuscriptVersionId": version["manuscriptVersionId"],
            "excerptDigest": blind_mapping["excerptDigest"],
        }
    )[:24]
    binding = {
        "schemaVersion": PAIRED_CARD_SOURCE_SCHEMA_VERSION,
        "versionRole": version_role,
        "manuscriptVersionId": version["manuscriptVersionId"],
        "contentDigest": version["contentDigest"],
        "scopeStartOffset": blind_mapping["startOffset"],
        "scopeEndOffset": blind_mapping["endOffset"],
        "excerptDigest": blind_mapping["excerptDigest"],
        "evaluationUnitId": evaluation_unit_id,
        "bindingDigest": "",
    }
    binding["bindingDigest"] = _sealed_digest(binding, "bindingDigest")
    return _validate_source_binding(binding)


def _validate_provider_verification(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(value, _VERIFICATION_FIELDS, "providerVerification")
    for field in ("providerId", "modelId", "probeId"):
        item[field] = _identifier(item[field], f"providerVerification.{field}")
    for field in ("providerVersion", "modelVersion"):
        item[field] = _concrete_version(item[field], f"providerVerification.{field}")
    for field in ("verifiedAt", "verificationExpiresAt"):
        item[field] = _timestamp(item[field], f"providerVerification.{field}")
    for field in ("canaryResponseDigest", "routeCanaryResponseDigest"):
        item[field] = _digest(item[field], f"providerVerification.{field}")
    if item["verifiedCapabilities"] != [
        "card-protocol-structured-result",
        "semantic-card-router-v2",
    ]:
        raise PairedCardMeasurementError(
            "paired_card_verification_invalid",
            "provider verification lacks the exact Card protocol capabilities",
        )
    adapter = _closed(item["adapter"], {"id", "version"}, "providerVerification.adapter")
    adapter["id"] = _identifier(adapter["id"], "providerVerification.adapter.id")
    adapter["version"] = _concrete_version(
        adapter["version"], "providerVerification.adapter.version"
    )
    item["adapter"] = adapter
    if not isinstance(item["testOnly"], bool) or not isinstance(item["productionEligible"], bool):
        raise PairedCardMeasurementError(
            "paired_card_verification_invalid", "provider eligibility flags must be boolean"
        )
    return item


def _policy_from_contracts(
    primary_contract: Mapping[str, Any],
    sentinel_contract: Mapping[str, Any],
    change_scale: str,
) -> dict[str, Any]:
    if change_scale not in ("micro", "local", "meso", "macro"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "changeScale is unsupported", status=400
        )
    primary = primary_contract["successTest"]
    sentinel = sentinel_contract["successTest"]
    fields = (
        "minimumQualityBandGain",
        "alternativePriorityPointReduction",
        "maximumUnapprovedSentinelRegression",
        "normalMinimumEvidenceConfidence",
        "macroMinimumEvidenceConfidence",
    )
    if any(primary[field] != sentinel[field] for field in fields):
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid",
            "Primary and Sentinel output-contract acceptance policies disagree",
        )
    threshold = (
        primary["macroMinimumEvidenceConfidence"]
        if change_scale == "macro"
        else primary["normalMinimumEvidenceConfidence"]
    )
    policy = {
        "schemaVersion": PAIRED_CARD_POLICY_SCHEMA_VERSION,
        "changeScale": change_scale,
        "minimumQualityBandGain": primary["minimumQualityBandGain"],
        "alternativePriorityPointReduction": primary[
            "alternativePriorityPointReduction"
        ],
        "maximumUnapprovedSentinelRegression": primary[
            "maximumUnapprovedSentinelRegression"
        ],
        "normalMinimumEvidenceConfidence": primary[
            "normalMinimumEvidenceConfidence"
        ],
        "macroMinimumEvidenceConfidence": primary[
            "macroMinimumEvidenceConfidence"
        ],
        "minimumEvidenceConfidenceApplied": threshold,
        "source": "exact-primary-and-sentinel-wisdom-card-output-contracts-v0.2",
        "policyDigest": "",
    }
    policy["policyDigest"] = _sealed_digest(policy, "policyDigest")
    return _validate_policy(policy)


def _validate_policy(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "changeScale",
            "minimumQualityBandGain",
            "alternativePriorityPointReduction",
            "maximumUnapprovedSentinelRegression",
            "normalMinimumEvidenceConfidence",
            "macroMinimumEvidenceConfidence",
            "minimumEvidenceConfidenceApplied",
            "source",
            "policyDigest",
        },
        "pairedCardPolicy",
    )
    if item["schemaVersion"] != PAIRED_CARD_POLICY_SCHEMA_VERSION:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card policy schema is unsupported", status=400
        )
    if item["changeScale"] not in ("micro", "local", "meso", "macro"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card policy scale is unsupported", status=400
        )
    if item["minimumQualityBandGain"] != 1 or item["alternativePriorityPointReduction"] != 20:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid", "Primary Card acceptance policy drifted"
        )
    if item["maximumUnapprovedSentinelRegression"] != 0.5:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid", "Sentinel Card tolerance policy drifted"
        )
    for field, expected in (
        ("normalMinimumEvidenceConfidence", 0.65),
        ("macroMinimumEvidenceConfidence", 0.75),
    ):
        item[field] = _number(item[field], f"pairedCardPolicy.{field}", 0, 1)
        if item[field] != expected:
            raise PairedCardMeasurementError(
                "paired_card_output_contract_invalid", "Card confidence policy drifted"
            )
    applied = (
        item["macroMinimumEvidenceConfidence"]
        if item["changeScale"] == "macro"
        else item["normalMinimumEvidenceConfidence"]
    )
    if item["minimumEvidenceConfidenceApplied"] != applied:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid", "applied Card confidence threshold drifted"
        )
    if item["source"] != "exact-primary-and-sentinel-wisdom-card-output-contracts-v0.2":
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid", "Card policy source attribution drifted"
        )
    item["policyDigest"] = _digest(item["policyDigest"], "pairedCardPolicy.policyDigest")
    if item["policyDigest"] != _sealed_digest(item, "policyDigest"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "paired Card policy digest drifted"
        )
    return item


def _comparison(
    role: str,
    baseline_run: Mapping[str, Any],
    candidate_run: Mapping[str, Any],
    policy: Mapping[str, Any],
    protected_invariants: Sequence[str],
) -> dict[str, Any]:
    baseline_score = int(baseline_run["anchoredScore"]["value"])
    candidate_score = int(candidate_run["anchoredScore"]["value"])
    score_delta = candidate_score - baseline_score
    quality_band_gain = score_delta / 2
    baseline_priority = int(baseline_run["priorityScore"])
    candidate_priority = int(candidate_run["priorityScore"])
    priority_reduction = baseline_priority - candidate_priority
    minimum_confidence = min(
        float(baseline_run["confidence"]), float(candidate_run["confidence"])
    )
    candidate_guardrails_pass = all(
        check["status"] == "pass" for check in candidate_run["guardrailChecks"]
    )
    invariant_set = set(protected_invariants)
    preserve_values = list(candidate_run["preserve"])
    preserve_evidence_bound = bool(preserve_values) and all(
        item in invariant_set for item in preserve_values
    )
    confidence_pass = minimum_confidence >= float(
        policy["minimumEvidenceConfidenceApplied"]
    )
    target_band_reached = candidate_score == 4
    failures: list[str] = []
    if not confidence_pass:
        failures.append("evidence-confidence-below-output-contract-threshold")
    if not candidate_guardrails_pass:
        failures.append("candidate-card-guardrail-risk")
    if not preserve_evidence_bound:
        failures.append("candidate-preserve-note-not-bound-to-declared-invariant")

    if role == "primary":
        improved = quality_band_gain >= float(policy["minimumQualityBandGain"])
        held_target = baseline_score == 4 and candidate_score == 4
        priority_reduced = priority_reduction >= int(
            policy["alternativePriorityPointReduction"]
        )
        if improved:
            outcome = "quality-band-improved"
        elif held_target:
            outcome = "quality-four-band-held"
        elif priority_reduced:
            outcome = "priority-reduced"
        else:
            outcome = "prioritized-repair"
            failures.append("primary-card-did-not-improve-a-band-or-reduce-priority")
        passed = (improved or held_target or priority_reduced) and not failures
        if not passed:
            outcome = "prioritized-repair"
    else:
        tolerance = float(policy["maximumUnapprovedSentinelRegression"])
        within_tolerance = score_delta >= -tolerance
        if not within_tolerance:
            failures.append("sentinel-card-regression-exceeds-output-contract-tolerance")
        passed = within_tolerance and not failures
        outcome = "within-tolerance" if passed else "sentinel-repair-prioritized"

    comparison = {
        "schemaVersion": PAIRED_CARD_COMPARISON_SCHEMA_VERSION,
        "role": role,
        "baselineAnchoredScore": baseline_score,
        "candidateAnchoredScore": candidate_score,
        "scoreDelta": score_delta,
        "qualityBandGain": quality_band_gain,
        "baselinePriorityScore": baseline_priority,
        "candidatePriorityScore": candidate_priority,
        "priorityReduction": priority_reduction,
        "minimumConfidence": round(minimum_confidence, 6),
        "requiredConfidence": policy["minimumEvidenceConfidenceApplied"],
        "targetQualityBandReached": target_band_reached,
        "candidateGuardrailsPass": candidate_guardrails_pass,
        "preserveEvidenceBound": preserve_evidence_bound,
        "policyOutcome": outcome,
        "passed": passed,
        "failedReasons": sorted(set(failures)),
        "repair": {
            "required": not passed,
            "priorityScore": candidate_priority,
            "oneBoundedAction": candidate_run["oneBoundedAction"],
            "successCriterion": candidate_run["successTest"]["criterion"],
        },
        "comparisonDigest": "",
    }
    comparison["comparisonDigest"] = _sealed_digest(
        comparison, "comparisonDigest"
    )
    return _validate_comparison(comparison)


def _validate_comparison(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "role",
            "baselineAnchoredScore",
            "candidateAnchoredScore",
            "scoreDelta",
            "qualityBandGain",
            "baselinePriorityScore",
            "candidatePriorityScore",
            "priorityReduction",
            "minimumConfidence",
            "requiredConfidence",
            "targetQualityBandReached",
            "candidateGuardrailsPass",
            "preserveEvidenceBound",
            "policyOutcome",
            "passed",
            "failedReasons",
            "repair",
            "comparisonDigest",
        },
        "cardComparison",
    )
    if item["schemaVersion"] != PAIRED_CARD_COMPARISON_SCHEMA_VERSION:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "Card comparison schema is unsupported", status=400
        )
    if item["role"] not in ("primary", "sentinel"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "Card comparison role is unsupported", status=400
        )
    for field in ("baselineAnchoredScore", "candidateAnchoredScore"):
        if isinstance(item[field], bool) or item[field] not in (0, 2, 4):
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid", f"cardComparison.{field} is invalid", status=400
            )
    if item["scoreDelta"] != item["candidateAnchoredScore"] - item["baselineAnchoredScore"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card score delta drifted"
        )
    if item["qualityBandGain"] != item["scoreDelta"] / 2:
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card quality-band gain drifted"
        )
    for field in ("baselinePriorityScore", "candidatePriorityScore"):
        if (
            isinstance(item[field], bool)
            or not isinstance(item[field], int)
            or not 0 <= item[field] <= 100
        ):
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid", f"cardComparison.{field} is invalid", status=400
            )
    if item["priorityReduction"] != item["baselinePriorityScore"] - item["candidatePriorityScore"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card priority reduction drifted"
        )
    for field in ("minimumConfidence", "requiredConfidence"):
        item[field] = _number(item[field], f"cardComparison.{field}", 0, 1)
    for field in (
        "targetQualityBandReached",
        "candidateGuardrailsPass",
        "preserveEvidenceBound",
        "passed",
    ):
        if not isinstance(item[field], bool):
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid", f"cardComparison.{field} must be boolean", status=400
            )
    allowed_outcomes = (
        {"quality-band-improved", "quality-four-band-held", "priority-reduced", "prioritized-repair"}
        if item["role"] == "primary"
        else {"within-tolerance", "sentinel-repair-prioritized"}
    )
    if item["policyOutcome"] not in allowed_outcomes:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "Card comparison policy outcome is invalid", status=400
        )
    if (
        not isinstance(item["failedReasons"], list)
        or item["failedReasons"] != sorted(set(item["failedReasons"]))
        or any(not isinstance(reason, str) or not reason for reason in item["failedReasons"])
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "Card comparison failures must be ordered and unique", status=400
        )
    repair = _closed(
        item["repair"],
        {"required", "priorityScore", "oneBoundedAction", "successCriterion"},
        "cardComparison.repair",
    )
    if repair["required"] is not (not item["passed"]):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card repair requirement drifted"
        )
    if repair["priorityScore"] != item["candidatePriorityScore"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card repair priority drifted"
        )
    repair["oneBoundedAction"] = _text(
        repair["oneBoundedAction"], "cardComparison.repair.oneBoundedAction"
    )
    repair["successCriterion"] = _text(
        repair["successCriterion"], "cardComparison.repair.successCriterion"
    )
    item["repair"] = repair
    item["comparisonDigest"] = _digest(
        item["comparisonDigest"], "cardComparison.comparisonDigest"
    )
    if item["comparisonDigest"] != _sealed_digest(item, "comparisonDigest"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "Card comparison digest drifted"
        )
    return item


def _validate_pair(value: Mapping[str, Any], role: str) -> dict[str, Any]:
    item = _closed(
        value,
        {"role", "cardBinding", "baselineRun", "candidateRun", "comparison"},
        f"cardPairs.{role}",
    )
    if item["role"] != role:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", f"cardPairs.{role}.role drifted", status=400
        )
    binding = _validate_card_binding(item["cardBinding"])
    if binding["role"] != role:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", f"cardPairs.{role} Card role drifted", status=400
        )
    try:
        baseline = validate_card_protocol_run(item["baselineRun"])
        candidate = validate_card_protocol_run(item["candidateRun"])
    except CardProtocolError as error:
        raise PairedCardMeasurementError(
            "paired_card_protocol_run_invalid", str(error), status=400
        ) from error
    for run in (baseline, candidate):
        if (
            run["role"] != role
            or run["cardId"] != binding["cardId"]
            or run["cardRevisionId"] != binding["cardRevisionId"]
            or run["protocolSnapshot"]["cardRevisionNumber"]
            != binding["cardRevisionNumber"]
            or run["protocolSnapshot"]["cardName"] != binding["cardName"]
        ):
            raise PairedCardMeasurementError(
                "paired_card_revision_invalid",
                f"{role} Card protocol run does not match its exact revision binding",
            )
    comparison = _validate_comparison(item["comparison"])
    if comparison["role"] != role:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", f"{role} comparison role drifted", status=400
        )
    item.update(
        {
            "cardBinding": binding,
            "baselineRun": baseline,
            "candidateRun": candidate,
            "comparison": comparison,
        }
    )
    return item


def validate_paired_card_measurement(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "measurementId",
            "projectId",
            "branchId",
            "branchDiffId",
            "branchDiffRecordDigest",
            "revisionProposalBindingDigest",
            "blindSessionId",
            "blindSealDigest",
            "blindBindingDigest",
            "scopeLabel",
            "sources",
            "constitutionSnapshotDigest",
            "protectedInvariants",
            "protectedInvariantsDigest",
            "cardPairs",
            "providerVerification",
            "providerVerificationDigest",
            "policy",
            "executor",
            "authority",
            "truthBoundary",
            "executedAt",
            "recordDigest",
        },
        "pairedCardMeasurement",
    )
    if item["schemaVersion"] != PAIRED_CARD_MEASUREMENT_SCHEMA_VERSION:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card measurement schema is unsupported", status=400
        )
    for field in (
        "measurementId",
        "projectId",
        "branchId",
        "branchDiffId",
        "blindSessionId",
    ):
        item[field] = _identifier(item[field], f"pairedCardMeasurement.{field}")
    for field in (
        "branchDiffRecordDigest",
        "revisionProposalBindingDigest",
        "blindSealDigest",
        "blindBindingDigest",
        "constitutionSnapshotDigest",
        "protectedInvariantsDigest",
        "providerVerificationDigest",
        "recordDigest",
    ):
        item[field] = _digest(item[field], f"pairedCardMeasurement.{field}")
    item["scopeLabel"] = _text(item["scopeLabel"], "pairedCardMeasurement.scopeLabel", 1_000)
    sources = _closed(item["sources"], {"baseline", "candidate"}, "pairedCardMeasurement.sources")
    sources = {
        role: _validate_source_binding(sources[role])
        for role in ("baseline", "candidate")
    }
    if any(sources[role]["versionRole"] != role for role in sources):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card source roles are inverted", status=400
        )
    if sources["baseline"]["manuscriptVersionId"] == sources["candidate"]["manuscriptVersionId"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid", "paired Card sources must be distinct versions", status=400
        )
    if (
        not isinstance(item["protectedInvariants"], list)
        or not item["protectedInvariants"]
        or len(item["protectedInvariants"]) > 2_000
        or any(not isinstance(value, str) or not value.strip() for value in item["protectedInvariants"])
        or len(set(item["protectedInvariants"])) != len(item["protectedInvariants"])
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            "paired Card protected invariants must be a bounded unique non-empty list",
            status=400,
        )
    if item["protectedInvariantsDigest"] != _digest_document(
        {"items": item["protectedInvariants"]}
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "protected-invariant digest drifted"
        )
    pairs = _closed(item["cardPairs"], {"primary", "sentinel"}, "pairedCardMeasurement.cardPairs")
    pairs = {role: _validate_pair(pairs[role], role) for role in ("primary", "sentinel")}
    if pairs["primary"]["cardBinding"]["cardId"] == pairs["sentinel"]["cardBinding"]["cardId"]:
        raise PairedCardMeasurementError(
            "paired_card_measurement_invalid",
            "Primary and Sentinel must be distinct exact Card revisions",
            status=400,
        )
    verification = _validate_provider_verification(item["providerVerification"])
    if item["providerVerificationDigest"] != _digest_document(verification):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "provider verification digest drifted"
        )
    policy = _validate_policy(item["policy"])
    expected_policy = _policy_from_contracts(
        pairs["primary"]["cardBinding"]["outputContract"],
        pairs["sentinel"]["cardBinding"]["outputContract"],
        policy["changeScale"],
    )
    if expected_policy != policy:
        raise PairedCardMeasurementError(
            "paired_card_output_contract_invalid", "paired Card policy does not replay from output contracts"
        )
    for role in ("primary", "sentinel"):
        pair = pairs[role]
        for version_role in ("baseline", "candidate"):
            run = pair[f"{version_role}Run"]
            source = sources[version_role]
            if (
                run["analysisRunId"] != item["measurementId"]
                or run["manuscriptVersionId"] != source["manuscriptVersionId"]
                or run["evaluationUnitId"] != source["evaluationUnitId"]
                or run["sourceValidation"]["projectId"] != item["projectId"]
                or run["sourceValidation"]["manuscriptVersionId"]
                != source["manuscriptVersionId"]
                or run["sourceValidation"]["evaluationUnitId"]
                != source["evaluationUnitId"]
                or run["sourceValidation"]["acceptedHeadDigest"]
                != sources["baseline"]["contentDigest"]
                or run["sourceValidation"]["evaluationUnitDigest"]
                != source["excerptDigest"]
                or run["providerProvenance"]["verification"] != verification
            ):
                raise PairedCardMeasurementError(
                    "paired_card_measurement_binding_mismatch",
                    f"{role} {version_role} run drifted from exact paired source or provider verification",
                )
            if (
                not run["preserve"]
                or any(
                    invariant not in item["protectedInvariants"]
                    for invariant in run["preserve"]
                )
            ):
                raise PairedCardMeasurementError(
                    "paired_card_preserve_unbound",
                    f"{role} {version_role} preserve evidence is not bound to the exact constitution invariants",
                )
        expected_comparison = _comparison(
            role,
            pair["baselineRun"],
            pair["candidateRun"],
            policy,
            item["protectedInvariants"],
        )
        if pair["comparison"] != expected_comparison:
            raise PairedCardMeasurementError(
                "paired_card_measurement_digest_mismatch", f"{role} Card comparison drifted"
            )
    executor = _closed(
        item["executor"],
        {
            "executorId",
            "capabilityId",
            "version",
            "candidateCapable",
            "acceptedHeadOnly",
        },
        "pairedCardMeasurement.executor",
    )
    if executor != {
        "executorId": PAIRED_CARD_EXECUTOR_ID,
        "capabilityId": PAIRED_CARD_CAPABILITY_ID,
        "version": PAIRED_CARD_EXECUTOR_VERSION,
        "candidateCapable": True,
        "acceptedHeadOnly": False,
    }:
        raise PairedCardMeasurementError(
            "paired_card_candidate_reasoning_unavailable",
            "measurement does not prove the candidate-capable paired Card executor",
        )
    item["executor"] = executor
    if item["authority"] != PAIRED_CARD_AUTHORITY:
        raise PairedCardMeasurementError(
            "paired_card_measurement_authority_forbidden", "paired Card authority boundary drifted", status=403
        )
    if item["truthBoundary"] != PAIRED_CARD_TRUTH_BOUNDARY:
        raise PairedCardMeasurementError(
            "paired_card_measurement_truth_overclaim", "paired Card truth boundary drifted", status=400
        )
    item["executedAt"] = _timestamp(item["executedAt"], "pairedCardMeasurement.executedAt")
    item.update(
        {
            "sources": sources,
            "cardPairs": pairs,
            "providerVerification": verification,
            "policy": policy,
        }
    )
    if item["recordDigest"] != _sealed_digest(item, "recordDigest"):
        raise PairedCardMeasurementError(
            "paired_card_measurement_digest_mismatch", "paired Card measurement record digest drifted"
        )
    return item


def verify_paired_card_measurement_history(
    db: Database,
    measurement: Mapping[str, Any],
    *,
    revision_proposal_binding: Mapping[str, Any],
    blind_binding: Mapping[str, Any],
    versions: Mapping[str, Mapping[str, Any]],
    constitution_snapshot: Mapping[str, Any],
    contents: Mapping[str, str],
) -> dict[str, Any]:
    item = validate_paired_card_measurement(measurement)
    if (
        item["projectId"] != revision_proposal_binding["projectId"]
        or item["branchId"] != revision_proposal_binding["branchId"]
        or item["branchDiffId"] != revision_proposal_binding["diffId"]
        or item["branchDiffRecordDigest"] != revision_proposal_binding["diffRecordDigest"]
        or item["revisionProposalBindingDigest"]
        != revision_proposal_binding["bindingDigest"]
        or item["blindSessionId"] != blind_binding["sessionId"]
        or item["blindSealDigest"] != blind_binding["sealDigest"]
        or item["blindBindingDigest"] != blind_binding["bindingDigest"]
        or item["scopeLabel"] != blind_binding["scopeLabel"]
        or item["constitutionSnapshotDigest"] != constitution_snapshot["snapshotDigest"]
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_binding_mismatch",
            "paired Card measurement does not bind the exact BranchDiff, blind seal, and constitution snapshot",
        )
    invariants = protected_invariants_from_constitution(constitution_snapshot)
    if (
        item["protectedInvariants"] != invariants
        or item["protectedInvariantsDigest"] != _digest_document({"items": invariants})
    ):
        raise PairedCardMeasurementError(
            "paired_card_measurement_binding_mismatch",
            "paired Card protected invariants drifted from the exact constitution snapshot",
        )
    for version_role in ("baseline", "candidate"):
        source = item["sources"][version_role]
        blind = blind_binding[version_role]
        version = versions[version_role]
        content = contents[version_role]
        excerpt = content[source["scopeStartOffset"] : source["scopeEndOffset"]]
        if (
            source["manuscriptVersionId"] != version["manuscriptVersionId"]
            or source["contentDigest"] != version["contentDigest"]
            or source["manuscriptVersionId"] != blind["manuscriptVersionId"]
            or source["contentDigest"] != blind["contentDigest"]
            or source["scopeStartOffset"] != blind["startOffset"]
            or source["scopeEndOffset"] != blind["endOffset"]
            or source["excerptDigest"] != blind["excerptDigest"]
            or digest_text(content) != source["contentDigest"]
            or digest_text(excerpt) != source["excerptDigest"]
        ):
            raise PairedCardMeasurementError(
                "paired_card_measurement_source_drift",
                f"paired Card {version_role} source no longer matches exact immutable content",
            )
        for role in ("primary", "sentinel"):
            run = item["cardPairs"][role][f"{version_role}Run"]
            for anchor in list(run["evidence"]) + list(run["counterevidence"]):
                if excerpt[anchor["startOffset"] : anchor["endOffset"]] != anchor["quote"]:
                    raise PairedCardMeasurementError(
                        "paired_card_measurement_source_drift",
                        f"{role} {version_role} Card evidence no longer matches exact source offsets",
                    )
    for role in ("primary", "sentinel"):
        binding = item["cardPairs"][role]["cardBinding"]
        payload, payload_digest = _load_card_revision(
            db,
            binding["cardId"],
            revision_id=binding["cardRevisionId"],
            require_current=False,
        )
        if (
            payload_digest != binding["cardRevisionPayloadDigest"]
            or payload["revision"]["number"] != binding["cardRevisionNumber"]
            or payload["name"] != binding["cardName"]
            or payload["outputContract"] != binding["outputContract"]
        ):
            raise PairedCardMeasurementError(
                "paired_card_revision_invalid", f"historical {role} Card revision binding drifted"
            )
    return item


class PairedCardMeasurementExecutor:
    """Read-only candidate-capable coordinator for four exact Card runs.

    The executor invokes a currently verified provider, but it writes no Studio
    record. The acceptance evaluation later embeds the sealed measurement in its
    append-only request and evaluation rows.
    """

    def __init__(
        self,
        db: Database,
        providers: ProviderRegistry,
        *,
        allow_test: bool = False,
    ):
        self.db = db
        self.providers = providers
        self.allow_test = allow_test

    @staticmethod
    def _card_request(card: Mapping[str, Any], role: str) -> dict[str, Any]:
        anchors = card.get("evaluation", {}).get("scoreAnchors", {})
        if set(anchors) != {"0", "2", "4"} or any(not anchors[key] for key in ("0", "2", "4")):
            raise PairedCardMeasurementError(
                "paired_card_revision_invalid", "Card revision lacks complete literal 0/2/4 anchors"
            )
        return {
            "cardId": card["cardId"],
            "cardRevisionId": card["revision"]["revisionId"],
            "role": role,
            "claim": card["claim"],
            "activationWhen": card["activation"]["when"],
            "evaluationProtocol": card["evaluation"]["protocol"],
            "evidenceToExtract": list(card["evaluation"]["evidenceToExtract"]),
            "scoreAnchors": dict(anchors),
            "compareAgainst": card["evaluation"]["compareAgainst"],
            "boundedAdvice": card["advice"]["pattern"],
            "successTest": card["advice"]["successTest"],
            "guardrails": list(card["guardrails"]),
        }

    def _execute_run(
        self,
        *,
        measurement_id: str,
        project_id: str,
        source: Mapping[str, Any],
        excerpt: str,
        accepted_head_digest: str,
        card: Mapping[str, Any],
        role: str,
        protected_invariants: Sequence[str],
        selection: Mapping[str, Any],
        requester_actor_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if len(excerpt) > MAX_EVALUATION_UNIT_CHARS:
            raise PairedCardMeasurementError(
                "paired_card_scope_too_large",
                f"paired Card source exceeds {MAX_EVALUATION_UNIT_CHARS:,} characters",
                status=413,
            )
        context_packet = {
            "schemaVersion": "hapa.writing-context-packet.v1",
            "projectId": project_id,
            "manuscriptVersionId": source["manuscriptVersionId"],
            "evaluationUnitId": source["evaluationUnitId"],
            "unitType": "bounded-branch-diff-scope",
            "developmentStage": "acceptance-evaluation",
            "writing": excerpt,
            "writingDigest": source["excerptDigest"],
            "intentStatement": (
                "Independently measure this exact immutable source through the selected Card; do not mutate prose."
            ),
            "protectedInvariants": list(protected_invariants),
            "changeBudget": "none-measurement-only",
            "truthLabels": [
                "source-text",
                "provider-model-hypothesis",
                "paired-card-measurement",
                "proposal-only",
            ],
        }
        card_request = self._card_request(card, role)
        binding_seed = {
            "nodeId": "hapa-wisdom-studio",
            "subjectId": CARD_EXECUTOR_ID,
            "capability": "wisdom.card-protocol.execute",
            "version": CARD_PROTOCOL_VERSION,
        }
        registry_binding = {
            "nodeId": "hapa-wisdom-studio",
            "eventSequence": int(
                self.db.connection.execute("SELECT COALESCE(MAX(sequence),0) FROM events").fetchone()[0]
            ),
            "recordDigest": _digest_document(binding_seed),
            "capability": {
                "id": "wisdom.card-protocol.execute",
                "version": CARD_PROTOCOL_VERSION,
            },
        }
        request = build_provider_request(
            mode="evaluate",
            context_packet=context_packet,
            card=card_request,
            registry_agent_id=CARD_EXECUTOR_ID,
            role=f"{role}-card-protocol-executor",
            executor_profile_id=(
                f"provider:{selection['providerId']}:{selection['modelId']}"
            ),
            registry_binding=registry_binding,
            accepted_head_digest=accepted_head_digest,
            prompt_template={
                "id": "wisdom-card-protocol",
                "version": CARD_PROTOCOL_VERSION,
                "digest": digest_text(PROMPT_TEMPLATE_TEXT),
            },
            tool_policy={
                "id": "wisdom-card-proposal-only-no-tools",
                "version": CARD_PROTOCOL_VERSION,
                "digest": digest_text(TOOL_POLICY_TEXT),
            },
            requester_actor_id=requester_actor_id,
            allowed_tools=[],
            invocation_id=new_id("paired-card-invocation"),
        )
        try:
            invocation = self.providers.invoke(
                selection["providerId"], request, model_id=selection["modelId"]
            )
            current = self.providers.assert_invocation_matches_verification(
                selection,
                invocation["providerResponse"]["executionProvenance"],
                allow_test=self.allow_test,
            )
        except ProviderRuntimeError as error:
            raise PairedCardMeasurementError(
                "paired_card_candidate_reasoning_unavailable",
                f"candidate-capable Card reasoning failed closed: {error}",
                status=error.status,
            ) from error
        if current != selection:
            raise PairedCardMeasurementError(
                "paired_card_verification_drift",
                "provider verification changed during paired Card execution",
            )
        response = invocation["providerResponse"]
        result = response["result"]
        if (
            not result["preserve"]
            or any(value not in protected_invariants for value in result["preserve"])
        ):
            raise PairedCardMeasurementError(
                "paired_card_preserve_unbound",
                "provider preserve evidence must name only exact declared project invariants",
            )
        score = dict(result["score"])
        impact = 3 if role == "primary" else 2
        priority = round(
            100
            * (1 if result["applicable"] else 0)
            * ((4 - score["value"]) / 4)
            * (impact / 5)
            * result["confidence"]
        )
        sealed_at = utc_now()
        protocol_snapshot = {
            **card_request,
            "cardName": card["name"],
            "cardRevisionNumber": card["revision"]["number"],
        }
        provider_provenance = {
            "contractVersion": CONTRACT_VERSION,
            "responseSchemaVersion": RESPONSE_SCHEMA_VERSION,
            "invocationId": response["invocationId"],
            "identity": _copy(response["identity"]),
            "baseState": _copy(response["baseState"]),
            "executionProvenance": _copy(response["executionProvenance"]),
            "verification": _copy(current),
        }
        anchors = list(result["evidence"]) + list(result["counterevidence"])
        record: dict[str, Any] = {
            "schemaVersion": CARD_PROTOCOL_SCHEMA_VERSION,
            "protocolRunId": new_id("paired-card-run"),
            "analysisRunId": measurement_id,
            "cardId": card["cardId"],
            "cardRevisionId": card["revision"]["revisionId"],
            "role": role,
            "evaluationUnitId": source["evaluationUnitId"],
            "manuscriptVersionId": source["manuscriptVersionId"],
            "protocolSnapshot": protocol_snapshot,
            "applicable": result["applicable"],
            "applicabilityRationale": result["applicabilityRationale"],
            "evidence": _copy(result["evidence"]),
            "counterevidence": _copy(result["counterevidence"]),
            "anchoredScore": score,
            "confidence": result["confidence"],
            "diagnosis": result["diagnosis"],
            "alternativeExplanations": list(result["alternativeExplanations"]),
            "action": _copy(result["action"]),
            "oneBoundedAction": result["action"]["summary"],
            "preserve": list(result["preserve"]),
            "preserveNote": result["preserveNote"],
            "successTest": _copy(result["successTest"]),
            "guardrailChecks": _copy(result["guardrailChecks"]),
            "priorityScore": max(0, min(100, priority)),
            "advocateId": CARD_EXECUTOR_ID,
            "participantType": "provider-model",
            "avatarParticipation": "not-invoked",
            "providerId": response["executionProvenance"]["providerId"],
            "modelId": response["executionProvenance"]["modelId"],
            "providerProvenance": provider_provenance,
            "providerResponseDigest": invocation["responseDigest"],
            "configurationDigest": invocation["configurationDigest"],
            "sourceValidation": {
                "status": "verified-exact-source",
                "projectId": project_id,
                "manuscriptVersionId": source["manuscriptVersionId"],
                "evaluationUnitId": source["evaluationUnitId"],
                "acceptedHeadDigest": accepted_head_digest,
                "evaluationUnitDigest": source["excerptDigest"],
                "anchorCount": len(anchors),
                "evidenceCount": len(result["evidence"]),
                "counterevidenceCount": len(result["counterevidence"]),
            },
            "truthStatus": invocation["truthStatus"],
            "truthBoundary": CARD_PROTOCOL_TRUTH_BOUNDARY,
            "sealedAt": sealed_at,
            "recordDigest": "",
        }
        record["recordDigest"] = _sealed_digest(record, "recordDigest")
        try:
            return validate_card_protocol_run(record), current
        except CardProtocolError as error:
            raise PairedCardMeasurementError(
                "paired_card_protocol_run_invalid", str(error), status=400
            ) from error

    def execute(
        self,
        *,
        revision_proposal_binding: Mapping[str, Any],
        blind_binding: Mapping[str, Any],
        versions: Mapping[str, Mapping[str, Any]],
        contents: Mapping[str, str],
        constitution_snapshot: Mapping[str, Any],
        primary_card_id: str,
        sentinel_card_id: str,
        change_scale: str,
        requester_actor_id: str,
        measurement_id: str | None = None,
    ) -> dict[str, Any]:
        if primary_card_id == sentinel_card_id:
            raise PairedCardMeasurementError(
                "paired_card_measurement_invalid",
                "Primary and Sentinel must be distinct explicit Cards",
                status=400,
            )
        try:
            selection = self.providers.verified_selection(allow_test=self.allow_test)
        except ProviderRuntimeError as error:
            raise PairedCardMeasurementError(
                "paired_card_candidate_reasoning_unavailable",
                f"current candidate-capable Card verification is unavailable: {error}",
                status=error.status,
            ) from error
        primary_card, primary_payload_digest = _load_card_revision(
            self.db, primary_card_id, revision_id=None, require_current=True
        )
        sentinel_card, sentinel_payload_digest = _load_card_revision(
            self.db, sentinel_card_id, revision_id=None, require_current=True
        )
        measurement_id = _identifier(
            measurement_id or new_id("paired-card-measurement"), "measurementId"
        )
        sources = {
            role: _source_binding(
                version_role=role,
                version=versions[role],
                blind_mapping=blind_binding[role],
                measurement_id=measurement_id,
            )
            for role in ("baseline", "candidate")
        }
        excerpts: dict[str, str] = {}
        for role in ("baseline", "candidate"):
            content = contents[role]
            source = sources[role]
            if digest_text(content) != source["contentDigest"]:
                raise PairedCardMeasurementError(
                    "paired_card_measurement_source_drift",
                    f"{role} content digest drifted before paired Card execution",
                )
            excerpt = content[source["scopeStartOffset"] : source["scopeEndOffset"]]
            if digest_text(excerpt) != source["excerptDigest"]:
                raise PairedCardMeasurementError(
                    "paired_card_measurement_source_drift",
                    f"{role} exact blind excerpt drifted before paired Card execution",
                )
            excerpts[role] = excerpt
        invariants = protected_invariants_from_constitution(constitution_snapshot)
        cards = {"primary": primary_card, "sentinel": sentinel_card}
        card_bindings = {
            "primary": _card_binding(primary_card, primary_payload_digest, "primary"),
            "sentinel": _card_binding(
                sentinel_card, sentinel_payload_digest, "sentinel"
            ),
        }
        policy = _policy_from_contracts(
            card_bindings["primary"]["outputContract"],
            card_bindings["sentinel"]["outputContract"],
            change_scale,
        )
        runs: dict[str, dict[str, dict[str, Any]]] = {
            "primary": {},
            "sentinel": {},
        }
        for card_role in ("primary", "sentinel"):
            for version_role in ("baseline", "candidate"):
                run, current = self._execute_run(
                    measurement_id=measurement_id,
                    project_id=revision_proposal_binding["projectId"],
                    source=sources[version_role],
                    excerpt=excerpts[version_role],
                    accepted_head_digest=revision_proposal_binding[
                        "acceptedHeadDigest"
                    ],
                    card=cards[card_role],
                    role=card_role,
                    protected_invariants=invariants,
                    selection=selection,
                    requester_actor_id=requester_actor_id,
                )
                if current != selection:
                    raise PairedCardMeasurementError(
                        "paired_card_verification_drift",
                        "provider verification changed across paired Card invocations",
                    )
                runs[card_role][version_role] = run
        # Re-read all mutable readiness/head/Card facts after the fourth
        # invocation. The append path repeats these checks under its write lock.
        try:
            current = self.providers.verified_selection(allow_test=self.allow_test)
        except ProviderRuntimeError as error:
            raise PairedCardMeasurementError(
                "paired_card_candidate_reasoning_unavailable",
                f"current provider verification disappeared after paired Card execution: {error}",
                status=error.status,
            ) from error
        if current != selection:
            raise PairedCardMeasurementError(
                "paired_card_verification_drift",
                "provider verification changed after paired Card execution",
            )
        for role, card_id in (
            ("primary", primary_card_id),
            ("sentinel", sentinel_card_id),
        ):
            current_card, current_digest = _load_card_revision(
                self.db, card_id, revision_id=None, require_current=True
            )
            if (
                current_card["revision"]["revisionId"]
                != card_bindings[role]["cardRevisionId"]
                or current_digest != card_bindings[role]["cardRevisionPayloadDigest"]
            ):
                raise PairedCardMeasurementError(
                    "paired_card_revision_stale",
                    f"{role} Card revision changed during paired execution",
                )
        head = self.db.one(
            """SELECT p.current_manuscript_version_id,m.content_digest
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id
               WHERE p.id=?""",
            (revision_proposal_binding["projectId"],),
        )
        candidate = self.db.one(
            "SELECT accepted FROM manuscript_versions WHERE id=? AND project_id=?",
            (
                revision_proposal_binding["candidateVersionId"],
                revision_proposal_binding["projectId"],
            ),
        )
        if (
            head is None
            or head["current_manuscript_version_id"]
            != revision_proposal_binding["acceptedHeadVersionId"]
            or head["content_digest"]
            != revision_proposal_binding["acceptedHeadDigest"]
            or candidate is None
            or bool(candidate["accepted"])
        ):
            raise PairedCardMeasurementError(
                "paired_card_measurement_source_drift",
                "accepted baseline or inert candidate changed during paired Card execution",
            )
        pairs = {
            role: {
                "role": role,
                "cardBinding": card_bindings[role],
                "baselineRun": runs[role]["baseline"],
                "candidateRun": runs[role]["candidate"],
                "comparison": _comparison(
                    role,
                    runs[role]["baseline"],
                    runs[role]["candidate"],
                    policy,
                    invariants,
                ),
            }
            for role in ("primary", "sentinel")
        }
        record = {
            "schemaVersion": PAIRED_CARD_MEASUREMENT_SCHEMA_VERSION,
            "measurementId": measurement_id,
            "projectId": revision_proposal_binding["projectId"],
            "branchId": revision_proposal_binding["branchId"],
            "branchDiffId": revision_proposal_binding["diffId"],
            "branchDiffRecordDigest": revision_proposal_binding[
                "diffRecordDigest"
            ],
            "revisionProposalBindingDigest": revision_proposal_binding[
                "bindingDigest"
            ],
            "blindSessionId": blind_binding["sessionId"],
            "blindSealDigest": blind_binding["sealDigest"],
            "blindBindingDigest": blind_binding["bindingDigest"],
            "scopeLabel": blind_binding["scopeLabel"],
            "sources": sources,
            "constitutionSnapshotDigest": constitution_snapshot["snapshotDigest"],
            "protectedInvariants": invariants,
            "protectedInvariantsDigest": _digest_document({"items": invariants}),
            "cardPairs": pairs,
            "providerVerification": _copy(selection),
            "providerVerificationDigest": _digest_document(selection),
            "policy": policy,
            "executor": {
                "executorId": PAIRED_CARD_EXECUTOR_ID,
                "capabilityId": PAIRED_CARD_CAPABILITY_ID,
                "version": PAIRED_CARD_EXECUTOR_VERSION,
                "candidateCapable": True,
                "acceptedHeadOnly": False,
            },
            "authority": _copy(PAIRED_CARD_AUTHORITY),
            "truthBoundary": PAIRED_CARD_TRUTH_BOUNDARY,
            "executedAt": utc_now(),
            "recordDigest": "",
        }
        record["recordDigest"] = _sealed_digest(record, "recordDigest")
        return validate_paired_card_measurement(record)

    def verify_current(self, measurement: Mapping[str, Any]) -> dict[str, Any]:
        item = validate_paired_card_measurement(measurement)
        try:
            current = self.providers.verified_selection(allow_test=self.allow_test)
        except ProviderRuntimeError as error:
            raise PairedCardMeasurementError(
                "paired_card_candidate_reasoning_unavailable",
                f"current provider verification is unavailable before acceptance append: {error}",
                status=error.status,
            ) from error
        if current != item["providerVerification"]:
            raise PairedCardMeasurementError(
                "paired_card_verification_drift",
                "provider verification changed before acceptance append",
            )
        for role in ("primary", "sentinel"):
            binding = item["cardPairs"][role]["cardBinding"]
            payload, payload_digest = _load_card_revision(
                self.db,
                binding["cardId"],
                revision_id=None,
                require_current=True,
            )
            if (
                payload["revision"]["revisionId"] != binding["cardRevisionId"]
                or payload_digest != binding["cardRevisionPayloadDigest"]
                or payload["outputContract"] != binding["outputContract"]
            ):
                raise PairedCardMeasurementError(
                    "paired_card_revision_stale",
                    f"current {role} Card revision or output contract changed before acceptance append",
                )
        return item
