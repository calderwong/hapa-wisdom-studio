from __future__ import annotations

import copy
import re
from collections import Counter
from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from .activation_bundles import ActivationBundleRegistry
from .cards import CardCatalog, digest_text
from .db import Database, json_dump, json_load, new_id, utc_now
from .distillation_store import SemanticDistillationStore
from .hierarchy import HierarchyStore
from .provider_contract import CONTRACT_VERSION, RESPONSE_SCHEMA_VERSION
from .semantic import CARD_ANSWER_STATUSES, SemanticStore


CARD_ANSWER_REQUEST_VERSION = "hapa.card-answer-request.v1"
CARD_ANSWER_PROVIDER_RESULT_VERSION = "hapa.card-answer-provider-result.v1"
CARD_ANSWER_INVOCATION_VERSION = "hapa.card-answer-provider-invocation.v1"
CARD_ANSWER_PLAN_VERSION = "hapa.card-answer-coverage-plan.v1"
CARD_ANSWER_COVERAGE_VERSION = "hapa.card-answer-coverage.v2"
CARD_ANSWER_COVERAGE_QUERY_VERSION = "hapa.card-answer-coverage-query.v1"
CARD_ANSWER_ENGINE_ID = "system:hapa-wisdom-card-answer-engine"
CARD_ANSWER_ENGINE_VERSION = "1.0.4"
CARD_ANSWER_CAPABILITY = {
    "id": "wisdom.card-answer.coverage",
    "version": CARD_ANSWER_ENGINE_VERSION,
}
EXPECTED_CARD_COUNT = 160
MAX_CARDS_PER_REQUEST = 40
MAX_SOURCE_UNIT_CHARS = 24_000
MAX_SOURCE_CHARS = 96_000
MAX_SOURCE_UNITS = 16
MAX_SEMANTIC_CONTEXT_ITEMS = 256
MAX_QUOTES_PER_ANSWER = 16
MAX_ALTERNATIVES_PER_ANSWER = 8
MAX_APPLICABILITY_RATIONALE_CHARACTERS = 200
CARD_ANSWER_EVIDENCE_POLICY_VERSION = "hapa.card-answer-evidence-quarantine.v1"
TRUSTED_QUARANTINE_ANSWER = "No evidence-grounded provider answer was accepted for this Card."
TRUSTED_QUARANTINE_RATIONALE = (
    "Trusted sealing rejected provider evidence, so the provider's semantic prose was not promoted."
)
TRUSTED_QUARANTINE_GAP = (
    "A new provider answer with exact, uniquely grounded evidence is required."
)
TRUSTED_QUARANTINE_ALTERNATIVE = (
    "Rerun this Card against the same bounded source with exact evidence."
)
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
PLACEHOLDER_VERSIONS = {"unknown", "latest", "unversioned", "n/a", "none"}
PROMPT_TEMPLATE_TEXT = (
    "Answer each supplied Wisdom Card against only the bounded source units and candidate-only semantic context. "
    "Use the Card's claim, activation, evaluation protocol, evidence request, comparison frame, advice, and guardrails. "
    "Return supported when exact evidence supports the Card claim and no exact source span contradicts it. Return "
    "conflicting only when one or more exact evidence quotes support the Card claim and different exact "
    "counterevidence quotes contradict that same claim; never copy one quote into both lists. Return "
    "insufficient-evidence only when the Card applies to this kind of writing but the bounded source cannot answer it, "
    "and name the missing evidence. Return not-applicable when the Card's domain or medium does not apply to the "
    "bounded writing (for example, a named poetic-meter question applied to prose), with no quotes and no evidence "
    "gap. Copy exact source quotes; never invent offsets, hashes, canon, author decisions, or Avatar participation."
)
TOOL_POLICY_TEXT = "No tools and no side effects. Provider output is inference-only and cannot mutate canon or accepted writing."
TRUTH_BOUNDARY = (
    "Answers are provider inferences sealed to exact source spans and current Card revisions. "
    "They are not canon, human acceptance, or Avatar participation."
)
COVERAGE_STATUSES = (
    "supported",
    "conflicting",
    "insufficient-evidence",
    "not-applicable",
    "not-yet-evaluated",
)
COVERAGE_STATUS_FILTERS = set(COVERAGE_STATUSES) | {"unknown"}
COVERAGE_VIEWS = {"all", "unknown", "coverage-debt", "exploration-priority"}
URGENT_DEFECT_STATUSES = {"conflicting"}
EXPLORATION_STATUSES = {"insufficient-evidence", "not-yet-evaluated"}


class CardAnswerError(ValueError):
    """A Card-answer request, invocation, or evidence record failed closed."""

    def __init__(self, message: str, code: str = "card_answer_invalid"):
        super().__init__(message)
        self.code = code


def card_answer_prompt_template() -> dict[str, str]:
    return {
        "id": "wisdom-card-answer-coverage",
        "version": CARD_ANSWER_ENGINE_VERSION,
        "digest": digest_text(PROMPT_TEMPLATE_TEXT),
    }


def card_answer_tool_policy() -> dict[str, str]:
    return {
        "id": "wisdom-card-answer-no-tools",
        "version": CARD_ANSWER_ENGINE_VERSION,
        "digest": digest_text(TOOL_POLICY_TEXT),
    }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Mapping[str, Any]) -> str:
    return digest_text(json_dump(dict(value)))


def _card_coverage_tags(card: Mapping[str, Any]) -> tuple[list[str], list[str], dict[str, str]]:
    activation = card.get("activation") if isinstance(card.get("activation"), dict) else {}
    tag_projection = activation.get("tagRegistry") if isinstance(activation.get("tagRegistry"), dict) else {}
    references = tag_projection.get("references") if isinstance(tag_projection.get("references"), list) else []
    canonical_ids: list[str] = []
    labels: dict[str, str] = {}
    for reference in references:
        if not isinstance(reference, dict):
            continue
        tag_id = reference.get("tagId")
        label = reference.get("canonicalLabel")
        if isinstance(tag_id, str) and tag_id and tag_id not in canonical_ids:
            canonical_ids.append(tag_id)
            labels[tag_id] = label if isinstance(label, str) and label else tag_id
    if not canonical_ids:
        for tag_id in tag_projection.get("canonicalTagIds", []):
            if isinstance(tag_id, str) and tag_id and tag_id not in canonical_ids:
                canonical_ids.append(tag_id)
                labels[tag_id] = tag_id
    source_tags = [
        value for value in activation.get("tags", [])
        if isinstance(value, str) and value
    ]
    return canonical_ids, source_tags, labels


def _coverage_provider_provenance(document: Mapping[str, Any]) -> dict[str, Any]:
    provenance = document["providerProvenance"]
    execution = provenance["executionProvenance"]
    identity = provenance["identity"]
    return {
        "invocationId": provenance["invocationId"],
        "registryAgentId": identity["registryAgentId"],
        "providerId": execution["providerId"],
        "providerVersion": execution["providerVersion"],
        "adapterId": execution["adapterId"],
        "adapterVersion": execution["adapterVersion"],
        "modelId": execution["modelId"],
        "modelVersion": execution["modelVersion"],
        "promptTemplate": _copy(execution["promptTemplate"]),
        "toolPolicy": _copy(execution["toolPolicy"]),
        "toolInvocationCount": sum(int(tool["invocations"]) for tool in execution["tools"]),
    }


def _coverage_priority(
    status: str,
    ordinal: int,
    *,
    quarantined: bool,
) -> dict[str, Any]:
    urgent = status in URGENT_DEFECT_STATUSES or quarantined
    if urgent:
        lane = "urgent-defect"
        bucket = 0
        reason = "quarantined-evidence" if quarantined else "conflicting-evidence"
    elif status == "insufficient-evidence":
        lane = "unknown-exploration"
        bucket = 1
        reason = "evidence-unknown"
    elif status == "not-yet-evaluated":
        lane = "coverage-debt"
        bucket = 2
        reason = "current-revision-not-evaluated"
    else:
        lane = "resolved"
        bucket = 3
        reason = "no-exploration-debt"
    return {
        "lane": lane,
        "reason": reason,
        "rank": bucket * 1_000 + ordinal,
        "urgentDefect": urgent,
        "explorationCandidate": status in EXPLORATION_STATUSES,
        "mayDisplaceUrgentDefects": False,
    }


