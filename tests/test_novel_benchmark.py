from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.novel_benchmark import (
    BENCHMARK_SCHEMA_VERSION,
    OFFICIAL_PROFILES,
    BenchmarkProfile,
    _profile_budgets,
    assert_body_free,
    build_suite_report,
    generate_synthetic_manuscript,
    profile_manifest,
    render_markdown,
    run_profile,
    validate_profile_report,
    validate_suite_report,
    write_suite_report,
)
from hapa_wisdom_studio.story import word_count


ROOT = Path(__file__).resolve().parents[1]


def quick_profile() -> BenchmarkProfile:
    budgets = _profile_budgets(
        total_seconds=120.0,
        generation_seconds=20.0,
        import_seconds=30.0,
        query_seconds=30.0,
        planning_seconds=30.0,
        artifact_seconds=20.0,
        representative_seconds=30.0,
        traced_memory_bytes=1024 * 1024 * 1024,
        rss_bytes=2 * 1024 * 1024 * 1024,
        database_bytes=512 * 1024 * 1024,
        artifact_bytes=64 * 1024 * 1024,
        recompute_fraction=3 / 20,
    )
    budgets["maxDatabaseBytesPerSourceByte"] = 100.0
    return BenchmarkProfile("test-2k", "Test 2k-word profile", 2_000, 20, False, budgets)


class NovelBenchmarkContractTests(unittest.TestCase):
    def test_official_profiles_freeze_50k_150k_and_serial_scale_budgets(self):
        self.assertEqual(
            [("novel-50k", 50_000, 500), ("epic-150k", 150_000, 1_500), ("serial-500k", 500_000, 5_000)],
            [(key, value.target_word_count, value.scene_count) for key, value in OFFICIAL_PROFILES.items()],
        )
        self.assertTrue(OFFICIAL_PROFILES["serial-500k"].serial_scale)
        for profile in OFFICIAL_PROFILES.values():
            self.assertEqual(3, profile.budgets["maxIncrementalRecomputedUnits"])
            self.assertEqual(0, profile.budgets["requiredRealModelInvocationCount"])
            self.assertEqual(0, profile.budgets["requiredAcceptedHeadMutationCount"])
            self.assertEqual(set(profile.budgets["maxPhaseSeconds"]), {
                "sourceGeneration", "databaseSetup", "baseImport", "baseArtifactSnapshot",
                "hierarchyQuery", "fullSemanticPlanning", "editGeneration", "editImport",
                "targetArtifactSnapshot", "incrementalPlanning", "representativeReplayRecovery",
            })
        manifest = profile_manifest()
        self.assertEqual("SYNTHETIC_PUBLIC", manifest["dataClassification"])
        self.assertEqual(64, len(manifest["manifestDigest"]))

    def test_generator_is_exact_deterministic_and_changes_one_same_length_token(self):
        profile = quick_profile()
        base = generate_synthetic_manuscript(profile)
        again = generate_synthetic_manuscript(profile)
        target = generate_synthetic_manuscript(
            profile,
            changed_scene_ordinal=profile.changed_scene_ordinal,
        )
        self.assertEqual(base, again)
        self.assertNotEqual(base, target)
        self.assertEqual(2_000, word_count(base))
        self.assertEqual(2_000, word_count(target))
        self.assertEqual(len(base.encode()), len(target.encode()))
        base_tokens = base.split()
        target_tokens = target.split()
        self.assertEqual(1, sum(left != right for left, right in zip(base_tokens, target_tokens)))

    def test_quick_profile_exercises_real_storage_planners_and_replay_without_a_model(self):
        report = run_profile(quick_profile())
        self.assertTrue(report["budgetEvaluation"]["passed"])
        self.assertEqual(20, report["measurements"]["fullSemanticPlanning"]["eligibleUnitCount"])
        incremental = report["measurements"]["incrementalPlanning"]
        self.assertEqual(17, incremental["reusedUnitCount"])
        self.assertEqual(3, incremental["recomputedUnitCount"])
        self.assertEqual([10, 11, 12], incremental["affectedUnitOrdinals"])
        self.assertFalse(incremental["priorResultReplayPerformedAtScale"])
        representative = report["measurements"]["representativeReplayRecovery"]
        self.assertEqual(2, representative["incrementalReusedUnitCount"])
        self.assertEqual(3, representative["incrementalRecomputedUnitCount"])
        self.assertTrue(representative["replayValid"])
        self.assertTrue(representative["recoveryValid"])
        self.assertEqual(0, representative["realModelInvocationCount"])
        self.assertEqual(0, representative["acceptedHeadMutationCount"])
        self.assertTrue(representative["acceptedHeadUnchanged"])
        self.assertEqual(2, report["measurements"]["artifactIntegrity"]["uniqueBlobCount"])
        self.assertEqual(2, report["measurements"]["artifactIntegrity"]["referenceCount"])
        self.assertGreater(report["measurements"]["storage"]["databaseGrowthBytes"], 0)
        self.assertGreater(report["measurements"]["storage"]["artifactGrowthBytes"], 0)
        self.assertEqual(0, report["authority"]["realModelInvocationCount"])
        self.assertTrue(report["authority"]["bodyFreeReport"])
        self.assertEqual(report, validate_profile_report(report))

    def test_suite_json_and_markdown_are_digest_sealed_body_free_and_path_safe(self):
        profile_report = run_profile(quick_profile())
        suite = build_suite_report([profile_report])
        self.assertEqual(BENCHMARK_SCHEMA_VERSION, suite["schemaVersion"])
        self.assertTrue(suite["summary"]["passed"])
        self.assertFalse(suite["summary"]["sourceBodiesIncluded"])
        self.assertEqual(0, suite["summary"]["totalRealModelInvocationCount"])
        self.assertEqual(suite, validate_suite_report(suite))
        assert_body_free(suite)
        encoded = json.dumps(suite)
        self.assertNotIn(str(Path.home()), encoded)
        self.assertNotIn('"content":', encoded)
        self.assertNotIn('"text":', encoded)
        markdown = render_markdown(suite)
        self.assertIn("No real provider, model, Avatar", markdown)
        self.assertIn("17 / 3", markdown)
        self.assertNotIn(str(Path.home()), markdown)
        with tempfile.TemporaryDirectory() as directory:
            paths = write_suite_report(suite, directory)
            self.assertEqual(suite, json.loads(Path(paths["json"]).read_text()))
            self.assertEqual(markdown, Path(paths["markdown"]).read_text())

    def test_tampering_and_body_bearing_fields_fail_closed(self):
        report = run_profile(quick_profile())
        tampered = copy.deepcopy(report)
        tampered["data"]["baseWordCount"] += 1
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            validate_profile_report(tampered)
        body_bearing = copy.deepcopy(report)
        body_bearing["measurements"]["content"] = "not allowed"
        with self.assertRaisesRegex(ValueError, "forbidden body-bearing"):
            assert_body_free(body_bearing)

    def test_static_report_schema_is_parseable_and_closed(self):
        schema = json.loads(
            (ROOT / "schemas" / "novel-scale-benchmark-report.schema.json").read_text()
        )
        self.assertFalse(schema["additionalProperties"])
        self.assertFalse(schema["$defs"]["profileReport"]["additionalProperties"])
        self.assertFalse(schema["$defs"]["profile"]["additionalProperties"])
        self.assertFalse(schema["$defs"]["phase"]["additionalProperties"])
        self.assertFalse(schema["$defs"]["authority"]["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
