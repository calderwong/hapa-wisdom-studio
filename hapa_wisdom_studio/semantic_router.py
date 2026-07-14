from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING, Any, Mapping

from .activation_bundles import ActivationBundleRegistry
from .cards import CardCatalog, digest_text
from .db import Database, json_dump, new_id, utc_now
from .semantic_router_contract import (
    MAX_ROUTING_SOURCE_CHARS,
    ROUTER_ACTOR_ID,
    ROUTER_VERSION,
    build_router_request,
)

if TYPE_CHECKING:
    from .providers import ProviderRegistry


ROUTE_SCHEMA_VERSION = "hapa.semantic-card-route.v1"
ROLES = ("primary", "companion", "sentinel")
SENTINEL_TAGS = {
    "voice", "continuity", "ethics", "ethical", "guardrail", "canon", "preservation",
    "authorship", "consistency", "safety", "authority", "hallucination", "regression",
}


class SemanticCardRouter:
    """Select zero to three Cards without granting revision or Avatar authority."""

    def __init__(
        self,
        db: Database,
        providers: "ProviderRegistry | None" = None,
        *,
        allow_test_provider: bool = False,
    ):
        self.db = db
        self.cards = CardCatalog(db)
        self.providers = providers
        self.allow_test_provider = allow_test_provider

    @staticmethod
    def _gate(
        status: str,
        *,
        hard: bool,
        basis: str,
        truth_status: str,
        rationale: str,
        details: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "status": status,
            "hard": hard,
            "basis": basis,
            "truthStatus": truth_status,
            "rationale": rationale,
            "details": dict(details or {}),
        }

    @staticmethod
    def _catalog_snapshot(cards: list[Mapping[str, Any]]) -> dict[str, Any]:
        entries = [
            {
                "cardId": card["cardId"],
                "cardRevisionId": card["revision"]["revisionId"],
                "sourceDigest": card.get("provenance", {}).get("sourceDigest"),
            }
            for card in cards
        ]
        return {
            "cardCount": len(entries),
            "cardRevisionSnapshotDigest": digest_text(json_dump(entries)),
            "entries": entries,
        }

    def _source_snapshot(self, packet: Mapping[str, Any]) -> dict[str, Any]:
        snapshot: dict[str, Any] = {
            "projectId": packet.get("projectId"),
            "manuscriptVersionId": packet.get("manuscriptVersionId"),
            "evaluationUnitId": packet["evaluationUnitId"],
            "evaluationUnitDigest": packet["writingDigest"],
            "currentManuscriptVersionId": None,
            "manuscriptContentDigest": None,
            "databaseBinding": "direct-source",
        }
        project_id = packet.get("projectId")
        if not project_id:
            return snapshot
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
        )
        if not project:
            raise ValueError(f"project not found while binding route source: {project_id}")
        version_id = packet.get("manuscriptVersionId") or project["current_manuscript_version_id"]
        if not version_id:
            raise ValueError("project has no manuscript version to bind")
        version = self.db.one(
            "SELECT id,content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not version:
            raise ValueError("the routed manuscript version no longer exists")
        unit = self.db.one(
            "SELECT id,content_digest,unit_type FROM chunks WHERE id=? AND manuscript_version_id=?",
            (packet["evaluationUnitId"], version_id),
        )
        if unit and unit["content_digest"] != packet["writingDigest"]:
            raise ValueError("the routed manuscript unit does not match its stored source digest")
        snapshot.update({
            "manuscriptVersionId": version_id,
            "currentManuscriptVersionId": project["current_manuscript_version_id"],
            "manuscriptContentDigest": version["content_digest"],
            "databaseBinding": "stored-chunk" if unit else "stored-manuscript-version",
            "storedUnitType": unit.get("unit_type") if unit else None,
        })
        return snapshot

    @staticmethod
    def _validate_explicit_ids(explicit_ids: list[str] | None, known: set[str]) -> list[str]:
        if explicit_ids is None:
            return []
        if not isinstance(explicit_ids, list):
            raise ValueError("cardIds must be an array of Card IDs")
        if any(not isinstance(card_id, str) or not card_id.strip() for card_id in explicit_ids):
            raise ValueError("cardIds must contain only non-empty Card IDs")
        values = [card_id.strip() for card_id in explicit_ids]
        if len(values) != len(set(values)):
            raise ValueError("cardIds contains duplicate Card IDs")
        if len(values) > 3:
            raise ValueError("at most three explicit Card IDs may be routed")
        unknown = sorted(set(values) - known)
        if unknown:
            raise ValueError(f"unknown Card IDs: {', '.join(unknown)}")
        return values

    @staticmethod
    def _validate_string_ids(values: list[str] | None, field: str) -> list[str]:
        if values is None:
            return []
        if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"{field} must be an array of non-empty IDs")
        normalized = [value.strip() for value in values]
        if len(normalized) != len(set(normalized)):
            raise ValueError(f"{field} contains duplicate IDs")
        return normalized

    def _scope_gate(self, card: Mapping[str, Any], packet: Mapping[str, Any]) -> dict[str, Any]:
        declared = [str(item) for item in card.get("activation", {}).get("unitTypes", [])]
        actual = str(packet.get("unitType", ""))
        if not declared:
            return self._gate(
                "undetermined", hard=False, basis="card-activation-unit-types-empty",
                truth_status="source-empty",
                rationale="This Card revision declares no unit-type applicability; the router did not infer one from tags.",
                details={"actualUnitType": actual, "declaredUnitTypes": []},
            )
        matches = actual.casefold() in {item.casefold() for item in declared}
        return self._gate(
            "pass" if matches else "fail", hard=True, basis="card-activation-unit-types",
            truth_status="card-revision-fact",
            rationale="The requested unit type matches this Card revision." if matches else "The requested unit type is outside this Card revision's declared applicability.",
            details={"actualUnitType": actual, "declaredUnitTypes": declared},
        )

    def _stage_gate(self, card: Mapping[str, Any], packet: Mapping[str, Any]) -> dict[str, Any]:
        declared = [str(item) for item in card.get("activation", {}).get("stages", [])]
        actual = str(packet.get("developmentStage", ""))
        if not declared:
            return self._gate(
                "undetermined", hard=False, basis="card-activation-stages-empty",
                truth_status="source-empty",
                rationale="This Card revision declares no development-stage applicability; the router did not manufacture one.",
                details={"actualStage": actual, "declaredStages": []},
            )
        matches = actual.casefold() in {item.casefold() for item in declared}
        return self._gate(
            "pass" if matches else "fail", hard=True, basis="card-activation-stages",
            truth_status="card-revision-fact",
            rationale="The requested stage matches this Card revision." if matches else "The requested stage is outside this Card revision's declared applicability.",
            details={"actualStage": actual, "declaredStages": declared},
        )

    def _sentinel_gate(
        self,
        card: Mapping[str, Any],
        role: str,
        relationship_registry: Mapping[str, Any],
        packet: Mapping[str, Any],
    ) -> dict[str, Any]:
        if role != "sentinel":
            return self._gate(
                "not-applicable", hard=False, basis="non-sentinel-role", truth_status="router-policy",
                rationale="Sentinel eligibility is evaluated only for the Sentinel role.",
            )
        card_id = card["cardId"]
        protects = [
            edge for edge in relationship_registry["items"]
            if edge.get("relation") == "protects" and edge.get("sentinelCardId") == card_id
        ]
        tags = {str(tag).casefold() for tag in card.get("activation", {}).get("tags", [])}
        invariant_terms = {
            token.casefold()
            for invariant in packet.get("protectedInvariants", [])
            for token in re.findall(r"[A-Za-z][A-Za-z-]{2,}", str(invariant))
        }
        tag_guard = sorted(tags & SENTINEL_TAGS)
        invariant_overlap = sorted(tags & invariant_terms)
        eligible = bool(protects or tag_guard or invariant_overlap)
        return self._gate(
            "pass" if eligible else "fail", hard=True, basis="typed-protects-or-declared-guard-tag",
            truth_status="curator-classification-and-card-revision" if protects else "card-revision-policy-match",
            rationale=(
                "The Card is eligible as a prospective regression guard through a typed protects edge or a declared protection tag."
                if eligible else
                "The Card has no typed protects role or declared protection tag supporting Sentinel use."
            ),
            details={
                "protectsEdgeIds": [edge["edgeId"] for edge in protects],
                "guardTags": tag_guard,
                "protectedInvariantTagOverlap": invariant_overlap,
            },
        )

    @staticmethod
    def _inactive_gates(reason: str) -> dict[str, Any]:
        def gate(name: str) -> dict[str, Any]:
            return {
                "status": "not-evaluated", "hard": name in {"evidence", "scope", "stage", "dependency", "sentinel", "authority"},
                "basis": "candidate-not-selected", "truthStatus": "router-accounting",
                "rationale": reason, "details": {},
            }

        return {name: gate(name) for name in ("trigger", "evidence", "scope", "stage", "dependency", "sentinel", "authority")}

    def route(
        self,
        context_packet: Mapping[str, Any],
        *,
        execution_path: str = "deterministic",
        explicit_ids: list[str] | None = None,
        satisfied_card_ids: list[str] | None = None,
        activation_bundle_ids: list[str] | None = None,
        requester_actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        if execution_path not in {"deterministic", "verified-provider"}:
            raise ValueError("executionPath must be deterministic or verified-provider")
        cards = self.cards.list(limit=2000)
        if len(cards) != 160:
            raise ValueError("semantic Card routing requires the complete 160-Card catalog")
        by_id = {card["cardId"]: card for card in cards}
        explicit = self._validate_explicit_ids(explicit_ids, set(by_id))
        satisfied = self._validate_string_ids(satisfied_card_ids, "satisfiedCardIds")
        unknown_satisfied = sorted(set(satisfied) - set(by_id))
        if unknown_satisfied:
            raise ValueError(f"unknown Card IDs: {', '.join(unknown_satisfied)}")
        bundle_ids = self._validate_string_ids(activation_bundle_ids, "activationBundleIds")
        route_id = new_id("route")
        catalog_snapshot = self._catalog_snapshot(cards)
        relationship_registry = self.cards.relationships()
        catalog_digests = {
            card.get("provenance", {}).get("catalogDigest") for card in cards
            if card.get("provenance", {}).get("catalogDigest")
        }
        if len(catalog_digests) != 1:
            raise ValueError("Card catalog source digest is missing or mixed")
        catalog_digest = next(iter(catalog_digests))
        source_before = self._source_snapshot(context_packet)
        router_request = build_router_request(
            context_packet,
            cards,
            route_id=route_id,
            catalog_digest=catalog_digest,
            relationship_manifest_digest=relationship_registry["classificationManifestSha256"],
        )

        bundle_retrieval: dict[str, Any] | None = None
        operational_bundle_cards: set[str] | None = None
        forced_no_card: tuple[str, str] | None = None
        if bundle_ids:
            bundle_retrieval = ActivationBundleRegistry().retrieve(bundle_ids)
            if bundle_retrieval["code"] != "ok":
                forced_no_card = (bundle_retrieval["code"], bundle_retrieval["message"])
            else:
                operational_bundle_cards = {item["cardId"] for item in bundle_retrieval["cards"]}

        provider_invocation: dict[str, Any] | None = None
        provider_result: dict[str, Any] | None = None
        verification: dict[str, Any] | None = None
        if forced_no_card is None and execution_path == "verified-provider" and not explicit:
            if not self.providers:
                raise ValueError("verified-provider routing requires a provider registry")
            verification = self.providers.verified_selection(allow_test=self.allow_test_provider)
            provider_invocation = self.providers.invoke_route(
                verification["providerId"], router_request, model_id=verification["modelId"]
            )
            response = provider_invocation["providerResponse"]
            self.providers.assert_invocation_matches_verification(
                verification,
                response["executionProvenance"],
                allow_test=self.allow_test_provider,
            )
            provider_result = response["result"]
            cards_after = self.cards.list(limit=2000)
            if self._catalog_snapshot(cards_after) != catalog_snapshot:
                raise ValueError("Card revisions changed while semantic routing was running")
            if self._source_snapshot(context_packet) != source_before:
                raise ValueError("the accepted manuscript head or routed source changed while semantic routing was running")

        nominated: list[dict[str, Any]] = []
        rejected_seed: dict[str, dict[str, Any]] = {}
        no_card_seed: tuple[str, str] | None = forced_no_card
        if forced_no_card:
            for card in cards:
                rejected_seed[card["cardId"]] = {
                    "reasonCode": forced_no_card[0], "rationale": forced_no_card[1],
                    "decisionSource": "source-audited-bundle-gate",
                }
        elif provider_result is not None:
            nominated = [dict(item) for item in provider_result["selected"]]
            rejected_seed = {item["cardId"]: dict(item) for item in provider_result["rejected"]}
            if not nominated:
                no_card_seed = ("provider-no-card", provider_result["noCardReason"])
        elif explicit:
            for index, card_id in enumerate(explicit):
                nominated.append({
                    "cardId": card_id,
                    "cardRevisionId": by_id[card_id]["revision"]["revisionId"],
                    "role": ROLES[index],
                    "rationale": "The human explicitly selected this Card as a route candidate.",
                    "evidence": [],
                    "confidence": None,
                    "decisionSource": "human-explicit-selection",
                })
            for card in cards:
                if card["cardId"] not in explicit:
                    rejected_seed[card["cardId"]] = {
                        "reasonCode": "not-explicitly-selected",
                        "rationale": "The human's bounded explicit selection did not include this Card.",
                        "decisionSource": "human-explicit-selection-accounting",
                    }
        else:
            no_card_seed = (
                "verified-provider-required",
                "Automatic semantic Card selection requires a currently verified provider; deterministic keyword routing is disabled.",
            )
            for card in cards:
                rejected_seed[card["cardId"]] = {
                    "reasonCode": "semantic-routing-not-run",
                    "rationale": no_card_seed[1],
                    "decisionSource": "router-safety-policy",
                }

        nominated_ids = [item["cardId"] for item in nominated]
        dependency_gate = self.cards.dependency_gate(nominated_ids, satisfied)
        ready = set(dependency_gate["requestedReadyNowCardIds"])
        blocked = {item["cardId"]: item for item in dependency_gate["blockedRequestedCards"]}
        selected: list[dict[str, Any]] = []
        demoted: dict[str, dict[str, Any]] = {}
        for nomination in nominated:
            card_id = nomination["cardId"]
            card = by_id[card_id]
            role = nomination["role"]
            scope_gate = self._scope_gate(card, context_packet)
            stage_gate = self._stage_gate(card, context_packet)
            evidence = list(nomination.get("evidence", []))
            evidence_gate = self._gate(
                "pass" if evidence else "deferred",
                hard=execution_path == "verified-provider",
                basis="exact-source-anchors" if evidence else "human-explicit-candidate",
                truth_status="source-validated" if evidence else "human-selection",
                rationale=(
                    "Every provider-nominated evidence quote was bound to exact source offsets and digests."
                    if evidence else
                    "Human selection is not semantic evidence; the selected Card protocol must test applicability before any diagnosis."
                ),
                details={"anchorCount": len(evidence)},
            )
            dependency = self._gate(
                "pass" if card_id in ready else "fail", hard=True,
                basis="curator-classified-requires-dag", truth_status="curator-classified",
                rationale=(
                    "All hard prerequisites are satisfied."
                    if card_id in ready else
                    "One or more hard requires prerequisites must be satisfied before this Card can run."
                ),
                details=blocked.get(card_id, {"missingRequires": []}),
            )
            sentinel = self._sentinel_gate(card, role, relationship_registry, context_packet)
            bundle_gate = self._gate(
                "pass" if operational_bundle_cards is None or card_id in operational_bundle_cards else "fail",
                hard=operational_bundle_cards is not None,
                basis="source-audited-bundle-membership" if operational_bundle_cards is not None else "no-operational-bundle-filter",
                truth_status="verified-source" if operational_bundle_cards is not None else "not-applicable",
                rationale=(
                    "The candidate is within the explicitly requested verified bundle membership."
                    if operational_bundle_cards is not None and card_id in operational_bundle_cards else
                    "No operational bundle membership constrained this candidate."
                    if operational_bundle_cards is None else
                    "The candidate is outside the explicitly requested verified bundle membership."
                ),
            )
            gates = {
                "trigger": self._gate(
                    "pass", hard=True,
                    basis="provider-semantic-nomination" if provider_result is not None else "human-explicit-selection",
                    truth_status="agent-hypothesis" if provider_result is not None else "human-selection",
                    rationale=nomination["rationale"],
                ),
                "evidence": evidence_gate,
                "scope": scope_gate,
                "stage": stage_gate,
                "dependency": dependency,
                "sentinel": sentinel,
                "authority": self._gate(
                    "pass", hard=True, basis="proposal-only-router-authority", truth_status="system-policy",
                    rationale="Routing may select Cards but cannot change accepted prose, canon, or project state.",
                ),
                "activationBundle": bundle_gate,
            }
            failed = next(
                (name for name, gate in gates.items() if gate["hard"] and gate["status"] == "fail"),
                None,
            )
            decision = {
                "cardId": card_id,
                "cardRevisionId": card["revision"]["revisionId"],
                "name": card["name"],
                "deck": card["deck"],
                "status": "selected" if failed is None else "rejected",
                "role": role if failed is None else None,
                "reasonCode": (
                    "semantic-activation-supported" if provider_result is not None else "human-explicit-candidate"
                ) if failed is None else {
                    "scope": "scope-mismatch", "stage": "stage-mismatch", "dependency": "dependency-gated",
                    "sentinel": "sentinel-role-invalid", "activationBundle": "bundle-membership-mismatch",
                    "evidence": "insufficient-evidence", "authority": "authority-denied", "trigger": "trigger-failed",
                }[failed],
                "rationale": nomination["rationale"] if failed is None else gates[failed]["rationale"],
                "confidence": nomination.get("confidence"),
                "evidence": evidence,
                "decisionSource": nomination["decisionSource"],
                "gates": gates,
            }
            if failed is None:
                selected.append(decision)
            else:
                demoted[card_id] = decision

        if selected and not any(item["role"] == "primary" for item in selected):
            replacement = next((item for item in selected if item["role"] == "companion"), None)
            if replacement:
                replacement["roleAdjustment"] = {
                    "from": "companion", "to": "primary", "reason": "nominated primary failed a hard gate",
                }
                replacement["role"] = "primary"
            else:
                for item in selected:
                    item["status"] = "rejected"
                    item["role"] = None
                    item["reasonCode"] = "primary-required"
                    item["rationale"] = "A Sentinel cannot form a route without an eligible Primary Card."
                    demoted[item["cardId"]] = item
                selected = []

        final_rejected: list[dict[str, Any]] = []
        selected_ids = {item["cardId"] for item in selected}
        for card in cards:
            card_id = card["cardId"]
            if card_id in selected_ids:
                continue
            if card_id in demoted:
                final_rejected.append(demoted[card_id])
                continue
            seed = rejected_seed.get(card_id) or {
                "reasonCode": "not-nominated-by-provider",
                "rationale": "The provider did not nominate this Card within the bounded top-three route.",
                "decisionSource": "trusted-router-accounting",
            }
            final_rejected.append({
                "cardId": card_id,
                "cardRevisionId": card["revision"]["revisionId"],
                "name": card["name"],
                "deck": card["deck"],
                "status": "rejected",
                "role": None,
                "reasonCode": seed["reasonCode"],
                "rationale": seed["rationale"],
                "confidence": None,
                "evidence": [],
                "decisionSource": seed["decisionSource"],
                "gates": self._inactive_gates(seed["rationale"]),
            })

        if selected:
            no_card = None
            outcome = "cards-selected"
        else:
            reason_code, rationale = no_card_seed or (
                "all-candidates-gated",
                "Every nominated Card failed at least one hard scope, stage, dependency, Sentinel, evidence, bundle, or authority gate.",
            )
            no_card = {
                "reasonCode": reason_code,
                "rationale": rationale,
                "suggestedNextActions": [
                    "Provide a larger stable writing unit when source evidence is insufficient.",
                    "Satisfy the listed hard prerequisites before retrying a gated Card.",
                    "Verify a provider for automatic semantic routing, or explicitly choose Card candidates.",
                ],
            }
            outcome = "no-card"

        execution_provenance = (
            provider_invocation["providerResponse"]["executionProvenance"]
            if provider_invocation else {}
        )
        execution = {
            "path": execution_path,
            "semantic": provider_result is not None,
            "actorId": ROUTER_ACTOR_ID if provider_result is not None else requester_actor_id,
            "participantType": "provider-model" if provider_result is not None else ("human-selection" if explicit else "deterministic-policy"),
            "providerId": execution_provenance.get("providerId"),
            "providerVersion": execution_provenance.get("providerVersion"),
            "modelId": execution_provenance.get("modelId"),
            "modelVersion": execution_provenance.get("modelVersion"),
            "avatarParticipation": "not-invoked",
            "verification": ({
                key: verification[key]
                for key in (
                    "probeId", "verifiedAt", "verificationExpiresAt", "canaryResponseDigest",
                    "routeCanaryResponseDigest", "verifiedCapabilities",
                    "providerId", "providerVersion", "modelId", "modelVersion", "adapter",
                )
            } if verification else None),
        }
        route = {
            "schemaVersion": ROUTE_SCHEMA_VERSION,
            "routerVersion": ROUTER_VERSION,
            "routeId": route_id,
            "outcome": outcome,
            "context": {
                "projectId": context_packet.get("projectId"),
                "manuscriptVersionId": context_packet.get("manuscriptVersionId"),
                "evaluationUnitId": context_packet["evaluationUnitId"],
                "unitType": context_packet["unitType"],
                "developmentStage": context_packet["developmentStage"],
                "sourceUnitDigest": context_packet["writingDigest"],
                "routingSourceDigest": router_request["context"]["writingDigest"],
                "sourceUnitCharacterCount": len(str(context_packet["writing"])),
                "routingCharacterCount": len(router_request["context"]["writing"]),
                "routingTruncated": len(str(context_packet["writing"])) > MAX_ROUTING_SOURCE_CHARS,
            },
            "request": {
                "explicitCardIds": explicit,
                "satisfiedCardIds": satisfied,
                "activationBundleIds": bundle_ids,
            },
            "catalog": {
                "catalogDigest": catalog_digest,
                "cardCount": 160,
                "cardRevisionSnapshotDigest": catalog_snapshot["cardRevisionSnapshotDigest"],
                "relationshipManifestDigest": relationship_registry["classificationManifestSha256"],
                "relationshipCount": relationship_registry["relationshipCount"],
                "hardRequiresCount": relationship_registry["hardGateCount"],
                "requiresDagVerified": relationship_registry["requiresDag"]["acyclic"],
            },
            "execution": execution,
            "gates": {
                "activationBundle": bundle_retrieval or {
                    "status": "not-requested", "code": "not-requested", "cards": [], "cardCount": 0,
                    "membershipInference": "forbidden", "fallbackUsed": False,
                },
                "dependency": dependency_gate,
                "scopeStagePolicy": {
                    "undeclaredApplicability": "nonblocking-undetermined",
                    "inferenceFromTags": "forbidden",
                    "truthBoundary": "Empty Card unitTypes/stages are source gaps, not universal applicability claims.",
                },
                "sentinelComposition": {
                    "selectedSentinelIds": [item["cardId"] for item in selected if item["role"] == "sentinel"],
                    "protectedInvariantCount": len(context_packet.get("protectedInvariants", [])),
                    "status": "present" if any(item["role"] == "sentinel" for item in selected) else (
                        "recommended-missing" if context_packet.get("protectedInvariants") else "not-required"
                    ),
                },
                "sourceSnapshot": source_before,
                "sourceDriftCheck": "passed" if provider_result is not None else "not-applicable",
            },
            "selected": selected,
            "rejected": final_rejected,
            "decisionCounts": {
                "selected": len(selected),
                "rejected": len(final_rejected),
                "total": len(selected) + len(final_rejected),
                "rejectionReasons": dict(sorted(Counter(item["reasonCode"] for item in final_rejected).items())),
            },
            "noCard": no_card,
            "providerInvocation": ({
                "configurationDigest": provider_invocation["configurationDigest"],
                "responseDigest": provider_invocation["responseDigest"],
                "resultDigest": provider_result["resultDigest"],
                "truthStatus": provider_invocation["truthStatus"],
                "productionEligible": provider_invocation["productionEligible"],
            } if provider_invocation and provider_result else None),
            "authority": {
                "outputDisposition": "route-proposal-only",
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
            "truthBoundary": (
                "A verified provider/model nominated Cards from exact source evidence; trusted gates sealed the route. "
                "No resolved Avatar participated and no prose, canon, Card, or project state changed."
                if provider_result is not None else
                "This route contains only explicit human selection or deterministic safety policy. It is not automatic semantic Card reasoning, and no Avatar or model participated."
            ),
            "createdAt": utc_now(),
        }
        route["recordDigest"] = digest_text(json_dump(route))
        return self.validate(route, cards)

    def validate(self, route: Mapping[str, Any], cards: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
        value = dict(route)
        if value.get("schemaVersion") != ROUTE_SCHEMA_VERSION:
            raise ValueError("semantic route schemaVersion is invalid")
        selected = value.get("selected")
        rejected = value.get("rejected")
        if not isinstance(selected, list) or not isinstance(rejected, list):
            raise ValueError("semantic route decisions must be arrays")
        if len(selected) > 3 or len(selected) + len(rejected) != 160:
            raise ValueError("semantic route must account for all 160 Cards and select at most three")
        decisions = selected + rejected
        ids = [item.get("cardId") for item in decisions if isinstance(item, dict)]
        if len(ids) != 160 or len(set(ids)) != 160:
            raise ValueError("semantic route must account for every Card exactly once")
        card_items = cards or self.cards.list(limit=2000)
        revisions = {card["cardId"]: card["revision"]["revisionId"] for card in card_items}
        for decision in decisions:
            if decision.get("cardRevisionId") != revisions.get(decision.get("cardId")):
                raise ValueError("semantic route contains stale or unknown Card revisions")
            if not isinstance(decision.get("rationale"), str) or not decision["rationale"].strip():
                raise ValueError("every Card decision requires a rationale")
        if selected:
            if value.get("outcome") != "cards-selected" or value.get("noCard") is not None:
                raise ValueError("selected semantic route outcome is inconsistent")
            if sum(item.get("role") == "primary" for item in selected) != 1:
                raise ValueError("a selected semantic route requires exactly one Primary Card")
            roles = [item.get("role") for item in selected]
            if any(role not in ROLES for role in roles) or len(roles) != len(set(roles)):
                raise ValueError("selected semantic route roles must be valid and unique")
            for item in selected:
                if item.get("status") != "selected":
                    raise ValueError("selected semantic route contains a rejected decision")
                gates = item.get("gates", {})
                if any(gate.get("hard") and gate.get("status") == "fail" for gate in gates.values() if isinstance(gate, dict)):
                    raise ValueError("a Card with a failed hard gate cannot remain selected")
        else:
            if value.get("outcome") != "no-card" or not isinstance(value.get("noCard"), dict):
                raise ValueError("empty semantic route must be an explained No Card result")
        if any(item.get("status") != "rejected" or item.get("role") is not None for item in rejected):
            raise ValueError("rejected semantic route decisions cannot retain active roles")
        if value.get("execution", {}).get("avatarParticipation") != "not-invoked":
            raise ValueError("semantic Card routing cannot claim Avatar participation")
        if value.get("authority") != {
            "outputDisposition": "route-proposal-only",
            "acceptedHeadWritePerformed": False,
            "externalMutationPerformed": False,
            "avatarParticipation": "not-invoked",
        }:
            raise ValueError("semantic Card route exceeded proposal-only authority")
        supplied = value.pop("recordDigest", None)
        if supplied != digest_text(json_dump(value)):
            raise ValueError("semantic Card route recordDigest is invalid")
        value["recordDigest"] = supplied
        return value