def _contains_forbidden_provider_body(value: Any) -> bool:
    if isinstance(value, dict):
        if set(value) & {"providerResult", "rawProviderResult", "rejectedText", "rejectedProviderText"}:
            return True
        return any(_contains_forbidden_provider_body(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_forbidden_provider_body(item) for item in value)
    return False


def validate_card_answer_coverage_projection(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the closed v2 current-revision coverage read model.

    This validator intentionally covers projection truth rather than replaying
    provider inference. It proves that global counts are derived from exactly
    one 160-Card current revision set, filtered rows belong to that set, stale
    answers are not current, and no raw/rejected provider body entered the
    public projection.
    """

    item = _exact(dict(value), "coverage", {
        "schemaVersion", "projectId", "manuscriptVersionId", "acceptedHeadDigest",
        "catalogDigest", "cardRevisionSetDigest", "currentCardRevisions",
        "expectedCardCount", "catalogCardCount", "currentAnswerCount",
        "notYetEvaluatedCount", "unknownCount", "coverageDebtCount", "complete",
        "missingCardIds", "stale", "statusCounts", "coverageStatusCounts",
        "filteredStatusCounts", "evidenceValidation", "filter", "facetOptions",
        "activationBundleDiagnostic", "priorityPolicy", "filteredCount",
        "coverageItems", "items", "participants", "avatarParticipation",
        "canonStatus", "canonMutationPerformed", "acceptedHeadMutationPerformed",
        "externalMutationPerformed", "authority", "truthBoundary",
    })
    if item["schemaVersion"] != CARD_ANSWER_COVERAGE_VERSION:
        raise CardAnswerError("coverage.schemaVersion is unsupported")
    if item["expectedCardCount"] != EXPECTED_CARD_COUNT or item["catalogCardCount"] != EXPECTED_CARD_COUNT:
        raise CardAnswerError("coverage must bind exactly 160 current Cards", "card_catalog_incomplete")
    revisions = item["currentCardRevisions"]
    if not isinstance(revisions, list) or len(revisions) != EXPECTED_CARD_COUNT:
        raise CardAnswerError("coverage.currentCardRevisions must contain exactly 160 entries")
    revision_pairs: list[dict[str, str]] = []
    for index, revision in enumerate(revisions):
        checked = _exact(revision, f"coverage.currentCardRevisions[{index}]", {"cardId", "cardRevisionId"})
        revision_pairs.append({
            "cardId": _identifier(checked["cardId"], f"coverage.currentCardRevisions[{index}].cardId"),
            "cardRevisionId": _identifier(
                checked["cardRevisionId"],
                f"coverage.currentCardRevisions[{index}].cardRevisionId",
            ),
        })
    if len({entry["cardId"] for entry in revision_pairs}) != EXPECTED_CARD_COUNT:
        raise CardAnswerError("coverage current Card IDs are not unique")
    if item["cardRevisionSetDigest"] != _digest({"cards": revision_pairs}):
        raise CardAnswerError("coverage.cardRevisionSetDigest does not match currentCardRevisions")
    status_counts = item["coverageStatusCounts"]
    if not isinstance(status_counts, dict) or set(status_counts) != set(COVERAGE_STATUSES):
        raise CardAnswerError("coverage.coverageStatusCounts is not closed over the five coverage states")
    if any(isinstance(count, bool) or not isinstance(count, int) or count < 0 for count in status_counts.values()):
        raise CardAnswerError("coverage status counts must be non-negative integers")
    if sum(status_counts.values()) != EXPECTED_CARD_COUNT:
        raise CardAnswerError("coverage status counts do not reconcile to the current Card revision set")
    if item["currentAnswerCount"] != EXPECTED_CARD_COUNT - status_counts["not-yet-evaluated"]:
        raise CardAnswerError("coverage.currentAnswerCount includes missing or stale answers")
    if item["notYetEvaluatedCount"] != status_counts["not-yet-evaluated"]:
        raise CardAnswerError("coverage.notYetEvaluatedCount does not reconcile")
    if item["unknownCount"] != status_counts["insufficient-evidence"]:
        raise CardAnswerError("coverage.unknownCount does not reconcile")
    if item["coverageDebtCount"] != item["unknownCount"] + item["notYetEvaluatedCount"]:
        raise CardAnswerError("coverage.coverageDebtCount does not reconcile")
    current_pairs = {(entry["cardId"], entry["cardRevisionId"]) for entry in revision_pairs}
    coverage_items = item["coverageItems"]
    if not isinstance(coverage_items, list) or item["filteredCount"] != len(coverage_items):
        raise CardAnswerError("coverage.filteredCount does not match coverageItems")
    coverage_item_fields = {
        "cardId", "cardRevisionId", "cardName", "deck", "subdeck", "canonicalTagIds",
        "sourceTags", "activationBundleIds", "coverageStatus", "evaluationState",
        "currentAnswer", "unknown", "quarantined", "semanticRevisionId", "staleAnswer",
        "answerOrigin", "answer", "confidence", "applicabilityRationale", "evidenceGap",
        "alternatives", "evidence", "counterevidence", "evidenceValidation",
        "providerProvenance", "explorationPriority", "truthStatus", "canonStatus",
        "avatarParticipation",
    }
    for index, coverage_item in enumerate(coverage_items):
        checked = _exact(coverage_item, f"coverage.coverageItems[{index}]", coverage_item_fields)
        if (checked["cardId"], checked["cardRevisionId"]) not in current_pairs:
            raise CardAnswerError("coverage contains a non-current Card revision")
        if checked["coverageStatus"] not in COVERAGE_STATUSES:
            raise CardAnswerError("coverage item has an unsupported coverage status")
        if checked["currentAnswer"] is not (checked["coverageStatus"] != "not-yet-evaluated"):
            raise CardAnswerError("coverage item currentAnswer conflicts with its status")
        if checked["canonStatus"] != "not-canon" or checked["avatarParticipation"] != "not-invoked":
            raise CardAnswerError("coverage item exceeds its canon or Avatar authority")
        if _contains_forbidden_provider_body(checked):
            raise CardAnswerError("coverage item exposes a raw or rejected provider body")
    if item["participants"] != [] or item["avatarParticipation"] != "not-invoked":
        raise CardAnswerError("coverage cannot claim Avatar participation")
    if item["canonStatus"] != "not-canon" or any(
        item[key] is not False
        for key in ("canonMutationPerformed", "acceptedHeadMutationPerformed", "externalMutationPerformed")
    ):
        raise CardAnswerError("coverage cannot claim canon, accepted-head, or external mutation")
    authority = _exact(item["authority"], "coverage.authority", {
        "projectionRead", "semanticLedgerWriteAllowed", "canonWriteAllowed",
        "acceptedHeadWriteAllowed", "externalMutationAllowed", "avatarParticipation",
    })
    if authority != {
        "projectionRead": "current-revision-derived-read-only",
        "semanticLedgerWriteAllowed": False,
        "canonWriteAllowed": False,
        "acceptedHeadWriteAllowed": False,
        "externalMutationAllowed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise CardAnswerError("coverage authority exceeds the read-only projection boundary")
    if _contains_forbidden_provider_body(item["items"]):
        raise CardAnswerError("legacy coverage items expose a raw or rejected provider body")
    return _copy(item)


def _digest_value(value: Any, path: str) -> str:
    try:
        return digest_text(json_dump(value))
    except (TypeError, ValueError) as error:
        raise CardAnswerError(f"{path} must contain only JSON values") from error


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CardAnswerError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        details: list[str] = []
        if missing:
            details.append(f"missing {', '.join(missing)}")
        if extra:
            details.append(f"unsupported {', '.join(extra)}")
        raise CardAnswerError(f"{path} does not match its closed contract ({'; '.join(details)})")
    return value


def _text(value: Any, path: str, maximum: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CardAnswerError(f"{path} must be non-empty text")
    if len(value) > maximum:
        raise CardAnswerError(f"{path} exceeds {maximum} characters")
    return value


def _nullable_text(value: Any, path: str, maximum: int = 20_000) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum)


def _identifier(value: Any, path: str) -> str:
    return _text(value, path, 300)


def _concrete_version(value: Any, path: str) -> str:
    version = _identifier(value, path)
    if version.strip().lower() in PLACEHOLDER_VERSIONS:
        raise CardAnswerError(f"{path} must be a concrete version")
    return version


def _sha256(value: Any, path: str) -> str:
    result = _text(value, path, 64)
    if not HEX_64.fullmatch(result):
        raise CardAnswerError(f"{path} must be a lowercase SHA-256 digest")
    return result


def _timestamp(value: Any, path: str) -> datetime:
    text = _text(value, path, 100)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise CardAnswerError(f"{path} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CardAnswerError(f"{path} must include a timezone offset")
    return parsed


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise CardAnswerError(f"{path} must be between 0 and 1")
    return float(value)


def _versioned_digest(value: Any, path: str) -> dict[str, str]:
    item = _exact(value, path, {"id", "version", "digest"})
    _identifier(item["id"], f"{path}.id")
    _concrete_version(item["version"], f"{path}.version")
    _sha256(item["digest"], f"{path}.digest")
    return item


def _semantic_id(project_id: str, card_id: str) -> str:
    return f"card-answer:{digest_text(project_id)[:20]}:{card_id}"


def _request_digest_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy(value) for key, value in request.items() if key not in {"requestId", "requestDigest"}}


def _request_identity(request: Mapping[str, Any]) -> str:
    return f"cardanswerreq-{_digest(_request_digest_material(request))[:24]}"


def _validate_card_snapshot(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {
            "cardId", "cardRevisionId", "cardRevisionNumber", "name", "deck", "subdeck", "claim",
            "activationWhen", "evaluationProtocol", "evidenceToExtract", "scoreAnchors", "compareAgainst",
            "advicePattern", "successTest", "guardrails",
        },
    )
    for field in (
        "cardId", "cardRevisionId", "name", "deck", "claim", "activationWhen", "evaluationProtocol",
        "compareAgainst", "advicePattern", "successTest",
    ):
        _text(item[field], f"{path}.{field}")
    if not isinstance(item["subdeck"], str):
        raise CardAnswerError(f"{path}.subdeck must be text")
    number = item["cardRevisionNumber"]
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise CardAnswerError(f"{path}.cardRevisionNumber must be a positive integer")
    for field in ("evidenceToExtract", "guardrails"):
        if not isinstance(item[field], list):
            raise CardAnswerError(f"{path}.{field} must be an array")
        for index, text in enumerate(item[field]):
            _text(text, f"{path}.{field}[{index}]")
    anchors = _exact(item["scoreAnchors"], f"{path}.scoreAnchors", {"0", "2", "4"})
    for score in ("0", "2", "4"):
        _text(anchors[score], f"{path}.scoreAnchors.{score}")
    return item


def _validate_source_unit(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"unitId", "unitType", "title", "startOffset", "endOffset", "unitDigest", "sourceChunkIds", "text"},
    )
    for field in ("unitId", "unitType", "title"):
        _text(item[field], f"{path}.{field}", 300)
    start, end = item["startOffset"], item["endOffset"]
    if any(isinstance(offset, bool) or not isinstance(offset, int) for offset in (start, end)) or start < 0 or end <= start:
        raise CardAnswerError(f"{path} offsets must be ordered non-negative integers")
    text = _text(item["text"], f"{path}.text", MAX_SOURCE_UNIT_CHARS)
    if end - start != len(text):
        raise CardAnswerError(f"{path} offsets do not bound the supplied text")
    if _sha256(item["unitDigest"], f"{path}.unitDigest") != digest_text(text):
        raise CardAnswerError(f"{path}.unitDigest does not match text")
    if not isinstance(item["sourceChunkIds"], list) or not item["sourceChunkIds"]:
        raise CardAnswerError(f"{path}.sourceChunkIds must be a non-empty array")
    for index, chunk_id in enumerate(item["sourceChunkIds"]):
        _identifier(chunk_id, f"{path}.sourceChunkIds[{index}]")
    return item


def _validate_execution_expectation(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"invocationId", "provider", "adapter", "model", "promptTemplate", "toolPolicy", "verification", "requestedAt"},
    )
    _identifier(item["invocationId"], f"{path}.invocationId")
    for field in ("provider", "adapter", "model"):
        binding = _exact(item[field], f"{path}.{field}", {"id", "version"})
        _identifier(binding["id"], f"{path}.{field}.id")
        _concrete_version(binding["version"], f"{path}.{field}.version")
    _versioned_digest(item["promptTemplate"], f"{path}.promptTemplate")
    _versioned_digest(item["toolPolicy"], f"{path}.toolPolicy")
    if item["promptTemplate"] != card_answer_prompt_template():
        raise CardAnswerError(f"{path}.promptTemplate is not the Card-answer prompt")
    if item["toolPolicy"] != card_answer_tool_policy():
        raise CardAnswerError(f"{path}.toolPolicy is not the Card-answer no-tools policy")
    verification = _exact(
        item["verification"],
        f"{path}.verification",
        {"artifactId", "artifactDigest", "verifiedAt", "expiresAt", "capability", "testOnly", "productionEligible"},
    )
    _identifier(verification["artifactId"], f"{path}.verification.artifactId")
    _sha256(verification["artifactDigest"], f"{path}.verification.artifactDigest")
    verified = _timestamp(verification["verifiedAt"], f"{path}.verification.verifiedAt")
    expires = _timestamp(verification["expiresAt"], f"{path}.verification.expiresAt")
    if expires <= verified:
        raise CardAnswerError(f"{path}.verification expiry must follow verification")
    capability = _exact(verification["capability"], f"{path}.verification.capability", {"id", "version"})
    if capability != CARD_ANSWER_CAPABILITY:
        raise CardAnswerError(f"{path}.verification does not verify the Card-answer capability")
    for flag in ("testOnly", "productionEligible"):
        if not isinstance(verification[flag], bool):
            raise CardAnswerError(f"{path}.verification.{flag} must be boolean")
    if verification["testOnly"] and verification["productionEligible"]:
        raise CardAnswerError(f"{path}.verification cannot be test-only and production-eligible")
    requested = _timestamp(item["requestedAt"], f"{path}.requestedAt")
    if not verified <= requested <= expires:
        raise CardAnswerError(f"{path}.requestedAt is outside the verification window")
    return item


def validate_card_answer_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(dict(value))
    item = _exact(
        request,
        "request",
        {
            "schemaVersion", "requestId", "requestDigest", "coverageId", "batchIndex", "batchCount",
            "project", "catalog", "scope", "semanticContext", "cards", "executionExpectation", "authority",
        },
    )
    if item["schemaVersion"] != CARD_ANSWER_REQUEST_VERSION:
        raise CardAnswerError("request.schemaVersion is unsupported")
    for field in ("requestId", "coverageId"):
        _identifier(item[field], f"request.{field}")
    for field in ("batchIndex", "batchCount"):
        number = item[field]
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise CardAnswerError(f"request.{field} must be a positive integer")
    if item["batchIndex"] > item["batchCount"]:
        raise CardAnswerError("request.batchIndex cannot exceed batchCount")

    project = _exact(
        item["project"],
        "request.project",
        {"projectId", "manuscriptVersionId", "manuscriptDigest", "acceptedHeadDigest"},
    )
    for field in ("projectId", "manuscriptVersionId"):
        _identifier(project[field], f"request.project.{field}")
    for field in ("manuscriptDigest", "acceptedHeadDigest"):
        _sha256(project[field], f"request.project.{field}")

    catalog = _exact(
        item["catalog"],
        "request.catalog",
        {"catalogDigest", "expectedCardCount", "coveredCardCount", "cardRevisionSetDigest"},
    )
    for field in ("catalogDigest", "cardRevisionSetDigest"):
        _sha256(catalog[field], f"request.catalog.{field}")
    if catalog["expectedCardCount"] != EXPECTED_CARD_COUNT:
        raise CardAnswerError(f"request.catalog.expectedCardCount must be {EXPECTED_CARD_COUNT}")
    covered = catalog["coveredCardCount"]
    if isinstance(covered, bool) or not isinstance(covered, int) or not 1 <= covered <= MAX_CARDS_PER_REQUEST:
        raise CardAnswerError(f"request.catalog.coveredCardCount must be between 1 and {MAX_CARDS_PER_REQUEST}")

    scope = _exact(
        item["scope"],
        "request.scope",
        {"hierarchyManifestId", "hierarchyProjectionDigest", "scopeDigest", "units"},
    )
    _identifier(scope["hierarchyManifestId"], "request.scope.hierarchyManifestId")
    for field in ("hierarchyProjectionDigest", "scopeDigest"):
        _sha256(scope[field], f"request.scope.{field}")
    if not isinstance(scope["units"], list) or not 1 <= len(scope["units"]) <= MAX_SOURCE_UNITS:
        raise CardAnswerError(f"request.scope.units must contain 1 to {MAX_SOURCE_UNITS} bounded units")
    unit_ids: set[str] = set()
    source_chars = 0
    for index, unit in enumerate(scope["units"]):
        checked = _validate_source_unit(unit, f"request.scope.units[{index}]")
        if checked["unitId"] in unit_ids:
            raise CardAnswerError("request.scope.units repeats a hierarchy unit")
        unit_ids.add(checked["unitId"])
        source_chars += len(checked["text"])
    if source_chars > MAX_SOURCE_CHARS:
        raise CardAnswerError(f"request source exceeds the {MAX_SOURCE_CHARS}-character coverage boundary")
    expected_scope_digest = _digest({
        "hierarchyManifestId": scope["hierarchyManifestId"],
        "hierarchyProjectionDigest": scope["hierarchyProjectionDigest"],
        "units": [
            {
                key: unit[key]
                for key in ("unitId", "unitType", "startOffset", "endOffset", "unitDigest", "sourceChunkIds")
            }
            for unit in scope["units"]
        ],
    })
    if scope["scopeDigest"] != expected_scope_digest:
        raise CardAnswerError("request.scope.scopeDigest does not match the bounded source scope")

    context = _exact(
        item["semanticContext"],
        "request.semanticContext",
        {"disposition", "canonStatus", "items"},
    )
    if context["disposition"] != "candidate-navigation-only" or context["canonStatus"] != "not-canon":
        raise CardAnswerError("request.semanticContext must remain candidate-only and not canon")
    if not isinstance(context["items"], list) or len(context["items"]) > MAX_SEMANTIC_CONTEXT_ITEMS:
        raise CardAnswerError(f"request.semanticContext.items must contain at most {MAX_SEMANTIC_CONTEXT_ITEMS} items")
    semantic_revisions: set[str] = set()
    for index, raw in enumerate(context["items"]):
        path = f"request.semanticContext.items[{index}]"
        candidate = _exact(
            raw,
            path,
            {
                "candidateRevisionId", "hierarchyUnitId", "semanticKind", "status", "statement", "confidence",
                "evidenceQuotes", "counterevidenceQuotes", "reviewStatus", "canonStatus",
            },
        )
        revision_id = _identifier(candidate["candidateRevisionId"], f"{path}.candidateRevisionId")
        if revision_id in semantic_revisions:
            raise CardAnswerError("request.semanticContext repeats a candidate revision")
        semantic_revisions.add(revision_id)
        if _identifier(candidate["hierarchyUnitId"], f"{path}.hierarchyUnitId") not in unit_ids:
            raise CardAnswerError(f"{path} falls outside the bounded source units")
        for field in ("semanticKind", "status", "statement", "reviewStatus"):
            _text(candidate[field], f"{path}.{field}")
        _confidence(candidate["confidence"], f"{path}.confidence")
        if candidate["canonStatus"] != "not-canon":
            raise CardAnswerError(f"{path}.canonStatus must be not-canon")
        for field in ("evidenceQuotes", "counterevidenceQuotes"):
            if not isinstance(candidate[field], list):
                raise CardAnswerError(f"{path}.{field} must be an array")
            for quote_index, quote in enumerate(candidate[field]):
                _text(quote, f"{path}.{field}[{quote_index}]", 4_000)

    if not isinstance(item["cards"], list) or len(item["cards"]) != covered:
        raise CardAnswerError("request.cards must exactly match coveredCardCount")
    card_ids: set[str] = set()
    revisions: list[dict[str, str]] = []
    for index, raw in enumerate(item["cards"]):
        card = _validate_card_snapshot(raw, f"request.cards[{index}]")
        if card["cardId"] in card_ids:
            raise CardAnswerError("request.cards repeats a Card ID")
        card_ids.add(card["cardId"])
        revisions.append({"cardId": card["cardId"], "cardRevisionId": card["cardRevisionId"]})
    if catalog["cardRevisionSetDigest"] != _digest({"cards": sorted(revisions, key=lambda value: value["cardId"])}):
        raise CardAnswerError("request.catalog.cardRevisionSetDigest does not match request.cards")

    _validate_execution_expectation(item["executionExpectation"], "request.executionExpectation")
    authority = _exact(
        item["authority"],
        "request.authority",
        {"outputDisposition", "canonWriteAllowed", "acceptedHeadWriteAllowed", "externalMutationAllowed", "avatarParticipation"},
    )
    if authority != {
        "outputDisposition": "provider-inference-for-semantic-ledger",
        "canonWriteAllowed": False,
        "acceptedHeadWriteAllowed": False,
        "externalMutationAllowed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise CardAnswerError("request.authority exceeds the Card-answer boundary")
    if item["requestId"] != _request_identity(item):
        raise CardAnswerError("request.requestId does not match the deterministic request identity")
    if _sha256(item["requestDigest"], "request.requestDigest") != _digest(_request_digest_material(item)):
        raise CardAnswerError("request.requestDigest does not match the request")
    return item


def _validate_quote_reference(value: Any, path: str) -> dict[str, str]:
    item = _exact(value, path, {"hierarchyUnitId", "quote"})
    _identifier(item["hierarchyUnitId"], f"{path}.hierarchyUnitId")
    _text(item["quote"], f"{path}.quote", 4_000)
    return item


def _validate_provider_answer_shell(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {
            "cardId", "cardRevisionId", "status", "answer", "confidence", "applicabilityRationale",
            "evidenceGap", "alternatives", "evidenceQuotes", "counterevidenceQuotes",
        },
    )
    for field in ("cardId", "cardRevisionId"):
        _identifier(item[field], f"{path}.{field}")
    if item["status"] not in CARD_ANSWER_STATUSES:
        raise CardAnswerError(f"{path}.status is unsupported")
    _text(item["answer"], f"{path}.answer")
    _confidence(item["confidence"], f"{path}.confidence")
    _text(
        item["applicabilityRationale"],
        f"{path}.applicabilityRationale",
        MAX_APPLICABILITY_RATIONALE_CHARACTERS,
    )
    gap = _nullable_text(item["evidenceGap"], f"{path}.evidenceGap", 4_000)
    if not isinstance(item["alternatives"], list) or not 1 <= len(item["alternatives"]) <= MAX_ALTERNATIVES_PER_ANSWER:
        raise CardAnswerError(f"{path}.alternatives must contain 1 to {MAX_ALTERNATIVES_PER_ANSWER} alternatives")
    for index, raw in enumerate(item["alternatives"]):
        alternative = _exact(raw, f"{path}.alternatives[{index}]", {"statement", "confidence"})
        _text(alternative["statement"], f"{path}.alternatives[{index}].statement")
        _confidence(alternative["confidence"], f"{path}.alternatives[{index}].confidence")
    return item


def _validate_provider_answer(value: Any, path: str) -> dict[str, Any]:
    item = _validate_provider_answer_shell(value, path)
    gap = item["evidenceGap"]
    for field in ("evidenceQuotes", "counterevidenceQuotes"):
        if not isinstance(item[field], list) or len(item[field]) > MAX_QUOTES_PER_ANSWER:
            raise CardAnswerError(f"{path}.{field} must contain at most {MAX_QUOTES_PER_ANSWER} quotes")
        seen: set[tuple[str, str]] = set()
        for index, raw in enumerate(item[field]):
            quote = _validate_quote_reference(raw, f"{path}.{field}[{index}]")
            identity = (quote["hierarchyUnitId"], quote["quote"])
            if identity in seen:
                raise CardAnswerError(f"{path}.{field} repeats a quote")
            seen.add(identity)
    evidence = item["evidenceQuotes"]
    counter = item["counterevidenceQuotes"]
    if {(q["hierarchyUnitId"], q["quote"]) for q in evidence} & {
        (q["hierarchyUnitId"], q["quote"]) for q in counter
    }:
        raise CardAnswerError(f"{path} cannot use the same quote as evidence and counterevidence")
    status = item["status"]
    if status == "supported" and (not evidence or counter or gap is not None):
        raise CardAnswerError(f"{path} supported answers require evidence only")
    if status == "conflicting" and (not evidence or not counter or gap is not None):
        raise CardAnswerError(f"{path} conflicting answers require evidence and counterevidence")
    if status == "insufficient-evidence" and (evidence or counter or gap is None):
        raise CardAnswerError(f"{path} insufficient-evidence answers require only an evidenceGap")
    if status == "not-applicable" and (evidence or counter or gap is not None):
        raise CardAnswerError(f"{path} not-applicable answers cannot claim evidence or an evidence gap")
    return item


def _trusted_quarantine_answer(card_id: str, card_revision_id: str) -> dict[str, Any]:
    return {
        "cardId": card_id,
        "cardRevisionId": card_revision_id,
        "status": "insufficient-evidence",
        "answer": TRUSTED_QUARANTINE_ANSWER,
        "confidence": 0.0,
        "applicabilityRationale": TRUSTED_QUARANTINE_RATIONALE,
        "evidenceGap": TRUSTED_QUARANTINE_GAP,
        "alternatives": [{"statement": TRUSTED_QUARANTINE_ALTERNATIVE, "confidence": 0.0}],
        "evidenceQuotes": [],
        "counterevidenceQuotes": [],
    }


def _evidence_failure(
    *,
    field: str,
    role: str,
    reason_code: str,
    match_state: str,
    quote: Any = None,
) -> dict[str, Any]:
    return {
        "field": field,
        "role": role,
        "reasonCode": reason_code,
        "matchState": match_state,
        "quoteDigest": digest_text(quote) if isinstance(quote, str) and quote else None,
        "rawQuotePromoted": False,
        "trustedAnchorCreated": False,
        "providerProsePromoted": False,
    }


def _answer_evidence_failures(
    answer: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    path: str,
    anchor_validator: Callable[[Mapping[str, str], str], Any] | None = None,
) -> list[dict[str, Any]]:
    units = {unit["unitId"]: unit for unit in request["scope"]["units"]}
    failures: list[dict[str, Any]] = []
    checked_quotes: dict[str, list[tuple[str, str]]] = {"evidenceQuotes": [], "counterevidenceQuotes": []}
    roles = {"evidenceQuotes": "evidence", "counterevidenceQuotes": "counterevidence"}

    for field in ("evidenceQuotes", "counterevidenceQuotes"):
        raw_quotes = answer[field]
        role = roles[field]
        if not isinstance(raw_quotes, list) or len(raw_quotes) > MAX_QUOTES_PER_ANSWER:
            failures.append(_evidence_failure(
                field=field,
                role=role,
                reason_code="malformed_evidence",
                match_state="malformed",
            ))
            continue
        seen: set[tuple[str, str]] = set()
        for index, raw in enumerate(raw_quotes):
            item_path = f"{field}[{index}]"
            if not isinstance(raw, dict) or set(raw) != {"hierarchyUnitId", "quote"}:
                quote = raw.get("quote") if isinstance(raw, dict) else None
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="malformed_evidence",
                    match_state="malformed",
                    quote=quote,
                ))
                continue
            unit_id, quote = raw.get("hierarchyUnitId"), raw.get("quote")
            if (
                not isinstance(unit_id, str)
                or not unit_id.strip()
                or len(unit_id) > 300
                or not isinstance(quote, str)
                or not quote.strip()
                or len(quote) > 4_000
            ):
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="malformed_evidence",
                    match_state="malformed",
                    quote=quote,
                ))
                continue
            identity = (unit_id, quote)
            checked_quotes[field].append(identity)
            if identity in seen:
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="duplicate_quote",
                    match_state="duplicate",
                    quote=quote,
                ))
                continue
            seen.add(identity)
            unit = units.get(unit_id)
            if unit is None:
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="unsupported_hierarchy_unit",
                    match_state="unbound",
                    quote=quote,
                ))
                continue
            local_start = unit["text"].find(quote)
            if local_start < 0:
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="fabricated_anchor",
                    match_state="absent",
                    quote=quote,
                ))
                continue
            if unit["text"].find(quote, local_start + 1) >= 0:
                failures.append(_evidence_failure(
                    field=item_path,
                    role=role,
                    reason_code="ambiguous_anchor",
                    match_state="ambiguous",
                    quote=quote,
                ))
                continue
            if anchor_validator is not None:
                try:
                    anchor_validator(raw, f"{path}.{item_path}")
                except CardAnswerError as error:
                    failures.append(_evidence_failure(
                        field=item_path,
                        role=role,
                        reason_code=error.code,
                        match_state="unbound",
                        quote=quote,
                    ))

    evidence = answer["evidenceQuotes"] if isinstance(answer["evidenceQuotes"], list) else []
    counter = answer["counterevidenceQuotes"] if isinstance(answer["counterevidenceQuotes"], list) else []
    overlap = set(checked_quotes["evidenceQuotes"]) & set(checked_quotes["counterevidenceQuotes"])
    for unit_id, quote in sorted(overlap):
        failures.append(_evidence_failure(
            field="evidenceQuotes+counterevidenceQuotes",
            role="evidence-contract",
            reason_code="cross_role_quote",
            match_state="duplicate",
            quote=quote,
        ))
    status = answer["status"]
    gap = answer["evidenceGap"]
    contract_valid = (
        (status == "supported" and bool(evidence) and not counter and gap is None)
        or (status == "conflicting" and bool(evidence) and bool(counter) and gap is None)
        or (status == "insufficient-evidence" and not evidence and not counter and gap is not None)
        or (status == "not-applicable" and not evidence and not counter and gap is None)
    )
    if not contract_valid:
        failures.append(_evidence_failure(
            field="status",
            role="evidence-contract",
            reason_code="status_evidence_contract_invalid",
            match_state="invalid-contract",
        ))
    return failures


def _audit_digest(value: Mapping[str, Any]) -> str:
    return _digest({key: item for key, item in value.items() if key != "auditDigest"})


def _answer_audit_disposition(total: int, quarantined: int) -> str:
    if quarantined == 0:
        return "all-evidence-accepted"
    if quarantined == total:
        return "quarantine-only"
    return "partial-answer-quarantine"


def _validate_answer_audit(
    value: Any,
    request: Mapping[str, Any],
    result: Mapping[str, Any],
    invocation_id: str,
) -> dict[str, Any]:
    audit = _exact(
        value,
        "invocation.answerAudit",
        {
            "policyVersion", "disposition", "providerRetry", "requestId", "requestDigest", "invocationId",
            "manuscriptDigest", "scopeDigest", "cardRevisionSetDigest", "providerResultDigest",
            "sealedProviderResultDigest", "providerAnswerCount", "acceptedAnswerCount", "quarantinedAnswerCount",
            "rejectedEvidenceCount", "rejectionReasonCounts", "accountingValid", "quarantinedAnswers",
            "auditDigest",
        },
    )
    if audit["policyVersion"] != CARD_ANSWER_EVIDENCE_POLICY_VERSION:
        raise CardAnswerError("invocation.answerAudit.policyVersion is unsupported")
    if audit["providerRetry"] != "not-performed-quarantine-selected":
        raise CardAnswerError("invocation.answerAudit.providerRetry is unsupported")
    if audit["requestId"] != request["requestId"] or audit["requestDigest"] != request["requestDigest"]:
        raise CardAnswerError("invocation.answerAudit does not bind the trusted request")
    if audit["invocationId"] != invocation_id:
        raise CardAnswerError("invocation.answerAudit does not bind the invocation")
    expected_bindings = {
        "manuscriptDigest": request["project"]["manuscriptDigest"],
        "scopeDigest": request["scope"]["scopeDigest"],
        "cardRevisionSetDigest": request["catalog"]["cardRevisionSetDigest"],
    }
    for field, expected in expected_bindings.items():
        if _sha256(audit[field], f"invocation.answerAudit.{field}") != expected:
            raise CardAnswerError(f"invocation.answerAudit.{field} drifted from the trusted request")
    _sha256(audit["providerResultDigest"], "invocation.answerAudit.providerResultDigest")
    if _sha256(audit["sealedProviderResultDigest"], "invocation.answerAudit.sealedProviderResultDigest") != _digest(result):
        raise CardAnswerError("invocation.answerAudit sealed result digest does not match providerResult")
    total = len(request["cards"])
    for field in ("providerAnswerCount", "acceptedAnswerCount", "quarantinedAnswerCount", "rejectedEvidenceCount"):
        number = audit[field]
        if isinstance(number, bool) or not isinstance(number, int) or number < 0:
            raise CardAnswerError(f"invocation.answerAudit.{field} must be a non-negative integer")
    if audit["providerAnswerCount"] != total or audit["acceptedAnswerCount"] + audit["quarantinedAnswerCount"] != total:
        raise CardAnswerError("invocation.answerAudit answer accounting is invalid")
    if audit["disposition"] != _answer_audit_disposition(total, audit["quarantinedAnswerCount"]):
        raise CardAnswerError("invocation.answerAudit disposition does not match its counts")
    if audit["accountingValid"] is not True:
        raise CardAnswerError("invocation.answerAudit accountingValid must be true")
    if not isinstance(audit["rejectionReasonCounts"], dict):
        raise CardAnswerError("invocation.answerAudit.rejectionReasonCounts must be an object")
    for reason, count in audit["rejectionReasonCounts"].items():
        _identifier(reason, f"invocation.answerAudit.rejectionReasonCounts.{reason}")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise CardAnswerError("invocation.answerAudit rejection reason counts must be positive integers")
    if not isinstance(audit["quarantinedAnswers"], list):
        raise CardAnswerError("invocation.answerAudit.quarantinedAnswers must be an array")
    if len(audit["quarantinedAnswers"]) != audit["quarantinedAnswerCount"]:
        raise CardAnswerError("invocation.answerAudit quarantined answer count does not match")
    expected = {card["cardId"]: card["cardRevisionId"] for card in request["cards"]}
    result_by_card = {answer["cardId"]: answer for answer in result["answers"]}
    seen: set[str] = set()
    reason_counts: Counter[str] = Counter()
    rejected = 0
    for item_index, raw in enumerate(audit["quarantinedAnswers"]):
        path = f"invocation.answerAudit.quarantinedAnswers[{item_index}]"
        item = _exact(
            raw,
            path,
            {
                "providerAnswerIndex", "cardId", "cardRevisionId", "rawAnswerDigest", "disposition", "failures",
            },
        )
        index = item["providerAnswerIndex"]
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < total:
            raise CardAnswerError(f"{path}.providerAnswerIndex is out of range")
        card_id = _identifier(item["cardId"], f"{path}.cardId")
        revision_id = _identifier(item["cardRevisionId"], f"{path}.cardRevisionId")
        if card_id in seen or expected.get(card_id) != revision_id:
            raise CardAnswerError("invocation.answerAudit repeats or fabricates a Card revision")
        if result["answers"][index]["cardId"] != card_id:
            raise CardAnswerError("invocation.answerAudit provider answer index does not match its Card")
        seen.add(card_id)
        _sha256(item["rawAnswerDigest"], f"{path}.rawAnswerDigest")
        if item["disposition"] != "quarantined-untrusted-provider-answer":
            raise CardAnswerError(f"{path}.disposition is unsupported")
        if not isinstance(item["failures"], list) or not item["failures"]:
            raise CardAnswerError(f"{path}.failures must be a non-empty array")
        for failure_index, raw_failure in enumerate(item["failures"]):
            failure_path = f"{path}.failures[{failure_index}]"
            failure = _exact(
                raw_failure,
                failure_path,
                {
                    "field", "role", "reasonCode", "matchState", "quoteDigest", "rawQuotePromoted",
                    "trustedAnchorCreated", "providerProsePromoted",
                },
            )
            for field in ("field", "role", "reasonCode", "matchState"):
                _identifier(failure[field], f"{failure_path}.{field}")
            if failure["quoteDigest"] is not None:
                _sha256(failure["quoteDigest"], f"{failure_path}.quoteDigest")
            for field in ("rawQuotePromoted", "trustedAnchorCreated", "providerProsePromoted"):
                if failure[field] is not False:
                    raise CardAnswerError(f"{failure_path}.{field} must be false")
            reason_counts[failure["reasonCode"]] += 1
            rejected += 1
        if result_by_card.get(card_id) != _trusted_quarantine_answer(card_id, revision_id):
            raise CardAnswerError("quarantined provider prose was promoted into providerResult")
    if rejected != audit["rejectedEvidenceCount"] or dict(sorted(reason_counts.items())) != audit["rejectionReasonCounts"]:
        raise CardAnswerError("invocation.answerAudit rejection accounting is invalid")
    if audit["auditDigest"] != _audit_digest(audit):
        raise CardAnswerError("invocation.answerAudit.auditDigest does not match the audit")
    return audit


def quarantine_invalid_card_answer_evidence(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    invocation_id: str,
    existing_audit: Mapping[str, Any] | None = None,
    anchor_validator: Callable[[Mapping[str, str], str], Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Quarantine only answers whose evidence cannot be trusted.

    The returned result contains no rejected quote or provider prose for a
    quarantined Card. The parallel audit is digest/count metadata only.
    """

    checked_request = validate_card_answer_request(request)
    result = _copy(dict(value))
    item = _exact(result, "providerResult", {"schemaVersion", "requestId", "answers"})
    if item["schemaVersion"] != CARD_ANSWER_PROVIDER_RESULT_VERSION:
        raise CardAnswerError("providerResult.schemaVersion is unsupported")
    if item["requestId"] != checked_request["requestId"]:
        raise CardAnswerError("providerResult.requestId does not match the trusted request")
    if not isinstance(item["answers"], list) or not item["answers"]:
        raise CardAnswerError("providerResult.answers must be a non-empty array")
    expected = {card["cardId"]: card["cardRevisionId"] for card in checked_request["cards"]}
    shells: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(item["answers"]):
        answer = _validate_provider_answer_shell(raw, f"providerResult.answers[{index}]")
        if answer["cardId"] in seen:
            raise CardAnswerError("providerResult.answers repeats a Card ID")
        seen.add(answer["cardId"])
        if expected.get(answer["cardId"]) != answer["cardRevisionId"]:
            raise CardAnswerError(
                "providerResult must answer every requested current Card revision exactly once",
                "card_answer_coverage_incomplete",
            )
        shells.append(answer)
    if seen != set(expected):
        raise CardAnswerError(
            "providerResult must answer every requested current Card revision exactly once",
            "card_answer_coverage_incomplete",
        )

    existing_entries: dict[str, dict[str, Any]] = {}
    provider_result_digest = _digest_value(item, "providerResult")
    if existing_audit is not None:
        validated_existing = _validate_answer_audit(existing_audit, checked_request, item, invocation_id)
        provider_result_digest = validated_existing["providerResultDigest"]
        existing_entries = {
            entry["cardId"]: _copy(entry)
            for entry in validated_existing["quarantinedAnswers"]
        }

    sanitized_answers: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    for index, answer in enumerate(shells):
        existing = existing_entries.get(answer["cardId"])
        if existing is not None:
            sanitized_answers.append(_copy(answer))
            quarantined.append(existing)
            continue
        failures = _answer_evidence_failures(
            answer,
            checked_request,
            path=f"providerResult.answers[{index}]",
            anchor_validator=anchor_validator,
        )
        if failures:
            sanitized_answers.append(_trusted_quarantine_answer(answer["cardId"], answer["cardRevisionId"]))
            quarantined.append({
                "providerAnswerIndex": index,
                "cardId": answer["cardId"],
                "cardRevisionId": answer["cardRevisionId"],
                "rawAnswerDigest": _digest_value(answer, f"providerResult.answers[{index}]"),
                "disposition": "quarantined-untrusted-provider-answer",
                "failures": failures,
            })
        else:
            sanitized_answers.append(_copy(answer))
    sanitized = {
        "schemaVersion": CARD_ANSWER_PROVIDER_RESULT_VERSION,
        "requestId": checked_request["requestId"],
        "answers": sanitized_answers,
    }
    validate_card_answer_provider_result(sanitized, checked_request)
    quarantined.sort(key=lambda entry: (entry["providerAnswerIndex"], entry["cardId"]))
    reason_counts = Counter(
        failure["reasonCode"]
        for entry in quarantined
        for failure in entry["failures"]
    )
    audit: dict[str, Any] = {
        "policyVersion": CARD_ANSWER_EVIDENCE_POLICY_VERSION,
        "disposition": _answer_audit_disposition(len(shells), len(quarantined)),
        "providerRetry": "not-performed-quarantine-selected",
        "requestId": checked_request["requestId"],
        "requestDigest": checked_request["requestDigest"],
        "invocationId": invocation_id,
        "manuscriptDigest": checked_request["project"]["manuscriptDigest"],
        "scopeDigest": checked_request["scope"]["scopeDigest"],
        "cardRevisionSetDigest": checked_request["catalog"]["cardRevisionSetDigest"],
        "providerResultDigest": provider_result_digest,
        "sealedProviderResultDigest": _digest(sanitized),
        "providerAnswerCount": len(shells),
        "acceptedAnswerCount": len(shells) - len(quarantined),
        "quarantinedAnswerCount": len(quarantined),
        "rejectedEvidenceCount": sum(len(entry["failures"]) for entry in quarantined),
        "rejectionReasonCounts": dict(sorted(reason_counts.items())),
        "accountingValid": True,
        "quarantinedAnswers": quarantined,
        "auditDigest": "pending",
    }
    audit["auditDigest"] = _audit_digest(audit)
    return sanitized, _validate_answer_audit(audit, checked_request, sanitized, invocation_id)


def validate_card_answer_provider_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    result = _copy(dict(value))
    item = _exact(result, "providerResult", {"schemaVersion", "requestId", "answers"})
    if item["schemaVersion"] != CARD_ANSWER_PROVIDER_RESULT_VERSION:
        raise CardAnswerError("providerResult.schemaVersion is unsupported")
    _identifier(item["requestId"], "providerResult.requestId")
    if not isinstance(item["answers"], list) or not item["answers"]:
        raise CardAnswerError("providerResult.answers must be a non-empty array")
    seen: set[str] = set()
    for index, raw in enumerate(item["answers"]):
        answer = _validate_provider_answer(raw, f"providerResult.answers[{index}]")
        if answer["cardId"] in seen:
            raise CardAnswerError("providerResult.answers repeats a Card ID")
        seen.add(answer["cardId"])
    if request is not None:
        checked_request = validate_card_answer_request(request)
        expected = {card["cardId"]: card["cardRevisionId"] for card in checked_request["cards"]}
        actual = {answer["cardId"]: answer["cardRevisionId"] for answer in item["answers"]}
        if item["requestId"] != checked_request["requestId"]:
            raise CardAnswerError("providerResult.requestId does not match the trusted request")
        if actual != expected:
            raise CardAnswerError(
                "providerResult must answer every requested current Card revision exactly once",
                "card_answer_coverage_incomplete",
            )
        unit_ids = {unit["unitId"] for unit in checked_request["scope"]["units"]}
        for answer in item["answers"]:
            for field in ("evidenceQuotes", "counterevidenceQuotes"):
                for quote in answer[field]:
                    if quote["hierarchyUnitId"] not in unit_ids:
                        raise CardAnswerError("providerResult cites a hierarchy unit outside the bounded request")
    return item


def validate_card_answer_invocation(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
) -> dict[str, Any]:
    checked_request = validate_card_answer_request(request)
    invocation = _copy(dict(value))
    item = _exact(
        invocation,
        "invocation",
        {
            "schemaVersion", "requestId", "invocationId", "executionProvenance", "verification",
            "providerResult", "providerResultDigest", "answerAudit", "authority",
        },
    )
    if item["schemaVersion"] != CARD_ANSWER_INVOCATION_VERSION:
        raise CardAnswerError("invocation.schemaVersion is unsupported")
    if item["requestId"] != checked_request["requestId"]:
        raise CardAnswerError("invocation.requestId does not match the trusted request")
    expected = checked_request["executionExpectation"]
    if item["invocationId"] != expected["invocationId"]:
        raise CardAnswerError("invocation.invocationId does not match the trusted request")
    execution = _exact(
        item["executionProvenance"],
        "invocation.executionProvenance",
        {
            "providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion",
            "promptTemplate", "toolPolicy", "tools", "startedAt", "completedAt",
        },
    )
    expected_runtime = {
        "providerId": expected["provider"]["id"],
        "providerVersion": expected["provider"]["version"],
        "adapterId": expected["adapter"]["id"],
        "adapterVersion": expected["adapter"]["version"],
        "modelId": expected["model"]["id"],
        "modelVersion": expected["model"]["version"],
        "promptTemplate": expected["promptTemplate"],
        "toolPolicy": expected["toolPolicy"],
    }
    for field, expected_value in expected_runtime.items():
        if execution[field] != expected_value:
            raise CardAnswerError(f"invocation execution {field} drifted from the verified request")
    if execution["tools"] != []:
        raise CardAnswerError("Card-answer invocations cannot use tools")
    started = _timestamp(execution["startedAt"], "invocation.executionProvenance.startedAt")
    completed = _timestamp(execution["completedAt"], "invocation.executionProvenance.completedAt")
    if completed < started:
        raise CardAnswerError("invocation completion precedes its start")
    verification = _validate_execution_expectation(
        {**expected, "verification": item["verification"]},
        "invocation.binding",
    )["verification"]
    if verification != expected["verification"]:
        raise CardAnswerError("invocation verification drifted from the request")
    if not _timestamp(verification["verifiedAt"], "invocation.verification.verifiedAt") <= completed <= _timestamp(
        verification["expiresAt"], "invocation.verification.expiresAt"
    ):
        raise CardAnswerError("invocation completed outside the verification window")
    result = validate_card_answer_provider_result(item["providerResult"], checked_request)
    if _sha256(item["providerResultDigest"], "invocation.providerResultDigest") != _digest(result):
        raise CardAnswerError("invocation.providerResultDigest does not match providerResult")
    _validate_answer_audit(item["answerAudit"], checked_request, result, item["invocationId"])
    authority = _exact(
        item["authority"],
        "invocation.authority",
        {"outputDisposition", "canonWritePerformed", "acceptedHeadWritePerformed", "externalMutationPerformed", "avatarParticipation"},
    )
    if authority != {
        "outputDisposition": "provider-inference-for-semantic-ledger",
        "canonWritePerformed": False,
        "acceptedHeadWritePerformed": False,
        "externalMutationPerformed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise CardAnswerError("invocation exceeded its no-mutation authority")
    return item


def card_answer_model_result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    """Return the untrusted model-output schema.

    Card revision identifiers are deliberately absent. They are immutable
    request-envelope metadata, not something a model should copy or infer.
    ``normalize_card_answer_model_result`` binds each returned Card ID to the
    exact trusted revision before the provider-result contract is evaluated.
    """

    checked = validate_card_answer_request(request)
    quote = {
        "type": "object",
        "additionalProperties": False,
        "required": ["hierarchyUnitId", "quote"],
        "properties": {
            "hierarchyUnitId": {"enum": [unit["unitId"] for unit in checked["scope"]["units"]]},
            "quote": {"type": "string", "minLength": 1, "maxLength": 4_000},
        },
    }
    requested = {card["cardId"]: card["cardRevisionId"] for card in checked["cards"]}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schemaVersion", "requestId", "answers"],
        "properties": {
            "schemaVersion": {"const": CARD_ANSWER_PROVIDER_RESULT_VERSION},
            "requestId": {"const": checked["requestId"]},
            "answers": {
                "type": "array",
                "minItems": len(requested),
                "maxItems": len(requested),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "cardId", "status", "answer", "confidence", "applicabilityRationale",
                        "evidenceGap", "alternatives", "evidenceQuotes", "counterevidenceQuotes",
                    ],
                    "properties": {
                        "cardId": {"enum": list(requested)},
                        "status": {"enum": sorted(CARD_ANSWER_STATUSES)},
                        "answer": {"type": "string", "minLength": 1},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "applicabilityRationale": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": MAX_APPLICABILITY_RATIONALE_CHARACTERS,
                        },
                        "evidenceGap": {"type": ["string", "null"]},
                        "alternatives": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": MAX_ALTERNATIVES_PER_ANSWER,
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
                        "evidenceQuotes": {"type": "array", "maxItems": MAX_QUOTES_PER_ANSWER, "items": quote},
                        "counterevidenceQuotes": {"type": "array", "maxItems": MAX_QUOTES_PER_ANSWER, "items": quote},
                    },
                },
            },
        },
    }


