import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.activation_bundles import (
    ActivationBundleRegistry,
    ActivationBundleSourceAuditError,
    CATALOG_SHA256,
    DEFAULT_SOURCE_ROOT,
    FRAMEWORK_SHA256,
    SOURCE_FILE_SPECS,
)


ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schemas" / "activation-bundle-registry.schema.json"


class ActivationBundleRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = ActivationBundleRegistry()
        cls.document = cls.registry.document()

    def test_source_audit_pins_every_file_locator_and_count(self):
        audit = self.document["sourceAudit"]
        self.assertEqual("verified", audit["integrity"])
        self.assertEqual(str(DEFAULT_SOURCE_ROOT), audit["sourceRoot"])
        self.assertEqual(9, audit["fileCount"])
        self.assertEqual(552674, audit["byteCount"])
        self.assertEqual(8, audit["uniqueContentDigestCount"])
        self.assertEqual(7, audit["researchReportFileCount"])
        self.assertEqual(6, audit["uniqueResearchReportDigestCount"])
        self.assertEqual(
            [(name, digest, byte_count) for name, digest, byte_count in SOURCE_FILE_SPECS],
            [(item["fileName"], item["sha256"], item["byteCount"]) for item in audit["files"]],
        )
        self.assertEqual(CATALOG_SHA256, audit["catalog"]["sha256"])
        self.assertEqual(160, audit["catalog"]["cardCount"])
        self.assertEqual(19, audit["catalog"]["columnCount"])
        self.assertEqual(0, audit["catalog"]["bundleColumnCount"])
        self.assertEqual(
            [
                ("activation-bundle-count-claim", 5, 5, "e0c721e7d22af51e66626ee0e9146f4b26e419508d4fcf33f52f1694e3b69859"),
                ("activation-bundle-labels", 665, 665, "0bfc876c2554cac8feb8957f42506e848790e477d25218c85105444a9f7e8b94"),
                ("activation-bundle-example-card-roles", 669, 671, "524fa28a7f7380cb20190bd01a13afc7bf134a8970f4dfe8e5a01eda0dae8dd7"),
            ],
            [
                (item["locatorId"], item["lineStart"], item["lineEnd"], item["lineSha256"])
                for item in audit["locators"]
            ],
        )
        self.assertTrue(all(item["sourceSha256"] == FRAMEWORK_SHA256 for item in audit["locators"]))

    def test_corrected_count_and_three_label_only_entries_are_explicit(self):
        self.assertEqual(
            {
                "sourceClaimedBundles": 26,
                "verifiedBundles": 0,
                "labelOnlyBundles": 3,
                "membershipMappings": 0,
                "roleEligibilityMappings": 0,
                "exampleCandidateBundleLabels": 3,
                "exampleSelectedCards": 3,
            },
            self.document["countAudit"],
        )
        self.assertEqual(
            [
                ("scene-chapter-review", "Scene/Chapter Review"),
                ("reader-engagement-and-pacing", "Reader Engagement and Pacing"),
                ("worldbuilding-in-a-scene", "Worldbuilding in a Scene"),
            ],
            [(item["bundleId"], item["name"]) for item in self.document["bundles"]],
        )
        for bundle in self.document["bundles"]:
            self.assertEqual("label-only-source", bundle["status"])
            self.assertEqual([], bundle["members"])
            self.assertEqual({"status": "unresolved", "allowedRoles": []}, bundle["roleEligibility"])

    def test_query_is_source_ordered_and_never_returns_cards(self):
        all_bundles = self.registry.query()
        self.assertEqual(3, all_bundles["count"])
        self.assertEqual([1, 2, 3], [item["sourceOrder"] for item in all_bundles["bundles"]])
        self.assertEqual([], all_bundles["cards"])
        self.assertFalse(all_bundles["fallbackUsed"])

        scene = self.registry.query("scene")
        self.assertEqual(
            ["scene-chapter-review", "worldbuilding-in-a-scene"],
            [item["bundleId"] for item in scene["bundles"]],
        )
        self.assertEqual([], scene["cards"])

    def test_label_only_retrieval_fails_closed_with_zero_cards(self):
        result = self.registry.retrieve(["scene-chapter-review"])
        self.assertEqual("unavailable", result["status"])
        self.assertEqual("bundle_not_operational", result["code"])
        self.assertEqual(["scene-chapter-review"], result["nonOperationalBundleIds"])
        self.assertEqual([], result["cards"])
        self.assertEqual(0, result["cardCount"])
        self.assertFalse(result["fallbackUsed"])
        self.assertEqual([], result["fallbackSources"])

    def test_example_preserves_card_roles_without_inventing_membership(self):
        example = self.document["examples"][0]
        self.assertEqual(
            [
                "scene-chapter-review",
                "reader-engagement-and-pacing",
                "worldbuilding-in-a-scene",
            ],
            example["candidateBundleIds"],
        )
        self.assertEqual(
            [
                {"cardId": "WLD-042", "role": "primary"},
                {"cardId": "NAR-009", "role": "companion"},
                {"cardId": "REV-023", "role": "sentinel"},
            ],
            example["selectedCards"],
        )
        self.assertEqual("not-stated", example["bundleMembershipAttribution"])
        self.assertEqual("forbidden", example["membershipInference"])
        self.assertTrue(all(bundle["members"] == [] for bundle in self.document["bundles"]))

    def test_dependency_scc_and_lexical_card_fallbacks_are_forbidden(self):
        diagnostic = self.document["sourceAudit"]["dependencyGraphDiagnostics"]
        self.assertEqual(278, diagnostic["dependencyEdgeCount"])
        self.assertEqual(26, diagnostic["cyclicSccCount"])
        self.assertEqual(80, diagnostic["cardsInCyclicSccs"])
        self.assertEqual("excluded-non-bundle-diagnostic", diagnostic["classification"])
        self.assertFalse(diagnostic["eligibleForBundleRetrieval"])

        scc_as_bundle = self.registry.retrieve(["chr-002-nar-010"])
        self.assertEqual("bundle_unknown", scc_as_bundle["code"])
        self.assertEqual([], scc_as_bundle["cards"])
        self.assertFalse(scc_as_bundle["fallbackUsed"])
        self.assertIn("dependency-scc", scc_as_bundle["prohibitedFallbacks"])

        lexical_card_query = self.registry.query("causality")
        self.assertEqual(0, lexical_card_query["count"])
        self.assertEqual([], lexical_card_query["cards"])
        self.assertFalse(lexical_card_query["fallbackUsed"])

    def test_retrieval_is_canonical_and_document_copies_are_isolated(self):
        forward = self.registry.retrieve([
            "scene-chapter-review",
            "worldbuilding-in-a-scene",
            "scene-chapter-review",
        ])
        reverse = self.registry.retrieve([
            "worldbuilding-in-a-scene",
            "scene-chapter-review",
        ])
        self.assertEqual(forward, reverse)
        self.assertEqual(
            ["scene-chapter-review", "worldbuilding-in-a-scene"],
            forward["resolvedBundleIds"],
        )

        mutated = self.registry.document()
        mutated["bundles"][0]["members"].append({"cardId": "NAR-001"})
        self.assertEqual([], self.registry.document()["bundles"][0]["members"])

    def test_unknown_invalid_and_empty_requests_never_fall_back(self):
        cases = [
            (self.registry.retrieve([]), "bundle_required"),
            (self.registry.retrieve(["not-a-bundle"]), "bundle_unknown"),
            (self.registry.retrieve([""]), "bundle_id_invalid"),
            (self.registry.retrieve(["scene-chapter-review"], role="architect"), "bundle_role_invalid"),
        ]
        for result, code in cases:
            self.assertEqual(code, result["code"])
            self.assertEqual([], result["cards"])
            self.assertEqual(0, result["cardCount"])
            self.assertFalse(result["fallbackUsed"])

    def test_any_source_drift_fails_before_registry_construction(self):
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / "source"
            shutil.copytree(DEFAULT_SOURCE_ROOT, copied)
            framework = copied / "hapa_continuous_improvement_framework.md"
            framework.write_bytes(framework.read_bytes() + b"\n")
            with self.assertRaises(ActivationBundleSourceAuditError) as caught:
                ActivationBundleRegistry(copied)
        self.assertEqual("activation_bundle_source_drift", caught.exception.code)
        self.assertIn("source file changed", str(caught.exception).casefold())

    def test_schema_is_valid_json_and_pins_the_same_truth_contract(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(
            "https://hapa.ai/schemas/hapa.activation-bundle-registry.v1.json",
            schema["$id"],
        )
        properties = schema["properties"]
        self.assertEqual("hapa.activation-bundle-registry.v1", properties["schemaVersion"]["const"])
        self.assertEqual(3, properties["bundles"]["minItems"])
        self.assertEqual(3, properties["bundles"]["maxItems"])
        count_properties = schema["$defs"]["countAudit"]["properties"]
        self.assertEqual(26, count_properties["sourceClaimedBundles"]["const"])
        self.assertEqual(0, count_properties["verifiedBundles"]["const"])
        self.assertEqual(3, count_properties["labelOnlyBundles"]["const"])
        policy = schema["$defs"]["routingPolicy"]["properties"]
        self.assertEqual("forbidden", policy["membershipInference"]["const"])
        self.assertEqual(
            ["dependency-scc", "lexical-card-matching", "example-adjacency"],
            policy["prohibitedFallbacks"]["const"],
        )


if __name__ == "__main__":
    unittest.main()
