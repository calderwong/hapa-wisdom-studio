import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.story import MAX_INGEST_BYTES


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


def readiness_signature(value):
    return {
        "schemaVersion": value["schemaVersion"],
        "state": value["state"],
        "core": value["core"],
        "provider": value["provider"],
        "operations": value["operations"],
        "modes": {
            mode: {
                "state": status["state"],
                "available": status["available"],
                "execution": status["execution"],
                "semantic": status["semantic"],
            }
            for mode, status in value["modes"].items()
        },
    }


class ReadinessCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "cli.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, *command):
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def test_status_readiness_and_capabilities_report_the_same_modes(self):
        status = self.invoke("status")
        readiness = self.invoke("readiness")
        capabilities = self.invoke("capabilities")

        self.assertTrue(status["ok"])
        self.assertEqual(
            readiness_signature(readiness),
            readiness_signature(status["readiness"]),
        )
        self.assertEqual(
            readiness_signature(readiness),
            readiness_signature(capabilities["readiness"]),
        )
        self.assertEqual(
            set(readiness["modes"]),
            set(capabilities["declaredModes"]),
        )
        self.assertEqual(status["runtimeSettings"], capabilities["runtimeSettings"])
        self.assertFalse(status["runtimeSettings"]["credentialValue"])

    def test_hapa_registration_prefers_managed_desktop_lifecycle_without_credentials(self):
        result = cli.register_node(dry_run=True)
        entry = result["entry"]
        self.assertEqual("hapa-wisdom-desktop start", entry["launch_config"]["command"])
        self.assertEqual("macOS-user-LaunchAgent", entry["launch_config"]["manager"])
        self.assertFalse(entry["launch_config"]["credential_args"])
        self.assertEqual(300, entry["service_lifecycle"]["storyboard_timeout_seconds"])
        self.assertNotIn("token", json.dumps(entry).lower())

    def test_provider_contract_reports_proposal_only_authority(self):
        contract = self.invoke("provider-contract")
        self.assertEqual("hapa.avatar-provider-contract.v1", contract["schemaVersion"])
        self.assertEqual("adapter-runtime-available", contract["runtimeState"])
        self.assertFalse(contract["authority"]["providerMayMutateAcceptedHead"])

    def test_activation_bundle_and_relationship_contracts_are_available(self):
        imported = self.invoke("import-cards", str(CATALOG))
        self.assertEqual(278, imported["relationshipClassification"]["relationshipCount"])

        relationships = self.invoke("card-relationships")
        self.assertEqual(278, relationships["relationshipCount"])
        self.assertEqual(58, relationships["relationCounts"]["requires"])
        requires = self.invoke("card-relationships", "--relation", "requires")
        self.assertEqual(58, requires["filteredCount"])
        self.assertTrue(all(item["hardGate"] for item in requires["items"]))
        gate = self.invoke("card-dependency-gate", "REV-007")
        self.assertEqual(["REV-002", "REV-004", "REV-006", "REV-007"], gate["requiresClosureCardIds"])
        self.assertFalse(gate["deadlock"])

        bundles = self.invoke("activation-bundles")
        self.assertEqual(26, bundles["countAudit"]["sourceClaimedBundles"])
        self.assertEqual(0, bundles["countAudit"]["verifiedBundles"])
        retrieval = self.invoke("activation-bundles", "--retrieve", "scene-chapter-review")
        self.assertEqual("bundle_not_operational", retrieval["code"])
        self.assertEqual([], retrieval["cards"])

    def test_local_ingest_accepts_absolute_regular_file_and_rejects_symlink_or_oversize(self):
        project = self.invoke("project", "create", "Local CLI")
        manuscript = Path(self.temp.name) / "local.md"
        manuscript.write_text("# Local\n\nDirect operator-owned content.", encoding="utf-8")
        imported = self.invoke("ingest", project["id"], str(manuscript.resolve()))
        self.assertGreater(imported["wordCount"], 0)

        linked = Path(self.temp.name) / "linked.md"
        linked.symlink_to(manuscript)
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(ValueError, "non-symlink"):
            cli.main(["--db", str(self.db_path), "ingest", project["id"], str(linked)])
        self.assertEqual("", output.getvalue())

        oversized = Path(self.temp.name) / "oversized.md"
        with oversized.open("wb") as handle:
            handle.truncate(MAX_INGEST_BYTES + 1)
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(ValueError, "bounded"):
            cli.main(["--db", str(self.db_path), "ingest", project["id"], str(oversized)])
        self.assertEqual("", output.getvalue())


if __name__ == "__main__":
    unittest.main()
