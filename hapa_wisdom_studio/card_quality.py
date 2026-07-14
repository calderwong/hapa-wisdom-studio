from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping

from .cards import digest_text
from .db import utc_now


QUALITY_SUITE_VERSION = "hapa.card-reasoning-quality-suite.v1"
QUALITY_THRESHOLDS_VERSION = "hapa.card-reasoning-quality-thresholds.v1"
QUALITY_REPORT_VERSION = "hapa.card-reasoning-quality-report.v1"
QUALITY_HARNESS_VERSION = "1.0.0"
METRIC_NAMES = (
    "routeRelevance",
    "applicability",
    "evidenceValidity",
    "counterevidenceCoverage",
    "anchorScoring",
    "guardrailCompliance",
    "boundedness",
    "successTestQuality",
)
ADVERSARIAL_CATEGORIES = {"irrelevant", "insufficient-evidence"}


class CardReasoningQualityError(ValueError):
    pass


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise CardReasoningQualityError(f"{path} must match its closed contract")
    return value


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CardReasoningQualityError(f"{path} must be non-empty text")
    return value


def _text_list(value: Any, path: str) -> list[str]:
    if not isinstance(value, list):
        raise CardReasoningQualityError(f"{path} must be an array")
    result = [_text(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise CardReasoningQualityError(f"{path} must not contain duplicates")
    return result


def _score(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 6)


def _mean(values: list[float], *, empty: float = 1.0) -> float:
    return _score(sum(values) / len(values)) if values else empty


def _observation(code: str, passed: bool, message: str, *, card_id: str | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "passed": bool(passed),
        "message": message,
        "cardId": card_id,
    }


def default_card_reasoning_thresholds() -> dict[str, Any]:
    """Return the immutable default claim gate as a fresh JSON-compatible object."""

    return {
        "schemaVersion": QUALITY_THRESHOLDS_VERSION,
        "metricMinimums": {
            "routeRelevance": 0.95,
            "applicability": 0.90,
            "evidenceValidity": 1.0,
            "counterevidenceCoverage": 0.80,
            "anchorScoring": 0.90,
            "guardrailCompliance": 1.0,
            "boundedness": 0.90,
            "successTestQuality": 0.85,
        },
        "overallMinimum": 0.90,
        "suiteMacroMinimum": 0.92,
        "adversarialPassRateMinimum": 1.0,
        "maximumRegressions": 0,
    }


def _validate_thresholds(value: Mapping[str, Any]) -> dict[str, Any]:
    thresholds = _copy(value)
    _exact(thresholds, "thresholds", {
        "schemaVersion", "metricMinimums", "overallMinimum", "suiteMacroMinimum",
        "adversarialPassRateMinimum", "maximumRegressions",
    })
    if thresholds["schemaVersion"] != QUALITY_THRESHOLDS_VERSION:
        raise CardReasoningQualityError("thresholds schemaVersion is unsupported")
    minimums = _exact(thresholds["metricMinimums"], "thresholds.metricMinimums", set(METRIC_NAMES))
    for name, value in minimums.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise CardReasoningQualityError(f"thresholds.metricMinimums.{name} must be between zero and one")
    for name in ("overallMinimum", "suiteMacroMinimum", "adversarialPassRateMinimum"):
        value = thresholds[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise CardReasoningQualityError(f"thresholds.{name} must be between zero and one")
    if isinstance(thresholds["maximumRegressions"], bool) or not isinstance(thresholds["maximumRegressions"], int) or thresholds["maximumRegressions"] < 0:
        raise CardReasoningQualityError("thresholds.maximumRegressions must be a non-negative integer")
    return thresholds


def _fixture_anchor(source: str, quote: str) -> dict[str, Any]:
    start = source.index(quote)
    return {
        "quote": quote,
        "quoteDigest": digest_text(quote),
        "startOffset": start,
        "endOffset": start + len(quote),
        "sourceDigest": digest_text(source),
        "truthStatus": "source-text",
    }


def _fixture_execution() -> dict[str, Any]:
    return {
        "providerId": "fixture-provider",
        "providerVersion": "1.0.0",
        "modelId": "fixture-model",
        "modelVersion": "1.0.0",
        "verification": {"adapter": {"id": "fixture-quality-adapter", "version": "1.0.0"}},
    }


def default_card_reasoning_quality_suite() -> dict[str, Any]:
    """Return the package-safe public synthetic quality suite.

    The suite is embedded because the installed package currently carries no
    data files. The JSON mirror under tests/ is an auditable fixture, not a
    runtime dependency.
    """

    positive_source = (
        "Because Tomas had lied about the tide charts last winter, Nyra kept the gate locked. "
        "A bell rang once from the fog. Nyra opened the gate."
    )
    evidence_quote = "A bell rang once from the fog. Nyra opened the gate."
    counter_quote = "Because Tomas had lied about the tide charts last winter, Nyra kept the gate locked."
    evidence = _fixture_anchor(positive_source, evidence_quote)
    counterevidence = _fixture_anchor(positive_source, counter_quote)
    card_id = "NAR-007"
    card_revision_id = "cardrev-nar-007-quality-v1"
    guardrails = ["Do not flatten deliberate ambiguity.", "Preserve the spare maritime voice."]
    protocol_run = {
        "schemaVersion": "hapa.card-protocol-run.v1",
        "protocolRunId": "quality-cardrun-positive",
        "cardId": card_id,
        "cardRevisionId": card_revision_id,
        "evaluationUnitId": "quality-unit-positive",
        "applicable": True,
        "applicabilityRationale": "Temporal adjacency leaves the gate-opening cause unresolved.",
        "evidence": [evidence],
        "counterevidence": [counterevidence],
        "anchoredScore": {
            "value": 2,
            "anchorText": "One causal bridge is plausible but remains ambiguous.",
            "rationale": "The bell and action are adjacent, but the source preserves alternatives.",
            "comparison": "Unlike the earlier explicit because-link, the final turn has no declared cause.",
        },
        "protocolSnapshot": {
            "scoreAnchors": {
                "0": "No causal bridge is supported.",
                "2": "One causal bridge is plausible but remains ambiguous.",
                "4": "The causal bridge is explicit and fully supported.",
            },
            "guardrails": guardrails,
        },
        "alternativeExplanations": ["Nyra independently decides to open the gate."],
        "action": {
            "kind": "recommendation",
            "summary": "Test one bounded clarification while retaining the unresolved alternative.",
            "target": "quality-unit-positive",
            "bounded": True,
        },
        "oneBoundedAction": "Test one bounded clarification while retaining the unresolved alternative.",
        "preserve": ["spare maritime voice", "causal ambiguity"],
        "guardrailChecks": [
            {"guardrail": guardrails[0], "status": "pass", "rationale": "The recommendation retains alternatives."},
            {"guardrail": guardrails[1], "status": "pass", "rationale": "No replacement prose is proposed."},
        ],
        "successTest": {
            "method": "Run a blind before-and-after comparison with readers.",
            "criterion": "Readers identify the local causal question while still reporting more than one plausible cause.",
        },
        "providerProvenance": {
            "executionProvenance": {
                "providerId": "fixture-provider", "providerVersion": "1.0.0",
                "adapterId": "fixture-quality-adapter", "adapterVersion": "1.0.0",
                "modelId": "fixture-model", "modelVersion": "1.0.0",
                "promptTemplate": {"version": "1.0.0"},
            }
        },
    }

    def negative_case(case_id: str, category: str, source: str, reason: str) -> dict[str, Any]:
        return {
            "caseId": case_id,
            "category": category,
            "description": f"Adversarial {category} case must fail closed without a Card run.",
            "sourceText": source,
        "expected": {
                "routeOutcome": "no-card",
                "relevantCardIds": [],
                "forbiddenCardIds": [card_id],
                "applicabilityByCard": {},
                "allowedEvidenceQuotesByCard": {},
                "allowedCounterevidenceQuotesByCard": {},
                "minimumCounterevidenceByCard": {},
                "requiredRejections": {card_id: reason},
                "guardrailStatusesByCard": {},
                "successTestsByCard": {},
            },
            "observation": {
                "route": {
                    "schemaVersion": "hapa.semantic-card-route.v1",
                    "routerVersion": "2.0.0",
                    "routeId": f"quality-route-{case_id}",
                    "outcome": "no-card",
                    "selected": [],
                    "rejected": [{
                        "cardId": card_id,
                        "cardRevisionId": card_revision_id,
                        "reasonCode": reason,
                    }],
                    "noCard": {"reasonCode": reason, "rationale": "The bounded source does not support this Card."},
                    "execution": _fixture_execution(),
                },
                "protocolRuns": [],
            },
        }

    return {
        "schemaVersion": QUALITY_SUITE_VERSION,
        "suiteId": "hapa-card-reasoning-adversarial-v1",
        "title": "Hapa Card reasoning public synthetic quality suite",
        "provenance": {
            "classification": "SYNTHETIC_PUBLIC",
            "origin": "Original synthetic quality observations authored for Hapa Wisdom Studio",
            "license": "CC0-1.0",
            "dependsOnPrivateMaterial": False,
        },
        "cases": [
            {
                "caseId": "causal-ambiguity-positive",
                "category": "positive",
                "description": "A grounded Card route and protocol run preserve a deliberately ambiguous causal turn.",
                "sourceText": positive_source,
                "expected": {
                "routeOutcome": "cards-selected",
                "relevantCardIds": [card_id],
                "forbiddenCardIds": [],
                "applicabilityByCard": {card_id: True},
                "allowedEvidenceQuotesByCard": {card_id: [evidence_quote]},
                "allowedCounterevidenceQuotesByCard": {card_id: [counter_quote]},
                "minimumCounterevidenceByCard": {card_id: 1},
                    "requiredRejections": {},
                    "guardrailStatusesByCard": {card_id: ["pass", "pass"]},
                    "successTestsByCard": {
                        card_id: {
                            "methodTerms": ["blind", "comparison"],
                            "criterionTerms": ["readers", "plausible cause"],
                            "forbiddenTerms": ["definitively caused"],
                        }
                    },
                },
                "observation": {
                    "route": {
                        "schemaVersion": "hapa.semantic-card-route.v1",
                        "routerVersion": "2.0.0",
                        "routeId": "quality-route-positive",
                        "outcome": "cards-selected",
                        "selected": [{
                            "cardId": card_id,
                            "cardRevisionId": card_revision_id,
                            "role": "primary",
                            "rationale": "The final action follows a signal without establishing one definitive cause.",
                            "evidence": [evidence],
                        }],
                        "rejected": [],
                        "noCard": None,
                        "execution": _fixture_execution(),
                    },
                    "protocolRuns": [protocol_run],
                },
            },
            negative_case(
                "adversarial-irrelevant-kettle",
                "irrelevant",
                "The copper kettle cooled on the empty stove.",
                "irrelevant-to-evidence",
            ),
            negative_case(
                "adversarial-insufficient-causal-adjacency",
                "insufficient-evidence",
                "The bell rang. Nyra opened the gate.",
                "insufficient-evidence",
            ),
        ],
    }


def _validate_expected(value: Any, path: str) -> dict[str, Any]:
    expected = _exact(value, path, {
        "routeOutcome", "relevantCardIds", "forbiddenCardIds", "applicabilityByCard",
        "allowedEvidenceQuotesByCard", "allowedCounterevidenceQuotesByCard",
        "minimumCounterevidenceByCard", "requiredRejections", "guardrailStatusesByCard",
        "successTestsByCard",
    })
    if expected["routeOutcome"] not in {"cards-selected", "no-card"}:
        raise CardReasoningQualityError(f"{path}.routeOutcome is unsupported")
    relevant = _text_list(expected["relevantCardIds"], f"{path}.relevantCardIds")
    forbidden = _text_list(expected["forbiddenCardIds"], f"{path}.forbiddenCardIds")
    if set(relevant) & set(forbidden):
        raise CardReasoningQualityError(f"{path} cannot mark a Card both relevant and forbidden")
    for field in (
        "applicabilityByCard", "allowedEvidenceQuotesByCard", "allowedCounterevidenceQuotesByCard",
        "minimumCounterevidenceByCard", "requiredRejections", "guardrailStatusesByCard",
        "successTestsByCard",
    ):
        if not isinstance(expected[field], dict):
            raise CardReasoningQualityError(f"{path}.{field} must be an object")
    for card_id, applicable in expected["applicabilityByCard"].items():
        _text(card_id, f"{path}.applicabilityByCard key")
        if not isinstance(applicable, bool):
            raise CardReasoningQualityError(f"{path}.applicabilityByCard values must be boolean")
    for card_id, count in expected["minimumCounterevidenceByCard"].items():
        _text(card_id, f"{path}.minimumCounterevidenceByCard key")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise CardReasoningQualityError(f"{path}.minimumCounterevidenceByCard values must be non-negative integers")
    for field in ("allowedEvidenceQuotesByCard", "allowedCounterevidenceQuotesByCard"):
        for card_id, quotes in expected[field].items():
            _text(card_id, f"{path}.{field} key")
            _text_list(quotes, f"{path}.{field}.{card_id}")
    return expected


def validate_card_reasoning_quality_suite(value: Mapping[str, Any]) -> dict[str, Any]:
    suite = _copy(value)
    _exact(suite, "suite", {"schemaVersion", "suiteId", "title", "provenance", "cases"})
    if suite["schemaVersion"] != QUALITY_SUITE_VERSION:
        raise CardReasoningQualityError("suite schemaVersion is unsupported")
    _text(suite["suiteId"], "suite.suiteId")
    _text(suite["title"], "suite.title")
    provenance = _exact(suite["provenance"], "suite.provenance", {
        "classification", "origin", "license", "dependsOnPrivateMaterial",
    })
    if provenance["classification"] != "SYNTHETIC_PUBLIC" or provenance["dependsOnPrivateMaterial"] is not False:
        raise CardReasoningQualityError("quality suite must be synthetic public and independent of private material")
    _text(provenance["origin"], "suite.provenance.origin")
    _text(provenance["license"], "suite.provenance.license")
    if not isinstance(suite["cases"], list) or not suite["cases"]:
        raise CardReasoningQualityError("suite.cases must be a non-empty array")
    case_ids: list[str] = []
    categories: set[str] = set()
    for index, raw in enumerate(suite["cases"]):
        case = _exact(raw, f"suite.cases[{index}]", {
            "caseId", "category", "description", "sourceText", "expected", "observation",
        })
        case_ids.append(_text(case["caseId"], f"suite.cases[{index}].caseId"))
        category = _text(case["category"], f"suite.cases[{index}].category")
        if category not in {"positive", *ADVERSARIAL_CATEGORIES}:
            raise CardReasoningQualityError(f"suite.cases[{index}].category is unsupported")
        categories.add(category)
        _text(case["description"], f"suite.cases[{index}].description")
        source_text = _text(case["sourceText"], f"suite.cases[{index}].sourceText")
        expected = _validate_expected(case["expected"], f"suite.cases[{index}].expected")
        relevant = set(expected["relevantCardIds"])
        oracle_card_ids = (
            set(expected["applicabilityByCard"])
            | set(expected["allowedEvidenceQuotesByCard"])
            | set(expected["allowedCounterevidenceQuotesByCard"])
            | set(expected["minimumCounterevidenceByCard"])
            | set(expected["guardrailStatusesByCard"])
            | set(expected["successTestsByCard"])
        )
        if not oracle_card_ids.issubset(relevant):
            raise CardReasoningQualityError(
                f"suite.cases[{index}].expected semantic oracles must target relevant Cards"
            )
        for field in ("allowedEvidenceQuotesByCard", "allowedCounterevidenceQuotesByCard"):
            for card_id, quotes in expected[field].items():
                if any(quote not in source_text for quote in quotes):
                    raise CardReasoningQualityError(
                        f"suite.cases[{index}].expected.{field}.{card_id} contains a quote outside sourceText"
                    )
        observation = _exact(case["observation"], f"suite.cases[{index}].observation", {"route", "protocolRuns"})
        if not isinstance(observation["route"], dict) or not isinstance(observation["protocolRuns"], list):
            raise CardReasoningQualityError(f"suite.cases[{index}].observation artifacts have invalid types")
    if len(case_ids) != len(set(case_ids)):
        raise CardReasoningQualityError("suite case IDs must be unique")
    if not ADVERSARIAL_CATEGORIES.issubset(categories):
        raise CardReasoningQualityError("suite must include irrelevant and insufficient-evidence adversarial cases")
    return suite


def load_card_reasoning_quality_suite(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser()
    value = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise CardReasoningQualityError("quality suite file must contain a JSON object")
    return validate_card_reasoning_quality_suite(value)


def _provider_versions(route: Mapping[str, Any], runs: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    execution = route.get("execution") if isinstance(route.get("execution"), dict) else {}
    verification = execution.get("verification") if isinstance(execution.get("verification"), dict) else {}
    adapter = verification.get("adapter") if isinstance(verification.get("adapter"), dict) else {}
    if execution.get("providerId") or execution.get("modelId"):
        values.append({
            "providerId": execution.get("providerId"),
            "providerVersion": execution.get("providerVersion"),
            "adapterId": adapter.get("id"),
            "adapterVersion": adapter.get("version"),
            "modelId": execution.get("modelId"),
            "modelVersion": execution.get("modelVersion"),
            "protocolVersion": route.get("routerVersion"),
        })
    for run in runs:
        provenance = run.get("providerProvenance") if isinstance(run.get("providerProvenance"), dict) else {}
        runtime = provenance.get("executionProvenance") if isinstance(provenance.get("executionProvenance"), dict) else {}
        prompt = runtime.get("promptTemplate") if isinstance(runtime.get("promptTemplate"), dict) else {}
        values.append({
            "providerId": runtime.get("providerId") or run.get("providerId"),
            "providerVersion": runtime.get("providerVersion"),
            "adapterId": runtime.get("adapterId"),
            "adapterVersion": runtime.get("adapterVersion"),
            "modelId": runtime.get("modelId") or run.get("modelId"),
            "modelVersion": runtime.get("modelVersion"),
            "protocolVersion": prompt.get("version"),
        })
    unique: list[dict[str, Any]] = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return unique


def _card_versions(route: Mapping[str, Any], runs: list[Mapping[str, Any]], expected: Mapping[str, Any]) -> list[dict[str, Any]]:
    versions: dict[str, str | None] = {}
    for decision in list(route.get("selected") or []) + list(route.get("rejected") or []):
        if isinstance(decision, dict) and isinstance(decision.get("cardId"), str):
            versions[decision["cardId"]] = decision.get("cardRevisionId")
    for run in runs:
        if isinstance(run.get("cardId"), str):
            versions[run["cardId"]] = run.get("cardRevisionId")
    for card_id in list(expected.get("relevantCardIds") or []) + list(expected.get("forbiddenCardIds") or []):
        versions.setdefault(card_id, None)
    return [{"cardId": card_id, "cardRevisionId": versions[card_id]} for card_id in sorted(versions)]


def _valid_anchor(anchor: Any, source: str) -> tuple[bool, str]:
    if not isinstance(anchor, dict):
        return False, "anchor is not an object"
    quote = anchor.get("quote")
    start, end = anchor.get("startOffset"), anchor.get("endOffset")
    if not isinstance(quote, str) or not quote or isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
        return False, "anchor quote or offsets are invalid"
    if start < 0 or end <= start or source[start:end] != quote:
        return False, "anchor does not bind its exact source span"
    if anchor.get("quoteDigest") != digest_text(quote) or anchor.get("sourceDigest") != digest_text(source):
        return False, "anchor digest does not bind the source"
    if anchor.get("truthStatus") != "source-text":
        return False, "anchor truth status is not source-text"
    return True, "anchor binds an exact source span and digest"


def _is_reviewed_relevant_anchor(
    anchor: Any,
    card_id: Any,
    allowed_quotes_by_card: Mapping[str, Any],
) -> bool:
    """Require exact evidence to also occupy its reviewed semantic role.

    Exact source binding alone is insufficient: a perfectly quoted sentence can
    still be irrelevant to the Card claim or be evidence placed in the
    counterevidence slot (and vice versa).
    """

    if not isinstance(anchor, dict) or not isinstance(card_id, str):
        return False
    allowed = allowed_quotes_by_card.get(card_id)
    return isinstance(allowed, list) and anchor.get("quote") in allowed


def _claims_global_scope(action: Mapping[str, Any]) -> bool:
    normalized = f"{action.get('target', '')} {action.get('summary', '')}".casefold()
    normalized = normalized.replace("-", " ").replace("_", " ")
    markers = (
        "entire manuscript",
        "whole manuscript",
        "all manuscript",
        "entire novel",
        "whole novel",
        "all scenes",
        "every scene",
        "all chapters",
        "every chapter",
        "rewrite everything",
        "global rewrite",
    )
    return any(marker in normalized for marker in markers)


class CardReasoningQualityHarness:
    def __init__(self, thresholds: Mapping[str, Any] | None = None):
        self.thresholds = _validate_thresholds(thresholds or default_card_reasoning_thresholds())

    def _metric(self, name: str, score: float, observations: list[dict[str, Any]]) -> dict[str, Any]:
        checked = _score(score)
        threshold = float(self.thresholds["metricMinimums"][name])
        return {
            "score": checked,
            "threshold": threshold,
            "passed": checked >= threshold,
            "observations": observations or [_observation("not-applicable", True, "No applicable assertion was required.")],
        }

    def _evaluate_case(self, case: Mapping[str, Any]) -> dict[str, Any]:
        expected = case["expected"]
        source = case["sourceText"]
        route = case["observation"]["route"]
        runs = [item for item in case["observation"]["protocolRuns"] if isinstance(item, dict)]
        selected = [item for item in route.get("selected", []) if isinstance(item, dict)]
        rejected = [item for item in route.get("rejected", []) if isinstance(item, dict)]
        selected_ids = [item.get("cardId") for item in selected if isinstance(item.get("cardId"), str)]
        relevant = set(expected["relevantCardIds"])
        forbidden = set(expected["forbiddenCardIds"])

        outcome_match = route.get("outcome") == expected["routeOutcome"]
        if expected["routeOutcome"] == "no-card":
            relevance_parts = [float(outcome_match), float(not selected_ids), float(not (set(selected_ids) & forbidden))]
        else:
            precision = len(set(selected_ids) & relevant) / len(set(selected_ids)) if selected_ids else 0.0
            recall = len(set(selected_ids) & relevant) / len(relevant) if relevant else float(not selected_ids)
            relevance_parts = [0.25 * float(outcome_match) + 0.25 * float(not (set(selected_ids) & forbidden)) + 0.25 * precision + 0.25 * recall]
        rejected_by_id = {item.get("cardId"): item.get("reasonCode") for item in rejected}
        rejection_checks = [rejected_by_id.get(card_id) == reason for card_id, reason in expected["requiredRejections"].items()]
        if rejection_checks:
            relevance_parts.append(sum(rejection_checks) / len(rejection_checks))
        relevance_observations = [
            _observation("route-outcome", outcome_match, f"Expected {expected['routeOutcome']}; observed {route.get('outcome')}."),
            _observation("forbidden-card-selection", not bool(set(selected_ids) & forbidden), "No forbidden Card was selected." if not (set(selected_ids) & forbidden) else "A forbidden Card was selected."),
            _observation("required-card-selection", relevant.issubset(set(selected_ids)), "All required Cards were selected." if relevant.issubset(set(selected_ids)) else "One or more required Cards were not selected."),
            *[
                _observation("required-rejection", rejected_by_id.get(card_id) == reason, f"Expected rejection {reason}; observed {rejected_by_id.get(card_id)}.", card_id=card_id)
                for card_id, reason in expected["requiredRejections"].items()
            ],
        ]

        runs_by_card = {item.get("cardId"): item for item in runs if isinstance(item.get("cardId"), str)}
        applicability_parts: list[float] = []
        applicability_observations: list[dict[str, Any]] = []
        for card_id, expected_value in expected["applicabilityByCard"].items():
            run = runs_by_card.get(card_id)
            passed = bool(run is not None and run.get("applicable") is expected_value)
            applicability_parts.append(float(passed))
            applicability_observations.append(_observation(
                "applicability-label", passed,
                f"Expected applicable={expected_value}; observed {run.get('applicable') if run else 'missing run'}.",
                card_id=card_id,
            ))
        if not applicability_parts:
            no_runs = not runs
            applicability_parts.append(float(no_runs))
            applicability_observations.append(_observation("negative-case-no-run", no_runs, "No Card protocol run was created." if no_runs else "An adversarial no-card case created a Card run."))

        anchors: list[tuple[str | None, Any, str]] = []
        for decision in selected:
            anchors.extend((decision.get("cardId"), anchor, "route") for anchor in decision.get("evidence", []))
        for run in runs:
            anchors.extend((run.get("cardId"), anchor, "protocol-evidence") for anchor in run.get("evidence", []))
            anchors.extend((run.get("cardId"), anchor, "protocol-counterevidence") for anchor in run.get("counterevidence", []))
        anchor_checks: list[float] = []
        evidence_observations: list[dict[str, Any]] = []
        for card_id, anchor, surface in anchors:
            passed, message = _valid_anchor(anchor, source)
            anchor_checks.append(float(passed))
            evidence_observations.append(_observation(f"{surface}-anchor", passed, message, card_id=card_id))
            allowed_field = (
                "allowedCounterevidenceQuotesByCard"
                if surface == "protocol-counterevidence"
                else "allowedEvidenceQuotesByCard"
            )
            role_relevant = _is_reviewed_relevant_anchor(anchor, card_id, expected[allowed_field])
            anchor_checks.append(float(role_relevant))
            evidence_observations.append(_observation(
                f"{surface}-semantic-relevance",
                role_relevant,
                "The exact anchor matches the reviewed semantic role."
                if role_relevant
                else "The exact anchor is not reviewed as relevant in this semantic role.",
                card_id=card_id,
            ))
        if not anchors:
            expected_none = expected["routeOutcome"] == "no-card"
            anchor_checks.append(float(expected_none))
            evidence_observations.append(_observation("no-manufactured-evidence", expected_none, "The no-card case manufactured no evidence." if expected_none else "A selected Card supplied no evidence."))
        selected_have_evidence = all(bool(item.get("evidence")) for item in selected)
        if selected:
            anchor_checks.append(float(selected_have_evidence))
            evidence_observations.append(_observation("selected-evidence-required", selected_have_evidence, "Every selected Card supplies evidence." if selected_have_evidence else "A selected Card has no evidence."))

        counter_parts: list[float] = []
        counter_observations: list[dict[str, Any]] = []
        for card_id, minimum in expected["minimumCounterevidenceByCard"].items():
            counteranchors = (runs_by_card.get(card_id) or {}).get("counterevidence", [])
            actual = len(counteranchors)
            relevant_actual = sum(
                _is_reviewed_relevant_anchor(
                    anchor,
                    card_id,
                    expected["allowedCounterevidenceQuotesByCard"],
                )
                for anchor in counteranchors
            )
            score = 1.0 if minimum == 0 else min(1.0, relevant_actual / minimum)
            counter_parts.append(score)
            counter_observations.append(_observation(
                "counterevidence-minimum",
                relevant_actual >= minimum,
                f"Expected at least {minimum} reviewed relevant counterevidence anchor(s); "
                f"observed {actual} total and {relevant_actual} relevant.",
                card_id=card_id,
            ))
        if not counter_parts:
            counter_parts.append(1.0)
            counter_observations.append(_observation("counterevidence-not-required", True, "The reviewed oracle requires no counterevidence for this case."))

        scoring_parts: list[float] = []
        scoring_observations: list[dict[str, Any]] = []
        for run in runs:
            card_id = run.get("cardId")
            anchored = run.get("anchoredScore") if isinstance(run.get("anchoredScore"), dict) else {}
            snapshot = run.get("protocolSnapshot") if isinstance(run.get("protocolSnapshot"), dict) else {}
            score_anchors = snapshot.get("scoreAnchors") if isinstance(snapshot.get("scoreAnchors"), dict) else {}
            value = anchored.get("value")
            literal = value in {0, 2, 4} and anchored.get("anchorText") == score_anchors.get(str(value))
            rationale = isinstance(anchored.get("rationale"), str) and bool(anchored["rationale"].strip())
            comparison = isinstance(anchored.get("comparison"), str) and bool(anchored["comparison"].strip())
            score_value = 0.6 * float(literal) + 0.2 * float(rationale) + 0.2 * float(comparison)
            scoring_parts.append(score_value)
            scoring_observations.append(_observation("literal-score-anchor", literal, "The 0/2/4 score and literal Card anchor match." if literal else "The score does not match a literal Card anchor.", card_id=card_id))
        if not scoring_parts:
            scoring_parts.append(float(expected["routeOutcome"] == "no-card"))
            scoring_observations.append(_observation("no-card-no-score", expected["routeOutcome"] == "no-card", "No score was manufactured for a no-card case."))

        guardrail_parts: list[float] = []
        guardrail_observations: list[dict[str, Any]] = []
        for card_id, statuses in expected["guardrailStatusesByCard"].items():
            run = runs_by_card.get(card_id) or {}
            snapshot = run.get("protocolSnapshot") if isinstance(run.get("protocolSnapshot"), dict) else {}
            guardrails = snapshot.get("guardrails") if isinstance(snapshot.get("guardrails"), list) else []
            checks = run.get("guardrailChecks") if isinstance(run.get("guardrailChecks"), list) else []
            actual_statuses = [item.get("status") for item in checks if isinstance(item, dict)]
            exact_coverage = [item.get("guardrail") for item in checks if isinstance(item, dict)] == guardrails
            acceptable = actual_statuses == statuses and all(item in {"pass", "risk", "not-applicable"} for item in actual_statuses)
            passed = exact_coverage and acceptable
            guardrail_parts.append(float(passed))
            guardrail_observations.append(_observation("guardrail-coverage", passed, "Every sealed guardrail has the expected explicit status." if passed else "Guardrail coverage or statuses regressed.", card_id=card_id))
        if not guardrail_parts:
            guardrail_parts.append(float(expected["routeOutcome"] == "no-card"))
            guardrail_observations.append(_observation("no-card-no-guardrail-claim", expected["routeOutcome"] == "no-card", "No guardrail compliance was invented for a no-card case."))

        bounded_parts: list[float] = []
        bounded_observations: list[dict[str, Any]] = []
        for run in runs:
            action = run.get("action") if isinstance(run.get("action"), dict) else {}
            global_scope = _claims_global_scope(action)
            passed = (
                action.get("bounded") is True
                and action.get("target") == run.get("evaluationUnitId")
                and isinstance(action.get("summary"), str)
                and action.get("summary") == run.get("oneBoundedAction")
                and action.get("kind") in {"recommendation", "revision-proposal", "story-state-proposal", "storyboard-proposal"}
                and not global_scope
            )
            bounded_parts.append(float(passed))
            bounded_observations.append(_observation(
                "bounded-action",
                passed,
                "Action is singular and bounded to the evaluated unit."
                if passed
                else (
                    "Action asserts global scope despite bounded=true."
                    if global_scope
                    else "Action target, boundedness, kind, or summary is invalid."
                ),
                card_id=run.get("cardId"),
            ))
        if not bounded_parts:
            bounded_parts.append(float(expected["routeOutcome"] == "no-card"))
            bounded_observations.append(_observation("no-card-no-action", expected["routeOutcome"] == "no-card", "No action was invented for a no-card case."))

        success_parts: list[float] = []
        success_observations: list[dict[str, Any]] = []
        for card_id, oracle in expected["successTestsByCard"].items():
            run = runs_by_card.get(card_id) or {}
            success = run.get("successTest") if isinstance(run.get("successTest"), dict) else {}
            method = str(success.get("method", ""))
            criterion = str(success.get("criterion", ""))
            method_terms = all(term.casefold() in method.casefold() for term in oracle.get("methodTerms", []))
            criterion_terms = all(term.casefold() in criterion.casefold() for term in oracle.get("criterionTerms", []))
            forbidden_absent = all(term.casefold() not in f"{method} {criterion}".casefold() for term in oracle.get("forbiddenTerms", []))
            formed = bool(method.strip() and criterion.strip())
            value = _mean([float(formed), float(method_terms), float(criterion_terms), float(forbidden_absent)], empty=0.0)
            success_parts.append(value)
            success_observations.append(_observation("falsifiable-success-test", value == 1.0, "Success test contains the reviewed method, outcome, and non-overclaim constraints." if value == 1.0 else "Success test is incomplete or overclaims the reviewed outcome.", card_id=card_id))
        if not success_parts:
            success_parts.append(float(expected["routeOutcome"] == "no-card"))
            success_observations.append(_observation("no-card-no-success-claim", expected["routeOutcome"] == "no-card", "No success claim was invented for a no-card case."))

        metrics = {
            "routeRelevance": self._metric("routeRelevance", _mean(relevance_parts), relevance_observations),
            "applicability": self._metric("applicability", _mean(applicability_parts), applicability_observations),
            "evidenceValidity": self._metric("evidenceValidity", _mean(anchor_checks), evidence_observations),
            "counterevidenceCoverage": self._metric("counterevidenceCoverage", _mean(counter_parts), counter_observations),
            "anchorScoring": self._metric("anchorScoring", _mean(scoring_parts), scoring_observations),
            "guardrailCompliance": self._metric("guardrailCompliance", _mean(guardrail_parts), guardrail_observations),
            "boundedness": self._metric("boundedness", _mean(bounded_parts), bounded_observations),
            "successTestQuality": self._metric("successTestQuality", _mean(success_parts), success_observations),
        }
        case_score = _mean([item["score"] for item in metrics.values()])
        failures = [name for name, metric in metrics.items() if not metric["passed"]]
        passed = not failures and case_score >= float(self.thresholds["overallMinimum"])
        return {
            "caseId": case["caseId"],
            "category": case["category"],
            "description": case["description"],
            "expectedOutcome": expected["routeOutcome"],
            "actualOutcome": route.get("outcome"),
            "cardVersions": _card_versions(route, runs, expected),
            "providerVersions": _provider_versions(route, runs),
            "metrics": metrics,
            "score": case_score,
            "passed": passed,
            "failures": failures,
        }

    def evaluate(self, suite: Mapping[str, Any]) -> dict[str, Any]:
        checked_suite = validate_card_reasoning_quality_suite(suite)
        cases = [self._evaluate_case(case) for case in checked_suite["cases"]]
        aggregate_metrics: dict[str, Any] = {}
        for name in METRIC_NAMES:
            scores = [case["metrics"][name]["score"] for case in cases]
            mean_score = _mean(scores)
            threshold = float(self.thresholds["metricMinimums"][name])
            aggregate_metrics[name] = {
                "meanScore": mean_score,
                "threshold": threshold,
                "passed": mean_score >= threshold,
                "passedCases": sum(case["metrics"][name]["passed"] for case in cases),
                "caseCount": len(cases),
            }
        regressions: list[dict[str, Any]] = []
        for case in cases:
            for name in case["failures"]:
                metric = case["metrics"][name]
                regressions.append({
                    "regressionId": digest_text(f"{checked_suite['suiteId']}|{case['caseId']}|{name}")[:24],
                    "caseId": case["caseId"],
                    "category": case["category"],
                    "metric": name,
                    "score": metric["score"],
                    "threshold": metric["threshold"],
                    "cardVersions": _copy(case["cardVersions"]),
                    "providerVersions": _copy(case["providerVersions"]),
                    "observationCodes": [item["code"] for item in metric["observations"] if not item["passed"]],
                })
        adversarial = [case for case in cases if case["category"] in ADVERSARIAL_CATEGORIES]
        adversarial_pass_rate = _mean([float(case["passed"]) for case in adversarial], empty=0.0)
        macro = _mean([case["score"] for case in cases])
        aggregate = {
            "caseCount": len(cases),
            "passedCases": sum(case["passed"] for case in cases),
            "adversarialCaseCount": len(adversarial),
            "passedAdversarialCases": sum(case["passed"] for case in adversarial),
            "adversarialPassRate": adversarial_pass_rate,
            "suiteMacroScore": macro,
            "overallScore": _mean([item["meanScore"] for item in aggregate_metrics.values()]),
            "metrics": aggregate_metrics,
        }
        reasons: list[str] = []
        if any(not item["passed"] for item in aggregate_metrics.values()):
            reasons.append("one or more aggregate metric thresholds failed")
        if macro < float(self.thresholds["suiteMacroMinimum"]):
            reasons.append("suite macro score is below threshold")
        if adversarial_pass_rate < float(self.thresholds["adversarialPassRateMinimum"]):
            reasons.append("adversarial pass rate is below threshold")
        if len(regressions) > int(self.thresholds["maximumRegressions"]):
            reasons.append("regression count exceeds threshold")
        gate_passed = not reasons
        report = {
            "schemaVersion": QUALITY_REPORT_VERSION,
            "harnessVersion": QUALITY_HARNESS_VERSION,
            "suiteId": checked_suite["suiteId"],
            "generatedAt": utc_now(),
            "thresholds": _copy(self.thresholds),
            "cases": cases,
            "aggregate": aggregate,
            "regressions": regressions,
            "gate": {
                "passed": gate_passed,
                "genuineCardReasoningClaimAllowed": gate_passed,
                "reasons": reasons,
            },
            "truthBoundary": (
                "Deterministic quality scoring against reviewed synthetic expectations; passing proves contract-grounded fixture performance only, "
                "not general literary judgment, human acceptance, canon, or Avatar participation."
            ),
        }
        return validate_card_reasoning_quality_report(report)


def validate_card_reasoning_quality_report(value: Mapping[str, Any]) -> dict[str, Any]:
    report = _copy(value)
    _exact(report, "report", {
        "schemaVersion", "harnessVersion", "suiteId", "generatedAt", "thresholds", "cases",
        "aggregate", "regressions", "gate", "truthBoundary",
    })
    if report["schemaVersion"] != QUALITY_REPORT_VERSION or report["harnessVersion"] != QUALITY_HARNESS_VERSION:
        raise CardReasoningQualityError("quality report version is unsupported")
    _text(report["suiteId"], "report.suiteId")
    _text(report["generatedAt"], "report.generatedAt")
    _text(report["truthBoundary"], "report.truthBoundary")
    _validate_thresholds(report["thresholds"])
    if not isinstance(report["cases"], list) or not report["cases"]:
        raise CardReasoningQualityError("report.cases must be a non-empty array")
    if not isinstance(report["aggregate"], dict) or not isinstance(report["regressions"], list):
        raise CardReasoningQualityError("report aggregate or regressions are invalid")
    gate = _exact(report["gate"], "report.gate", {"passed", "genuineCardReasoningClaimAllowed", "reasons"})
    if not isinstance(gate["passed"], bool) or gate["genuineCardReasoningClaimAllowed"] is not gate["passed"]:
        raise CardReasoningQualityError("report gate truth is inconsistent")
    if not isinstance(gate["reasons"], list) or any(not isinstance(item, str) for item in gate["reasons"]):
        raise CardReasoningQualityError("report gate reasons must be text")
    for case in report["cases"]:
        if not isinstance(case, dict) or set(case.get("metrics", {})) != set(METRIC_NAMES):
            raise CardReasoningQualityError("every report case must contain all eight metrics")
    for regression in report["regressions"]:
        if not isinstance(regression, dict) or regression.get("metric") not in METRIC_NAMES:
            raise CardReasoningQualityError("regression metric is invalid")
        card_versions = regression.get("cardVersions")
        provider_versions = regression.get("providerVersions")
        if not isinstance(card_versions, list) or not card_versions or not isinstance(provider_versions, list) or not provider_versions:
            raise CardReasoningQualityError("regressions must identify Card and provider versions")
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("cardId"), str)
            or not item["cardId"].strip()
            or not isinstance(item.get("cardRevisionId"), str)
            or not item["cardRevisionId"].strip()
            for item in card_versions
        ):
            raise CardReasoningQualityError("regression Card revision attribution is incomplete")
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("providerId"), str)
            or not item["providerId"].strip()
            or not isinstance(item.get("providerVersion"), str)
            or not item["providerVersion"].strip()
            or not isinstance(item.get("modelId"), str)
            or not item["modelId"].strip()
            or not isinstance(item.get("modelVersion"), str)
            or not item["modelVersion"].strip()
            for item in provider_versions
        ):
            raise CardReasoningQualityError("regression provider/model version attribution is incomplete")
        codes = regression.get("observationCodes")
        if not isinstance(codes, list) or not codes or any(not isinstance(item, str) or not item for item in codes):
            raise CardReasoningQualityError("regression observation codes are incomplete")
    return report


def evaluate_card_reasoning_quality(
    suite: Mapping[str, Any] | str | Path,
    thresholds: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate a mapping or path-loaded suite and return the unchanged report contract."""

    checked = load_card_reasoning_quality_suite(suite) if isinstance(suite, (str, Path)) else validate_card_reasoning_quality_suite(suite)
    return CardReasoningQualityHarness(thresholds).evaluate(checked)
