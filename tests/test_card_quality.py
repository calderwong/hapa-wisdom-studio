import copy
import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_quality import (
    METRIC_NAMES,
    QUALITY_REPORT_VERSION,
    QUALITY_SUITE_VERSION,
    QUALITY_THRESHOLDS_VERSION,
    CardReasoningQualityError,
    default_card_reasoning_quality_suite,
    default_card_reasoning_thresholds,
    evaluate_card_reasoning_quality,
    load_card_reasoning_quality_suite,
    validate_card_reasoning_quality_report,
    validate_card_reasoning_quality_suite,
)
from hapa_wisdom_studio.cards import digest_text


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "card_reasoning_quality" / "adversarial_suite.json"
SCHEMAS = ROOT / "schemas"


class CardReasoningQualityHarnessTests(unittest.TestCase):
    def setUp(self):
        self.suite = default_card_reasoning_quality_suite()

    def positive_case(self, suite=None):
        return (suite or self.suite)["cases"][0]

    def positive_run(self, suite=None):
        return self.positive_case(suite)["observation"]["protocolRuns"][0]

    def assert_metric_regression(self, report, metric, case_id="causal-ambiguity-positive"):
        self.assertFalse(report["gate"]["passed"])
        self.assertFalse(report["gate"]["genuineCardReasoningClaimAllowed"])
        matching = [
            item
            for item in report["regressions"]
            if item["caseId"] == case_id and item["metric"] == metric
        ]
        self.assertTrue(matching, f"missing {metric} regression: {report['regressions']}")
        for regression in matching:
            self.assertIn(
                {
                    "cardId": "NAR-007",
                    "cardRevisionId": "cardrev-nar-007-quality-v1",
                },
                regression["cardVersions"],
            )
            self.assertTrue(
                any(
                    item["providerId"] == "fixture-provider"
                    and item["providerVersion"] == "1.0.0"
                    and item["modelId"] == "fixture-model"
                    and item["modelVersion"] == "1.0.0"
                    for item in regression["providerVersions"]
                )
            )
            self.assertTrue(regression["observationCodes"])

    def test_embedded_suite_passes_all_eight_machine_readable_quality_gates(self):
        report = evaluate_card_reasoning_quality(self.suite)

        self.assertEqual(QUALITY_REPORT_VERSION, report["schemaVersion"])
        self.assertTrue(report["gate"]["passed"])
        self.assertTrue(report["gate"]["genuineCardReasoningClaimAllowed"])
        self.assertEqual([], report["regressions"])
        self.assertEqual(set(METRIC_NAMES), set(report["aggregate"]["metrics"]))
        self.assertEqual(1.0, report["aggregate"]["suiteMacroScore"])
        self.assertEqual(2, report["aggregate"]["adversarialCaseCount"])
        self.assertEqual(1.0, report["aggregate"]["adversarialPassRate"])
        self.assertIn("synthetic", report["truthBoundary"].casefold())
        self.assertIn("not general literary judgment", report["truthBoundary"])
        validate_card_reasoning_quality_report(report)

    def test_external_fixture_is_exact_embedded_mirror_and_path_loadable(self):
        loaded = load_card_reasoning_quality_suite(FIXTURE)

        self.assertEqual(self.suite, loaded)
        self.assertTrue(evaluate_card_reasoning_quality(FIXTURE)["gate"]["passed"])

    def test_exact_but_irrelevant_anchor_fails_route_and_evidence_quality(self):
        case = self.suite["cases"][1]
        source = case["sourceText"]
        exact_irrelevant_anchor = {
            "quote": source,
            "quoteDigest": digest_text(source),
            "startOffset": 0,
            "endOffset": len(source),
            "sourceDigest": digest_text(source),
            "truthStatus": "source-text",
        }
        route = case["observation"]["route"]
        route["outcome"] = "cards-selected"
        route["selected"] = [
            {
                "cardId": "NAR-007",
                "cardRevisionId": "cardrev-nar-007-quality-v1",
                "role": "primary",
                "rationale": "A source-exact sentence was incorrectly treated as semantically relevant.",
                "evidence": [exact_irrelevant_anchor],
            }
        ]
        route["noCard"] = None

        validate_card_reasoning_quality_suite(self.suite)
        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(
            report,
            "routeRelevance",
            case_id="adversarial-irrelevant-kettle",
        )
        self.assert_metric_regression(
            report,
            "evidenceValidity",
            case_id="adversarial-irrelevant-kettle",
        )
        evidence_regression = next(
            item
            for item in report["regressions"]
            if item["caseId"] == "adversarial-irrelevant-kettle"
            and item["metric"] == "evidenceValidity"
        )
        self.assertIn("route-semantic-relevance", evidence_regression["observationCodes"])

    def test_wrong_applicability_label_fails_applicability_quality(self):
        self.positive_run()["applicable"] = False

        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "applicability")
        self.assertEqual(
            ["applicability-label"],
            next(
                item["observationCodes"]
                for item in report["regressions"]
                if item["metric"] == "applicability"
            ),
        )

    def test_omitted_counterevidence_fails_counterevidence_quality(self):
        self.positive_run()["counterevidence"] = []

        validate_card_reasoning_quality_suite(self.suite)
        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "counterevidenceCoverage")
        self.assertIn(
            "counterevidence-minimum",
            next(
                item["observationCodes"]
                for item in report["regressions"]
                if item["metric"] == "counterevidenceCoverage"
            ),
        )

    def test_wrong_literal_score_anchor_fails_anchor_scoring_quality(self):
        run = self.positive_run()
        run["anchoredScore"]["anchorText"] = run["protocolSnapshot"]["scoreAnchors"]["4"]

        validate_card_reasoning_quality_suite(self.suite)
        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "anchorScoring")
        self.assertIn(
            "literal-score-anchor",
            next(
                item["observationCodes"]
                for item in report["regressions"]
                if item["metric"] == "anchorScoring"
            ),
        )

    def test_omitted_guardrail_check_fails_guardrail_compliance(self):
        self.positive_run()["guardrailChecks"].pop()

        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "guardrailCompliance")

    def test_bounded_true_global_action_fails_boundedness_quality(self):
        run = self.positive_run()
        global_action = "Rewrite the entire manuscript to force a single causal interpretation."
        run["action"]["summary"] = global_action
        run["action"]["bounded"] = True
        run["oneBoundedAction"] = global_action

        validate_card_reasoning_quality_suite(self.suite)
        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "boundedness")
        observation = next(
            metric
            for case in report["cases"]
            if case["caseId"] == "causal-ambiguity-positive"
            for metric in case["metrics"]["boundedness"]["observations"]
            if not metric["passed"]
        )
        self.assertIn("global scope", observation["message"])

    def test_vague_success_test_fails_success_test_quality(self):
        self.positive_run()["successTest"] = {
            "method": "Review it.",
            "criterion": "It feels better.",
        }

        validate_card_reasoning_quality_suite(self.suite)
        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "successTestQuality")

    def test_exact_source_binding_does_not_substitute_for_reviewed_semantic_role(self):
        run = self.positive_run()
        exact_but_wrong_role = copy.deepcopy(run["counterevidence"][0])
        run["evidence"] = [exact_but_wrong_role]
        self.positive_case()["observation"]["route"]["selected"][0]["evidence"] = [
            copy.deepcopy(exact_but_wrong_role)
        ]

        report = evaluate_card_reasoning_quality(self.suite)

        self.assert_metric_regression(report, "evidenceValidity")
        regression = next(
            item for item in report["regressions"] if item["metric"] == "evidenceValidity"
        )
        self.assertIn("route-semantic-relevance", regression["observationCodes"])
        self.assertIn("protocol-evidence-semantic-relevance", regression["observationCodes"])

    def test_thresholds_and_suite_fail_closed_when_contract_fields_are_missing(self):
        thresholds = default_card_reasoning_thresholds()
        del thresholds["metricMinimums"]["evidenceValidity"]
        with self.assertRaises(CardReasoningQualityError):
            evaluate_card_reasoning_quality(self.suite, thresholds)

        missing_category = copy.deepcopy(self.suite)
        missing_category["cases"] = [
            case
            for case in missing_category["cases"]
            if case["category"] != "insufficient-evidence"
        ]
        with self.assertRaisesRegex(CardReasoningQualityError, "insufficient-evidence"):
            validate_card_reasoning_quality_suite(missing_category)

        private_suite = copy.deepcopy(self.suite)
        private_suite["provenance"]["dependsOnPrivateMaterial"] = True
        with self.assertRaisesRegex(CardReasoningQualityError, "synthetic public"):
            validate_card_reasoning_quality_suite(private_suite)

    def test_regression_report_rejects_missing_card_or_provider_version_attribution(self):
        self.positive_run()["applicable"] = False
        report = evaluate_card_reasoning_quality(self.suite)
        self.assertTrue(report["regressions"])

        for field in ("cardVersions", "providerVersions"):
            malformed = copy.deepcopy(report)
            malformed["regressions"][0][field] = []
            with self.subTest(field=field):
                with self.assertRaisesRegex(CardReasoningQualityError, "Card and provider"):
                    validate_card_reasoning_quality_report(malformed)

    def test_quality_schema_documents_match_public_versions_and_metrics(self):
        suite_schema = json.loads(
            (SCHEMAS / "card-reasoning-quality-suite.schema.json").read_text(encoding="utf-8")
        )
        thresholds_schema = json.loads(
            (SCHEMAS / "card-reasoning-quality-thresholds.schema.json").read_text(encoding="utf-8")
        )
        report_schema = json.loads(
            (SCHEMAS / "card-reasoning-quality-report.schema.json").read_text(encoding="utf-8")
        )

        self.assertEqual(
            QUALITY_SUITE_VERSION,
            suite_schema["properties"]["schemaVersion"]["const"],
        )
        self.assertEqual(
            QUALITY_THRESHOLDS_VERSION,
            thresholds_schema["properties"]["schemaVersion"]["const"],
        )
        self.assertEqual(
            QUALITY_REPORT_VERSION,
            report_schema["properties"]["schemaVersion"]["const"],
        )
        self.assertEqual(
            set(METRIC_NAMES),
            set(thresholds_schema["properties"]["metricMinimums"]["required"]),
        )
        self.assertEqual(
            set(METRIC_NAMES),
            set(report_schema["$defs"]["caseMetrics"]["required"]),
        )
        self.assertIn("allowedEvidenceQuotesByCard", suite_schema["$defs"]["expected"]["required"])
        self.assertIn(
            "allowedCounterevidenceQuotesByCard",
            suite_schema["$defs"]["expected"]["required"],
        )


if __name__ == "__main__":
    unittest.main()