def normalize_card_answer_model_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
) -> dict[str, Any]:
    """Bind untrusted model answers to trusted current Card revisions.

    The model must still return every requested Card ID exactly once. Revision
    IDs are copied only from the validated request, ordered by that request,
    and never accepted as model-authored semantic content. An older adapter may
    still emit ``cardRevisionId``; it is ignored in favor of the trusted
    binding while all other unexpected fields continue to fail closed.
    """

    checked = validate_card_answer_request(request)
    result = _copy(dict(value))
    item = _exact(result, "modelResult", {"schemaVersion", "requestId", "answers"})
    if item["schemaVersion"] != CARD_ANSWER_PROVIDER_RESULT_VERSION:
        raise CardAnswerError("modelResult.schemaVersion is unsupported")
    if item["requestId"] != checked["requestId"]:
        raise CardAnswerError("modelResult.requestId does not match the trusted request")
    if not isinstance(item["answers"], list) or not item["answers"]:
        raise CardAnswerError("modelResult.answers must be a non-empty array")

    expected = {card["cardId"]: card["cardRevisionId"] for card in checked["cards"]}
    semantic_fields = {
        "cardId", "status", "answer", "confidence", "applicabilityRationale",
        "evidenceGap", "alternatives", "evidenceQuotes", "counterevidenceQuotes",
    }
    by_card: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(item["answers"]):
        path = f"modelResult.answers[{index}]"
        if not isinstance(raw, dict) or set(raw) not in (semantic_fields, semantic_fields | {"cardRevisionId"}):
            raise CardAnswerError(f"{path} has missing or unknown fields")
        answer = _copy(raw)
        card_id = _identifier(answer["cardId"], f"{path}.cardId")
        if card_id not in expected or card_id in by_card:
            raise CardAnswerError(
                "modelResult must answer every requested Card ID exactly once",
                "card_answer_coverage_incomplete",
            )
        # This is a trusted identity binding, not a repair of model reasoning.
        answer["cardRevisionId"] = expected[card_id]
        by_card[card_id] = _validate_provider_answer_shell(answer, path)

    if set(by_card) != set(expected):
        raise CardAnswerError(
            "modelResult must answer every requested Card ID exactly once",
            "card_answer_coverage_incomplete",
        )
    return {
        "schemaVersion": CARD_ANSWER_PROVIDER_RESULT_VERSION,
        "requestId": checked["requestId"],
        "answers": [by_card[card["cardId"]] for card in checked["cards"]],
    }


