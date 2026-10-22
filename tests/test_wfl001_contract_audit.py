from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = ROOT / "docs" / "roadmap" / "2026-09-20" / "wfl001-contract-reuse-audit.json"
PLAN_PATH = ROOT / "docs" / "roadmap" / "2026-09-20" / "board-plan.json"


class WisdomFlywheelContractAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
        cls.plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))

    def test_every_wfl_card_and_acceptance_is_mapped_exactly_once(self) -> None:
        planned = {
            item["id"]: len(item["acceptance"])
            for item in self.plan["revisions"]
            if item["id"].startswith("WFL-")
        }
        mapped = {item["cardId"]: item["acceptanceCount"] for item in self.audit["wflMappings"]}
        planned_rows = [item for item in self.plan["revisions"] if item["id"].startswith("WFL-")]
        self.assertEqual(len(planned_rows), len(planned), "Duplicate WFL plan entry")
        self.assertEqual(len(self.audit["wflMappings"]), len(mapped), "Duplicate WFL audit mapping")
        self.assertEqual({f"WFL-{index:03d}" for index in range(26)}, set(mapped))
        self.assertEqual(planned, mapped)
        inventory_ids = {item["id"] for item in self.audit["contractInventory"]}
        self.assertEqual(len(inventory_ids), len(self.audit["contractInventory"]))
        for item in self.audit["wflMappings"]:
            self.assertTrue(item["gap"])
            self.assertTrue(item["reuse"])
            for reused in item["reuse"]:
                self.assertIn(reused, inventory_ids | ({"all-inventory"} if item["cardId"] == "WFL-001" else set()))

    def test_every_reused_source_and_schema_exists(self) -> None:
        for contract in self.audit["contractInventory"]:
            self.assertTrue(contract["reuse"])
            self.assertTrue(contract["gap"])
            for relative in contract["source"] + contract["schemas"]:
                self.assertTrue((ROOT / relative).is_file(), relative)

    def test_historical_truth_does_not_relabel_planned_runtime_as_available(self) -> None:
        runtime = self.audit["liveRuntime"]
        self.assertEqual("degraded", runtime["studio"]["readiness"])
        self.assertFalse(runtime["studio"]["providerVerified"])
        self.assertFalse(runtime["plannedIsolatedOmlx"]["reachable"])
        self.assertFalse(runtime["plannedIsolatedOmlx"]["aliasAdvertisedByPrimary"])
        self.assertFalse(runtime["hermes"]["dedicatedExperimentProfileExists"])
        self.assertFalse(runtime["hermes"]["studioBindingExists"])
        self.assertFalse(self.audit["source"]["runtimeCommitExposed"])

    def test_review_scope_is_historical_and_contains_no_workstation_paths(self) -> None:
        scope = self.audit["reviewScope"]
        self.assertEqual("historical-architecture-and-runtime-report", scope["classification"])
        self.assertEqual(self.audit["generatedAt"], scope["runtimeObservedAt"])
        self.assertFalse(scope["runtimeRequeried"])
        self.assertFalse(scope["runtimeOrModelWorkPerformed"])
        self.assertNotIn("/Users/", json.dumps(self.audit))
        self.assertNotIn("file:///", json.dumps(self.audit))

    def test_migration_and_rollback_preserve_existing_authority(self) -> None:
        self.assertEqual("additive-versioned-adapters", self.audit["migrationDesign"]["strategy"])
        self.assertGreaterEqual(len(self.audit["migrationDesign"]["plannedExtensions"]), 6)
        self.assertFalse(self.audit["rollbackDesign"]["wfl001MutationPerformed"])
        authority = self.audit["authority"]
        self.assertTrue(all(value is False for value in authority.values()))

    def test_required_known_gates_have_explicit_successor_owners(self) -> None:
        gates = {item["id"]: item for item in self.audit["currentGates"]}
        for gate_id in (
            "runtime-build-revision-not-exposed",
            "studio-provider-verification-expired",
            "planned-8001-fast-runtime-absent",
            "no-live-hermes-studio-binding",
            "no-live-blind-session-or-human-literary-judgment",
            "no-calibrated-rating-flywheel",
        ):
            self.assertEqual("open", gates[gate_id]["state"])
            self.assertIn(gates[gate_id]["ownerCard"], {item["cardId"] for item in self.audit["wflMappings"]})


if __name__ == "__main__":
    unittest.main()
