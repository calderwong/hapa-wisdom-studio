from __future__ import annotations

from typing import Any, Mapping, Sequence

from .card_protocol import CardProtocolError, validate_card_protocol_run
from .db import Database, json_load
from .distillation_store import SemanticDistillationStore
from .hierarchy import HierarchyStore
from .providers import ProviderRegistry
from .storyboard_generator import CardGuidedStoryboardGenerator, StoryboardGenerationError


class StoryboardGenerationService:
    """Expose eligible generation inputs and the strict Card-guided generator."""

    def __init__(self, db: Database, provider_registry: ProviderRegistry):
        self.db = db
        self.providers = provider_registry
        self.generator = CardGuidedStoryboardGenerator(db, provider_registry)
        self.hierarchies = HierarchyStore(db)
        self.candidates = SemanticDistillationStore(db)

    def inputs(self, project_id: str) -> dict[str, Any]:
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        )
        if not project:
            raise KeyError(project_id)
        version_id = project["current_manuscript_version_id"]
        if not version_id:
            raise StoryboardGenerationError("project has no accepted manuscript head")
        version = self.db.one(
            "SELECT content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not version:
            raise StoryboardGenerationError("accepted manuscript head is missing")
        hierarchy = self.hierarchies.inspect(project_id, version_id)
        source_units = [
            {
                "unitId": unit["unitId"],
                "unitType": unit["type"],
                "title": unit.get("title") or unit["type"],
                "startOffset": unit["startOffset"],
                "endOffset": unit["endOffset"],
                "unitDigest": unit["contentDigest"],
                "sourceChunkIds": list(unit["sourceChunkIds"]),
            }
            for unit in hierarchy["units"]
            if unit["type"] in {"book", "part", "chapter", "scene", "beat", "span"}
        ]
        queue = self.candidates.queue(
            project_id,
            manuscript_version_id=version_id,
            current_version_only=True,
            include_history=False,
            limit=2_000,
        )
        semantic_candidates = [
            {
                "revisionId": item["revisionId"],
                "candidateId": item["candidateId"],
                "semanticKind": item["semanticKind"],
                "statement": item["statement"],
                "status": item["status"],
                "reviewStatus": item["review"]["status"],
                "canonStatus": item["review"]["canonStatus"],
                "hierarchyUnitId": item["sourceBinding"]["hierarchyUnitId"],
                "eligible": item["review"]["status"] != "rejected",
            }
            for item in queue["items"]
        ]
        card_findings: list[dict[str, Any]] = []
        current_card_revisions = {
            row["id"]: row["current_revision_id"]
            for row in self.db.all("SELECT id,current_revision_id FROM cards")
        }
        rows = self.db.all(
            """SELECT r.record_json,r.run_id FROM card_run_records r
               JOIN analysis_runs a ON a.id=r.run_id
               WHERE a.project_id=? ORDER BY r.rowid DESC""",
            (project_id,),
        )
        for row in rows:
            raw = json_load(row["record_json"], {})
            try:
                record = validate_card_protocol_run(raw)
            except CardProtocolError:
                continue
            validation = record["sourceValidation"]
            eligible = (
                record["manuscriptVersionId"] == version_id
                and validation["acceptedHeadDigest"] == version["content_digest"]
                and record["avatarParticipation"] == "not-invoked"
                and current_card_revisions.get(record["cardId"]) == record["cardRevisionId"]
            )
            card_findings.append({
                "protocolRunId": record["protocolRunId"],
                "analysisRunId": row["run_id"],
                "cardId": record["cardId"],
                "cardRevisionId": record["cardRevisionId"],
                "role": record["role"],
                "evaluationUnitId": record["evaluationUnitId"],
                "diagnosis": record["diagnosis"],
                "providerId": record["providerId"],
                "modelId": record["modelId"],
                "eligible": eligible,
                "ineligibilityReason": None if eligible else (
                    "not bound to the current Card revision"
                    if current_card_revisions.get(record["cardId"]) != record["cardRevisionId"]
                    else "not bound to the current accepted manuscript head"
                ),
            })
        return {
            "schemaVersion": "hapa.card-guided-storyboard-inputs.v1",
            "projectId": project_id,
            "manuscriptVersionId": version_id,
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "sourceUnits": source_units,
            "semanticCandidates": semantic_candidates,
            "cardFindings": card_findings,
            "limits": {
                "sourceUnits": 16,
                "semanticCandidates": 64,
                "cardFindings": 3,
            },
            "authority": {
                "inputDiscoveryOnly": True,
                "canonMutation": False,
                "acceptedHeadWrite": False,
                "avatarParticipation": "not-invoked",
            },
        }

    def generate(
        self,
        project_id: str,
        *,
        generation_key: str,
        source_unit_ids: Sequence[str],
        semantic_candidate_revision_ids: Sequence[str],
        card_protocol_run_ids: Sequence[str],
        allow_test: bool = False,
    ) -> dict[str, Any]:
        return self.generator.generate(
            project_id,
            generation_key=generation_key,
            source_unit_ids=source_unit_ids,
            semantic_candidate_revision_ids=semantic_candidate_revision_ids,
            card_protocol_run_ids=card_protocol_run_ids,
            allow_test=allow_test,
        )
