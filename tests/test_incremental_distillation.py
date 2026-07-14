from __future__ import annotations

import copy
import json
import tempfile
import time
import types
import unittest
from pathlib import Path

from hapa_wisdom_studio.card_answers import CardAnswerEngine
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.distillation_service import SemanticDistillationService
from hapa_wisdom_studio.incremental_distillation import plan_unit_changes, seal_digest
from hapa_wisdom_studio.providers import ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.semantic_distiller import DISTILLATION_PROVIDER_RESULT_VERSION
from hapa_wisdom_studio.story import StoryStudio


def scene_source(changed: bool = False) -> str:
    scenes = [
        "Aster opens the copper gate at dawn.",
        "Bram hides the blue ledger beneath the stair.",
        "Cyra chooses the eastern road before noon.",
        "Dane hears the harbor bell after the storm.",
        "Esme returns the borrowed key at dusk.",
    ]
    if changed:
        scenes[2] = "Cyra burns the old map and chooses the western road before noon."
    return "\n\n***\n\n".join(scenes)


class IncrementalDistillationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "studio.sqlite3")
        self.studio = StoryStudio(self.db)
        project = self.studio.create_project("Incremental semantic fixture")
        self.project_id = project["id"]
        self.base = self.studio.ingest_text(
            self.project_id,
            scene_source(),
            "incremental.md",
        )
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
            timeout=0.1,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        self.registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        self.invocation_count = 0

        def generate(adapter, request, model_id):
            self.invocation_count += 1
            quote = request["source"]["text"]
            valid = {
                "candidateKey": "entity:scene-observation",
                "semanticKind": "entity",
                "statement": "The bounded scene contains an observable event.",
                "status": "supported",
                "confidence": 0.91,
                "subject": {"kind": "event", "label": "scene observation"},
                "predicate": "is-present",
                "object": None,
                "scopeQuote": quote,
                "evidenceQuotes": [quote],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            }
            invalid_quote = "A normalized sentence absent from every source scene."
            invalid = {
                **copy.deepcopy(valid),
                "candidateKey": "entity:normalized-provider-error",
                "scopeQuote": invalid_quote,
                "evidenceQuotes": [invalid_quote],
            }
            return {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": [valid, invalid],
            }, {
                "providerVersion": "test-fixture-1.0.0",
                "modelVersion": "fixture-1.0.0",
            }

        self.registry.adapters["fake-test"].generate_distillation = types.MethodType(
            generate,
            self.registry.adapters["fake-test"],
        )
        self.service = SemanticDistillationService(self.db, self.registry)
        base_plan = self.service.plan(
            self.project_id,
            self.base["manuscriptVersionId"],
            unit_type="scene",
        )
        self.assertEqual(5, base_plan["eligibleUnitCount"])
        for unit in base_plan["units"]:
            self.service.run_unit(
                self.project_id,
                hierarchy_unit_id=unit["unitId"],
                manuscript_version_id=self.base["manuscriptVersionId"],
                allow_test=True,
            )
        self.base_invocation_count = self.invocation_count
        self.target = self.studio.ingest_text(
            self.project_id,
            scene_source(changed=True),
            "incremental.md",
            change_summary="Change one middle scene",
        )

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def test_plan_reuses_far_units_and_recomputes_changed_dependency_neighborhood(self):
        plan = self.service.incremental_plan(self.project_id, unit_type="scene")
        self.assertEqual(self.base["manuscriptVersionId"], plan["baseManuscriptVersionId"])
        self.assertEqual(self.target["manuscriptVersionId"], plan["targetManuscriptVersionId"])
        self.assertEqual(5, plan["summary"]["eligibleUnitCount"])
        self.assertEqual(2, plan["summary"]["reusedUnitCount"])
        self.assertEqual(3, plan["summary"]["recomputedUnitCount"])
        self.assertEqual(3, plan["summary"]["providerInvocationUpperBound"])
        self.assertEqual(
            ["reuse", "recompute", "recompute", "recompute", "reuse"],
            [item["action"] for item in plan["units"]],
        )
        self.assertFalse(plan["authority"]["writePerformed"])
        self.assertEqual(5, self.db.counts()["semantic_distillation_batches"])

    def test_run_reseals_current_views_with_explicit_reuse_and_quarantine_lineage(self):
        run = self.service.run_incremental(self.project_id, unit_type="scene", allow_test=True)
        self.assertEqual("completed", run["status"])
        self.assertEqual(2, run["summary"]["reusedUnitCount"])
        self.assertEqual(3, run["summary"]["recomputedUnitCount"])
        self.assertEqual(3, run["summary"]["providerInvocationCount"])
        self.assertEqual(self.base_invocation_count + 3, self.invocation_count)
        self.assertEqual(5, run["summary"]["candidateCount"])
        self.assertEqual(5, run["summary"]["quarantinedCandidateCount"])
        self.assertFalse(run["authority"]["acceptedHeadMutation"])
        self.assertEqual("unchanged", run["authority"]["canonLayer"])

        reused = [item for item in run["units"] if item["action"] == "reuse"]
        self.assertEqual(2, len(reused))
        for outcome in reused:
            lineage = outcome["reuseLineage"]
            self.assertFalse(outcome["providerInvocationPerformed"])
            self.assertFalse(lineage["providerInvocationPerformed"])
            self.assertTrue(lineage["exactUnitDigestMatch"])
            self.assertTrue(lineage["exactNeighborhoodDigestMatch"])
            self.assertTrue(lineage["priorBatchReplayVerified"])
            self.assertEqual(1, len(lineage["candidateMappings"]))
            self.assertEqual(
                ["entity:normalized-provider-error"],
                lineage["quarantinedCandidateKeys"],
            )
            target_batch = self.service.store.get_batch(outcome["batchId"], include_payload=True)
            self.assertEqual(1, target_batch["quarantinedCandidateCount"])

        queue = self.service.store.queue(self.project_id)
        self.assertEqual(self.target["manuscriptVersionId"], queue["manuscriptVersionId"])
        self.assertEqual(5, queue["counts"]["total"])
        self.assertTrue(all(
            item["sourceBinding"]["manuscriptVersionId"] == self.target["manuscriptVersionId"]
            for item in queue["items"]
        ))
        target_units = {item["targetUnit"]["unitId"] for item in run["units"]}
        semantic_context = CardAnswerEngine(self.db)._semantic_context(
            self.project_id,
            self.target["manuscriptVersionId"],
            target_units,
        )
        self.assertEqual(5, len(semantic_context))
        self.assertEqual(1, self.db.counts()["semantic_distillation_incremental_runs"])
        self.assertEqual(self.target["manuscriptVersionId"], self.studio.get_project(self.project_id)["current_manuscript_version_id"])

        stored = self.service.store.get_incremental_run(run["runId"])
        self.assertEqual(run["runDigest"], stored["run"]["runDigest"])
        self.assertNotIn("content", stored["run"])
        replay = self.service.store.replay_incremental_run(run["runId"])
        self.assertTrue(replay["valid"])
        self.assertFalse(replay["writePerformed"])
        recovery = self.service.store.recover_incremental_runs(self.project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["runCount"])
        self.assertFalse(recovery["writePerformed"])

        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute(
                "UPDATE semantic_distillation_incremental_runs SET reused_unit_count=0 WHERE id=?",
                (run["runId"],),
            )
        self.db.connection.rollback()
        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute(
                "DELETE FROM semantic_distillation_incremental_runs WHERE id=?",
                (run["runId"],),
            )
        self.db.connection.rollback()

        tampered = copy.deepcopy(stored["run"])
        reused_outcome = next(item for item in tampered["units"] if item["action"] == "reuse")
        lineage = copy.deepcopy(reused_outcome["reuseLineage"])
        lineage["candidateMappings"] = []
        reused_outcome["reuseLineage"] = seal_digest(lineage, "lineageDigest")
        tampered = seal_digest(tampered, "runDigest")
        batches = [
            self.service.store.get_batch(item["batchId"], include_payload=True)["batch"]
            for item in tampered["units"]
        ]
        with self.assertRaisesRegex(Exception, "mapping"):
            self.service.store.append_incremental_run(
                stored["plan"],
                tampered,
                batches,
            )

    def test_provider_failure_before_atomic_append_leaves_no_target_projection(self):
        calls = 0
        real_generate = self.registry.adapters["fake-test"].generate_distillation

        def fail_second(adapter, request, model_id):
            nonlocal calls
            calls += 1
            if calls == 2:
                return {
                    "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                    "requestId": request["requestId"],
                    "candidates": [{"unexpected": True}],
                }, {
                    "providerVersion": "test-fixture-1.0.0",
                    "modelVersion": "fixture-1.0.0",
                }
            return real_generate(request, model_id)

        self.registry.adapters["fake-test"].generate_distillation = types.MethodType(
            fail_second,
            self.registry.adapters["fake-test"],
        )
        before_batches = self.db.counts()["semantic_distillation_batches"]
        with self.assertRaises(ProviderRuntimeError):
            self.service.run_incremental(self.project_id, unit_type="scene", allow_test=True)
        self.assertEqual(before_batches, self.db.counts()["semantic_distillation_batches"])
        self.assertEqual(0, self.db.counts()["semantic_distillation_incremental_runs"])
        self.assertEqual([], self.service.store.queue(self.project_id)["items"])


