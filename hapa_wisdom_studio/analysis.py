from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING, Any

from .cards import CardCatalog, digest_text
from .card_protocol import CARD_EXECUTOR_ID
from .db import Database, json_dump, json_load, new_id, utc_now
from .dissent_synthesis import (
    CREATIVE_DIRECTOR_ROUTE,
    DissentSynthesisError,
    synthesize_council_dissent,
    validate_dissent_synthesis,
)
from .experience_store import (
    REQUEST_SCHEMA_VERSION,
    ExperienceStore,
    blank_event_data,
    empty_provenance,
)
from .readiness import ALL_MODES, current_readiness, require_mode
from .parallel_advocates import ParallelCardAdvocateCouncil
from .separation_of_duty import build_analysis_duty_chain, require_human_acceptance_actor
from .semantic_router import SemanticCardRouter
from .story import StoryStudio

if TYPE_CHECKING:
    from .agent_registry import AgentRegistryClient
    from .providers import ProviderRegistry


DEFAULT_ROSTER = [
    {"actorId": "role-template:red-reaper", "displayName": "Red Reaper", "role": "router-card-scout", "authority": "route-only", "participantType": "role-template", "executionState": "not-connected"},
    {"actorId": "role-template:blue-architect", "displayName": "Blue Architect", "role": "revision-architect", "authority": "propose-only", "participantType": "role-template", "executionState": "not-connected"},
    {"actorId": "role-template:green-structure-dog", "displayName": "Structure-Dog", "role": "continuity-librarian", "authority": "sentinel-and-memory", "participantType": "role-template", "executionState": "not-connected"},
    {"actorId": "role-template:leo-bard", "displayName": "Leo Bard", "role": "writer-implementer", "authority": "branch-only", "participantType": "role-template", "executionState": "not-connected"},
    {"actorId": "role-template:blind-reader-a", "displayName": "Blind Reader A", "role": "blind-evaluator", "authority": "evaluate-only", "participantType": "role-template", "executionState": "not-connected"},
    {"actorId": "role-template:human-operator", "displayName": "Human Operator", "role": "creative-director", "authority": "final", "participantType": "role-template", "executionState": "not-connected"},
]

DETERMINISTIC_ACTOR_ID = "system:hapa-wisdom-deterministic"

