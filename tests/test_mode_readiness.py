from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.readiness import build_readiness
from hapa_wisdom_studio.server import readiness_document


class _Registry:
    def __init__(self, document):
        self.document = document

    def readiness(self):
        return copy.deepcopy(self.document)


class ModeReadinessTests(unittest.TestCase):
    def test_deterministic_contracts_are_separate_from_legacy_analysis_modes(self):
        document = readiness_document()
        operation = document["operations"]["modeOrchestration"]

        self.assertEqual("hapa.mode-orchestration-readiness.v1", operation["schemaVersion"])
        self.assertEqual(
            ["evaluate", "recommend", "update"], operation["availableModes"]
        )
        self.assertFalse(document["modes"]["recommend"]["available"])
        self.assertTrue(operation["contracts"]["recommend"]["available"])
        self.assertFalse(operation["contracts"]["recommend"]["semantic"])
        self.assertTrue(operation["contracts"]["update"]["available"])
        self.assertTrue(operation["contracts"]["update"]["authority"]["exactTargetRequired"])
        self.assertFalse(operation["contracts"]["evaluate"]["authority"]["proseRewriteAllowed"])

    def test_provider_contracts_follow_their_distinct_canaries(self):
        source = build_readiness(
            provider_configured=True,
            adapter_implemented=True,
            provider_reachable=True,
            provider_verified=True,
            checked_at="2026-07-13T00:00:00Z",
        )
        source["operations"]["storyboardGeneration"] = {
            "state": "provider-ready",
            "available": True,
            "reason": "storyboard canary is current",
        }
        source["operations"]["writerGeneration"] = {
            "state": "degraded",
            "available": False,
            "reason": "writer canary must be refreshed",
        }
        document = readiness_document(_Registry(source))
        contracts = document["operations"]["modeOrchestration"]["contracts"]

        self.assertTrue(contracts["storyboard"]["available"])
        self.assertFalse(contracts["generate"]["available"])
        self.assertFalse(contracts["enhance"]["available"])
        self.assertEqual("writer canary must be refreshed", contracts["enhance"]["reason"])
        self.assertFalse(contracts["generate"]["authority"]["mergeAllowed"])


if __name__ == "__main__":
    unittest.main()