class IncrementalDistillationBenchmarkTests(unittest.TestCase):
    def test_incremental_machine_contracts_are_parseable_and_closed(self):
        root = Path(__file__).resolve().parents[1]
        plan = json.loads(
            (root / "schemas" / "semantic-distillation-incremental-plan.schema.json").read_text()
        )
        run = json.loads(
            (root / "schemas" / "semantic-distillation-incremental-run.schema.json").read_text()
        )
        self.assertFalse(plan["additionalProperties"])
        self.assertFalse(plan["properties"]["hierarchy"]["additionalProperties"])
        self.assertFalse(plan["$defs"]["planSummary"]["additionalProperties"])
        self.assertFalse(plan["$defs"]["plannedUnit"]["additionalProperties"])
        self.assertFalse(run["additionalProperties"])
        self.assertFalse(run["$defs"]["runSummary"]["additionalProperties"])
        self.assertFalse(run["$defs"]["outcome"]["additionalProperties"])
        self.assertFalse(run["$defs"]["reuseLineage"]["additionalProperties"])

    def test_150k_word_single_scene_change_bounds_semantic_recomputation_to_three_units(self):
        unit_count = 1_500
        words_per_unit = 100

        def units(prefix: str, changed_index: int | None = None):
            result = []
            cursor = 0
            for index in range(unit_count):
                content_key = f"scene-content-{index}"
                if index == changed_index:
                    content_key += "-changed"
                length = 700
                result.append({
                    "unitId": f"{prefix}-{index}",
                    "type": "scene",
                    "title": f"Scene {index + 1}",
                    "startOffset": cursor,
                    "endOffset": cursor + length,
                    "contentDigest": digest_text(content_key),
                    "wordCount": words_per_unit,
                    "path": [f"{prefix}-{index}"],
                })
                cursor += length
            return result

        base = units("base")
        target = units("target", changed_index=unit_count // 2)
        batches = {
            unit["unitId"]: {
                "batchId": f"batch-{index}",
                "payloadDigest": digest_text(f"payload-{index}"),
                "replayDigest": digest_text(f"replay-{index}"),
                "providerResultDigest": digest_text(f"provider-{index}"),
                "candidateCount": 1,
                "quarantinedCandidateCount": 0,
                "priorBatchReplayVerified": True,
            }
            for index, unit in enumerate(base)
        }
        started = time.perf_counter()
        planned = plan_unit_changes(base, target, batches)
        elapsed = time.perf_counter() - started
        recomputed = [item for item in planned if item["action"] == "recompute"]
        self.assertEqual(150_000, unit_count * words_per_unit)
        self.assertEqual(3, len(recomputed))
        self.assertEqual(unit_count - 3, sum(item["action"] == "reuse" for item in planned))
        self.assertEqual(
            [unit_count // 2 - 1, unit_count // 2, unit_count // 2 + 1],
            [target.index(next(unit for unit in target if unit["unitId"] == item["targetUnit"]["unitId"])) for item in recomputed],
        )
        self.assertLess(elapsed, 3.0)


if __name__ == "__main__":
    unittest.main()
