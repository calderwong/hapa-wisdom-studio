from __future__ import annotations

import copy
import tempfile
import types
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.distillation_service import SemanticDistillationService
from hapa_wisdom_studio.providers import ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    default_semantic_distillation_fixture,
)
from hapa_wisdom_studio.story import StoryStudio


class SemanticDistillationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "studio.sqlite3")
        self.config = root / "providers.json"
        self.fixture = default_semantic_distillation_fixture()
        studio = StoryStudio(self.db)
        project = studio.create_project("Provider distillation fixture")
        studio.ingest_text(project["id"], self.fixture["sourceText"], "fixture.md")
        self.project_id = project["id"]

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def registry(self, *, verified: bool = True) -> ProviderRegistry:
        registry = ProviderRegistry(
            config_path=self.config,
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
            timeout=0.1,
        )
        registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        if verified:
            registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        return registry

    def install_nonempty_result(self, registry: ProviderRegistry) -> None:
        candidates = copy.deepcopy(self.fixture["providerResult"]["candidates"])

        def generate(adapter, request, model_id):
            return {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": copy.deepcopy(candidates),
            }, {
                "providerVersion": "test-fixture-1.0.0",
                "modelVersion": "fixture-1.0.0",
            }

        registry.adapters["fake-test"].generate_distillation = types.MethodType(
            generate,
            registry.adapters["fake-test"],
        )

    def test_plan_exposes_bounded_hierarchy_units_without_invocation(self):
        registry = self.registry(verified=False)
        service = SemanticDistillationService(self.db, registry)
        plan = service.plan(self.project_id)
        self.assertGreaterEqual(plan["eligibleUnitCount"], 1)
        self.assertEqual("none", plan["fallback"])
        self.assertFalse(plan["authority"]["canonMutationAvailable"])
        self.assertEqual(0, self.db.counts()["semantic_distillation_batches"])

    def test_verified_provider_result_is_sealed_stored_and_queued(self):
        registry = self.registry()
        self.install_nonempty_result(registry)
        service = SemanticDistillationService(self.db, registry)
        run = service.run_unit(self.project_id, allow_test=True)
        self.assertEqual("completed", run["status"])
        self.assertTrue(run["providerParticipation"]["participated"])
        self.assertEqual("fake-test", run["providerParticipation"]["providerId"])
        self.assertEqual("fixture-1.0.0", run["providerParticipation"]["modelVersion"])
        self.assertEqual("not-invoked", run["avatarParticipation"])
        self.assertEqual(6, run["candidateCount"])
        self.assertEqual("unchanged", run["reviewQueue"]["canonLayer"])
        self.assertFalse(run["authority"]["canonMutationPerformed"])
        queue = service.store.queue(self.project_id)
        self.assertEqual(6, queue["counts"]["total"])
        self.assertEqual(1, self.db.counts()["semantic_distillation_batches"])
        self.assertEqual(6, self.db.counts()["semantic_distillation_candidates"])

    def test_invalid_provider_candidate_is_quarantined_while_valid_peer_commits(self):
        registry = self.registry()
        valid = copy.deepcopy(self.fixture["providerResult"]["candidates"][0])
        invalid = copy.deepcopy(valid)
        invalid_quote = "priority = impact + urgency"
        invalid.update({
            "candidateKey": "hapa-card-catalog-priority-formula",
            "statement": "Priority is impact plus urgency.",
            "scopeQuote": invalid_quote,
            "evidenceQuotes": [invalid_quote],
        })

        def generate(adapter, request, model_id):
            return {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": [copy.deepcopy(valid), copy.deepcopy(invalid)],
            }, {
                "providerVersion": "test-fixture-1.0.0",
                "modelVersion": "fixture-1.0.0",
            }

        registry.adapters["fake-test"].generate_distillation = types.MethodType(
            generate,
            registry.adapters["fake-test"],
        )
        service = SemanticDistillationService(self.db, registry)
        run = service.run_unit(self.project_id, allow_test=True)

        self.assertEqual("completed", run["status"])
        self.assertEqual(2, run["providerCandidateCount"])
        self.assertEqual(1, run["candidateCount"])
        self.assertEqual(1, run["quarantinedCandidateCount"])
        self.assertEqual("partial-seal-with-quarantine", run["candidateAudit"]["disposition"])
        self.assertEqual("fabricated_quote", run["candidateAudit"]["quarantinedCandidates"][0]["failures"][0]["reasonCode"])
        self.assertNotIn(invalid_quote, str(run["candidateAudit"]))
        self.assertEqual(1, self.db.counts()["semantic_distillation_batches"])
        self.assertEqual(1, self.db.counts()["semantic_distillation_candidates"])
        self.assertEqual(1, service.store.queue(self.project_id)["counts"]["total"])

        stored = service.store.get_batch(run["batchId"], include_payload=True)
        self.assertEqual(2, stored["providerCandidateCount"])
        self.assertEqual(1, stored["quarantinedCandidateCount"])
        self.assertEqual(run["candidateAudit"], stored["candidateAudit"])
        replay = service.store.replay(run["batchId"])
        self.assertEqual(run["candidateAudit"], replay["candidateAudit"])

    def test_unverified_provider_fails_without_candidates_or_fallback(self):
        service = SemanticDistillationService(self.db, self.registry(verified=False))
        with self.assertRaises(ProviderRuntimeError) as caught:
            service.run_unit(self.project_id, allow_test=True)
        self.assertEqual("provider_verification_required", caught.exception.code)
        self.assertEqual(0, self.db.counts()["semantic_distillation_batches"])
        self.assertEqual(0, self.db.counts()["semantic_distillation_candidates"])

    def test_explicit_unit_binding_matches_plan(self):
        registry = self.registry()
        self.install_nonempty_result(registry)
        service = SemanticDistillationService(self.db, registry)
        plan = service.plan(self.project_id)
        unit_id = plan["units"][0]["unitId"]
        run = service.run_unit(
            self.project_id,
            hierarchy_unit_id=unit_id,
            allow_test=True,
        )
        self.assertEqual(unit_id, run["hierarchyUnit"]["unitId"])
        self.assertEqual(plan["hierarchyProjectionDigest"], run["candidates"][0]["sourceBinding"]["hierarchyProjectionDigest"])


if __name__ == "__main__":
    unittest.main()