def card_answer_model_prompt(request: Mapping[str, Any]) -> str:
    checked = validate_card_answer_request(request)
    return (
        f"{PROMPT_TEMPLATE_TEXT}\n"
        "Rules: answer every requested Card ID exactly once in REQUEST order. Do not emit cardRevisionId; the "
        "adapter binds that immutable identity from the trusted request. evidenceQuotes support the Card claim; "
        "counterevidenceQuotes contradict that claim, and the two lists must be disjoint. supported requires exact "
        "evidence and no counterevidence; conflicting requires supporting evidence plus different contradictory "
        "counterevidence; insufficient-evidence requires only a specific evidenceGap for an applicable Card; "
        "not-applicable means the Card's domain or medium does not apply and requires no source quotes or evidenceGap. "
        "Include at least one plausible alternative for every answer. Keep applicabilityRationale concise: it must "
        f"contain no more than {MAX_APPLICABILITY_RATIONALE_CHARACTERS} Unicode characters. "
        "Semantic context is candidate-only navigation and never proves canon. Return only JSON matching RESULT_SCHEMA.\n"
        f"REQUEST:\n{json_dump(checked)}\n"
        f"RESULT_SCHEMA:\n{json_dump(card_answer_model_result_schema(checked))}"
    )


def _card_snapshot(card: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "cardId": card["cardId"],
        "cardRevisionId": card["revision"]["revisionId"],
        "cardRevisionNumber": int(card["revision"]["number"]),
        "name": card["name"],
        "deck": card["deck"],
        "subdeck": card.get("subdeck", ""),
        "claim": card["claim"],
        "activationWhen": card["activation"]["when"],
        "evaluationProtocol": card["evaluation"]["protocol"],
        "evidenceToExtract": list(card["evaluation"]["evidenceToExtract"]),
        "scoreAnchors": dict(card["evaluation"]["scoreAnchors"]),
        "compareAgainst": card["evaluation"]["compareAgainst"],
        "advicePattern": card["advice"]["pattern"],
        "successTest": card["advice"]["successTest"],
        "guardrails": list(card["guardrails"]),
    }


