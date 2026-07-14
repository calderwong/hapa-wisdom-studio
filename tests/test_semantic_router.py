import copy
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.providers import ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.semantic_router import SemanticCardRouter
from hapa_wisdom_studio.semantic_router_contract import (
    SemanticRouterContractError,
    build_router_request,
    normalize_router_model_result,
    router_model_result_schema,
)


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class SemanticCardRouterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "semantic-router.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "test:semantic-router")
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        probe = self.registry.probe(
            "fake-test", depth="canary", model_id="fake-structured-v1"
        )
        self.assertTrue(probe["verified"])
        self.engine = WisdomEngine(
            self.db, self.registry, allow_test_provider=True
        )
        self.router = self.engine.router
        self.request = {
            "writing": (
                "Mara crossed the harbor before dawn because the city gates would "
                "close at sunrise. Ivo kept watch from the eastern wall."
            ),
            "unitType": "scene",
            "developmentStage": "draft",
            "intentStatement": "Clarify the scene's causal turn without changing its spare voice.",
            "protectedInvariants": ["spare voice", "Mara chooses whether to enter"],
            "changeBudget": "local",
        }
        self.packet = self.engine.build_context_packet(self.request)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def assert_no_writes(self, before):
        self.assertEqual(before, self.db.counts())

    def router_request(self):
        cards = self.router.cards.list(limit=2000)
        catalog_digests = {
            card.get("provenance", {}).get("catalogDigest") for card in cards
        }
        return build_router_request(
            self.packet,
            cards,
            route_id="route-contract-test",
            catalog_digest=next(iter(catalog_digests)),
            relationship_manifest_digest=self.router.cards.relationships()[
                "classificationManifestSha256"
            ],
        )

    def test_deterministic_automatic_routing_is_honest_no_card_and_writes_nothing(self):
        before = self.db.counts()
        route = self.router.route(self.packet)

        self.assertEqual("no-card", route["outcome"])
        self.assertEqual([], route["selected"])
        self.assertEqual(160, len(route["rejected"]))
        self.assertEqual("verified-provider-required", route["noCard"]["reasonCode"])
        self.assertFalse(route["execution"]["semantic"])
        self.assertEqual("deterministic-policy", route["execution"]["participantType"])
        self.assertIsNone(route["providerInvocation"])
        self.assertEqual("not-invoked", route["execution"]["avatarParticipation"])
        self.assert_no_writes(before)

    def test_explicit_three_card_route_and_input_validation(self):
        route = self.router.route(
            self.packet,
            explicit_ids=["NAR-002", "NAR-009", "REV-023"],
            requester_actor_id="human:test",
        )
        self.assertEqual("cards-selected", route["outcome"])
        self.assertEqual(
            ["NAR-002", "NAR-009", "REV-023"],
            [item["cardId"] for item in route["selected"]],
        )
        self.assertEqual(
            ["primary", "companion", "sentinel"],
            [item["role"] for item in route["selected"]],
        )
        self.assertEqual(160, route["decisionCounts"]["total"])
        self.assertFalse(route["execution"]["semantic"])

        cases = (
            (["NAR-009", "NAR-009"], "duplicate Card IDs"),
            (["NOT-A-CARD"], "unknown Card IDs"),
            (["NAR-001", "NAR-002", "NAR-003", "NAR-004"], "at most three"),
        )
        for explicit_ids, message in cases:
            with self.subTest(explicit_ids=explicit_ids):
                with self.assertRaisesRegex(ValueError, message):
                    self.router.route(self.packet, explicit_ids=explicit_ids)

    def test_rev_007_requires_gate_blocks_then_passes_with_full_prerequisites(self):
        blocked = self.router.route(self.packet, explicit_ids=["REV-007"])
        decision = next(
            item for item in blocked["rejected"] if item["cardId"] == "REV-007"
        )
        self.assertEqual("no-card", blocked["outcome"])
        self.assertEqual("dependency-gated", decision["reasonCode"])
        self.assertEqual(
            ["REV-002", "REV-004", "REV-006", "REV-007"],
            blocked["gates"]["dependency"]["requiresClosureCardIds"],
        )
        self.assertEqual(
            ["REV-006"],
            decision["gates"]["dependency"]["details"]["missingRequires"],
        )

        ready = self.router.route(
            self.packet,
            explicit_ids=["REV-007"],
            satisfied_card_ids=["REV-002", "REV-004", "REV-006"],
        )
        self.assertEqual(["REV-007"], [item["cardId"] for item in ready["selected"]])
        self.assertEqual("pass", ready["selected"][0]["gates"]["dependency"]["status"])
        self.assertEqual(
            ["REV-007"], ready["gates"]["dependency"]["requestedReadyNowCardIds"]
        )

    def test_reciprocal_narrative_pair_is_retrievable_and_never_blocks(self):
        route = self.router.route(
            self.packet, explicit_ids=["NAR-012", "NAR-013"]
        )
        self.assertEqual(
            ["NAR-012", "NAR-013"],
            [item["cardId"] for item in route["selected"]],
        )
        reciprocal = [
            edge
            for edge in route["gates"]["dependency"]["nonBlockingRelationships"]
            if edge["relation"] == "reciprocal_system"
            and {edge["sourceCardId"], edge["targetCardId"]}
            == {"NAR-012", "NAR-013"}
        ]
        self.assertEqual(2, len(reciprocal))
        self.assertTrue(all(edge["hardGate"] is False for edge in reciprocal))
        self.assertEqual([], route["gates"]["dependency"]["blockedRequestedCards"])

    def test_label_only_activation_bundle_fails_closed_without_fallback(self):
        route = self.router.route(
            self.packet,
            explicit_ids=["NAR-009"],
            activation_bundle_ids=["scene-chapter-review"],
        )
        bundle = route["gates"]["activationBundle"]
        self.assertEqual("no-card", route["outcome"])
        self.assertEqual("bundle_not_operational", route["noCard"]["reasonCode"])
        self.assertEqual("bundle_not_operational", bundle["code"])
        self.assertEqual([], bundle["cards"])
        self.assertEqual(0, bundle["cardCount"])
        self.assertFalse(bundle["fallbackUsed"])
        self.assertEqual(160, len(route["rejected"]))

    def test_verified_fake_route_has_exact_evidence_provenance_no_avatar_and_all_160(self):
        self.registry.env["HAPA_WISDOM_STUDIO_FAKE_ROUTE_CARD_IDS"] = (
            "NAR-002,NAR-009,REV-023"
        )
        before = self.db.counts()
        route = self.router.route(self.packet, execution_path="verified-provider")

        self.assertEqual(3, len(route["selected"]))
        self.assertEqual(157, len(route["rejected"]))
        self.assertEqual(160, route["decisionCounts"]["total"])
        self.assertEqual(3, route["decisionCounts"]["selected"])
        self.assertTrue(route["execution"]["semantic"])
        self.assertEqual("provider-model", route["execution"]["participantType"])
        self.assertEqual("fake-test", route["execution"]["providerId"])
        self.assertEqual("fake-structured-v1", route["execution"]["modelId"])
        self.assertEqual("not-invoked", route["execution"]["avatarParticipation"])
        self.assertEqual("not-invoked", route["authority"]["avatarParticipation"])
        self.assertIsNotNone(route["execution"]["verification"])
        self.assertRegex(route["providerInvocation"]["configurationDigest"], r"^[a-f0-9]{64}$")
        self.assertRegex(route["providerInvocation"]["responseDigest"], r"^[a-f0-9]{64}$")
        self.assertRegex(route["providerInvocation"]["resultDigest"], r"^[a-f0-9]{64}$")
        for decision in route["selected"]:
            self.assertEqual(1, len(decision["evidence"]))
            anchor = decision["evidence"][0]
            self.assertEqual(self.packet["writing"], anchor["quote"])
            self.assertEqual(digest_text(anchor["quote"]), anchor["quoteDigest"])
            self.assertEqual((0, len(self.packet["writing"])), (anchor["startOffset"], anchor["endOffset"]))
            self.assertEqual(self.packet["writingDigest"], anchor["sourceDigest"])
            self.assertEqual("source-text", anchor["truthStatus"])
        self.assertIn("No resolved Avatar participated", route["truthBoundary"])
        self.assert_no_writes(before)

    def test_verified_fake_can_return_honest_no_card(self):
        self.registry.env["HAPA_WISDOM_STUDIO_FAKE_ROUTE_CARD_IDS"] = "no-card"
        route = self.router.route(self.packet, execution_path="verified-provider")

        self.assertEqual("no-card", route["outcome"])
        self.assertEqual([], route["selected"])
        self.assertEqual(160, len(route["rejected"]))
        self.assertEqual("provider-no-card", route["noCard"]["reasonCode"])
        self.assertTrue(route["execution"]["semantic"])
        self.assertIsNotNone(route["providerInvocation"])
        self.assertEqual("not-invoked", route["execution"]["avatarParticipation"])

    def test_model_facing_contract_is_minimal_but_trusted_result_accounts_for_all_cards(self):
        request = self.router_request()
        schema = router_model_result_schema(request)
        self.assertEqual(["selected", "noCardReason"], schema["required"])
        self.assertNotIn("rejectedCandidates", schema["properties"])
        self.assertEqual(
            ["cardId", "role", "rationale", "quote", "confidence"],
            schema["properties"]["selected"]["items"]["required"],
        )

        quote = "Mara crossed the harbor before dawn"
        result = normalize_router_model_result(
            {
                "selected": [{
                    "cardId": "NAR-009",
                    "role": "primary",
                    "rationale": "The sentence explicitly links action and deadline.",
                    "quote": quote,
                    "confidence": 0.8,
                }],
                "noCardReason": "",
            },
            request,
        )
        self.assertEqual(1, len(result["selected"]))
        self.assertEqual(159, len(result["rejected"]))
        self.assertEqual(160, result["catalogDecisionCount"])
        self.assertEqual(quote, result["selected"][0]["evidence"][0]["quote"])
        self.assertTrue(all(
            item["reasonCode"] == "not-nominated-by-provider"
            and item["decisionSource"] == "trusted-adapter-complete-catalog-accounting"
            for item in result["rejected"]
        ))

    def test_model_facing_contract_rejects_extra_fields_and_nonempty_selected_no_card_reason(self):
        request = self.router_request()
        selected = {
            "selected": [{
                "cardId": "NAR-009",
                "role": "primary",
                "rationale": "The sentence explicitly links action and deadline.",
                "quote": "Mara crossed the harbor before dawn",
                "confidence": 0.8,
            }],
            "noCardReason": "A contradictory reason.",
        }
        with self.assertRaisesRegex(SemanticRouterContractError, "empty string"):
            normalize_router_model_result(selected, request)
        with self.assertRaisesRegex(SemanticRouterContractError, "closed contract"):
            normalize_router_model_result(
                {**selected, "noCardReason": "", "rejectedCandidates": []}, request
            )

    def test_model_facing_contract_rejects_identity_role_confidence_and_no_card_failures(self):
        request = self.router_request()

        def nomination(card_id="NAR-009", role="primary", confidence=0.8):
            return {
                "cardId": card_id,
                "role": role,
                "rationale": "The source contains a bounded causal link.",
                "quote": "Mara crossed the harbor before dawn",
                "confidence": confidence,
            }

        cases = (
            ({"selected": [], "noCardReason": ""}, "non-empty text"),
            ({"selected": [nomination(role="companion")], "noCardReason": ""}, "primary"),
            ({"selected": [nomination(), nomination("NAR-002")], "noCardReason": ""}, "roles"),
            ({"selected": [nomination(), nomination(role="companion")], "noCardReason": ""}, "duplicate Card"),
            ({"selected": [nomination("NOT-A-CARD")], "noCardReason": ""}, "unknown or duplicate"),
            ({"selected": [nomination(confidence=1.1)], "noCardReason": ""}, "between 0 and 1"),
        )
        for value, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(SemanticRouterContractError, message):
                    normalize_router_model_result(value, request)

    def test_model_facing_contract_rejects_ambiguous_repeated_quote(self):
        request = self.router_request()
        writing = "Mara waited. Mara waited."
        request["context"].update({
            "writing": writing,
            "writingDigest": digest_text(writing),
            "sourceUnitDigest": digest_text(writing),
            "sourceUnitCharacterCount": len(writing),
            "routingCharacterCount": len(writing),
            "routingTruncated": False,
        })
        with self.assertRaisesRegex(SemanticRouterContractError, "exactly once"):
            normalize_router_model_result(
                {
                    "selected": [{
                        "cardId": "NAR-009",
                        "role": "primary",
                        "rationale": "The repeated sentence is not a unique anchor.",
                        "quote": "Mara waited.",
                        "confidence": 0.5,
                    }],
                    "noCardReason": "",
                },
                request,
            )

    def test_fabricated_provider_route_quote_fails_at_closed_contract(self):
        self.registry.env["HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR"] = "route-anchor-invalid"
        before = self.db.counts()
        with self.assertRaises(ProviderRuntimeError) as caught:
            self.router.route(self.packet, execution_path="verified-provider")
        self.assertEqual("semantic_router_contract_invalid", caught.exception.code)
        self.assert_no_writes(before)

    def test_engine_preview_is_zero_write_and_route_digest_detects_tampering(self):
        before = self.db.counts()
        route = self.engine.preview_route(
            {**self.request, "cardIds": ["NAR-009"]}, actor_id="human:preview"
        )
        self.assertEqual("cards-selected", route["outcome"])
        self.assert_no_writes(before)

        tampered = copy.deepcopy(route)
        tampered["truthBoundary"] = "A tampered truth claim."
        with self.assertRaisesRegex(ValueError, "recordDigest"):
            self.router.validate(tampered)

    def test_readiness_exposes_semantic_card_routing_only_for_production_verified_selection(self):
        unavailable = self.registry.readiness()["operations"]["semanticCardRouting"]
        self.assertFalse(unavailable["available"])
        self.assertEqual("degraded", unavailable["state"])

        adapter = self.registry.adapters["fake-test"]
        adapter.test_only = False
        adapter.production_eligible = True
        self.registry.set_selection("fake-test", "fake-structured-v1")
        self.registry.probe(
            "fake-test", depth="canary", model_id="fake-structured-v1"
        )
        operation = self.registry.readiness()["operations"]["semanticCardRouting"]
        self.assertTrue(operation["available"])
        self.assertTrue(operation["semantic"])
        self.assertEqual("provider-ready", operation["state"])
        self.assertEqual("sealed-semantic-card-route", operation["outputKind"])
        self.assertIn("complete-160-card-catalog", operation["requires"])
        self.assertIn("typed-dependency-and-sentinel-gates", operation["requires"])


if __name__ == "__main__":
    unittest.main()
