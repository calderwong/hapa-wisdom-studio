from __future__ import annotations

import copy
import hashlib
from typing import Any, Sequence

from .cards import CardCatalog
from .db import Database, json_dump, json_load
from .memory import MemoryIntegrityError
from .subdeck_taxonomy import SubdeckTaxonomy
from .temporal_model import TemporalModelStore
from .wisdom_candidates import WisdomCandidateStore


OVERVIEW_SCHEMA_VERSION = "hapa.wisdom-specialist-overview.v1"
DEFAULT_CURRICULUM_CARD_IDS = ("NAR-007", "NAR-019", "NAR-024")


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _seal(value: dict[str, Any], field: str = "projectionDigest") -> dict[str, Any]:
    result = copy.deepcopy(value)
    result[field] = _digest({key: item for key, item in result.items() if key != field})
    return result


class WisdomSpecialistWorkbench:
    """Read-only projection over existing Wisdom, temporal, canon, and curriculum owners."""

    def __init__(self, db: Database):
        self.db = db

    def _table_exists(self, name: str) -> bool:
        return self.db.one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ) is not None

    def _project(self, project_id: str | None) -> dict[str, Any] | None:
        if project_id is None:
            return None
        row = self.db.one(
            """SELECT p.id,p.name,p.kind,p.status,p.current_manuscript_version_id,
                      m.content_digest AS manuscript_digest
               FROM projects p
               LEFT JOIN manuscript_versions m ON m.id=p.current_manuscript_version_id
               WHERE p.id=?""",
            (project_id,),
        )
        if row is None:
            raise MemoryIntegrityError(
                "wisdom_specialist_project_unknown",
                "Wisdom specialist project does not exist",
                status=404,
            )
        return {
            "projectId": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "status": row["status"],
            "acceptedHeadVersionId": row["current_manuscript_version_id"],
            "acceptedHeadDigest": row["manuscript_digest"],
        }

    @staticmethod
    def _card_ids(card_ids: Sequence[str] | None) -> list[str]:
        values = list(card_ids or DEFAULT_CURRICULUM_CARD_IDS)
        if not 1 <= len(values) <= 3 or len(values) != len(set(values)):
            raise MemoryIntegrityError(
                "wisdom_specialist_contract_invalid",
                "curriculum cardIds must contain one to three unique Card IDs",
                status=400,
            )
        if any(not isinstance(value, str) or not value for value in values):
            raise MemoryIntegrityError(
                "wisdom_specialist_contract_invalid",
                "curriculum cardIds must be non-empty strings",
                status=400,
            )
        return values

    def _candidate_case(self, binding: dict[str, Any]) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM card_governance_cases WHERE id=?",
            (binding["caseId"],),
        )
        record = json_load(row["record_json"], {}) if row else {}
        return {
            "caseId": binding["caseId"],
            "caseDigest": binding["caseDigest"],
            "evidenceRole": binding["evidenceRole"],
            "caseType": record.get("caseType"),
            "summary": record.get("summary"),
            "truthStatus": record.get("truthStatus"),
            "sourceRefs": copy.deepcopy(record.get("sourceRefs", [])),
        }

    def _wisdom_mining(self, card_ids: Sequence[str]) -> dict[str, Any]:
        catalog = CardCatalog(self.db)
        candidates = WisdomCandidateStore(self.db)
        items: list[dict[str, Any]] = []
        for card_id in card_ids:
            card = catalog.get(card_id)
            if card is None:
                raise MemoryIntegrityError(
                    "wisdom_specialist_card_unknown",
                    f"Wisdom Card {card_id} does not exist",
                    status=404,
                )
            for dossier in candidates.list(source_card_id=card_id, limit=2_000):
                proposal = dossier["proposal"]
                cases = [self._candidate_case(item) for item in proposal["caseBindings"]]
                supporting = [item for item in cases if item["evidenceRole"] == "supporting"]
                counterexamples = [item for item in cases if item["evidenceRole"] == "counterexample"]
                items.append(
                    {
                        "candidateId": proposal["candidateId"],
                        "candidateDigest": proposal["candidateDigest"],
                        "candidateType": proposal["candidateType"],
                        "effectiveStatus": dossier["effectiveStatus"],
                        "requiredProposalFields": {
                            "scopedClaim": proposal["proposal"]["proposedChange"],
                            "activationConditions": card["activation"]["when"],
                            "procedure": card["evaluation"]["protocol"],
                            "evidenceRequirements": copy.deepcopy(card["evaluation"]["evidenceToExtract"]),
                            "boundedAdvice": card["advice"]["pattern"],
                            "preserveInstruction": proposal["proposal"]["preserve"],
                            "falsifiableSuccessTest": proposal["proposal"]["successTest"],
                            "misuseGuardrail": copy.deepcopy(card["guardrails"]),
                            "counterexamples": counterexamples,
                            "sourceCasesOutcomes": cases,
                            "provenance": {
                                "sourceCard": copy.deepcopy(proposal["sourceCard"]),
                                "miner": copy.deepcopy(proposal["miner"]),
                            },
                            "authority": copy.deepcopy(proposal["authority"]),
                            "confidenceBasis": {
                                "method": "categorical-case-diversity-not-calibrated-probability",
                                "supportingCaseCount": len(supporting),
                                "counterexampleCaseCount": len(counterexamples),
                                "independentSourceLineagesNotClaimed": True,
                            },
                        },
                        "caseDiversityGate": {
                            "supportingCasePresent": bool(supporting),
                            "counterexamplePresent": bool(counterexamples),
                            "passed": bool(supporting and counterexamples),
                        },
                        "decision": copy.deepcopy(dossier["decision"]),
                    }
                )
        return {
            "owner": "hapa-wisdom-studio.card-governance-and-wisdom-candidate-ledgers",
            "status": "executed" if items else "not-executed-no-mined-proposals",
            "proposalCount": len(items),
            "proposals": items,
            "catalogMutationPerformed": False,
            "cardRevisionMutationPerformed": False,
            "humanPromotionBoundary": "candidate disposition permits separate authoring only; Card governance remains separate",
        }

    def _timeline_canon_review(self, project: dict[str, Any] | None) -> dict[str, Any]:
        base: dict[str, Any] = {
            "owner": "hapa-wisdom-studio.temporal-model-and-story-owners",
            "realm": "project" if project else "project-unspecified",
            "projectId": project["projectId"] if project else None,
            "status": "not-executed-project-required",
            "models": [],
            "modelCount": 0,
            "conflictTicketCount": 0,
            "openConflictTicketCount": 0,
            "reviewDimensions": [
                "authoring/revision time",
                "in-world event time",
                "presentation order",
                "character observation time",
                "record-ingestion time",
                "branch-scoped canon snapshot",
            ],
            "authority": {
                "reviewOnly": True,
                "canonStatus": "not-canon",
                "canonMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "humanCanonPromotionRequired": True,
            },
        }
        if project is None:
            return base
        if not self._table_exists("temporal_model_revisions"):
            base["status"] = "not-executed-no-temporal-model"
            return base
        rows = self.db.all(
            """SELECT model_id,revision_id FROM temporal_model_revisions revision
               WHERE project_id=? AND sequence=(
                 SELECT MAX(candidate.sequence) FROM temporal_model_revisions candidate
                 WHERE candidate.model_id=revision.model_id
               ) ORDER BY model_id""",
            (project["projectId"],),
        )
        if not rows:
            base["status"] = "not-executed-no-temporal-model"
            return base
        store = TemporalModelStore(self.db)
        models: list[dict[str, Any]] = []
        ticket_count = 0
        open_count = 0
        for row in rows:
            model = store.get(project["projectId"], row["model_id"], row["revision_id"])
            tickets = store.list_tickets(
                project["projectId"], row["model_id"], row["revision_id"]
            )
            replay = store.replay(project["projectId"], row["model_id"])
            open_tickets = sum(1 for item in tickets["items"] if item["currentStatus"] == "open")
            ticket_count += tickets["count"]
            open_count += open_tickets
            models.append(
                {
                    "modelId": model["modelId"],
                    "revisionId": model["revisionId"],
                    "recordDigest": model["recordDigest"],
                    "acceptedHead": copy.deepcopy(model["acceptedHead"]),
                    "canonStatus": model["authority"]["canonStatus"],
                    "conflictTicketCount": tickets["count"],
                    "openConflictTicketCount": open_tickets,
                    "ticketListDigest": tickets["listDigest"],
                    "replayDigest": replay["replayDigest"],
                    "replayDeterministic": replay["deterministic"],
                }
            )
        base.update(
            {
                "status": "executed-candidate-review-not-canon-promotion",
                "models": models,
                "modelCount": len(models),
                "conflictTicketCount": ticket_count,
                "openConflictTicketCount": open_count,
            }
        )
        return base

    def _curriculum(self, project: dict[str, Any] | None, card_ids: Sequence[str]) -> dict[str, Any]:
        catalog = CardCatalog(self.db)
        taxonomy = SubdeckTaxonomy()
        stages = []
        for ordinal, card_id in enumerate(card_ids, start=1):
            card = catalog.get(card_id)
            if card is None:
                raise MemoryIntegrityError(
                    "wisdom_specialist_card_unknown",
                    f"Wisdom Card {card_id} does not exist",
                    status=404,
                )
            mapping = taxonomy.card_mapping(card_id)
            family = taxonomy.family(mapping["primaryFamilyId"])
            track = taxonomy.track(family["trackId"])
            stages.append(
                {
                    "ordinal": ordinal,
                    "cardId": card_id,
                    "cardName": card["name"],
                    "cardRevisionId": card["revision"]["revisionId"],
                    "cardRevisionDigest": _digest(
                        {
                            key: value
                            for key, value in card.items()
                            if key not in {"experience", "history", "caseHistory"}
                        }
                    ),
                    "trackId": track["trackId"],
                    "trackName": track["name"],
                    "familyId": family["familyId"],
                    "familyName": family["name"],
                    "learningQuestion": family["learningQuestion"],
                    "activationConditions": card["activation"]["when"],
                    "procedure": card["evaluation"]["protocol"],
                    "evidenceRequirements": copy.deepcopy(card["evaluation"]["evidenceToExtract"]),
                    "boundedExercise": card["advice"]["pattern"],
                    "preserveInstruction": card["advice"]["preserve"],
                    "successTest": card["advice"]["successTest"],
                    "misuseGuardrails": copy.deepcopy(card["guardrails"]),
                }
            )
        material = {
            "projectId": project["projectId"] if project else None,
            "acceptedHeadVersionId": project["acceptedHeadVersionId"] if project else None,
            "cardIds": list(card_ids),
            "taxonomyDigest": taxonomy.document()["taxonomySha256"],
        }
        return {
            "planId": f"curriculum-{_digest(material)[:20]}",
            "owner": "hapa-wisdom-studio.subdeck-taxonomy-and-card-catalog",
            "realm": "project" if project else "project-unspecified",
            "projectId": material["projectId"],
            "acceptedHeadVersionId": material["acceptedHeadVersionId"],
            "status": "candidate-curriculum-not-promoted",
            "taxonomyBinding": {
                "taxonomyId": taxonomy.document()["taxonomyId"],
                "taxonomyVersion": taxonomy.document()["taxonomyVersion"],
                "taxonomyDigest": material["taxonomyDigest"],
            },
            "cardCount": len(stages),
            "stages": stages,
            "authority": {
                "proposalOnly": True,
                "mayRewriteCatalog": False,
                "mayMutateCanon": False,
                "mayMutateAcceptedHead": False,
                "humanPromotionRequired": True,
            },
        }

    def overview(
        self,
        project_id: str | None = None,
        card_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        selected = self._card_ids(card_ids)
        project = self._project(project_id)
        before = self.db.connection.total_changes
        result: dict[str, Any] = {
            "schemaVersion": OVERVIEW_SCHEMA_VERSION,
            "project": project,
            "realm": "project" if project else "project-unspecified",
            "selectedCardIds": selected,
            "wisdomMining": self._wisdom_mining(selected),
            "timelineCanonReview": self._timeline_canon_review(project),
            "curriculumProposal": self._curriculum(project, selected),
            "sourceOwners": [
                "cards/card_revisions and card_governance_cases",
                "wisdom_candidate_proposals and wisdom_candidate_decisions",
                "temporal_model_revisions and temporal_conflict_tickets",
                "projects/manuscript_versions and Story owners",
                "frozen Subdeck learning taxonomy",
            ],
            "authority": {
                "projectionOnly": True,
                "sourceMutationPerformed": False,
                "catalogMutationPerformed": False,
                "canonMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "humanPromotionRequired": True,
            },
            "recovery": {
                "projectionRebuildable": True,
                "deterministicForSameInputs": True,
                "databaseRowsChanged": 0,
                "recoveryDigest": "",
            },
            "projectionDigest": "",
        }
        changed = self.db.connection.total_changes - before
        result["recovery"]["databaseRowsChanged"] = changed
        if changed:
            raise MemoryIntegrityError(
                "wisdom_specialist_read_mutated_state",
                "Wisdom specialist projection unexpectedly changed database state",
            )
        result["recovery"]["recoveryDigest"] = _digest(
            {
                "project": project,
                "selectedCardIds": selected,
                "wisdomMining": result["wisdomMining"],
                "timelineCanonReview": result["timelineCanonReview"],
                "curriculumProposal": result["curriculumProposal"],
            }
        )
        return _seal(result)


__all__ = [
    "DEFAULT_CURRICULUM_CARD_IDS",
    "OVERVIEW_SCHEMA_VERSION",
    "WisdomSpecialistWorkbench",
]