def _validate_plan(value: Mapping[str, Any]) -> dict[str, Any]:
    plan = _copy(dict(value))
    item = _exact(
        plan,
        "plan",
        {
            "schemaVersion", "coverageId", "projectId", "manuscriptVersionId", "catalogDigest",
            "cardRevisionSetDigest", "expectedCardCount", "scopeDigest", "requestCount", "requests",
            "truthBoundary", "authority", "planDigest",
        },
    )
    if item["schemaVersion"] != CARD_ANSWER_PLAN_VERSION:
        raise CardAnswerError("plan.schemaVersion is unsupported")
    for field in ("coverageId", "projectId", "manuscriptVersionId"):
        _identifier(item[field], f"plan.{field}")
    for field in ("catalogDigest", "cardRevisionSetDigest", "scopeDigest", "planDigest"):
        _sha256(item[field], f"plan.{field}")
    if item["expectedCardCount"] != EXPECTED_CARD_COUNT:
        raise CardAnswerError(f"plan.expectedCardCount must be {EXPECTED_CARD_COUNT}")
    if not isinstance(item["requests"], list) or item["requestCount"] != len(item["requests"]) or not item["requests"]:
        raise CardAnswerError("plan.requests must exactly match requestCount")
    cards: dict[str, str] = {}
    request_ids: set[str] = set()
    for index, request in enumerate(item["requests"]):
        checked = validate_card_answer_request(request)
        if checked["requestId"] in request_ids:
            raise CardAnswerError("plan.requests repeats a request identity")
        request_ids.add(checked["requestId"])
        if checked["coverageId"] != item["coverageId"]:
            raise CardAnswerError("plan request coverageId does not match")
        if checked["project"]["projectId"] != item["projectId"] or checked["project"]["manuscriptVersionId"] != item["manuscriptVersionId"]:
            raise CardAnswerError("plan requests cross project or manuscript boundaries")
        if checked["catalog"]["catalogDigest"] != item["catalogDigest"] or checked["scope"]["scopeDigest"] != item["scopeDigest"]:
            raise CardAnswerError("plan requests drift across catalog or source scope")
        if checked["batchIndex"] != index + 1 or checked["batchCount"] != len(item["requests"]):
            raise CardAnswerError("plan requests have non-contiguous batch indexes")
        for card in checked["cards"]:
            if card["cardId"] in cards:
                raise CardAnswerError("plan assigns one Card to more than one request")
            cards[card["cardId"]] = card["cardRevisionId"]
    if len(cards) != EXPECTED_CARD_COUNT:
        raise CardAnswerError(
            f"plan must cover exactly {EXPECTED_CARD_COUNT} unique Card revisions",
            "card_answer_coverage_incomplete",
        )
    if item["cardRevisionSetDigest"] != _digest({
        "cards": [{"cardId": card_id, "cardRevisionId": cards[card_id]} for card_id in sorted(cards)]
    }):
        raise CardAnswerError("plan.cardRevisionSetDigest does not match its complete Card set")
    if item["truthBoundary"] != TRUTH_BOUNDARY:
        raise CardAnswerError("plan.truthBoundary is unsupported")
    if item["authority"] != {
        "semanticLedgerWrite": "append-only-after-complete-validation",
        "canonWriteAllowed": False,
        "acceptedHeadWriteAllowed": False,
        "externalMutationAllowed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise CardAnswerError("plan authority exceeds the Card-answer boundary")
    expected_digest = _digest({key: value for key, value in item.items() if key != "planDigest"})
    if item["planDigest"] != expected_digest:
        raise CardAnswerError("plan.planDigest does not match the plan")
    return item


class CardAnswerEngine:
    """Build, seal, append, and project all-Card evidence coverage.

    Provider calls deliberately remain outside this class. The provider runtime
    must return one trusted invocation envelope for each request. This class
    accepts no partial coverage and appends all 160 Semantic Ledger revisions in
    one transaction only after every quote, Card revision, provider binding, and
    accepted-head binding validates.
    """

    def __init__(self, db: Database):
        self.db = db
        self.cards = CardCatalog(db)
        self.hierarchies = HierarchyStore(db)
        self.distillations = SemanticDistillationStore(db)
        self.semantic = SemanticStore(db)

    def _version_context(self, project_id: str, manuscript_version_id: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not project:
            raise KeyError(project_id)
        version_id = manuscript_version_id or project["current_manuscript_version_id"]
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not version:
            raise CardAnswerError("manuscript version does not belong to the project", "wrong_version")
        head = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (project["current_manuscript_version_id"],))
        if not head:
            raise CardAnswerError("project has no accepted manuscript head", "missing_accepted_head")
        return project, {**version, "accepted_head_digest": head["content_digest"]}

    def _scope(
        self,
        project_id: str,
        version: Mapping[str, Any],
        hierarchy_unit_ids: Sequence[str] | None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        hierarchy = self.hierarchies.inspect(project_id, version["id"])
        by_id = {unit["unitId"]: unit for unit in hierarchy["units"]}
        if hierarchy_unit_ids:
            requested = list(hierarchy_unit_ids)
            if len(requested) != len(set(requested)):
                raise CardAnswerError("hierarchy_unit_ids repeats a unit")
            missing = [unit_id for unit_id in requested if unit_id not in by_id]
            if missing:
                raise CardAnswerError(f"unknown or inactive hierarchy unit: {missing[0]}", "unknown_hierarchy_unit")
            selected = [by_id[unit_id] for unit_id in requested]
        else:
            root = by_id[hierarchy["rootUnitId"]]
            if int(root["endOffset"]) - int(root["startOffset"]) > MAX_SOURCE_UNIT_CHARS:
                raise CardAnswerError(
                    "the manuscript exceeds one bounded provider scope; select stable hierarchy units explicitly",
                    "bounded_scope_required",
                )
            selected = [root]
        if not 1 <= len(selected) <= MAX_SOURCE_UNITS:
            raise CardAnswerError(f"coverage scope must contain 1 to {MAX_SOURCE_UNITS} hierarchy units")
        ordered = sorted(selected, key=lambda unit: (int(unit["startOffset"]), int(unit["endOffset"]), unit["unitId"]))
        for left, right in zip(ordered, ordered[1:]):
            if int(right["startOffset"]) < int(left["endOffset"]):
                raise CardAnswerError("coverage scope cannot contain overlapping hierarchy units")
        units: list[dict[str, Any]] = []
        total = 0
        for unit in ordered:
            start, end = int(unit["startOffset"]), int(unit["endOffset"])
            text = version["content"][start:end]
            if len(text) > MAX_SOURCE_UNIT_CHARS:
                raise CardAnswerError(
                    f"hierarchy unit {unit['unitId']} exceeds the {MAX_SOURCE_UNIT_CHARS}-character provider boundary",
                    "bounded_scope_required",
                )
            total += len(text)
            units.append({
                "unitId": unit["unitId"],
                "unitType": unit["type"],
                "title": unit["title"],
                "startOffset": start,
                "endOffset": end,
                "unitDigest": unit["contentDigest"],
                "sourceChunkIds": list(unit["sourceChunkIds"]),
                "text": text,
            })
        if total > MAX_SOURCE_CHARS:
            raise CardAnswerError(
                f"combined hierarchy scope exceeds the {MAX_SOURCE_CHARS}-character coverage boundary",
                "bounded_scope_required",
            )
        return hierarchy, units

    def _semantic_context(self, project_id: str, version_id: str, unit_ids: set[str]) -> list[dict[str, Any]]:
        queue = self.distillations.queue(
            project_id,
            manuscript_version_id=version_id,
            current_version_only=False,
            include_history=False,
            limit=2_000,
        )
        items: list[dict[str, Any]] = []
        for candidate in queue["items"]:
            unit_id = candidate["sourceBinding"]["hierarchyUnitId"]
            if unit_id not in unit_ids:
                continue
            items.append({
                "candidateRevisionId": candidate["revisionId"],
                "hierarchyUnitId": unit_id,
                "semanticKind": candidate["semanticKind"],
                "status": candidate["status"],
                "statement": candidate["statement"],
                "confidence": candidate["confidence"],
                "evidenceQuotes": [anchor["quote"] for anchor in candidate["evidence"]],
                "counterevidenceQuotes": [anchor["quote"] for anchor in candidate["counterevidence"]],
                "reviewStatus": candidate["review"]["status"],
                "canonStatus": "not-canon",
            })
        items.sort(key=lambda item: (item["hierarchyUnitId"], item["semanticKind"], item["candidateRevisionId"]))
        if len(items) > MAX_SEMANTIC_CONTEXT_ITEMS:
            raise CardAnswerError(
                "semantic candidate context exceeds the bounded request; select a smaller hierarchy scope",
                "bounded_scope_required",
            )
        return items

    def plan(
        self,
        project_id: str,
        execution_factory: Callable[[int, int], Mapping[str, Any]],
        *,
        manuscript_version_id: str | None = None,
        hierarchy_unit_ids: Sequence[str] | None = None,
        cards_per_request: int = 20,
        coverage_id: str | None = None,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        if isinstance(cards_per_request, bool) or not isinstance(cards_per_request, int) or not 1 <= cards_per_request <= MAX_CARDS_PER_REQUEST:
            raise CardAnswerError(f"cards_per_request must be between 1 and {MAX_CARDS_PER_REQUEST}")
        _, version = self._version_context(project_id, manuscript_version_id)
        hierarchy, units = self._scope(project_id, version, hierarchy_unit_ids)
        catalog_cards = self.cards.list(limit=2_000)
        if len(catalog_cards) != EXPECTED_CARD_COUNT or len({card["cardId"] for card in catalog_cards}) != EXPECTED_CARD_COUNT:
            raise CardAnswerError(
                f"the current catalog must contain exactly {EXPECTED_CARD_COUNT} unique Cards",
                "card_catalog_incomplete",
            )
        catalog_digests = {card["provenance"].get("catalogDigest") for card in catalog_cards}
        if len(catalog_digests) != 1 or None in catalog_digests:
            raise CardAnswerError("current Cards do not share one source catalog digest", "card_catalog_drift")
        catalog_digest = next(iter(catalog_digests))
        _sha256(catalog_digest, "catalogDigest")
        snapshots = [_card_snapshot(card) for card in sorted(catalog_cards, key=lambda card: card["cardId"])]
        revision_set = [{"cardId": card["cardId"], "cardRevisionId": card["cardRevisionId"]} for card in snapshots]
        card_revision_set_digest = _digest({"cards": revision_set})
        scope_digest_material = {
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "units": [
                {
                    key: unit[key]
                    for key in ("unitId", "unitType", "startOffset", "endOffset", "unitDigest", "sourceChunkIds")
                }
                for unit in units
            ],
        }
        scope_digest = _digest(scope_digest_material)
        semantic_context = self._semantic_context(project_id, version["id"], {unit["unitId"] for unit in units})
        coverage_id = coverage_id or new_id("cardanswercoverage")
        batches = [snapshots[index:index + cards_per_request] for index in range(0, len(snapshots), cards_per_request)]
        requests: list[dict[str, Any]] = []
        for index, batch in enumerate(batches, start=1):
            expectation = _copy(dict(execution_factory(index, len(batches))))
            if expectation.get("promptTemplate") != card_answer_prompt_template():
                raise CardAnswerError("execution_factory must bind the exact Card-answer prompt template")
            if expectation.get("toolPolicy") != card_answer_tool_policy():
                raise CardAnswerError("execution_factory must bind the no-tools Card-answer policy")
            verification = expectation.get("verification")
            if not isinstance(verification, dict):
                raise CardAnswerError("execution_factory must supply a Card-answer verification artifact")
            if verification.get("testOnly") is True and not allow_test:
                raise CardAnswerError("test-only Card-answer verification is not production eligible", "test_provider_not_allowed")
            if verification.get("testOnly") is not True and verification.get("productionEligible") is not True:
                raise CardAnswerError("Card-answer verification is not production eligible", "provider_verification_required")
            request: dict[str, Any] = {
                "schemaVersion": CARD_ANSWER_REQUEST_VERSION,
                "requestId": "pending",
                "requestDigest": "pending",
                "coverageId": coverage_id,
                "batchIndex": index,
                "batchCount": len(batches),
                "project": {
                    "projectId": project_id,
                    "manuscriptVersionId": version["id"],
                    "manuscriptDigest": version["content_digest"],
                    "acceptedHeadDigest": version["accepted_head_digest"],
                },
                "catalog": {
                    "catalogDigest": catalog_digest,
                    "expectedCardCount": EXPECTED_CARD_COUNT,
                    "coveredCardCount": len(batch),
                    "cardRevisionSetDigest": _digest({
                        "cards": sorted(
                            [{"cardId": card["cardId"], "cardRevisionId": card["cardRevisionId"]} for card in batch],
                            key=lambda value: value["cardId"],
                        )
                    }),
                },
                "scope": {
                    "hierarchyManifestId": hierarchy["manifestId"],
                    "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                    "scopeDigest": scope_digest,
                    "units": _copy(units),
                },
                "semanticContext": {
                    "disposition": "candidate-navigation-only",
                    "canonStatus": "not-canon",
                    "items": semantic_context,
                },
                "cards": batch,
                "executionExpectation": expectation,
                "authority": {
                    "outputDisposition": "provider-inference-for-semantic-ledger",
                    "canonWriteAllowed": False,
                    "acceptedHeadWriteAllowed": False,
                    "externalMutationAllowed": False,
                    "avatarParticipation": "not-invoked",
                },
            }
            request["requestId"] = _request_identity(request)
            request["requestDigest"] = _digest(_request_digest_material(request))
            requests.append(validate_card_answer_request(request))
        plan: dict[str, Any] = {
            "schemaVersion": CARD_ANSWER_PLAN_VERSION,
            "coverageId": coverage_id,
            "projectId": project_id,
            "manuscriptVersionId": version["id"],
            "catalogDigest": catalog_digest,
            "cardRevisionSetDigest": card_revision_set_digest,
            "expectedCardCount": EXPECTED_CARD_COUNT,
            "scopeDigest": scope_digest,
            "requestCount": len(requests),
            "requests": requests,
            "truthBoundary": TRUTH_BOUNDARY,
            "authority": {
                "semanticLedgerWrite": "append-only-after-complete-validation",
                "canonWriteAllowed": False,
                "acceptedHeadWriteAllowed": False,
                "externalMutationAllowed": False,
                "avatarParticipation": "not-invoked",
            },
            "planDigest": "pending",
        }
        plan["planDigest"] = _digest({key: value for key, value in plan.items() if key != "planDigest"})
        return _validate_plan(plan)

    def _validate_database_binding(self, plan: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        _, version = self._version_context(plan["projectId"], plan["manuscriptVersionId"])
        first = plan["requests"][0]
        project_binding = first["project"]
        if version["content_digest"] != project_binding["manuscriptDigest"]:
            raise CardAnswerError("manuscript content changed from the coverage plan", "manuscript_drift")
        if version["accepted_head_digest"] != project_binding["acceptedHeadDigest"]:
            raise CardAnswerError("accepted manuscript head changed during Card-answer coverage", "accepted_head_drift")
        hierarchy = self.hierarchies.inspect(plan["projectId"], version["id"])
        scope = first["scope"]
        if hierarchy["manifestId"] != scope["hierarchyManifestId"] or hierarchy["projectionDigest"] != scope["hierarchyProjectionDigest"]:
            raise CardAnswerError("hierarchy projection changed during Card-answer coverage", "hierarchy_drift")
        by_id = {unit["unitId"]: unit for unit in hierarchy["units"]}
        for supplied in scope["units"]:
            current = by_id.get(supplied["unitId"])
            if not current:
                raise CardAnswerError("coverage hierarchy unit is no longer active", "hierarchy_drift")
            expected = {
                "unitType": current["type"],
                "startOffset": current["startOffset"],
                "endOffset": current["endOffset"],
                "unitDigest": current["contentDigest"],
                "sourceChunkIds": current["sourceChunkIds"],
                "text": version["content"][current["startOffset"]:current["endOffset"]],
            }
            if any(supplied[key] != value for key, value in expected.items()):
                raise CardAnswerError("coverage hierarchy unit binding is stale or fabricated", "hierarchy_drift")
        current_cards = self.cards.list(limit=2_000)
        current_revisions = {card["cardId"]: card["revision"]["revisionId"] for card in current_cards}
        planned_revisions = {
            card["cardId"]: card["cardRevisionId"]
            for request in plan["requests"]
            for card in request["cards"]
        }
        if len(current_revisions) != EXPECTED_CARD_COUNT or current_revisions != planned_revisions:
            raise CardAnswerError("Card revisions changed during answer coverage", "card_catalog_drift")
        if plan["catalogDigest"] != next(iter({card["provenance"].get("catalogDigest") for card in current_cards}), None):
            raise CardAnswerError("Card catalog source changed during answer coverage", "card_catalog_drift")
        return version, hierarchy

    def _trusted_anchor(
        self,
        request: Mapping[str, Any],
        reference: Mapping[str, str],
        path: str,
    ) -> dict[str, Any]:
        unit = next(
            (item for item in request["scope"]["units"] if item["unitId"] == reference["hierarchyUnitId"]),
            None,
        )
        if not unit:
            raise CardAnswerError(f"{path} references an unbound hierarchy unit", "fabricated_anchor")
        quote = reference["quote"]
        local_start = unit["text"].find(quote)
        if local_start < 0:
            raise CardAnswerError(f"{path} is not an exact source quote", "fabricated_anchor")
        if unit["text"].find(quote, local_start + 1) >= 0:
            raise CardAnswerError(f"{path} occurs more than once in its hierarchy unit", "ambiguous_anchor")
        start = int(unit["startOffset"]) + local_start
        end = start + len(quote)
        chunks = self.db.all(
            """SELECT * FROM chunks WHERE project_id=? AND manuscript_version_id=?
               AND start_offset<=? AND end_offset>=? ORDER BY ordinal""",
            (request["project"]["projectId"], request["project"]["manuscriptVersionId"], start, end),
        )
        if len(chunks) != 1:
            raise CardAnswerError(
                f"{path} must fall inside exactly one stable source chunk",
                "fabricated_anchor",
            )
        chunk = chunks[0]
        if chunk["content"][start - chunk["start_offset"]:end - chunk["start_offset"]] != quote:
            raise CardAnswerError(f"{path} does not match the stable source chunk", "fabricated_anchor")
        return {
            "projectId": request["project"]["projectId"],
            "manuscriptVersionId": request["project"]["manuscriptVersionId"],
            "manuscriptDigest": request["project"]["manuscriptDigest"],
            "chunkId": chunk["id"],
            "chunkDigest": chunk["content_digest"],
            "offsetBasis": "manuscript-content",
            "startOffset": start,
            "endOffset": end,
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "truthStatus": "source-text",
        }

    def _provider_provenance(
        self,
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        event_sequence: int,
    ) -> dict[str, Any]:
        binding_seed = {
            "nodeId": "hapa-wisdom-studio",
            "subjectId": CARD_ANSWER_ENGINE_ID,
            "capability": CARD_ANSWER_CAPABILITY,
            "engineVersion": CARD_ANSWER_ENGINE_VERSION,
        }
        return {
            "contractVersion": CONTRACT_VERSION,
            "responseSchemaVersion": RESPONSE_SCHEMA_VERSION,
            "invocationId": invocation["invocationId"],
            "identity": {
                "registryAgentId": CARD_ANSWER_ENGINE_ID,
                "registryBinding": {
                    "nodeId": "hapa-wisdom-studio",
                    "eventSequence": event_sequence,
                    "recordDigest": _digest(binding_seed),
                    "capability": _copy(CARD_ANSWER_CAPABILITY),
                },
                "role": "card-answer-engine",
                "executorProfileId": (
                    f"provider:{invocation['executionProvenance']['providerId']}:"
                    f"{invocation['executionProvenance']['modelId']}"
                ),
                "executorSessionId": invocation["invocationId"],
            },
            "baseState": {
                "projectId": request["project"]["projectId"],
                "baseVersionId": request["project"]["manuscriptVersionId"],
                "acceptedHeadDigest": request["project"]["acceptedHeadDigest"],
                "evaluationUnitDigest": request["project"]["manuscriptDigest"],
            },
            "executionProvenance": _copy(invocation["executionProvenance"]),
        }

    def seal_and_append(
        self,
        plan: Mapping[str, Any],
        invocations: Sequence[Mapping[str, Any]],
        *,
        actor_id: str = "system:hapa-wisdom-card-answer-engine",
        run_id: str | None = None,
        allow_test: bool = False,
        binding_event_sequence: int | None = None,
    ) -> dict[str, Any]:
        checked_plan = _validate_plan(plan)
        for request in checked_plan["requests"]:
            verification = request["executionExpectation"]["verification"]
            if verification["testOnly"] and not allow_test:
                raise CardAnswerError("test-only Card-answer verification is not production eligible", "test_provider_not_allowed")
            if not verification["testOnly"] and not verification["productionEligible"]:
                raise CardAnswerError("Card-answer verification is not production eligible", "provider_verification_required")
        if len(invocations) != checked_plan["requestCount"]:
            raise CardAnswerError(
                "coverage requires one provider invocation for every request before any append",
                "card_answer_coverage_incomplete",
            )
        by_request: dict[str, dict[str, Any]] = {}
        for raw in invocations:
            if not isinstance(raw, dict) or not isinstance(raw.get("requestId"), str):
                raise CardAnswerError("each invocation must identify its request")
            if raw["requestId"] in by_request:
                raise CardAnswerError("invocations repeat a request identity")
            by_request[raw["requestId"]] = dict(raw)
        expected_request_ids = {request["requestId"] for request in checked_plan["requests"]}
        if set(by_request) != expected_request_ids:
            raise CardAnswerError(
                "invocations must cover every planned request exactly once",
                "card_answer_coverage_incomplete",
            )
        version, _ = self._validate_database_binding(checked_plan)
        if run_id is not None:
            run = self.db.one("SELECT project_id FROM analysis_runs WHERE id=?", (run_id,))
            if not run or run["project_id"] != checked_plan["projectId"]:
                raise CardAnswerError("run_id does not belong to the coverage project", "cross_project_run")
        checked_invocations: dict[str, dict[str, Any]] = {}
        for request in checked_plan["requests"]:
            raw_invocation = _copy(by_request[request["requestId"]])
            raw_result = raw_invocation.get("providerResult")
            if not isinstance(raw_result, dict):
                raise CardAnswerError("invocation.providerResult must be an object")
            supplied_digest = _sha256(
                raw_invocation.get("providerResultDigest"),
                "invocation.providerResultDigest",
            )
            if supplied_digest != _digest_value(raw_result, "invocation.providerResult"):
                raise CardAnswerError("invocation.providerResultDigest does not match providerResult")
            sanitized, audit = quarantine_invalid_card_answer_evidence(
                raw_result,
                request,
                invocation_id=request["executionExpectation"]["invocationId"],
                existing_audit=raw_invocation.get("answerAudit"),
                anchor_validator=lambda reference, path, bound_request=request: self._trusted_anchor(
                    bound_request,
                    reference,
                    path,
                ),
            )
            raw_invocation["providerResult"] = sanitized
            raw_invocation["providerResultDigest"] = _digest(sanitized)
            raw_invocation["answerAudit"] = audit
            checked_invocations[request["requestId"]] = validate_card_answer_invocation(
                raw_invocation,
                request,
            )
        invocation_digests = [
            _digest(checked_invocations[request["requestId"]])
            for request in checked_plan["requests"]
        ]
        batch_id = f"sem-cardanswers-{_digest({'coverageId': checked_plan['coverageId'], 'invocations': invocation_digests})[:24]}"
        existing_batch = self.db.one(
            "SELECT project_id,manuscript_version_id,payload_digest FROM semantic_batches WHERE id=?",
            (batch_id,),
        )
        if existing_batch is not None:
            if (
                existing_batch["project_id"] != checked_plan["projectId"]
                or existing_batch["manuscript_version_id"] != version["id"]
            ):
                raise CardAnswerError(
                    "stored coverage batch identity belongs to different source work",
                    "card_answer_coverage_conflict",
                )
            append = self.semantic.append_result(batch_id)
            if append["revisionCount"] != EXPECTED_CARD_COUNT:
                raise CardAnswerError(
                    "stored coverage batch is incomplete",
                    "card_answer_coverage_incomplete",
                )
            expected_invocations = {
                invocation["invocationId"] for invocation in checked_invocations.values()
            }
            if {
                revision["providerProvenance"]["invocationId"]
                for revision in append["revisions"]
            } != expected_invocations:
                raise CardAnswerError(
                    "stored coverage batch provider lineage drifted",
                    "card_answer_coverage_conflict",
                )
            coverage = self.coverage(
                checked_plan["projectId"], manuscript_version_id=version["id"]
            )
            if not coverage["complete"]:
                raise CardAnswerError(
                    "stored Card coverage projection is incomplete",
                    "card_answer_coverage_incomplete",
                )
            return {
                "schemaVersion": CARD_ANSWER_COVERAGE_VERSION,
                "coverageId": checked_plan["coverageId"],
                "planDigest": checked_plan["planDigest"],
                "projectId": checked_plan["projectId"],
                "manuscriptVersionId": version["id"],
                "batchId": append["batchId"],
                "answerCount": append["revisionCount"],
                "statusCounts": coverage["statusCounts"],
                "evidenceValidation": coverage["evidenceValidation"],
                "validation": {
                    "schemaVersion": "hapa.semantic-output-validation.v1",
                    "valid": True,
                    "batchId": append["batchId"],
                    "projectId": checked_plan["projectId"],
                    "manuscriptVersionId": version["id"],
                    "assertionCount": append["revisionCount"],
                    "payloadDigest": existing_batch["payload_digest"],
                    "writePerformed": False,
                },
                "append": append,
                "coverage": coverage,
                "participants": [],
                "avatarParticipation": "not-invoked",
                "canonStatus": "not-canon",
                "canonMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "externalMutationPerformed": False,
                "truthBoundary": TRUTH_BOUNDARY,
            }
        if (
            binding_event_sequence is not None
            and (
                isinstance(binding_event_sequence, bool)
                or not isinstance(binding_event_sequence, int)
                or binding_event_sequence < 0
            )
        ):
            raise CardAnswerError("binding_event_sequence must be a non-negative integer")
        event_sequence = (
            binding_event_sequence
            if binding_event_sequence is not None
            else int(
                self.db.connection.execute(
                    "SELECT COALESCE(MAX(sequence),0) FROM events"
                ).fetchone()[0]
            )
        )
        assertions: list[dict[str, Any]] = []
        for request in checked_plan["requests"]:
            invocation = checked_invocations[request["requestId"]]
            provenance = self._provider_provenance(request, invocation, event_sequence)
            quarantined_by_card = {
                item["cardId"]: item
                for item in invocation["answerAudit"]["quarantinedAnswers"]
            }
            for answer in invocation["providerResult"]["answers"]:
                semantic_id = _semantic_id(checked_plan["projectId"], answer["cardId"])
                current = self.semantic.get(semantic_id, project_id=checked_plan["projectId"])
                quarantine = quarantined_by_card.get(answer["cardId"])
                evidence = [
                    self._trusted_anchor(request, quote, f"{answer['cardId']} evidence[{index}]")
                    for index, quote in enumerate(answer["evidenceQuotes"])
                ]
                counterevidence = [
                    self._trusted_anchor(request, quote, f"{answer['cardId']} counterevidence[{index}]")
                    for index, quote in enumerate(answer["counterevidenceQuotes"])
                ]
                evidence_validation = {
                    "disposition": "quarantined" if quarantine else "accepted",
                    "providerAnswerDigest": (
                        quarantine["rawAnswerDigest"] if quarantine else _digest_value(answer, answer["cardId"])
                    ),
                    "answerAuditDigest": invocation["answerAudit"]["auditDigest"],
                    "rejectedEvidenceCount": len(quarantine["failures"]) if quarantine else 0,
                    "reasonCodes": (
                        sorted({failure["reasonCode"] for failure in quarantine["failures"]})
                        if quarantine else []
                    ),
                    "rejectionReasonCounts": (
                        dict(sorted(Counter(
                            failure["reasonCode"] for failure in quarantine["failures"]
                        ).items()))
                        if quarantine else {}
                    ),
                }
                assertions.append({
                    "semanticId": semantic_id,
                    "assertionType": "card-answer",
                    "parentRevisionId": current["revisionId"] if current else None,
                    "subject": {"kind": "project", "id": checked_plan["projectId"]},
                    "predicate": "wisdom-card.answer",
                    "statement": answer["answer"],
                    "details": {
                        "kind": "card-answer",
                        "cardId": answer["cardId"],
                        "cardRevisionId": answer["cardRevisionId"],
                        "status": answer["status"],
                        "answer": answer["answer"],
                        "evidenceGap": answer["evidenceGap"],
                        "applicabilityRationale": answer["applicabilityRationale"],
                        "answerOrigin": "trusted-evidence-quarantine" if quarantine else "provider-output",
                        "evidenceValidation": evidence_validation,
                    },
                    "truthStatus": "provider-inference",
                    "confidence": float(answer["confidence"]),
                    "alternatives": [] if quarantine else [
                        {
                            "statement": alternative["statement"],
                            "confidence": float(alternative["confidence"]),
                            "truthStatus": "provider-inference",
                        }
                        for alternative in answer["alternatives"]
                    ],
                    "evidence": evidence,
                    "counterevidence": counterevidence,
                    "providerProvenance": _copy(provenance),
                })
        assertions.sort(key=lambda item: item["details"]["cardId"])
        if len(assertions) != EXPECTED_CARD_COUNT or len({item["details"]["cardId"] for item in assertions}) != EXPECTED_CARD_COUNT:
            raise CardAnswerError(
                f"sealed coverage must contain exactly {EXPECTED_CARD_COUNT} unique Card answers",
                "card_answer_coverage_incomplete",
            )
        batch = {
            "schemaVersion": "hapa.semantic-output-batch.v1",
            "batchId": batch_id,
            "projectId": checked_plan["projectId"],
            "manuscriptVersionId": version["id"],
            "runId": run_id,
            "assertions": assertions,
        }
        validation = self.semantic.validate_batch(batch)
        append = self.semantic.append_batch(batch, actor_id=actor_id)
        coverage = self.coverage(checked_plan["projectId"], manuscript_version_id=version["id"])
        if not coverage["complete"]:
            raise CardAnswerError("post-append Card coverage projection is incomplete", "card_answer_coverage_incomplete")
        return {
            "schemaVersion": CARD_ANSWER_COVERAGE_VERSION,
            "coverageId": checked_plan["coverageId"],
            "planDigest": checked_plan["planDigest"],
            "projectId": checked_plan["projectId"],
            "manuscriptVersionId": version["id"],
            "batchId": append["batchId"],
            "answerCount": len(assertions),
            "statusCounts": coverage["statusCounts"],
            "evidenceValidation": coverage["evidenceValidation"],
            "validation": validation,
            "append": append,
            "coverage": coverage,
            "participants": [],
            "avatarParticipation": "not-invoked",
            "canonStatus": "not-canon",
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "externalMutationPerformed": False,
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def coverage(
        self,
        project_id: str,
        *,
        manuscript_version_id: str | None = None,
        status: str | None = None,
        view: str = "all",
        activation_bundle_id: str | None = None,
        deck: str | None = None,
        subdeck: str | None = None,
        tag_id: str | None = None,
    ) -> dict[str, Any]:
        if status is not None and status not in COVERAGE_STATUS_FILTERS:
            raise CardAnswerError(
                "unsupported Card-answer coverage status filter",
                "card_answer_coverage_query_invalid",
            )
        if view not in COVERAGE_VIEWS:
            raise CardAnswerError(
                "unsupported Card-answer coverage view",
                "card_answer_coverage_query_invalid",
            )
        for label, supplied in (
            ("activation_bundle_id", activation_bundle_id),
            ("deck", deck),
            ("subdeck", subdeck),
            ("tag_id", tag_id),
        ):
            if supplied is not None and (not isinstance(supplied, str) or not supplied.strip()):
                raise CardAnswerError(
                    f"{label} must be a non-empty exact identifier",
                    "card_answer_coverage_query_invalid",
                )
        _, version = self._version_context(project_id, manuscript_version_id)
        cards = sorted(self.cards.list(limit=2_000), key=lambda item: item["cardId"])
        if len(cards) != EXPECTED_CARD_COUNT or len({card["cardId"] for card in cards}) != EXPECTED_CARD_COUNT:
            raise CardAnswerError(
                f"the current catalog must contain exactly {EXPECTED_CARD_COUNT} unique Cards",
                "card_catalog_incomplete",
            )
        catalog_digests = {card.get("provenance", {}).get("catalogDigest") for card in cards}
        if len(catalog_digests) != 1 or None in catalog_digests:
            raise CardAnswerError("current Cards do not share one source catalog digest", "card_catalog_drift")
        catalog_digest = next(iter(catalog_digests))
        if not isinstance(catalog_digest, str) or not HEX_64.fullmatch(catalog_digest):
            raise CardAnswerError("current Card catalog digest is invalid", "card_catalog_drift")

        current_card_revisions = [
            {"cardId": card["cardId"], "cardRevisionId": card["revision"]["revisionId"]}
            for card in cards
        ]
        card_revision_set_digest = _digest({"cards": current_card_revisions})
        revision_by_card = {entry["cardId"]: entry["cardRevisionId"] for entry in current_card_revisions}

        decks = sorted({card["deck"] for card in cards})
        subdecks = sorted({card.get("subdeck", "") for card in cards if card.get("subdeck", "")})
        if deck is not None and deck not in decks:
            raise CardAnswerError("unknown exact Card Deck filter", "card_answer_coverage_query_invalid")
        if subdeck is not None and subdeck not in subdecks:
            raise CardAnswerError("unknown exact Card Subdeck filter", "card_answer_coverage_query_invalid")

        tag_ids_by_card: dict[str, list[str]] = {}
        source_tags_by_card: dict[str, list[str]] = {}
        tag_labels: dict[str, str] = {}
        for card in cards:
            canonical_ids, source_tags, labels = _card_coverage_tags(card)
            tag_ids_by_card[card["cardId"]] = canonical_ids
            source_tags_by_card[card["cardId"]] = source_tags
            tag_labels.update(labels)
        if tag_id is not None and tag_id not in tag_labels:
            raise CardAnswerError("unknown exact canonical Card tag filter", "card_answer_coverage_query_invalid")

        bundle_document = ActivationBundleRegistry().document()
        bundles = sorted(
            bundle_document["bundles"],
            key=lambda item: (int(item["sourceOrder"]), item["bundleId"]),
        )
        bundle_by_id = {item["bundleId"]: item for item in bundles}
        if activation_bundle_id is not None and activation_bundle_id not in bundle_by_id:
            raise CardAnswerError("unknown activation-bundle filter", "card_answer_coverage_query_invalid")
        card_bundle_ids: dict[str, list[str]] = {card["cardId"]: [] for card in cards}
        operational_bundle_members: dict[str, set[str]] = {}
        for bundle in bundles:
            operational = bundle["status"] in {"verified-source", "curator-approved"}
            members = {
                member["cardId"]
                for member in bundle.get("members", [])
                if operational
                and member.get("cardId") in revision_by_card
                and member.get("cardRevisionId") == revision_by_card[member["cardId"]]
            }
            operational_bundle_members[bundle["bundleId"]] = members
            for card_id in sorted(members):
                card_bundle_ids[card_id].append(bundle["bundleId"])
        activation_bundle_diagnostic: dict[str, Any] | None = None
        if activation_bundle_id is not None:
            bundle = bundle_by_id[activation_bundle_id]
            operational = bundle["status"] in {"verified-source", "curator-approved"}
            activation_bundle_diagnostic = {
                "bundleId": bundle["bundleId"],
                "name": bundle["name"],
                "status": bundle["status"],
                "operational": operational,
                "exactCurrentMembershipCount": len(operational_bundle_members[bundle["bundleId"]]),
                "membershipInference": "forbidden",
                "fallbackUsed": False,
                "code": "ok" if operational else "bundle_not_operational",
                "message": (
                    "Only explicit current-revision bundle memberships were applied."
                    if operational
                    else "The source names this bundle but defines no Card membership; zero Cards match and no fallback was used."
                ),
            }

        current: list[dict[str, Any]] = []
        missing: list[str] = []
        stale: list[dict[str, Any]] = []
        coverage_items: list[dict[str, Any]] = []
        for ordinal, card in enumerate(cards, start=1):
            document = self.semantic.get(_semantic_id(project_id, card["cardId"]), project_id=project_id)
            stale_answer: dict[str, Any] | None = None
            if not document:
                missing.append(card["cardId"])
                evaluation_state = "missing"
            else:
                stale_reasons: list[str] = []
                if document["manuscriptVersionId"] != version["id"]:
                    stale_reasons.append("manuscript-version")
                if document["details"]["cardRevisionId"] != card["revision"]["revisionId"]:
                    stale_reasons.append("card-revision")
                if stale_reasons:
                    stale_answer = {
                        "cardId": card["cardId"],
                        "currentCardRevisionId": card["revision"]["revisionId"],
                        "semanticRevisionId": document["revisionId"],
                        "answerManuscriptVersionId": document["manuscriptVersionId"],
                        "answerCardRevisionId": document["details"]["cardRevisionId"],
                        "reason": "+".join(stale_reasons),
                        "reasonCodes": stale_reasons,
                    }
                    stale.append(_copy(stale_answer))
                    evaluation_state = "stale"
                else:
                    evaluation_state = "current"
                    current.append({
                        **document,
                        "cardName": card["name"],
                        "deck": card["deck"],
                        "subdeck": card.get("subdeck", ""),
                        "canonStatus": "not-canon",
                        "avatarParticipation": "not-invoked",
                    })

            current_answer = evaluation_state == "current"
            details = document["details"] if current_answer and document is not None else {}
            coverage_status = details.get("status", "not-yet-evaluated")
            evidence_validation = details.get("evidenceValidation") if current_answer else None
            quarantined = bool(
                isinstance(evidence_validation, dict)
                and evidence_validation.get("disposition") == "quarantined"
            )
            coverage_items.append({
                "cardId": card["cardId"],
                "cardRevisionId": card["revision"]["revisionId"],
                "cardName": card["name"],
                "deck": card["deck"],
                "subdeck": card.get("subdeck", ""),
                "canonicalTagIds": tag_ids_by_card[card["cardId"]],
                "sourceTags": source_tags_by_card[card["cardId"]],
                "activationBundleIds": card_bundle_ids[card["cardId"]],
                "coverageStatus": coverage_status,
                "evaluationState": evaluation_state,
                "currentAnswer": current_answer,
                "unknown": coverage_status == "insufficient-evidence",
                "quarantined": quarantined,
                "semanticRevisionId": document["revisionId"] if current_answer and document is not None else None,
                "staleAnswer": stale_answer,
                "answerOrigin": details.get("answerOrigin") if current_answer else None,
                "answer": (details.get("answer") or document.get("statement")) if current_answer and document is not None else None,
                "confidence": float(document["confidence"]) if current_answer and document is not None else None,
                "applicabilityRationale": details.get("applicabilityRationale") if current_answer else None,
                "evidenceGap": details.get("evidenceGap") if current_answer else None,
                "alternatives": _copy(document["alternatives"]) if current_answer and document is not None else [],
                "evidence": _copy(document["evidence"]) if current_answer and document is not None else [],
                "counterevidence": _copy(document["counterevidence"]) if current_answer and document is not None else [],
                "evidenceValidation": _copy(evidence_validation),
                "providerProvenance": _coverage_provider_provenance(document) if current_answer and document is not None else None,
                "explorationPriority": _coverage_priority(coverage_status, ordinal, quarantined=quarantined),
                "truthStatus": document["truthStatus"] if current_answer and document is not None else None,
                "canonStatus": "not-canon",
                "avatarParticipation": "not-invoked",
            })
        counts = Counter(item["details"]["status"] for item in current)
        coverage_counts = Counter(item["coverageStatus"] for item in coverage_items)
        evidence_records = [
            item["details"].get("evidenceValidation")
            for item in current
            if isinstance(item["details"].get("evidenceValidation"), dict)
        ]
        quarantined_records = [
            record for record in evidence_records if record["disposition"] == "quarantined"
        ]
        rejection_reason_counts = Counter(
            reason
            for record in quarantined_records
            for reason, count in record["rejectionReasonCounts"].items()
            for _ in range(count)
        )
        evidence_validation = {
            "trackedAnswerCount": len(evidence_records),
            "acceptedAnswerCount": sum(record["disposition"] == "accepted" for record in evidence_records),
            "quarantinedAnswerCount": len(quarantined_records),
            "untrackedLegacyAnswerCount": len(current) - len(evidence_records),
            "rejectedEvidenceCount": sum(record["rejectedEvidenceCount"] for record in quarantined_records),
            "rejectionReasonCounts": dict(sorted(rejection_reason_counts.items())),
        }
        resolved_statuses = (
            ["insufficient-evidence"]
            if status == "unknown"
            else ([status] if status is not None else [])
        )

        def included(item: Mapping[str, Any]) -> bool:
            if resolved_statuses and item["coverageStatus"] not in resolved_statuses:
                return False
            if view == "unknown" and item["coverageStatus"] != "insufficient-evidence":
                return False
            if view == "coverage-debt" and item["coverageStatus"] not in EXPLORATION_STATUSES:
                return False
            if view == "exploration-priority" and not (
                item["explorationPriority"]["urgentDefect"]
                or item["explorationPriority"]["explorationCandidate"]
            ):
                return False
            if activation_bundle_id is not None and activation_bundle_id not in item["activationBundleIds"]:
                return False
            if deck is not None and item["deck"] != deck:
                return False
            if subdeck is not None and item["subdeck"] != subdeck:
                return False
            if tag_id is not None and tag_id not in item["canonicalTagIds"]:
                return False
            return True

        filtered_coverage = [item for item in coverage_items if included(item)]
        if view == "exploration-priority":
            filtered_coverage.sort(key=lambda item: (item["explorationPriority"]["rank"], item["cardId"]))
        filtered_ids = [item["cardId"] for item in filtered_coverage if item["currentAnswer"]]
        current_by_card = {item["details"]["cardId"]: item for item in current}
        filtered = [current_by_card[card_id] for card_id in filtered_ids]
        filtered_counts = Counter(item["coverageStatus"] for item in filtered_coverage)
        complete = (
            len(current) == EXPECTED_CARD_COUNT
            and not missing
            and not stale
            and sum(counts.values()) == EXPECTED_CARD_COUNT
        )
        deck_counts = Counter(card["deck"] for card in cards)
        subdeck_counts = Counter((card["deck"], card.get("subdeck", "")) for card in cards)
        tag_counts = Counter(tag for values in tag_ids_by_card.values() for tag in values)
        bundle_options = [
            {
                "bundleId": bundle["bundleId"],
                "name": bundle["name"],
                "status": bundle["status"],
                "operational": bundle["status"] in {"verified-source", "curator-approved"},
                "exactCurrentMembershipCount": len(operational_bundle_members[bundle["bundleId"]]),
            }
            for bundle in bundles
        ]
        result = {
            "schemaVersion": CARD_ANSWER_COVERAGE_VERSION,
            "projectId": project_id,
            "manuscriptVersionId": version["id"],
            "acceptedHeadDigest": version["accepted_head_digest"],
            "catalogDigest": catalog_digest,
            "cardRevisionSetDigest": card_revision_set_digest,
            "currentCardRevisions": current_card_revisions,
            "expectedCardCount": EXPECTED_CARD_COUNT,
            "catalogCardCount": len(cards),
            "currentAnswerCount": len(current),
            "notYetEvaluatedCount": coverage_counts["not-yet-evaluated"],
            "unknownCount": coverage_counts["insufficient-evidence"],
            "coverageDebtCount": (
                coverage_counts["insufficient-evidence"] + coverage_counts["not-yet-evaluated"]
            ),
            "complete": complete,
            "missingCardIds": missing,
            "stale": stale,
            "statusCounts": {answer_status: counts.get(answer_status, 0) for answer_status in sorted(CARD_ANSWER_STATUSES)},
            "coverageStatusCounts": {
                answer_status: coverage_counts.get(answer_status, 0)
                for answer_status in COVERAGE_STATUSES
            },
            "filteredStatusCounts": {
                answer_status: filtered_counts.get(answer_status, 0)
                for answer_status in COVERAGE_STATUSES
            },
            "evidenceValidation": evidence_validation,
            "filter": {
                "schemaVersion": CARD_ANSWER_COVERAGE_QUERY_VERSION,
                "status": status,
                "resolvedStatuses": resolved_statuses,
                "view": view,
                "activationBundleId": activation_bundle_id,
                "deck": deck,
                "subdeck": subdeck,
                "tagId": tag_id,
            },
            "facetOptions": {
                "activationBundles": bundle_options,
                "decks": [
                    {"deck": item, "cardCount": deck_counts[item]}
                    for item in decks
                ],
                "subdecks": [
                    {"deck": item_deck, "subdeck": item_subdeck, "cardCount": count}
                    for (item_deck, item_subdeck), count in sorted(subdeck_counts.items())
                    if item_subdeck
                ],
                "tags": [
                    {"tagId": item, "canonicalLabel": tag_labels[item], "cardCount": tag_counts[item]}
                    for item in sorted(tag_labels, key=lambda value: (tag_labels[value].casefold(), value))
                ],
            },
            "activationBundleDiagnostic": activation_bundle_diagnostic,
            "priorityPolicy": {
                "urgentDefectRules": ["conflicting-evidence", "quarantined-evidence"],
                "explorationRules": ["insufficient-evidence", "not-yet-evaluated"],
                "urgentDefectCount": sum(item["explorationPriority"]["urgentDefect"] for item in coverage_items),
                "explorationCandidateCount": sum(item["explorationPriority"]["explorationCandidate"] for item in coverage_items),
                "urgentDefectsFirst": True,
                "explorationMayDisplaceUrgentDefects": False,
                "ordering": "urgent-defects-then-unknown-then-not-yet-evaluated-by-current-card-order",
            },
            "filteredCount": len(filtered_coverage),
            "coverageItems": filtered_coverage,
            "items": filtered,
            "participants": [],
            "avatarParticipation": "not-invoked",
            "canonStatus": "not-canon",
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "externalMutationPerformed": False,
            "authority": {
                "projectionRead": "current-revision-derived-read-only",
                "semanticLedgerWriteAllowed": False,
                "canonWriteAllowed": False,
                "acceptedHeadWriteAllowed": False,
                "externalMutationAllowed": False,
                "avatarParticipation": "not-invoked",
            },
            "truthBoundary": (
                f"{TRUTH_BOUNDARY} Every count is derived from the exact current 160-Card revision set. "
                "Missing or stale answers are not current answers; they appear as not-yet-evaluated. "
                "Unknown means insufficient evidence, not provider failure or canon uncertainty."
            ),
        }
        return validate_card_answer_coverage_projection(result)
