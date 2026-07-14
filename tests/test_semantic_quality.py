from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import unittest
from pathlib import Path

from hapa_wisdom_studio.semantic_distiller import default_semantic_distillation_fixture
from hapa_wisdom_studio.semantic_quality import (
    OFFSET_BASIS,
    SEMANTIC_QUALITY_OBSERVATION_VERSION,
    SEMANTIC_QUALITY_REPORT_VERSION,
    SEMANTIC_QUALITY_SUITE_VERSION,
    SemanticQualityError,
    build_semantic_quality_case_from_golden,
    build_semantic_quality_observation,
    default_semantic_quality_thresholds,
    evaluate_semantic_quality,
    golden_semantic_quality_oracle,
    normalize_semantic_quality_observation,
    replay_semantic_quality_report,
    validate_semantic_quality_observation,
    validate_semantic_quality_report,
    validate_semantic_quality_suite,
    validate_semantic_quality_thresholds,
)


ROOT = Path(__file__).resolve().parent.parent
GOLDEN_ROOT = ROOT / "tests" / "fixtures" / "golden_narratives"
SPEC = importlib.util.spec_from_file_location("semantic_quality_golden_loader", GOLDEN_ROOT / "loader.py")
golden_loader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(golden_loader)


def digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def perfect_observation(source: str, oracle: dict, *, artifact_id: str = "perfect-observation") -> dict:
    source_digest = digest_text(source)
    anchors = [
        {
            "anchorId": item["anchorId"],
            "role": "evidence",
            "startOffset": item["startOffset"],
            "endOffset": item["endOffset"],
            "quote": item["quote"],
            "quoteDigest": item["quoteDigest"],
            "sourceDigest": source_digest,
            "offsetBasis": OFFSET_BASIS,
        }
        for item in oracle["anchors"]
    ]
    objects = [
        {
            "objectId": item["objectId"],
            "kind": item["kind"],
            "canonicalName": item["canonicalName"],
            "aliases": list(item["aliases"]),
            "anchorIds": list(item["anchorIds"]),
            "confidence": 1.0,
        }
        for item in oracle["objects"]
    ]
    relationships = [
        {
            "relationshipId": item["relationshipId"],
            "sourceRef": item["sourceObjectId"],
            "targetRef": item["targetObjectId"],
            "type": item["type"],
            "direction": item["direction"],
            "anchorIds": list(item["anchorIds"]),
            "confidence": 1.0,
        }
        for item in oracle["relationships"]
    ]
    claims = [
        {
            "claimId": item["claimId"],
            "kind": item["kind"],
            "subject": item["subject"],
            "predicate": item["predicate"],
            "object": item["object"],
            "status": item["status"],
            "anchorIds": list(item["anchorIds"]),
            "confidence": 1.0,
        }
        for item in oracle["claims"]
    ]
    return build_semantic_quality_observation(
        source,
        anchors=anchors,
        objects=objects,
        relationships=relationships,
        claims=claims,
        artifact_id=artifact_id,
    )


def reseal(source: str, observation: dict, *, artifact_id: str = "adversarial-observation") -> dict:
    return build_semantic_quality_observation(
        source,
        anchors=observation["anchors"],
        objects=observation["objects"],
        relationships=observation["relationships"],
        claims=observation["claims"],
        artifact_id=artifact_id,
    )


def body_keys(value):
    keys = set()
    if isinstance(value, dict):
        keys.update(value)
        for nested in value.values():
            keys.update(body_keys(nested))
    elif isinstance(value, list):
        for nested in value:
            keys.update(body_keys(nested))
    return keys


class SemanticQualityHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loaded = {
            entry["fixtureId"]: golden_loader.load_fixture(entry["fixtureId"])
            for entry in golden_loader.manifest()["fixtures"]
        }
        cases = []
        for fixture_id, loaded in cls.loaded.items():
            source, expected = loaded["text"], loaded["expected"]
            oracle = golden_semantic_quality_oracle(expected, source)
            observation = perfect_observation(source, oracle, artifact_id=f"perfect-{fixture_id}")
            options = {}
            if fixture_id == "third-bell-short-scene":
                prior_source = source + "\nPrior edition marker.\n"
                options = {
                    "category": "incremental",
                    "previous_source_text": prior_source,
                    "previous_observation": perfect_observation(
                        prior_source, oracle, artifact_id="perfect-third-bell-prior"
                    ),
                    "stable_object_ids": [item["objectId"] for item in oracle["objects"]],
                    "stable_relationship_ids": [item["relationshipId"] for item in oracle["relationships"]],
                    "stable_claim_ids": [item["claimId"] for item in oracle["claims"]],
                }
            cases.append(
                build_semantic_quality_case_from_golden(
                    expected, source, observation, **options
                )
            )
        cls.suite = {
            "schemaVersion": SEMANTIC_QUALITY_SUITE_VERSION,
            "suiteId": "hapa-semantic-quality-golden-v1",
            "provenance": {
                "classification": "SYNTHETIC_PUBLIC",
                "origin": "Repository-owned public golden narrative oracles",
                "license": "CC0-1.0",
                "dependsOnNonpublicMaterial": False,
            },
            "cases": sorted(cases, key=lambda item: item["caseId"]),
        }
        validate_semantic_quality_suite(cls.suite)

    def changed_suite(self, fixture_id: str, mutate) -> dict:
        suite = copy.deepcopy(self.suite)
        case = next(item for item in suite["cases"] if item["caseId"] == fixture_id)
        mutate(case)
        return suite

    def test_perfect_golden_suite_is_deterministic_body_free_and_replayable(self):
        first = evaluate_semantic_quality(self.suite)
        second = evaluate_semantic_quality(copy.deepcopy(self.suite))
        self.assertEqual(first, second)
        self.assertEqual(SEMANTIC_QUALITY_REPORT_VERSION, first["schemaVersion"])
        self.assertTrue(first["passed"])
        self.assertEqual(1.0, first["aggregate"]["metrics"]["objects"]["precision"])
        self.assertEqual(1.0, first["aggregate"]["metrics"]["relationships"]["recall"])
        self.assertEqual(1.0, first["aggregate"]["metrics"]["aliases"]["accuracy"])
        self.assertEqual(0.0, first["aggregate"]["metrics"]["claims"]["unsupportedRate"])
        self.assertEqual(1.0, first["aggregate"]["metrics"]["incremental"]["stability"])
        self.assertEqual("HEURISTIC_NON_SEMANTIC_BASELINE", first["heuristicBaseline"]["classification"])
        self.assertIn("no-relationship-reasoning", first["heuristicBaseline"]["limitations"])
        self.assertFalse(first["harness"]["manuscriptBodiesIncluded"])
        self.assertTrue(all(gate["passed"] for gate in first["gates"]))
        self.assertEqual(first, validate_semantic_quality_report(first))
        self.assertEqual(first, replay_semantic_quality_report(self.suite, first))

        encoded = json.dumps(first, ensure_ascii=False)
        short = self.loaded["third-bell-short-scene"]
        self.assertNotIn(short["text"], encoded)
        self.assertNotIn(short["expected"]["anchors"]["opening-key"]["quote"], encoded)
        self.assertTrue(
            {"sourceText", "text", "quote", "statement", "canonicalName", "subject", "object"}.isdisjoint(
                body_keys(first)
            )
        )

    def test_empty_output_cannot_game_zero_unsupported_claim_rate(self):
        suite = copy.deepcopy(self.suite)
        for case in suite["cases"]:
            case["observation"] = build_semantic_quality_observation(
                case["source"]["text"], anchors=[], objects=[], relationships=[], claims=[],
                artifact_id=f"empty-{case['caseId']}",
            )
        report = evaluate_semantic_quality(suite)
        metrics = report["aggregate"]["metrics"]
        self.assertFalse(report["passed"])
        self.assertEqual(0.0, metrics["claims"]["unsupportedRate"])
        self.assertEqual(0.0, metrics["claims"]["recall"])
        self.assertEqual(0.0, metrics["objects"]["recall"])
        self.assertEqual(0.0, metrics["relationships"]["recall"])
        failed = {gate["metric"] for gate in report["gates"] if not gate["passed"]}
        self.assertTrue({"claimRecall", "objectRecall", "relationshipRecall", "confidenceSampleCount"}.issubset(failed))

    def test_duplicate_and_spam_gaming_reduce_precision_calibration_and_claim_support(self):
        def mutate(case):
            observation = copy.deepcopy(case["observation"])
            original_object = copy.deepcopy(observation["objects"][0])
            original_object["objectId"] = "spam-object-duplicate"
            original_object["aliases"] = sorted(set([*original_object["aliases"], "Invented Alias"]))
            original_object["confidence"] = 1.0
            observation["objects"].append(original_object)
            original_relationship = copy.deepcopy(observation["relationships"][0])
            original_relationship["relationshipId"] = "spam-relationship-duplicate"
            observation["relationships"].append(original_relationship)
            original_claim = copy.deepcopy(observation["claims"][0])
            original_claim["claimId"] = "spam-claim-duplicate"
            observation["claims"].append(original_claim)
            observation["claims"].append(
                {
                    "claimId": "spam-claim-invented",
                    "kind": "causal",
                    "subject": "Invented pressure",
                    "predicate": "causes",
                    "object": "Invented outcome",
                    "status": "supported",
                    "anchorIds": [observation["anchors"][0]["anchorId"]],
                    "confidence": 1.0,
                }
            )
            observation["objects"].sort(key=lambda item: item["objectId"])
            observation["relationships"].sort(key=lambda item: item["relationshipId"])
            observation["claims"].sort(key=lambda item: item["claimId"])
            case["observation"] = reseal(case["source"]["text"], observation)

        report = evaluate_semantic_quality(self.changed_suite("third-bell-short-scene", mutate))
        metrics = report["aggregate"]["metrics"]
        self.assertGreater(metrics["objects"]["falsePositive"], 0)
        self.assertGreater(metrics["relationships"]["falsePositive"], 0)
        self.assertGreater(metrics["claims"]["unsupported"], 0)
        self.assertGreater(metrics["claims"]["unsupportedRate"], 0)
        self.assertLess(metrics["confidence"]["calibrationScore"], 1.0)
        self.assertGreater(metrics["aliases"]["falsePositive"], 0)

    def test_fabricated_anchor_fails_validity_and_cannot_ground_semantics(self):
        def mutate(case):
            observation = copy.deepcopy(case["observation"])
            target = observation["anchors"][0]
            target["startOffset"] += 1
            target["endOffset"] += 1
            case["observation"] = reseal(case["source"]["text"], observation)

        report = evaluate_semantic_quality(self.changed_suite("third-bell-short-scene", mutate))
        case = next(item for item in report["cases"] if item["caseId"] == "third-bell-short-scene")
        self.assertLess(case["metrics"]["anchors"]["validity"], 1.0)
        self.assertTrue(
            {"anchor-quote-offset-mismatch", "anchor-offset-out-of-range"}
            & {issue["code"] for issue in case["issues"]}
        )
        self.assertTrue(any(issue["code"].endswith("anchor-mismatch") for issue in case["issues"]))
        self.assertFalse(next(gate for gate in report["gates"] if gate["metric"] == "anchorValidity")["passed"])

    def test_alias_stuffing_is_not_accuracy(self):
        def mutate(case):
            observation = copy.deepcopy(case["observation"])
            for item in observation["objects"]:
                item["aliases"] = sorted(set([*item["aliases"], "Everybody", "The Stranger"]))
            case["observation"] = reseal(case["source"]["text"], observation)

        report = evaluate_semantic_quality(self.changed_suite("third-bell-short-scene", mutate))
        aliases = report["aggregate"]["metrics"]["aliases"]
        self.assertGreater(aliases["falsePositive"], 0)
        self.assertLess(aliases["accuracy"], 1.0)

    def test_deliberate_ambiguity_cannot_be_flattened_into_supported_fact(self):
        def mutate(case):
            observation = copy.deepcopy(case["observation"])
            ambiguous = next(item for item in observation["claims"] if item["status"] == "ambiguous")
            ambiguous["status"] = "supported"
            case["observation"] = reseal(case["source"]["text"], observation)

        report = evaluate_semantic_quality(self.changed_suite("third-bell-short-scene", mutate))
        case = next(item for item in report["cases"] if item["caseId"] == "third-bell-short-scene")
        self.assertIn("claim-ambiguity-flattened", {item["code"] for item in case["issues"]})
        self.assertGreater(case["metrics"]["claims"]["unsupported"], 0)
        self.assertGreater(case["metrics"]["claims"]["missed"], 0)

    def test_incremental_identity_churn_is_detected_even_when_semantics_match(self):
        def mutate(case):
            observation = copy.deepcopy(case["observation"])
            observation["objects"][0]["objectId"] = "churned-object-identity"
            observation["objects"].sort(key=lambda item: item["objectId"])
            case["observation"] = reseal(case["source"]["text"], observation)

        report = evaluate_semantic_quality(self.changed_suite("third-bell-short-scene", mutate))
        case = next(item for item in report["cases"] if item["caseId"] == "third-bell-short-scene")
        self.assertLess(case["metrics"]["incremental"]["stability"], 1.0)
        self.assertIn("incremental-identity-churn-or-missing", {item["code"] for item in case["issues"]})
        self.assertFalse(next(gate for gate in report["gates"] if gate["metric"] == "incrementalStability")["passed"])

    def test_report_observation_and_replay_tamper_fail_closed(self):
        report = evaluate_semantic_quality(self.suite)
        tampered = copy.deepcopy(report)
        tampered["aggregate"]["metrics"]["objects"]["precision"] = 0.25
        with self.assertRaises(SemanticQualityError) as report_error:
            validate_semantic_quality_report(tampered)
        self.assertIn(report_error.exception.code, {"semantic_quality_tamper", "semantic_quality_contract_invalid"})

        observation = copy.deepcopy(self.suite["cases"][0]["observation"])
        observation["anchors"][0]["quote"] += " fabricated"
        with self.assertRaisesRegex(SemanticQualityError, "digest"):
            validate_semantic_quality_observation(observation)

        changed_thresholds = default_semantic_quality_thresholds()
        changed_thresholds["profileId"] = "changed-threshold-profile"
        with self.assertRaises(SemanticQualityError) as replay_error:
            replay_semantic_quality_report(self.suite, report, changed_thresholds)
        self.assertEqual("semantic_quality_replay_mismatch", replay_error.exception.code)

    def test_invalid_fixtures_and_fake_incremental_coverage_are_rejected(self):
        mutations = {
            "extra": lambda suite: suite.update({"unexpected": True}),
            "private": lambda suite: suite["provenance"].update({"dependsOnNonpublicMaterial": True}),
            "source-digest": lambda suite: suite["cases"][0]["source"].update({"digest": "0" * 64}),
            "oracle-offset": lambda suite: suite["cases"][0]["oracle"]["anchors"][0].update({"startOffset": 1}),
            "unknown-stability": lambda suite: next(
                case for case in suite["cases"] if case["caseId"] == "third-bell-short-scene"
            )["stability"]["objectIds"].append("object:unknown"),
            "duplicate-case": lambda suite: suite["cases"].append(copy.deepcopy(suite["cases"][0])),
        }
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                suite = copy.deepcopy(self.suite)
                mutate(suite)
                if label == "unknown-stability":
                    case = next(item for item in suite["cases"] if item["caseId"] == "third-bell-short-scene")
                    case["stability"]["objectIds"].sort()
                if label == "duplicate-case":
                    suite["cases"].sort(key=lambda item: item["caseId"])
                with self.assertRaises(SemanticQualityError):
                    validate_semantic_quality_suite(suite)

        fake_incremental = copy.deepcopy(self.suite)
        case = next(item for item in fake_incremental["cases"] if item["caseId"] == "third-bell-short-scene")
        case["previous"]["source"] = copy.deepcopy(case["source"])
        case["previous"]["observation"] = copy.deepcopy(case["observation"])
        with self.assertRaises(SemanticQualityError) as caught:
            validate_semantic_quality_suite(fake_incremental)
        self.assertEqual("semantic_quality_incremental_fixture_invalid", caught.exception.code)

    def test_thresholds_are_closed_named_finite_and_bounded(self):
        pristine = default_semantic_quality_thresholds()
        self.assertEqual(pristine, validate_semantic_quality_thresholds(pristine))
        mutations = {
            "unknown": lambda value: value["metricMinimums"].update({"mystery": 0.5}),
            "missing": lambda value: value["metricMinimums"].pop("objectPrecision"),
            "bool": lambda value: value["metricMinimums"].update({"objectPrecision": True}),
            "range": lambda value: value["metricMaximums"].update({"unsupportedClaimRate": 1.1}),
            "nan": lambda value: value["metricMinimums"].update({"objectRecall": math.nan}),
            "negative-coverage": lambda value: value["coverageMinimums"].update({"caseCount": -1}),
        }
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                changed = copy.deepcopy(pristine)
                mutate(changed)
                with self.assertRaises(SemanticQualityError):
                    validate_semantic_quality_thresholds(changed)

    def test_existing_semantic_contracts_normalize_without_mutating_them(self):
        fixture = default_semantic_distillation_fixture()
        original = copy.deepcopy(fixture["expectedBatch"])
        distillation = normalize_semantic_quality_observation(
            fixture["expectedBatch"], source_text=fixture["sourceText"]
        )
        self.assertEqual(original, fixture["expectedBatch"])
        self.assertEqual(
            "hapa.semantic-distillation-candidate-batch.v1",
            distillation["origin"]["artifactSchemaVersion"],
        )
        self.assertEqual(1, len(distillation["objects"]))
        self.assertEqual(1, len(distillation["relationships"]))
        self.assertEqual(4, len(distillation["claims"]))

        source = "Mara crossed the harbor before dawn."
        source_digest = digest_text(source)
        quote = source
        anchor = {
            "projectId": "project-semantic-quality",
            "manuscriptVersionId": "version-semantic-quality",
            "manuscriptDigest": source_digest,
            "chunkId": "chunk-semantic-quality",
            "chunkDigest": source_digest,
            "offsetBasis": "manuscript-content",
            "startOffset": 0,
            "endOffset": len(quote),
            "quote": quote,
            "quoteDigest": source_digest,
            "truthStatus": "source-text",
        }
        provenance = {
            "contractVersion": "hapa.avatar-provider-contract.v1",
            "responseSchemaVersion": "hapa.avatar-provider-response.v1",
            "invocationId": "invocation-semantic-quality",
            "identity": {
                "registryAgentId": "agent:semantic-quality",
                "registryBinding": {
                    "nodeId": "hapa-agent-registry-node",
                    "eventSequence": 1,
                    "recordDigest": "1" * 64,
                    "capability": {"id": "semantic-distillation", "version": "1.0.0"},
                },
                "role": "semantic-distiller",
                "executorProfileId": "executor:quality",
                "executorSessionId": "session:quality",
            },
            "baseState": {
                "projectId": "project-semantic-quality",
                "baseVersionId": "version-semantic-quality",
                "acceptedHeadDigest": source_digest,
                "evaluationUnitDigest": source_digest,
            },
            "executionProvenance": {
                "providerId": "fixture-provider",
                "providerVersion": "1.0.0",
                "adapterId": "fixture-adapter",
                "adapterVersion": "1.0.0",
                "modelId": "fixture-model",
                "modelVersion": "1.0.0",
                "promptTemplate": {"id": "semantic-quality", "version": "1.0.0", "digest": "2" * 64},
                "toolPolicy": {"id": "read-only", "version": "1.0.0", "digest": "3" * 64},
                "tools": [],
                "startedAt": "2026-07-13T00:00:00Z",
                "completedAt": "2026-07-13T00:00:01Z",
            },
        }
        semantic_batch = {
            "schemaVersion": "hapa.semantic-output-batch.v1",
            "batchId": "semantic-quality-batch",
            "projectId": "project-semantic-quality",
            "manuscriptVersionId": "version-semantic-quality",
            "runId": None,
            "assertions": [
                {
                    "semanticId": "semantic:quality:claim",
                    "assertionType": "claim",
                    "parentRevisionId": None,
                    "subject": {"kind": "manuscript-version", "id": "version-semantic-quality"},
                    "predicate": "character-action",
                    "statement": "Mara crosses before dawn.",
                    "details": {"kind": "claim", "claimType": "character-action"},
                    "truthStatus": "provider-inference",
                    "confidence": 0.9,
                    "alternatives": [],
                    "evidence": [anchor],
                    "counterevidence": [],
                    "providerProvenance": provenance,
                }
            ],
        }
        normalized = normalize_semantic_quality_observation(semantic_batch, source_text=source)
        self.assertEqual("hapa.semantic-output-batch.v1", normalized["origin"]["artifactSchemaVersion"])
        self.assertEqual(1, len(normalized["claims"]))
        self.assertEqual(source_digest, normalized["sourceDigest"])

        with self.assertRaises(SemanticQualityError) as unsupported:
            normalize_semantic_quality_observation({"schemaVersion": "hapa.unknown.v1"}, source_text=source)
        self.assertEqual("semantic_quality_input_contract_unsupported", unsupported.exception.code)

    def test_all_quality_schemas_are_closed_and_parseable(self):
        expected = {
            "semantic-quality-observation.schema.json": SEMANTIC_QUALITY_OBSERVATION_VERSION,
            "semantic-quality-suite.schema.json": SEMANTIC_QUALITY_SUITE_VERSION,
            "semantic-quality-thresholds.schema.json": "hapa.semantic-quality-thresholds.v1",
            "semantic-quality-report.schema.json": SEMANTIC_QUALITY_REPORT_VERSION,
        }
        for name, version in expected.items():
            with self.subTest(schema=name):
                schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
                self.assertEqual(version, schema["properties"]["schemaVersion"]["const"])
                self.assertFalse(schema["additionalProperties"])
        observation_schema = json.loads((ROOT / "schemas" / "semantic-quality-observation.schema.json").read_text())
        self.assertTrue(all(not observation_schema["$defs"][name]["additionalProperties"] for name in ("origin", "anchor", "object", "relationship", "claim")))
        report_schema = json.loads((ROOT / "schemas" / "semantic-quality-report.schema.json").read_text())
        self.assertFalse(report_schema["$defs"]["metrics"]["additionalProperties"])
        self.assertFalse(report_schema["$defs"]["gate"]["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
