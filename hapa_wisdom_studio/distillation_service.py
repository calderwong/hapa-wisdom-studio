from __future__ import annotations

import copy
from typing import Any

from .db import Database
from .distillation_store import SemanticDistillationStore
from .hierarchy import HierarchyStore
from .incremental_distillation import (
    INCREMENTAL_PLAN_VERSION,
    INCREMENTAL_PLANNER_VERSION,
    INCREMENTAL_RUN_VERSION,
    REUSE_LINEAGE_VERSION,
    canonical_digest,
    plan_unit_changes,
    seal_digest,
)
from .providers import ProviderRegistry
from .semantic_distiller import (
    MAX_DISTILLATION_SOURCE_CHARS,
    build_distillation_request,
    replay_distillation_batch,
    seal_distillation_candidates_with_quarantine,
)


RUN_VERSION = "hapa.semantic-distillation-run.v1"
PLAN_VERSION = "hapa.semantic-distillation-plan.v1"
SERVICE_VERSION = "hapa-semantic-distillation-service/1.2.0"


class SemanticDistillationService:
    """Connect hierarchy units, a verified provider, the sealer, and review storage."""

    def __init__(self, db: Database, provider_registry: ProviderRegistry):
        self.db = db
        self.providers = provider_registry
        self.hierarchies = HierarchyStore(db)
        self.store = SemanticDistillationStore(db)

    def _context(
        self,
        project_id: str,
        manuscript_version_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        hierarchy = self.hierarchies.inspect(project_id, manuscript_version_id)
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (hierarchy["manuscriptVersionId"], project_id),
        )
        if not version:
            raise KeyError(hierarchy["manuscriptVersionId"])
        if version["content_digest"] != hierarchy["manuscriptDigest"]:
            raise ValueError("hierarchy and manuscript source digests do not match")
        return hierarchy, version

    @staticmethod
    def _unit_request(
        hierarchy: dict[str, Any],
        unit: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "projectId": hierarchy["projectId"],
            "manuscriptVersionId": hierarchy["manuscriptVersionId"],
            "manuscriptDigest": hierarchy["manuscriptDigest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "unitId": unit["unitId"],
            "unitType": unit["type"],
            "startOffset": unit["startOffset"],
            "endOffset": unit["endOffset"],
            "unitDigest": unit["contentDigest"],
            "sourceChunkIds": unit["sourceChunkIds"],
        }

    @staticmethod
    def _eligible(units: list[dict[str, Any]], requested_type: str) -> list[dict[str, Any]]:
        preferred = [item for item in units if item["type"] == requested_type]
        if not preferred and requested_type == "scene":
            preferred = [item for item in units if item["type"] in {"chapter", "book"}]
        result: list[dict[str, Any]] = []
        for item in preferred:
            size = int(item["endOffset"]) - int(item["startOffset"])
            if 0 < size <= MAX_DISTILLATION_SOURCE_CHARS:
                result.append(item)
                continue
            descendants = [
                child for child in units
                if child["type"] in {"beat", "span"}
                and item["unitId"] in child.get("path", [])
                and 0 < int(child["endOffset"]) - int(child["startOffset"]) <= MAX_DISTILLATION_SOURCE_CHARS
            ]
            # Beats cover prose without the extreme call explosion of sentence spans.
            beats = [child for child in descendants if child["type"] == "beat"]
            result.extend(beats or [child for child in descendants if child["type"] == "span"])
        unique: dict[str, dict[str, Any]] = {}
        for item in sorted(result, key=lambda unit: (unit["startOffset"], unit["endOffset"], unit["unitId"])):
            unique[item["unitId"]] = item
        return list(unique.values())

    def plan(
        self,
        project_id: str,
        manuscript_version_id: str | None = None,
        *,
        unit_type: str = "scene",
    ) -> dict[str, Any]:
        if unit_type not in {"book", "part", "chapter", "scene", "beat", "span"}:
            raise ValueError("unitType is unsupported")
        hierarchy, _ = self._context(project_id, manuscript_version_id)
        eligible = self._eligible(hierarchy["units"], unit_type)
        return {
            "schemaVersion": PLAN_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "projectId": project_id,
            "manuscriptVersionId": hierarchy["manuscriptVersionId"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
            "requestedUnitType": unit_type,
            "maximumSourceCharactersPerInvocation": MAX_DISTILLATION_SOURCE_CHARS,
            "eligibleUnitCount": len(eligible),
            "units": [
                {
                    "unitId": unit["unitId"],
                    "type": unit["type"],
                    "title": unit["title"],
                    "startOffset": unit["startOffset"],
                    "endOffset": unit["endOffset"],
                    "wordCount": unit["wordCount"],
                    "contentDigest": unit["contentDigest"],
                }
                for unit in eligible
            ],
            "execution": "one verified-provider invocation per selected unit",
            "fallback": "none",
            "authority": {
                "outputDisposition": "candidate-review-queue",
                "canonMutationAvailable": False,
                "avatarParticipation": "not-invoked",
            },
        }

    def _base_version_id(
        self,
        project_id: str,
        target_version: dict[str, Any],
        requested_base_version_id: str | None,
    ) -> str | None:
        base_id = requested_base_version_id or target_version.get("parent_version_id")
        if not base_id:
            return None
        if base_id == target_version["id"]:
            raise ValueError("base manuscript version must precede the target version")
        cursor = target_version.get("parent_version_id")
        ancestors: set[str] = set()
        while cursor:
            ancestors.add(str(cursor))
            row = self.db.one(
                "SELECT parent_version_id FROM manuscript_versions WHERE id=? AND project_id=?",
                (cursor, project_id),
            )
            if not row:
                raise ValueError("target manuscript ancestry is incomplete")
            cursor = row["parent_version_id"]
        if base_id not in ancestors:
            raise ValueError("base manuscript version must be an ancestor of the target version")
        return str(base_id)

    def _prior_batches(self, project_id: str, version_id: str) -> dict[str, dict[str, Any]]:
        rows = self.db.all(
            """SELECT id,hierarchy_unit_id FROM semantic_distillation_batches
               WHERE project_id=? AND manuscript_version_id=? ORDER BY rowid DESC""",
            (project_id, version_id),
        )
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            unit_id = row["hierarchy_unit_id"]
            if unit_id in result:
                continue
            stored = self.store.get_batch(row["id"], include_payload=True)
            if not stored:
                continue
            batch = stored["batch"]
            replay = replay_distillation_batch(
                batch,
                batch["inputs"]["request"]["source"]["text"],
            )
            result[unit_id] = {
                "batchId": batch["batchId"],
                "payloadDigest": stored["payloadDigest"],
                "replayDigest": replay["replayDigest"],
                "providerResultDigest": replay["providerResultDigest"],
                "candidateCount": replay["candidateCount"],
                "quarantinedCandidateCount": (
                    replay.get("candidateAudit", {}).get("quarantinedCandidateCount", 0)
                ),
                "priorBatchReplayVerified": True,
            }
        return result

    def incremental_plan(
        self,
        project_id: str,
        manuscript_version_id: str | None = None,
        *,
        base_manuscript_version_id: str | None = None,
        unit_type: str = "scene",
    ) -> dict[str, Any]:
        if unit_type not in {"book", "part", "chapter", "scene", "beat", "span"}:
            raise ValueError("unitType is unsupported")
        target_hierarchy, target_version = self._context(project_id, manuscript_version_id)
        base_id = self._base_version_id(
            project_id,
            target_version,
            base_manuscript_version_id,
        )
        target_units = self._eligible(target_hierarchy["units"], unit_type)
        base_hierarchy: dict[str, Any] | None = None
        base_units: list[dict[str, Any]] = []
        prior_batches: dict[str, dict[str, Any]] = {}
        if base_id:
            base_hierarchy, _ = self._context(project_id, base_id)
            base_units = self._eligible(base_hierarchy["units"], unit_type)
            prior_batches = self._prior_batches(project_id, base_id)
        units = plan_unit_changes(
            base_units,
            target_units,
            prior_batches,
            base_all_units=base_hierarchy["units"] if base_hierarchy else [],
            target_all_units=target_hierarchy["units"],
        )
        reused = sum(item["action"] == "reuse" for item in units)
        recomputed = len(units) - reused
        total_chars = sum(
            item["targetUnit"]["endOffset"] - item["targetUnit"]["startOffset"]
            for item in units
        )
        recompute_chars = sum(
            item["targetUnit"]["endOffset"] - item["targetUnit"]["startOffset"]
            for item in units if item["action"] == "recompute"
        )
        seed = {
            "projectId": project_id,
            "baseManuscriptVersionId": base_id,
            "targetManuscriptVersionId": target_version["id"],
            "baseHierarchyProjectionDigest": base_hierarchy["projectionDigest"] if base_hierarchy else None,
            "targetHierarchyProjectionDigest": target_hierarchy["projectionDigest"],
            "requestedUnitType": unit_type,
            "units": units,
        }
        document = {
            "schemaVersion": INCREMENTAL_PLAN_VERSION,
            "plannerVersion": INCREMENTAL_PLANNER_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "planId": f"distillincrplan-{canonical_digest(seed)[:24]}",
            **seed,
            "hierarchy": {
                "baseManifestId": base_hierarchy["manifestId"] if base_hierarchy else None,
                "baseProjectionDigest": base_hierarchy["projectionDigest"] if base_hierarchy else None,
                "targetManifestId": target_hierarchy["manifestId"],
                "targetProjectionDigest": target_hierarchy["projectionDigest"],
            },
            "summary": {
                "eligibleUnitCount": len(units),
                "reusedUnitCount": reused,
                "recomputedUnitCount": recomputed,
                "providerInvocationUpperBound": recomputed,
                "totalCharacterCount": total_chars,
                "recomputedCharacterCount": recompute_chars,
                "boundedWorkFraction": (recompute_chars / total_chars) if total_chars else 0.0,
                "dependencyRadius": 1,
            },
            "authority": {
                "writePerformed": False,
                "providerInvocationPerformed": False,
                "candidateLayer": "append-only-current-version-revisions",
                "canonLayer": "unchanged",
                "acceptedHeadMutation": False,
                "avatarParticipation": "not-invoked",
            },
        }
        return seal_digest(document, "planDigest")

    @staticmethod
    def _reused_provenance(source_request: dict[str, Any]) -> dict[str, Any]:
        execution = source_request["execution"]
        return {
            "invocationId": execution["invocationId"],
            "providerId": execution["provider"]["id"],
            "providerVersion": execution["provider"]["version"],
            "adapterId": execution["adapter"]["id"],
            "adapterVersion": execution["adapter"]["version"],
            "modelId": execution["model"]["id"],
            "modelVersion": execution["model"]["version"],
            "promptTemplate": copy.deepcopy(execution["promptTemplate"]),
            "requestedAt": execution["requestedAt"],
        }

    def run_incremental(
        self,
        project_id: str,
        manuscript_version_id: str | None = None,
        *,
        base_manuscript_version_id: str | None = None,
        unit_type: str = "scene",
        actor_id: str = "human:operator",
        allow_test: bool = False,
    ) -> dict[str, Any]:
        plan = self.incremental_plan(
            project_id,
            manuscript_version_id,
            base_manuscript_version_id=base_manuscript_version_id,
            unit_type=unit_type,
        )
        target_hierarchy, target_version = self._context(
            project_id,
            plan["targetManuscriptVersionId"],
        )
        target_by_id = {unit["unitId"]: unit for unit in target_hierarchy["units"]}
        batches: list[dict[str, Any]] = []
        outcomes: list[dict[str, Any]] = []
        provider_invocations = 0
        for unit_plan in plan["units"]:
            target = target_by_id[unit_plan["targetUnit"]["unitId"]]
            source_text = target_version["content"][target["startOffset"]:target["endOffset"]]
            source_reuse: dict[str, Any] | None = None
            if unit_plan["action"] == "reuse":
                source_meta = unit_plan["reuseSource"]
                stored = self.store.get_batch(source_meta["batchId"], include_payload=True)
                if not stored:
                    raise ValueError("planned reuse source batch is no longer available")
                source_batch = stored["batch"]
                replay_distillation_batch(
                    source_batch,
                    source_batch["inputs"]["request"]["source"]["text"],
                )
                request = build_distillation_request(
                    self._unit_request(target_hierarchy, target),
                    source_text,
                    self._reused_provenance(source_batch["inputs"]["request"]),
                )
                reused_result = copy.deepcopy(source_batch["inputs"]["providerResult"])
                reused_result["requestId"] = request["requestId"]
                batch = seal_distillation_candidates_with_quarantine(request, reused_result)
                source_candidates = {
                    item["candidateKey"]: item
                    for item in source_batch["candidateLayer"]["candidates"]
                }
                target_candidates = {
                    item["candidateKey"]: item
                    for item in batch["candidateLayer"]["candidates"]
                }
                if set(source_candidates) != set(target_candidates):
                    raise ValueError("reused candidate keys changed during exact-source resealing")
                lineage_material = {
                    "schemaVersion": REUSE_LINEAGE_VERSION,
                    "sourceBatchId": source_batch["batchId"],
                    "sourceManuscriptVersionId": source_batch["sourceSnapshot"]["manuscriptVersionId"],
                    "sourceHierarchyUnitId": source_batch["sourceSnapshot"]["hierarchyUnitId"],
                    "sourceUnitDigest": source_batch["sourceSnapshot"]["unitDigest"],
                    "sourceNeighborhoodDigest": source_meta["neighborhoodDigest"],
                    "sourceReplayDigest": source_batch["validation"]["replayDigest"],
                    "sourceProviderResultDigest": source_batch["validation"]["providerResultDigest"],
                    "targetBatchId": batch["batchId"],
                    "targetManuscriptVersionId": target_version["id"],
                    "targetHierarchyUnitId": target["unitId"],
                    "targetUnitDigest": target["contentDigest"],
                    "targetNeighborhoodDigest": unit_plan["targetUnit"]["neighborhoodDigest"],
                    "exactUnitDigestMatch": source_batch["sourceSnapshot"]["unitDigest"] == target["contentDigest"],
                    "exactNeighborhoodDigestMatch": source_meta["neighborhoodDigest"] == unit_plan["targetUnit"]["neighborhoodDigest"],
                    "priorBatchReplayVerified": True,
                    "providerInvocationPerformed": False,
                    "semanticRecomputePerformed": False,
                    "candidateMappings": [
                        {
                            "candidateKey": key,
                            "sourceCandidateId": source_candidates[key]["candidateId"],
                            "sourceRevisionId": source_candidates[key]["revisionId"],
                            "sourceEnvelopeDigest": source_candidates[key]["envelopeDigest"],
                            "targetCandidateId": target_candidates[key]["candidateId"],
                            "targetRevisionId": target_candidates[key]["revisionId"],
                            "targetEnvelopeDigest": target_candidates[key]["envelopeDigest"],
                        }
                        for key in sorted(source_candidates)
                    ],
                    "quarantinedCandidateKeys": sorted(
                        item["candidateKey"]
                        for item in batch["validation"].get("candidateAudit", {}).get("quarantinedCandidates", [])
                    ),
                }
                source_reuse = seal_digest(lineage_material, "lineageDigest")
            else:
                provenance = self.providers.distillation_provenance(allow_test=allow_test)
                request = build_distillation_request(
                    self._unit_request(target_hierarchy, target),
                    source_text,
                    provenance,
                )
                invocation = self.providers.invoke_distillation(request, allow_test=allow_test)
                provider_invocations += 1
                batch = seal_distillation_candidates_with_quarantine(
                    request,
                    invocation["providerResult"],
                )
            batches.append(batch)
            audit = batch["validation"].get("candidateAudit")
            outcomes.append({
                "targetUnit": copy.deepcopy(unit_plan["targetUnit"]),
                "action": unit_plan["action"],
                "reasonCode": unit_plan["reasonCode"],
                "batchId": batch["batchId"],
                "candidateCount": len(batch["candidateLayer"]["candidates"]),
                "quarantinedCandidateCount": audit["quarantinedCandidateCount"] if audit else 0,
                "providerInvocationPerformed": unit_plan["action"] == "recompute",
                "semanticRecomputePerformed": unit_plan["action"] == "recompute",
                "reuseLineage": source_reuse,
            })
        run_material = {
            "schemaVersion": INCREMENTAL_RUN_VERSION,
            "plannerVersion": INCREMENTAL_PLANNER_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "projectId": project_id,
            "baseManuscriptVersionId": plan["baseManuscriptVersionId"],
            "targetManuscriptVersionId": plan["targetManuscriptVersionId"],
            "planId": plan["planId"],
            "planDigest": plan["planDigest"],
            "requestedUnitType": unit_type,
            "hierarchy": copy.deepcopy(plan["hierarchy"]),
            "units": outcomes,
            "summary": {
                **copy.deepcopy(plan["summary"]),
                "providerInvocationCount": provider_invocations,
                "candidateCount": sum(item["candidateCount"] for item in outcomes),
                "quarantinedCandidateCount": sum(item["quarantinedCandidateCount"] for item in outcomes),
            },
            "authority": {
                "candidateLayer": "append-only-current-version-revisions",
                "canonLayer": "unchanged",
                "acceptedHeadMutation": False,
                "externalMutation": False,
                "avatarParticipation": "not-invoked",
            },
        }
        run_material["runId"] = f"distillincr-{canonical_digest(run_material)[:24]}"
        run = seal_digest(run_material, "runDigest")
        storage = self.store.append_incremental_run(plan, run, batches, actor_id)
        return {**run, "status": "completed", "storage": storage}

    def run_unit(
        self,
        project_id: str,
        *,
        hierarchy_unit_id: str | None = None,
        manuscript_version_id: str | None = None,
        unit_type: str = "scene",
        actor_id: str = "human:operator",
        allow_test: bool = False,
    ) -> dict[str, Any]:
        hierarchy, version = self._context(project_id, manuscript_version_id)
        by_id = {unit["unitId"]: unit for unit in hierarchy["units"]}
        if hierarchy_unit_id:
            unit = by_id.get(hierarchy_unit_id)
            if not unit:
                raise KeyError(hierarchy_unit_id)
            source_size = int(unit["endOffset"]) - int(unit["startOffset"])
            if source_size > MAX_DISTILLATION_SOURCE_CHARS:
                raise ValueError(
                    "selected hierarchy unit exceeds the provider boundary; choose one of its beat or span units"
                )
        else:
            eligible = self._eligible(hierarchy["units"], unit_type)
            if not eligible:
                raise ValueError("no bounded hierarchy unit is eligible for semantic distillation")
            unit = eligible[0]
        source = version["content"][unit["startOffset"]:unit["endOffset"]]
        provenance = self.providers.distillation_provenance(allow_test=allow_test)
        request = build_distillation_request(
            self._unit_request(hierarchy, unit),
            source,
            provenance,
        )
        invocation = self.providers.invoke_distillation(request, allow_test=allow_test)
        batch = seal_distillation_candidates_with_quarantine(
            request,
            invocation["providerResult"],
        )
        append = self.store.append_batch(batch, actor_id)
        candidate_audit = batch["validation"].get("candidateAudit")
        provider_candidate_count = len(invocation["providerResult"]["candidates"])
        quarantined_candidate_count = (
            candidate_audit["quarantinedCandidateCount"] if candidate_audit else 0
        )
        return {
            "schemaVersion": RUN_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "status": "completed",
            "projectId": project_id,
            "manuscriptVersionId": hierarchy["manuscriptVersionId"],
            "hierarchyUnit": {
                "unitId": unit["unitId"],
                "type": unit["type"],
                "title": unit["title"],
                "startOffset": unit["startOffset"],
                "endOffset": unit["endOffset"],
                "contentDigest": unit["contentDigest"],
            },
            "providerParticipation": {
                "participated": True,
                "providerId": invocation["executionProvenance"]["providerId"],
                "providerVersion": invocation["executionProvenance"]["providerVersion"],
                "modelId": invocation["executionProvenance"]["modelId"],
                "modelVersion": invocation["executionProvenance"]["modelVersion"],
                "adapterId": invocation["executionProvenance"]["adapterId"],
                "adapterVersion": invocation["executionProvenance"]["adapterVersion"],
                "invocationId": invocation["executionProvenance"]["invocationId"],
                "invocationDigest": invocation["invocationDigest"],
            },
            "avatarParticipation": "not-invoked",
            "batchId": batch["batchId"],
            "providerCandidateCount": provider_candidate_count,
            "candidateCount": len(batch["candidateLayer"]["candidates"]),
            "quarantinedCandidateCount": quarantined_candidate_count,
            "candidateAudit": candidate_audit,
            "candidates": batch["candidateLayer"]["candidates"],
            "reviewQueue": {
                "status": "pending-human-review",
                "candidateLayer": "separate",
                "canonLayer": "unchanged",
            },
            "storage": append,
            "authority": invocation["authority"],
        }