class WisdomEngine:
    def __init__(
        self,
        db: Database,
        provider_registry: "ProviderRegistry | None" = None,
        agent_registry: "AgentRegistryClient | None" = None,
        *,
        allow_test_provider: bool = False,
    ):
        self.db = db
        self.cards = CardCatalog(db)
        self.story = StoryStudio(db)
        self.providers = provider_registry
        self.agent_registry = agent_registry
        self.allow_test_provider = allow_test_provider
        self.router = SemanticCardRouter(
            db, provider_registry, allow_test_provider=allow_test_provider
        )
        self.experiences = ExperienceStore(db)

    @staticmethod
    def _card_run_record_digest(record: dict[str, Any]) -> str:
        sealed = record.get("recordDigest")
        if isinstance(sealed, str) and re.fullmatch(r"[a-f0-9]{64}", sealed):
            return sealed
        return digest_text(json_dump(record))

    @staticmethod
    def _experience_evidence_refs(
        record_id: str,
        record: dict[str, Any],
        source_digest: str,
    ) -> list[dict[str, Any]]:
        refs: list[dict[str, Any]] = []
        for index, evidence in enumerate(record.get("evidence") or []):
            if not isinstance(evidence, dict):
                continue
            quote_digest = evidence.get("quoteDigest")
            if not isinstance(quote_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", quote_digest):
                continue
            start = evidence.get("startOffset")
            end = evidence.get("endOffset")
            if not isinstance(start, int) or isinstance(start, bool) or not isinstance(end, int) or isinstance(end, bool) or end <= start:
                start, end = None, None
            candidate_source = evidence.get("sourceDigest")
            refs.append({
                "referenceType": "source-span-digest",
                "referenceId": f"{record_id}:evidence:{index + 1}",
                "sourceDigest": candidate_source if isinstance(candidate_source, str) and re.fullmatch(r"[a-f0-9]{64}", candidate_source) else source_digest,
                "quoteDigest": quote_digest,
                "startOffset": start,
                "endOffset": end,
                "truthStatus": "source-text-digest",
            })
        return refs

    def _run_experience_request(
        self,
        *,
        packet: dict[str, Any],
        run_id: str,
        record_id: str,
        record: dict[str, Any],
        context_fingerprint: str,
        occurred_at: str,
        connection: Any,
    ) -> dict[str, Any]:
        record_digest = self._card_run_record_digest(record)
        provenance = empty_provenance(
            actor_id=record["advocateId"],
            actor_type="provider-model" if record.get("providerId") else "deterministic-engine",
        )
        provenance["actor"].update({
            "avatarRole": record.get("role"),
            "providerId": record.get("providerId"),
            "modelId": record.get("modelId"),
        })
        provenance["source"] = {
            "sourceType": "evaluation-unit",
            "sourceId": packet["evaluationUnitId"],
            "sourceDigest": packet["writingDigest"],
            "manuscriptVersionId": packet.get("manuscriptVersionId"),
            "unitId": packet["evaluationUnitId"],
        }
        provenance["run"] = {
            "runId": run_id,
            "cardRunRecordId": record_id,
            "cardRunRecordDigest": record_digest,
        }
        provider_digest = record.get("providerResponseDigest")
        if not isinstance(provider_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", provider_digest):
            provider_digest = None
        return {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "projectId": packet.get("projectId"),
            "cardId": record["cardId"],
            "cardRevisionId": record["cardRevisionId"],
            "eventType": "run-sealed",
            "contextFingerprint": context_fingerprint,
            "correctsEventId": None,
            "supersedesEventId": None,
            "idempotencyKey": f"experience:{run_id}:{record['cardId']}:run-sealed",
            "expectedTail": self.experiences.tail(packet.get("projectId"), record["cardId"], connection=connection),
            "provenance": provenance,
            "evidenceRefs": self._experience_evidence_refs(record_id, record, packet["writingDigest"]),
            "eventData": blank_event_data(
                applicable=bool(record.get("applicable")),
                confidence=record.get("confidence"),
                priorityScore=record.get("priorityScore"),
                truthStatus=record.get("truthStatus") if record.get("truthStatus") in {"agent-hypothesis", "synthetic-test"} else "agent-hypothesis",
                cardRunRecordDigest=record_digest,
                providerResponseDigest=provider_digest,
            ),
            "occurredAt": occurred_at,
        }

    def _resolve_roster(self, roster: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Record identity eligibility without claiming that any Avatar executed."""

        resolutions: list[dict[str, Any]] = []
        for member in roster:
            role = str(member.get("role") or "unassigned-role")
            requested = member.get("registryAgentId")
            if requested is None:
                actor_id = member.get("actorId")
                if isinstance(actor_id, str) and actor_id and not actor_id.startswith("role-template:"):
                    requested = actor_id
            required = member.get("requiredCapabilities") or []
            if requested is not None and self.agent_registry is not None:
                resolution = self.agent_registry.resolve(str(requested), role, required)
            else:
                resolution = {
                    "schemaVersion": "hapa.role-template-resolution.v1",
                    "requestedAgentId": requested,
                    "resolved": False,
                    "actorId": None,
                    "role": role,
                    "displayName": member.get("displayName"),
                    "publicCapabilities": [],
                    "actionTypes": [],
                    "artifactTypes": [],
                    "requiredCapabilities": list(required),
                    "missingCapabilities": list(required),
                    "allowedAuthorities": [],
                    "authorityBoundary": "no-authority-until-registry-resolution-and-executor-binding",
                    "participationStatus": "not-participating",
                    "reason": {
                        "code": "agent_id_required" if requested is None else "agent_registry_client_unavailable",
                        "message": (
                            "This seat is an unbound logical role template."
                            if requested is None else
                            "No Agent Registry client was available for this requested identity."
                        ),
                    },
                }
            resolutions.append(resolution)
        return resolutions

    def build_context_packet(self, request: dict[str, Any]) -> dict[str, Any]:
        project_id = request.get("projectId")
        project = self.story.get_project(project_id) if project_id else None
        writing = request.get("writing") or ""
        version_id = request.get("manuscriptVersionId")
        evaluation_unit_id = request.get("evaluationUnitId") or new_id("unit")
        if not writing and project_id:
            manuscript = self.story.manuscript(project_id, version_id)
            chunks = manuscript.get("chunks", [])
            target = request.get("targetId")
            selected = next((chunk for chunk in chunks if chunk["id"] == target), None)
            requested_unit = str(request.get("unitType", "scene"))
            if not selected and requested_unit in {"manuscript", "novel", "book"}:
                writing = manuscript.get("version", {}).get("content", "")
                evaluation_unit_id = manuscript.get("version", {}).get("id") or evaluation_unit_id
                version_id = manuscript.get("version", {}).get("id")
            elif not selected and chunks:
                selected = chunks[0]
            if selected:
                writing = selected["content"]
                evaluation_unit_id = selected["id"]
                version_id = manuscript.get("version", {}).get("id")
                request = {**request, "unitType": selected.get("unit_type", requested_unit)}
        if not writing.strip():
            raise ValueError("writing is required, either directly or through a project manuscript target")
        constitution = (project or {}).get("constitution", {})
        protected = request.get("protectedInvariants")
        if protected is None:
            protected = list(constitution.get("voiceAndStyleInvariants", [])) + list(constitution.get("canonConstraints", []))
        context_text = request.get("context") or request.get("boundaryContext") or ""
        packet = {
            "schemaVersion": "hapa.writing-context-packet.v1",
            "projectId": project_id,
            "manuscriptVersionId": version_id,
            "evaluationUnitId": evaluation_unit_id,
            "unitType": request.get("unitType", "scene"),
            "developmentStage": request.get("developmentStage", "draft"),
            "writing": writing,
            "writingDigest": digest_text(writing),
            "boundaryContext": context_text,
            "contextDigest": digest_text(context_text),
            "intentStatement": request.get("intentStatement") or constitution.get("premise", "") or "Improve the declared reader experience without changing the work into a different work.",
            "genreContract": request.get("genreContract") or constitution.get("genreContract", ""),
            "protectedInvariants": protected,
            "changeBudget": request.get("changeBudget", "local"),
            "knownState": request.get("knownState", {}),
            "observedSymptoms": request.get("observedSymptoms", []),
            "baselineMeasures": request.get("baselineMeasures", {}),
            "historyWindow": request.get("historyWindow", []),
            "forbiddenOperations": request.get("forbiddenOperations", []),
            "truthLabels": {
                "sourceText": ["writing"],
                "authorIntent": ["intentStatement", "genreContract", "protectedInvariants"],
                "readerObservation": ["observedSymptoms"],
                "agentInference": [],
                "canonFact": ["knownState"],
                "hypothesis": [],
            },
        }
        return packet

    def _evidence(self, writing: str, card: dict[str, Any]) -> list[dict[str, Any]]:
        needles = [tag.lower() for tag in card.get("activation", {}).get("tags", []) if len(tag) >= 4]
        sentences = re.split(r"(?<=[.!?])\s+|\n{2,}", writing)
        result: list[dict[str, Any]] = []
        cursor = 0
        for sentence in sentences:
            clean = sentence.strip()
            if not clean:
                continue
            start = writing.find(clean, cursor)
            cursor = max(cursor, start + len(clean)) if start >= 0 else cursor
            hits = [needle for needle in needles if needle in clean.lower()]
            if hits:
                result.append({
                    "quote": clean[:500], "startOffset": max(0, start),
                    "endOffset": max(0, start) + min(len(clean), 500), "matchedTags": hits[:5],
                    "quoteDigest": digest_text(clean[:500]), "truthStatus": "source-text",
                })
            if len(result) >= 5:
                break
        return result

    def _card_record(self, packet: dict[str, Any], selection: dict[str, Any], role_template_id: str) -> dict[str, Any]:
        card = selection["card"]
        evidence = self._evidence(packet["writing"], card)
        applicable = bool(evidence) or selection.get("routeDecisionSource") == "human-explicit-selection"
        applicability = 2 if applicable and evidence else 1 if applicable else 0
        quality = 2
        confidence = 0.68 if evidence else 0.35
        impact = 3 if selection["role"] == "primary" else 2
        dependency_multiplier = 1.0
        priority = min(100, round(100 * (applicability / 2) * ((4 - quality) / 4) * (impact / 5) * confidence * dependency_multiplier))
        diagnosis = (
            f"Candidate evidence touches {', '.join(sorted({hit for item in evidence for hit in item['matchedTags']})[:6])}. "
            f"Test the card's claim against these spans before treating the finding as confirmed."
            if evidence else
            "Not enough source evidence was found by deterministic extraction. Widen the context or run an audience-matched advocate."
        )
        return {
            "cardId": card["cardId"],
            "cardRevisionId": card["revision"]["revisionId"],
            "role": selection["role"],
            "applicable": applicable,
            "applicabilityScore": applicability,
            "evaluationUnit": packet["evaluationUnitId"],
            "peerSet": {"projectId": packet.get("projectId"), "unitType": packet["unitType"], "stage": packet["developmentStage"]},
            "evidence": evidence,
            "counterevidence": [],
            "qualityScore": quality,
            "impactScore": impact,
            "confidence": confidence,
            "dependencyMultiplier": dependency_multiplier,
            "priorityScore": priority,
            "peerPercentile": None,
            "diagnosis": diagnosis,
            "alternativeExplanation": "The observed symptom may originate at a wider scope or from a different reader contract.",
            "oneBoundedAction": card["advice"]["pattern"],
            "preserve": packet.get("protectedInvariants", []),
            "successTest": card["advice"]["successTest"],
            "predictedGain": "One quality band if the hypothesis is confirmed and the bounded action is effective.",
            "regressionRisks": card.get("guardrails", []),
            "lineage": [card.get("provenance", {}).get("lineage", "")],
            "guardrail": " ".join(card.get("guardrails", [])),
            "advocateId": DETERMINISTIC_ACTOR_ID,
            "roleTemplateId": role_template_id,
            "participantType": "deterministic-engine",
            "avatarParticipation": "not-invoked",
            "providerId": None,
            "modelId": None,
            "truthBoundary": "deterministic candidate; not a model or human literary verdict",
        }

    def preview_route(self, request: dict[str, Any], actor_id: str = "human") -> dict[str, Any]:
        """Return the same sealed Card route used by a run, without any database writes."""

        packet = self.build_context_packet(request)
        return self.router.route(
            packet,
            execution_path=request.get("executionPath", "deterministic"),
            explicit_ids=request.get("cardIds"),
            satisfied_card_ids=request.get("satisfiedCardIds"),
            activation_bundle_ids=request.get("activationBundleIds"),
            requester_actor_id=actor_id,
        )

    def run(self, request: dict[str, Any], actor_id: str = "human") -> dict[str, Any]:
        mode = request.get("mode", "evaluate")
        if mode not in ALL_MODES:
            raise ValueError(f"unsupported mode: {mode}")
        execution_path = request.get("executionPath", "deterministic")
        if execution_path not in {"deterministic", "verified-provider"}:
            raise ValueError("executionPath must be deterministic or verified-provider")
        if execution_path == "verified-provider":
            if not self.providers:
                raise ValueError("verified-provider execution requires a provider registry")
            readiness = self.providers.readiness()
        else:
            readiness = current_readiness()
        if execution_path == "verified-provider" and self.allow_test_provider and mode == "evaluate":
            # Test-only adapters exercise the complete sealed path without ever
            # becoming production-selectable or changing public readiness.
            mode_status = {
                "state": "synthetic-test",
                "available": True,
                "execution": "test-only-card-protocol",
                "semantic": True,
            }
        else:
            mode_status = require_mode(mode, readiness)
        packet = self.build_context_packet(request)
        route = self.router.route(
            packet,
            execution_path=execution_path,
            explicit_ids=request.get("cardIds"),
            satisfied_card_ids=request.get("satisfiedCardIds"),
            activation_bundle_ids=request.get("activationBundleIds"),
            requester_actor_id=actor_id,
        )
        roster = request.get("agentRoster") or DEFAULT_ROSTER
        if not isinstance(roster, list) or not roster or any(not isinstance(member, dict) for member in roster):
            raise ValueError("agentRoster must be a non-empty array of role bindings")
        actor_resolutions = self._resolve_roster(roster)
        if not route["selected"]:
            return {
                "status": "no-card",
                "truthBoundary": route["truthBoundary"],
                "mode": mode,
                "executionPath": execution_path,
                "execution": {
                    "state": mode_status["state"],
                    "kind": route["execution"]["participantType"],
                    "semantic": route["execution"]["semantic"],
                    "actorId": route["execution"]["actorId"],
                    "providerId": route["execution"].get("providerId"),
                    "modelId": route["execution"].get("modelId"),
                    "participants": [],
                    "providerParticipants": [],
                    "roleTemplates": roster,
                    "actorResolutions": actor_resolutions,
                    "avatarParticipation": "not-invoked",
                },
                "route": route,
                "noCard": route["noCard"],
                "cardRuns": [],
                "advocateCouncil": None,
                "dissentSynthesis": None,
                "separationOfDuty": None,
                "revisionTransaction": None,
                "proposalId": None,
                "runId": None,
                "storyboard": None,
                "agentHandoff": None,
            }
        selections = [
            {
                "card": self.cards.get(decision["cardId"]),
                "role": decision["role"],
                "routeScore": decision.get("confidence"),
                "routeReason": decision["reasonCode"],
                "routeRationale": decision["rationale"],
                "routeEvidence": decision["evidence"],
                "routeDecisionSource": decision["decisionSource"],
            }
            for decision in route["selected"]
        ]
        advocates = [member for member in roster if member.get("role") not in {"creative-director", "writer-implementer", "blind-evaluator"}]
        run_id = new_id("run")
        advocate_council = None
        dissent_synthesis = None
        if execution_path == "verified-provider":
            # Registry documents advertise identity eligibility only. They may
            # annotate a provider-model seat, but never upgrade it to Avatar
            # participation without a separate hardened executor proof.
            registry_advocates = [
                resolution
                for member, resolution in zip(roster, actor_resolutions)
                if member.get("role") not in {"creative-director", "writer-implementer", "blind-evaluator"}
                and resolution.get("schemaVersion") == "hapa.resolved-actor.v1"
            ]
            council_selections = []
            for index, selection in enumerate(selections):
                council_seat = {
                    "cardId": selection["card"]["cardId"],
                    "role": selection["role"],
                }
                if registry_advocates:
                    council_seat["registryResolution"] = registry_advocates[index % len(registry_advocates)]
                council_selections.append(council_seat)
            advocate_council = ParallelCardAdvocateCouncil(
                self.db,
                self.providers,
                allow_test_provider=self.allow_test_provider,
            ).execute_or_raise(
                context_packet=packet,
                project_id=packet.get("projectId"),
                selections=council_selections,
                analysis_run_id=run_id,
                requester_actor_id=actor_id,
                mode=mode,
                timeout_seconds=request.get("cardAdvocateTimeoutSeconds", 125.0),
            )
            dissent_synthesis = validate_dissent_synthesis(
                synthesize_council_dissent(advocate_council)
            )
            if (
                dissent_synthesis["analysisRunId"] != run_id
                or dissent_synthesis["councilId"] != advocate_council["councilId"]
                or dissent_synthesis["projectId"] != packet.get("projectId")
                or dissent_synthesis["evaluationUnitId"] != packet["evaluationUnitId"]
                or dissent_synthesis["councilRecordDigest"] != advocate_council["recordDigest"]
                or dissent_synthesis["councilSealDigest"] != advocate_council["seal"]["sealDigest"]
            ):
                raise DissentSynthesisError(
                    "dissent_synthesis_binding_mismatch",
                    "The validated dissent synthesis does not bind the completed analysis Council exactly.",
                    status=409,
                )
            records = advocate_council["cardRuns"]
        else:
            records = [
                self._card_record(packet, selection, advocates[index % len(advocates)]["actorId"] if advocates else f"role-template:advocate-{index+1}")
                for index, selection in enumerate(selections)
            ]
        primary = records[0]
        evidence_cluster = [
            {"cardId": record["cardId"], "role": record["role"], "evidence": record["evidence"], "diagnosis": record["diagnosis"]}
            for record in records
        ]
        selected_cards = [
            {"cardId": record["cardId"], "cardRevisionId": record["cardRevisionId"], "role": record["role"]}
            for record in records
        ]
        if dissent_synthesis is not None:
            root_hypothesis = (
                "The sealed Card Advocates provide co-equal, source-bound hypotheses. Their scope, goal, evidence, "
                "mechanism, and value disagreements remain unresolved until the proposed discriminating experiments "
                "or an explicit human Creative Director tradeoff decision supplies new evidence."
            )
            bounded_action = (
                "Preserve every sealed Council action as a co-equal proposal and select none. Execute no prose change; "
                "use only the synthesis's bounded discriminating experiments, and route true tradeoffs to "
                f"{CREATIVE_DIRECTOR_ROUTE}."
            )
            predicted_card_deltas = {
                record["cardId"]: "unresolved; no preferred action or predicted delta selected"
                for record in records
            }
            candidate_actions = [
                {
                    "cardId": record["cardId"],
                    "cardRevisionId": record["cardRevisionId"],
                    "protocolRunId": record["protocolRunId"],
                    "recordDigest": record["recordDigest"],
                    "role": record["role"],
                    "oneBoundedAction": record["oneBoundedAction"],
                }
                for record in records
            ]
        else:
            root_hypothesis = (
                f"Because the mechanism tested by {primary['cardId']} may be producing the observed reader effect, "
                f"the bounded action should improve that dimension while preserving the declared invariants; "
                "the before/after card run and blind reader preference must confirm it."
            )
            bounded_action = primary["oneBoundedAction"]
            predicted_card_deltas = {primary["cardId"]: "+1 quality band if confirmed"}
            candidate_actions = []
        transaction_id = new_id("revision")
        transaction = {
            "schemaVersion": "hapa.revision-transaction.v1",
            "transactionId": transaction_id,
            "projectId": packet.get("projectId"),
            "baseVersionId": packet.get("manuscriptVersionId"),
            "target": {"evaluationUnitId": packet["evaluationUnitId"], "unitType": packet["unitType"]},
            "selectedCards": selected_cards,
            "evidenceCluster": evidence_cluster,
            "rootCauseHypothesis": root_hypothesis,
            "boundedAction": bounded_action,
            "allowedOperations": ["propose", "branch", "annotate"] if packet["changeBudget"] == "macro" else ["propose", "branch", "annotate", "modular-patch"],
            "protectedInvariants": packet["protectedInvariants"],
            "predictedCardDeltas": predicted_card_deltas,
            "sentinelThresholds": {record["cardId"]: "no fall greater than 0.5" for record in records if record["role"] == "sentinel"},
            "validation": {
                "blindEvaluationRequired": True,
                "primaryMustImprove": True,
                "normalConfidenceGate": 0.65,
                "macroConfidenceGate": 0.75,
            },
            "rollbackReference": packet.get("manuscriptVersionId") or packet["writingDigest"],
            "owner": actor_id,
            "status": "proposed",
            "createdAt": utc_now(),
        }
        if dissent_synthesis is not None:
            transaction["candidateActions"] = candidate_actions
            transaction["dissentResolution"] = {
                "synthesisId": dissent_synthesis["synthesisId"],
                "synthesisRecordDigest": dissent_synthesis["recordDigest"],
                "state": "unresolved",
                "unresolvedCount": dissent_synthesis["summary"]["unresolvedCount"],
                "preferredActionSelected": False,
                "averagedVerdictProduced": False,
                "trueTradeoffRoute": CREATIVE_DIRECTOR_ROUTE,
            }
            transaction["validation"].update({
                "primaryMustImprove": False,
                "allCandidateActionsRemainCoEqual": True,
                "allDissentMustRemainVisible": True,
                "preferredActionSelectionForbidden": True,
                "trueTradeoffsRequireHumanCreativeDirector": True,
            })
        duty_chain = build_analysis_duty_chain(
            analysis_run_id=run_id,
            change_budget=packet["changeBudget"],
            transaction=transaction,
            card_records=records,
            route=route,
            advocate_council=advocate_council,
            roster=roster,
            actor_resolutions=actor_resolutions,
        )
        provider_execution = execution_path == "verified-provider"
        provenance = primary.get("providerProvenance", {}) if provider_execution else {}
        runtime = provenance.get("executionProvenance", {}) if isinstance(provenance, dict) else {}
        output = {
            "truthBoundary": (
                "Verified provider/model reasoning was sealed through each selected Card's exact protocol. Post-seal dissent remains unresolved, unaveraged, and without a preferred action; true tradeoffs route to the human Creative Director. Outputs remain proposal-only; no resolved Avatar participated, no canon was promoted, and no prose was changed."
                if provider_execution else
                "Deterministic routing, source-span matching, and transaction packaging only. No Avatar or model participated; no prose was generated."
            ),
            "mode": mode,
            "executionPath": execution_path,
            "execution": {
                "state": mode_status["state"],
                "kind": mode_status["execution"],
                "semantic": provider_execution,
                "actorId": CARD_EXECUTOR_ID if provider_execution else DETERMINISTIC_ACTOR_ID,
                "providerId": runtime.get("providerId"),
                "modelId": runtime.get("modelId"),
                "participants": [],
                "providerParticipants": ([{
                    "participantType": "provider-model",
                    "actorId": CARD_EXECUTOR_ID,
                    "providerId": runtime.get("providerId"),
                    "providerVersion": runtime.get("providerVersion"),
                    "modelId": runtime.get("modelId"),
                    "modelVersion": runtime.get("modelVersion"),
                }] if provider_execution else []),
                "roleTemplates": roster,
                "actorResolutions": actor_resolutions,
                "avatarParticipation": "not-invoked",
            },
            "cardRuns": records,
            "advocateCouncil": advocate_council,
            "dissentSynthesis": dissent_synthesis,
            "separationOfDuty": duty_chain,
            "route": route,
            "revisionTransaction": transaction,
            "storyboard": None,
            "agentHandoff": None if provider_execution else {
                "purpose": "Provide this bounded packet to a Hapa Avatar or model adapter.",
                "contextPacket": {**packet, "writing": packet["writing"][:12000]},
                "instructions": [
                    "Use only the selected card's protocol and cited source spans.",
                    "Return evidence before judgment and name counterevidence.",
                    "Propose one bounded action; do not silently rewrite unrelated material.",
                    "Preserve the declared invariants and produce a success test.",
                ],
            },
        }
        context_fingerprint = hashlib.sha256(json_dump({k: v for k, v in packet.items() if k != "writing"}).encode("utf-8") + packet["writingDigest"].encode()).hexdigest()
        stored_packet = dict(packet)
        if len(stored_packet["writing"]) > 20000:
            stored_packet["writing"] = stored_packet["writing"][:20000]
            stored_packet["writingTruncatedInRunRecord"] = True
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO analysis_runs(
                   id,project_id,mode,status,context_packet_json,selected_cards_json,agent_roster_json,
                   output_json,created_by,created_at,completed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, packet.get("projectId"), mode, "proposed", json_dump(stored_packet), json_dump(selected_cards),
                 json_dump([
                     {"roleBinding": member, "registryResolution": resolution}
                     for member, resolution in zip(roster, actor_resolutions)
                 ]), json_dump(output), actor_id, now, now),
            )
            cx.execute(
                """INSERT INTO revision_transactions(
                   id,run_id,project_id,base_version_id,status,payload_json,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (transaction_id, run_id, packet.get("projectId"), packet.get("manuscriptVersionId"), "proposed", json_dump(transaction), actor_id, now),
            )
            proposal_id = new_id("proposal")
            cx.execute(
                """INSERT INTO proposals(
                   id,transaction_id,target_type,target_id,operation,base_revision_id,patch_json,status,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (proposal_id, transaction_id, "manuscript", packet["evaluationUnitId"], "editorial-brief",
                 packet.get("manuscriptVersionId"), json_dump({
                     "boundedAction": transaction["boundedAction"],
                     "requiresGeneratedText": dissent_synthesis is None,
                     "dissentSynthesisId": dissent_synthesis["synthesisId"] if dissent_synthesis else None,
                     "preferredActionSelected": False if dissent_synthesis else None,
                     "candidateActions": candidate_actions if dissent_synthesis else [],
                 }),
                 "proposed", now),
            )
            for record in records:
                record_id = record.get("protocolRunId") or new_id("cardrun")
                cx.execute(
                    """INSERT INTO card_run_records(
                       id,run_id,card_id,card_revision_id,role,advocate_id,record_json,sealed_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (record_id, run_id, record["cardId"], record["cardRevisionId"], record["role"],
                     record["advocateId"], json_dump(record), now),
                )
                self.experiences.append(
                    self._run_experience_request(
                        packet=packet,
                        run_id=run_id,
                        record_id=record_id,
                        record=record,
                        context_fingerprint=context_fingerprint,
                        occurred_at=now,
                        connection=cx,
                    ),
                    connection=cx,
                )
                if record["applicable"] and record["priorityScore"] >= 10 and packet.get("projectId"):
                    ticket_id = new_id("issue")
                    cx.execute(
                        """INSERT INTO opportunity_tickets(
                           id,project_id,card_id,run_id,scope,title,evidence_json,priority,dependency_status,
                           status,expected_gain,regression_risk,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (ticket_id, packet["projectId"], record["cardId"], run_id, packet["unitType"],
                         f"Evaluate {record['cardId']} candidate", json_dump(record["evidence"]), record["priorityScore"],
                         "precheck-not-hard-gated", "observed", 1.0, 0.25, now, now),
                    )
            self.db.append_event(
                "analysis-run.completed", "analysis-run", run_id,
                {"projectId": packet.get("projectId"), "mode": mode, "executionPath": execution_path,
                 "selectedCards": selected_cards, "recordDigests": [record.get("recordDigest") for record in records if record.get("recordDigest")],
                 "advocateCouncilId": advocate_council.get("councilId") if advocate_council else None,
                 "advocateCouncilRecordDigest": advocate_council.get("recordDigest") if advocate_council else None,
                 "advocateCouncilSealDigest": advocate_council.get("seal", {}).get("sealDigest") if advocate_council else None,
                 "dissentSynthesisId": dissent_synthesis.get("synthesisId") if dissent_synthesis else None,
                 "dissentSynthesisRecordDigest": dissent_synthesis.get("recordDigest") if dissent_synthesis else None,
                 "dissentSynthesisCouncilRecordDigest": dissent_synthesis.get("councilRecordDigest") if dissent_synthesis else None,
                 "dissentUnresolvedCount": dissent_synthesis.get("summary", {}).get("unresolvedCount") if dissent_synthesis else 0,
                 "dissentTrueTradeoffCount": dissent_synthesis.get("summary", {}).get("countsByCategory", {}).get("true-tradeoff") if dissent_synthesis else 0,
                 "dissentCreativeDirectorQueueCount": len(dissent_synthesis.get("creativeDirectorQueue", [])) if dissent_synthesis else 0,
                 "dissentPreferredActionSelected": dissent_synthesis.get("summary", {}).get("preferredActionSelected") if dissent_synthesis else None,
                 "dutyChainId": duty_chain["chainId"], "dutyChainDigest": duty_chain["recordDigest"],
                 "routeId": route["routeId"], "routeDigest": route["recordDigest"],
                 "actorResolutionDigest": digest_text(json_dump(actor_resolutions)),
                 "resolvedEligibleActorIds": [
                     item["actorId"] for item in actor_resolutions if item.get("resolved") is True
                 ],
                 "avatarParticipation": "not-invoked",
                 "transactionId": transaction_id, "proposalId": proposal_id, "contextFingerprint": context_fingerprint},
                actor_id=actor_id, correlation_id=run_id, connection=cx,
            )
        output.update({"runId": run_id, "proposalId": proposal_id})
        return output

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self.db.one("SELECT * FROM analysis_runs WHERE id=?", (run_id,))
        if not run:
            return None
        for key in ("context_packet_json", "selected_cards_json", "agent_roster_json", "output_json"):
            run[key.removesuffix("_json")] = json_load(run.pop(key), {})
        run["cardRuns"] = [
            json_load(row["record_json"], {})
            for row in self.db.all("SELECT record_json FROM card_run_records WHERE run_id=? ORDER BY rowid", (run_id,))
        ]
        run["proposals"] = self.db.all(
            """SELECT p.* FROM proposals p JOIN revision_transactions t ON t.id=p.transaction_id
               WHERE t.run_id=? ORDER BY p.created_at""", (run_id,),
        )
        for proposal in run["proposals"]:
            proposal["patch"] = json_load(proposal.pop("patch_json"), {})
        return run

    def decide_proposal(
        self,
        proposal_id: str,
        decision: str,
        rationale: str,
        actor_id: str = "human",
        replacement_text: str | None = None,
    ) -> dict[str, Any]:
        if decision not in {"accept", "reject", "defer"}:
            raise ValueError("decision must be accept, reject, or defer")
        if replacement_text is not None:
            raise ValueError(
                "direct proposal replacement text is disabled; stage a content-addressed "
                "branch diff and use an explicit revision-head decision"
            )
        proposal = self.db.one(
            """SELECT p.*,t.run_id,t.project_id,t.base_version_id FROM proposals p
               JOIN revision_transactions t ON t.id=p.transaction_id WHERE p.id=?""", (proposal_id,),
        )
        if not proposal:
            raise KeyError(proposal_id)
        if proposal["status"] != "proposed":
            raise ValueError("proposal is no longer pending")
        run = self.db.one("SELECT output_json FROM analysis_runs WHERE id=?", (proposal["run_id"],))
        output = json_load(run["output_json"], {}) if run else {}
        duty_chain = output.get("separationOfDuty") if isinstance(output, dict) else None
        duty_authority = (
            require_human_acceptance_actor(duty_chain, actor_identity_id=actor_id, decision=decision)
            if isinstance(duty_chain, dict)
            else None
        )
        resulting_revision_id = None
        status = {"accept": "accepted", "reject": "rejected", "defer": "deferred"}[decision]
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """UPDATE proposals SET status=?,decision_actor=?,decision_rationale=?,resulting_revision_id=?,decided_at=? WHERE id=?""",
                (status, actor_id, rationale, resulting_revision_id, now, proposal_id),
            )
            cx.execute(
                "UPDATE revision_transactions SET status=?,decided_at=? WHERE id=?",
                (status, now, proposal["transaction_id"]),
            )
            for record in cx.execute("SELECT * FROM card_run_records WHERE run_id=?", (proposal["run_id"],)).fetchall():
                record_payload = json_load(record["record_json"], {})
                if not isinstance(record_payload, dict):
                    record_payload = {}
                record_digest = self._card_run_record_digest(record_payload)
                rationale_digest = digest_text(rationale or "")
                decision_digest = digest_text(json_dump({
                    "proposalId": proposal_id,
                    "transactionId": proposal["transaction_id"],
                    "runId": proposal["run_id"],
                    "cardRunRecordId": record["id"],
                    "status": status,
                    "actorId": actor_id,
                    "rationaleDigest": rationale_digest,
                    "resultingRevisionId": resulting_revision_id,
                }))
                provenance = empty_provenance(actor_id=actor_id, actor_type="human")
                provenance["actor"]["avatarRole"] = "creative-director"
                provenance["source"] = {
                    "sourceType": "proposal-decision",
                    "sourceId": proposal_id,
                    "sourceDigest": decision_digest,
                    "manuscriptVersionId": None,
                    "unitId": None,
                }
                provenance["run"] = {
                    "runId": proposal["run_id"],
                    "cardRunRecordId": record["id"],
                    "cardRunRecordDigest": record_digest,
                }
                provenance["proposal"] = {
                    "proposalId": proposal_id,
                    "transactionId": proposal["transaction_id"],
                }
                provenance["decision"] = {
                    "decisionId": f"decision:{proposal_id}:{record['id']}",
                    "decisionType": status,
                    "decisionDigest": decision_digest,
                    "rationaleDigest": rationale_digest,
                    "resultingRevisionId": resulting_revision_id,
                }
                self.experiences.append({
                    "schemaVersion": REQUEST_SCHEMA_VERSION,
                    "projectId": proposal["project_id"],
                    "cardId": record["card_id"],
                    "cardRevisionId": record["card_revision_id"],
                    "eventType": status,
                    "contextFingerprint": None,
                    "correctsEventId": None,
                    "supersedesEventId": None,
                    "idempotencyKey": f"experience:{proposal_id}:{record['card_id']}:{status}",
                    "expectedTail": self.experiences.tail(proposal["project_id"], record["card_id"], connection=cx),
                    "provenance": provenance,
                    "evidenceRefs": [],
                    "eventData": blank_event_data(
                        adopted=status == "accepted",
                        truthStatus="human-decision",
                        verdict=status,
                        noteDigest=rationale_digest,
                        cardRunRecordDigest=record_digest,
                        resultingRevisionId=resulting_revision_id,
                    ),
                    "occurredAt": now,
                }, connection=cx)
            self.db.append_event(
                f"revision-proposal.{status}", "proposal", proposal_id,
                {"runId": proposal["run_id"], "rationale": rationale, "resultingRevisionId": resulting_revision_id,
                 "dutyAuthority": duty_authority},
                actor_id=actor_id, correlation_id=proposal["run_id"], connection=cx,
            )
        return self.db.one("SELECT * FROM proposals WHERE id=?", (proposal_id,)) or {}
