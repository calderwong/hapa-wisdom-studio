from __future__ import annotations

import copy
from collections import Counter
from typing import Any, Mapping

from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now
from .hierarchy import HierarchyStore
from .incremental_distillation import (
    INCREMENTAL_PLAN_VERSION,
    INCREMENTAL_RUN_VERSION,
    REUSE_LINEAGE_VERSION,
    validate_sealed_digest,
)
from .semantic_distiller import (
    EVIDENCE_STATUSES,
    SEMANTIC_KINDS,
    SemanticDistillationError,
    replay_distillation_batch,
    validate_distillation_batch,
)


STORE_VERSION = "hapa-semantic-distillation-store/1.1.0"
QUEUE_VERSION = "hapa.semantic-distillation-review-queue.v1"
APPEND_VERSION = "hapa.semantic-distillation-append-result.v1"
DECISION_VERSION = "hapa.semantic-distillation-review-decision.v1"
RECOVERY_VERSION = "hapa.semantic-distillation-store-recovery.v1"
INCREMENTAL_REPLAY_VERSION = "hapa.semantic-distillation-incremental-replay.v1"
INCREMENTAL_RECOVERY_VERSION = "hapa.semantic-distillation-incremental-recovery.v1"
REVIEW_DECISIONS = ("confirm-candidate", "reject", "defer", "needs-revision")
REVIEW_PROJECTIONS = {
    "confirm-candidate": "confirmed-candidate-not-canon",
    "reject": "rejected",
    "defer": "deferred",
    "needs-revision": "needs-revision",
}


class DistillationStoreError(ValueError):
    """A candidate-store operation violated source, lineage, or review boundaries."""


class StaleDistillationReviewError(DistillationStoreError):
    """The caller attempted to supersede a non-current review decision."""


def _text(value: Any, label: str, maximum: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DistillationStoreError(f"{label} must be non-empty text")
    if len(value) > maximum:
        raise DistillationStoreError(f"{label} exceeds {maximum} characters")
    return value.strip()


def _payload_digest(value: Mapping[str, Any]) -> str:
    return digest_text(json_dump(dict(value)))


class SemanticDistillationStore:
    """Append immutable provider candidates and project their human review state.

    A confirmed candidate is deliberately still not canon. Canon promotion is a
    separate, future authority boundary and cannot be reached through this store.
    """

    def __init__(self, db: Database):
        self.db = db
        self.hierarchies = HierarchyStore(db)

    def _validate_database_binding(self, batch: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
        request = batch["inputs"]["request"]
        unit_binding = request["unit"]
        project_id = unit_binding["projectId"]
        version_id = unit_binding["manuscriptVersionId"]
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not project:
            raise DistillationStoreError("distillation project does not exist")
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not version:
            raise DistillationStoreError("distillation manuscript version does not belong to the project")
        if version["content_digest"] != unit_binding["manuscriptDigest"]:
            raise DistillationStoreError("distillation manuscript digest is stale")

        hierarchy = self.hierarchies.inspect(project_id, version_id)
        if hierarchy["manifestId"] != unit_binding["hierarchyManifestId"]:
            raise DistillationStoreError("distillation hierarchy manifest is stale")
        if hierarchy["projectionDigest"] != unit_binding["hierarchyProjectionDigest"]:
            raise DistillationStoreError("distillation hierarchy projection is stale")
        unit = next(
            (item for item in hierarchy["units"] if item["unitId"] == unit_binding["unitId"]),
            None,
        )
        if not unit:
            raise DistillationStoreError("distillation hierarchy unit is not active")
        expected = {
            "unitType": unit["type"],
            "startOffset": unit["startOffset"],
            "endOffset": unit["endOffset"],
            "unitDigest": unit["contentDigest"],
            "sourceChunkIds": unit["sourceChunkIds"],
        }
        actual = {key: unit_binding[key] for key in expected}
        if actual != expected:
            raise DistillationStoreError("distillation hierarchy unit binding is stale or fabricated")
        source = version["content"][unit["startOffset"]:unit["endOffset"]]
        if source != request["source"]["text"]:
            raise DistillationStoreError("distillation source does not match the stored manuscript unit")
        validate_distillation_batch(batch, source)
        return version, source

    def append_batch(
        self,
        value: Mapping[str, Any],
        actor_id: str = "system:semantic-distiller",
    ) -> dict[str, Any]:
        actor_id = _text(actor_id, "actorId", 200)
        prepared = self._prepare_batch(value)
        batch = prepared["batch"]
        digest = prepared["payloadDigest"]
        existing = self.db.one("SELECT payload_digest FROM semantic_distillation_batches WHERE id=?", (batch["batchId"],))
        if existing:
            if existing["payload_digest"] != digest:
                raise DistillationStoreError("distillation batch identity has conflicting payload")
            document = self.get_batch(batch["batchId"], include_payload=True)
            if not document:
                raise DistillationStoreError("stored distillation batch cannot be projected")
            return {**document, "idempotentReplay": True}

        with self.db.transaction() as cx:
            event_id = self._insert_prepared_batch(cx, prepared, actor_id, batch["batchId"])
        return self._append_projection(prepared, [event_id], False)

    def _prepare_batch(self, value: Mapping[str, Any]) -> dict[str, Any]:
        batch = copy.deepcopy(dict(value))
        version, source = self._validate_database_binding(batch)
        request = batch["inputs"]["request"]
        candidates = batch["candidateLayer"]["candidates"]
        candidate_audit = batch["validation"].get("candidateAudit")
        return {
            "batch": batch,
            "version": version,
            "source": source,
            "request": request,
            "execution": request["execution"],
            "candidates": candidates,
            "candidateAudit": candidate_audit,
            "providerCandidateCount": len(batch["inputs"]["providerResult"]["candidates"]),
            "quarantinedCandidateCount": (
                candidate_audit["quarantinedCandidateCount"] if candidate_audit else 0
            ),
            "payloadDigest": _payload_digest(batch),
        }

    def _insert_prepared_batch(
        self,
        connection: Any,
        prepared: Mapping[str, Any],
        actor_id: str,
        correlation_id: str,
    ) -> str:
        batch = prepared["batch"]
        request = prepared["request"]
        execution = prepared["execution"]
        candidates = prepared["candidates"]
        candidate_audit = prepared["candidateAudit"]
        version = prepared["version"]
        now = utc_now()
        connection.execute(
            """INSERT INTO semantic_distillation_batches(
               id,project_id,manuscript_version_id,hierarchy_unit_id,request_id,request_digest,
               provider_id,provider_version,model_id,model_version,adapter_id,adapter_version,
               prompt_id,prompt_version,payload_json,payload_digest,candidate_count,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                batch["batchId"], request["unit"]["projectId"], version["id"], request["unit"]["unitId"],
                request["requestId"], request["requestDigest"], execution["provider"]["id"],
                execution["provider"]["version"], execution["model"]["id"], execution["model"]["version"],
                execution["adapter"]["id"], execution["adapter"]["version"],
                execution["promptTemplate"]["id"], execution["promptTemplate"]["version"],
                json_dump(batch), prepared["payloadDigest"], len(candidates), actor_id, now,
            ),
        )
        for candidate in candidates:
            connection.execute(
                """INSERT INTO semantic_distillation_candidates(
                   revision_id,candidate_id,batch_id,project_id,manuscript_version_id,hierarchy_unit_id,
                   candidate_key,semantic_kind,evidence_status,confidence,payload_json,payload_digest,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    candidate["revisionId"], candidate["candidateId"], batch["batchId"],
                    request["unit"]["projectId"], version["id"], request["unit"]["unitId"],
                    candidate["candidateKey"], candidate["semanticKind"], candidate["status"],
                    candidate["confidence"], json_dump(candidate), _payload_digest(candidate), now,
                ),
            )
        return self.db.append_event(
            "semantic-distillation.candidates-appended",
            "semantic-distillation-batch",
            batch["batchId"],
            {
                "projectId": request["unit"]["projectId"],
                "manuscriptVersionId": version["id"],
                "hierarchyUnitId": request["unit"]["unitId"],
                "requestId": request["requestId"],
                "providerCandidateCount": prepared["providerCandidateCount"],
                "candidateCount": len(candidates),
                "quarantinedCandidateCount": prepared["quarantinedCandidateCount"],
                "candidateAuditDigest": candidate_audit["auditDigest"] if candidate_audit else None,
                "sourceSpanCount": batch["validation"]["sourceSpanCount"],
                "providerId": execution["provider"]["id"],
                "providerVersion": execution["provider"]["version"],
                "modelId": execution["model"]["id"],
                "modelVersion": execution["model"]["version"],
                "payloadDigest": prepared["payloadDigest"],
                "candidateLayer": "pending-human-review",
                "canonLayer": "unchanged",
            },
            actor_id=actor_id,
            causation_id=execution["invocationId"],
            correlation_id=correlation_id,
            connection=connection,
        )

    @staticmethod
    def _append_projection(
        prepared: Mapping[str, Any],
        event_ids: list[str],
        idempotent: bool,
    ) -> dict[str, Any]:
        batch = prepared["batch"]
        request = prepared["request"]
        candidates = prepared["candidates"]
        replay = replay_distillation_batch(batch, prepared["source"])
        return {
            "schemaVersion": APPEND_VERSION,
            "batchId": batch["batchId"],
            "projectId": request["unit"]["projectId"],
            "manuscriptVersionId": prepared["version"]["id"],
            "hierarchyUnitId": request["unit"]["unitId"],
            "providerCandidateCount": prepared["providerCandidateCount"],
            "candidateCount": len(candidates),
            "quarantinedCandidateCount": prepared["quarantinedCandidateCount"],
            "candidateAudit": prepared["candidateAudit"],
            "sourceSpanCount": replay["sourceSpanCount"],
            "payloadDigest": prepared["payloadDigest"],
            "eventIds": event_ids,
            "candidateLayer": "pending-human-review",
            "canonLayer": "unchanged",
            "canonMutationPerformed": False,
            "idempotentReplay": idempotent,
        }

    def append_incremental_run(
        self,
        plan_value: Mapping[str, Any],
        run_value: Mapping[str, Any],
        batches: list[Mapping[str, Any]],
        actor_id: str = "system:incremental-semantic-distiller",
    ) -> dict[str, Any]:
        actor_id = _text(actor_id, "actorId", 200)
        plan = validate_sealed_digest(plan_value, "planDigest")
        run = validate_sealed_digest(run_value, "runDigest")
        if plan.get("schemaVersion") != INCREMENTAL_PLAN_VERSION:
            raise DistillationStoreError("incremental plan schemaVersion is unsupported")
        if run.get("schemaVersion") != INCREMENTAL_RUN_VERSION:
            raise DistillationStoreError("incremental run schemaVersion is unsupported")
        for field in (
            "projectId", "baseManuscriptVersionId", "targetManuscriptVersionId",
            "planId", "planDigest", "requestedUnitType", "hierarchy",
        ):
            if run.get(field) != plan.get(field):
                raise DistillationStoreError(f"incremental run {field} does not match its plan")
        outcomes = run.get("units")
        if not isinstance(outcomes, list) or len(outcomes) != len(plan.get("units", [])):
            raise DistillationStoreError("incremental run does not account for every planned unit")
        by_batch = {str(batch.get("batchId")): batch for batch in batches}
        if set(by_batch) != {str(item.get("batchId")) for item in outcomes}:
            raise DistillationStoreError("incremental run batch set does not match unit outcomes")
        prepared = [self._prepare_batch(by_batch[str(item["batchId"])]) for item in outcomes]
        prepared_by_id = {item["batch"]["batchId"]: item for item in prepared}
        for planned, outcome in zip(plan["units"], outcomes):
            if outcome.get("targetUnit") != planned.get("targetUnit"):
                raise DistillationStoreError("incremental run target unit drifted from its plan")
            if outcome.get("action") != planned.get("action") or outcome.get("reasonCode") != planned.get("reasonCode"):
                raise DistillationStoreError("incremental run action drifted from its plan")
            target = outcome["targetUnit"]
            item = prepared_by_id[outcome["batchId"]]
            request = item["request"]
            if (
                request["unit"]["projectId"] != run["projectId"]
                or request["unit"]["manuscriptVersionId"] != run["targetManuscriptVersionId"]
                or request["unit"]["unitId"] != target["unitId"]
                or request["unit"]["unitDigest"] != target["unitDigest"]
            ):
                raise DistillationStoreError("incremental target batch binding drifted")
            if outcome["candidateCount"] != len(item["candidates"]):
                raise DistillationStoreError("incremental candidate count drifted")
            lineage = outcome.get("reuseLineage")
            if outcome["action"] == "reuse":
                if outcome.get("providerInvocationPerformed") is not False or outcome.get("semanticRecomputePerformed") is not False:
                    raise DistillationStoreError("reuse outcome falsely claims provider recomputation")
                if not isinstance(lineage, dict):
                    raise DistillationStoreError("reuse outcome is missing explicit lineage")
                lineage = validate_sealed_digest(lineage, "lineageDigest")
                if lineage.get("schemaVersion") != REUSE_LINEAGE_VERSION:
                    raise DistillationStoreError("reuse lineage schemaVersion is unsupported")
                source = self.get_batch(lineage["sourceBatchId"], include_payload=True)
                if not source:
                    raise DistillationStoreError("reuse lineage source batch does not exist")
                source_batch = source["batch"]
                replay_distillation_batch(
                    source_batch,
                    source_batch["inputs"]["request"]["source"]["text"],
                )
                source_request = source_batch["inputs"]["request"]
                target_result = copy.deepcopy(item["batch"]["inputs"]["providerResult"])
                source_result = copy.deepcopy(source_batch["inputs"]["providerResult"])
                target_result["requestId"] = source_result["requestId"]
                if target_result != source_result:
                    raise DistillationStoreError("reuse target changed prior provider semantic material")
                if request["execution"] != source_request["execution"]:
                    raise DistillationStoreError("reuse target changed original provider invocation provenance")
                if request["source"]["digest"] != source_request["source"]["digest"]:
                    raise DistillationStoreError("reuse source and target unit digests differ")
                source_candidates = {
                    candidate["candidateKey"]: candidate
                    for candidate in source_batch["candidateLayer"]["candidates"]
                }
                target_candidates = {
                    candidate["candidateKey"]: candidate
                    for candidate in item["candidates"]
                }
                expected_mappings = [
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
                ]
                if set(source_candidates) != set(target_candidates) or lineage.get("candidateMappings") != expected_mappings:
                    raise DistillationStoreError("reuse candidate mapping is incomplete or drifted")
                source_meta = planned.get("reuseSource") or {}
                expected_lineage = {
                    "sourceBatchId": source_batch["batchId"],
                    "sourceManuscriptVersionId": source_request["unit"]["manuscriptVersionId"],
                    "sourceHierarchyUnitId": source_request["unit"]["unitId"],
                    "sourceUnitDigest": source_request["unit"]["unitDigest"],
                    "sourceNeighborhoodDigest": source_meta.get("neighborhoodDigest"),
                    "sourceReplayDigest": source_batch["validation"]["replayDigest"],
                    "sourceProviderResultDigest": source_batch["validation"]["providerResultDigest"],
                    "targetBatchId": item["batch"]["batchId"],
                    "targetManuscriptVersionId": request["unit"]["manuscriptVersionId"],
                    "targetHierarchyUnitId": request["unit"]["unitId"],
                    "targetUnitDigest": request["unit"]["unitDigest"],
                    "targetNeighborhoodDigest": target["neighborhoodDigest"],
                }
                for key, expected in expected_lineage.items():
                    if lineage.get(key) != expected:
                        raise DistillationStoreError(f"reuse lineage {key} drifted")
                for key in (
                    "exactUnitDigestMatch", "exactNeighborhoodDigestMatch",
                    "priorBatchReplayVerified",
                ):
                    if lineage.get(key) is not True:
                        raise DistillationStoreError(f"reuse lineage {key} must be true")
                for key in ("providerInvocationPerformed", "semanticRecomputePerformed"):
                    if lineage.get(key) is not False:
                        raise DistillationStoreError(f"reuse lineage {key} must be false")
            else:
                if lineage is not None or outcome.get("providerInvocationPerformed") is not True or outcome.get("semanticRecomputePerformed") is not True:
                    raise DistillationStoreError("recomputed outcome has invalid reuse/provider facts")
        summary = run.get("summary", {})
        reused = sum(item["action"] == "reuse" for item in outcomes)
        recomputed = len(outcomes) - reused
        if (
            summary.get("reusedUnitCount") != reused
            or summary.get("recomputedUnitCount") != recomputed
            or summary.get("providerInvocationCount") != recomputed
        ):
            raise DistillationStoreError("incremental run summary accounting is invalid")
        existing_run = self.db.one(
            "SELECT payload_digest FROM semantic_distillation_incremental_runs WHERE id=?",
            (run["runId"],),
        )
        if existing_run:
            if existing_run["payload_digest"] != run["runDigest"]:
                raise DistillationStoreError("incremental run identity has conflicting payload")
            return {
                "runId": run["runId"], "runDigest": run["runDigest"],
                "batchCount": len(batches), "idempotentReplay": True,
            }
        batch_events: list[str] = []
        with self.db.transaction() as cx:
            for item in prepared:
                batch = item["batch"]
                existing = cx.execute(
                    "SELECT payload_digest FROM semantic_distillation_batches WHERE id=?",
                    (batch["batchId"],),
                ).fetchone()
                if existing:
                    if existing["payload_digest"] != item["payloadDigest"]:
                        raise DistillationStoreError("incremental batch identity has conflicting payload")
                    continue
                batch_events.append(self._insert_prepared_batch(cx, item, actor_id, run["runId"]))
            now = utc_now()
            cx.execute(
                """INSERT INTO semantic_distillation_incremental_runs(
                   id,project_id,base_manuscript_version_id,target_manuscript_version_id,
                   plan_id,plan_digest,plan_json,payload_json,payload_digest,reused_unit_count,
                   recomputed_unit_count,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run["runId"], run["projectId"], run["baseManuscriptVersionId"],
                    run["targetManuscriptVersionId"], run["planId"], run["planDigest"],
                    json_dump(plan), json_dump(run), run["runDigest"], reused, recomputed, actor_id, now,
                ),
            )
            run_event = self.db.append_event(
                "semantic-distillation.incremental-run-appended",
                "semantic-distillation-incremental-run",
                run["runId"],
                {
                    "projectId": run["projectId"],
                    "baseManuscriptVersionId": run["baseManuscriptVersionId"],
                    "targetManuscriptVersionId": run["targetManuscriptVersionId"],
                    "planId": run["planId"],
                    "planDigest": run["planDigest"],
                    "runDigest": run["runDigest"],
                    "reusedUnitCount": reused,
                    "recomputedUnitCount": recomputed,
                    "providerInvocationCount": recomputed,
                    "candidateLayer": "append-only-current-version-revisions",
                    "canonLayer": "unchanged",
                    "acceptedHeadMutation": False,
                },
                actor_id=actor_id,
                causation_id=plan["planId"],
                correlation_id=run["runId"],
                connection=cx,
            )
        return {
            "runId": run["runId"],
            "runDigest": run["runDigest"],
            "batchCount": len(batches),
            "batchEventIds": batch_events,
            "runEventId": run_event,
            "reusedUnitCount": reused,
            "recomputedUnitCount": recomputed,
            "candidateLayer": "append-only-current-version-revisions",
            "canonLayer": "unchanged",
            "acceptedHeadMutationPerformed": False,
            "idempotentReplay": False,
        }

    @staticmethod
    def _decision_document(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": DECISION_VERSION,
            "decisionId": row["id"],
            "candidateRevisionId": row["candidate_revision_id"],
            "decision": row["decision"],
            "projectedStatus": REVIEW_PROJECTIONS[row["decision"]],
            "rationale": row["rationale"],
            "supersedesDecisionId": row["supersedes_decision_id"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "canonStatus": "not-canon",
            "canonMutationPerformed": False,
        }

    def _decision_rows(self, revision_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not revision_ids:
            return {}
        placeholders = ",".join("?" for _ in revision_ids)
        rows = self.db.all(
            f"""SELECT * FROM semantic_distillation_review_decisions
                WHERE candidate_revision_id IN ({placeholders}) ORDER BY rowid""",
            tuple(revision_ids),
        )
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["candidate_revision_id"], []).append(row)
        return grouped

    def _candidate_documents(self, rows: list[dict[str, Any]], include_history: bool) -> list[dict[str, Any]]:
        decisions = self._decision_rows([row["revision_id"] for row in rows])
        documents: list[dict[str, Any]] = []
        for row in rows:
            payload = json_load(row["payload_json"], {})
            if _payload_digest(payload) != row["payload_digest"]:
                raise DistillationStoreError("stored distillation candidate digest mismatch")
            history = [self._decision_document(item) for item in decisions.get(row["revision_id"], [])]
            latest = history[-1] if history else None
            document = {
                **payload,
                "batchId": row["batch_id"],
                "review": {
                    "status": latest["projectedStatus"] if latest else "pending-human-review",
                    "latestDecision": latest,
                    "decisionCount": len(history),
                    "canonStatus": "not-canon",
                    "canonMutationPerformed": False,
                },
            }
            if include_history:
                document["review"]["history"] = history
            documents.append(document)
        return documents

    def queue(
        self,
        project_id: str,
        *,
        semantic_kind: str | None = None,
        review_status: str | None = None,
        manuscript_version_id: str | None = None,
        hierarchy_unit_id: str | None = None,
        current_version_only: bool = True,
        include_history: bool = False,
        limit: int = 500,
    ) -> dict[str, Any]:
        _text(project_id, "projectId", 200)
        if semantic_kind is not None and semantic_kind not in SEMANTIC_KINDS:
            raise DistillationStoreError("unsupported semantic kind")
        allowed_review = {"pending-human-review", *REVIEW_PROJECTIONS.values()}
        if review_status is not None and review_status not in allowed_review:
            raise DistillationStoreError("unsupported review status")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2_000:
            raise DistillationStoreError("limit must be between 1 and 2000")
        project = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,))
        if not project:
            raise KeyError(project_id)
        resolved_version = manuscript_version_id
        if current_version_only and not resolved_version:
            resolved_version = project["current_manuscript_version_id"]
        clauses = ["project_id=?"]
        params: list[Any] = [project_id]
        for field, value in (
            ("semantic_kind", semantic_kind),
            ("manuscript_version_id", resolved_version),
            ("hierarchy_unit_id", hierarchy_unit_id),
        ):
            if value is not None:
                clauses.append(f"{field}=?")
                params.append(value)
        rows = self.db.all(
            "SELECT * FROM semantic_distillation_candidates WHERE " + " AND ".join(clauses)
            + " ORDER BY created_at DESC,revision_id LIMIT ?",
            (*params, limit),
        )
        items = self._candidate_documents(rows, include_history)
        if review_status is not None:
            items = [item for item in items if item["review"]["status"] == review_status]
        status_counts = Counter(item["review"]["status"] for item in items)
        kind_counts = Counter(item["semanticKind"] for item in items)
        evidence_counts = Counter(item["status"] for item in items)
        return {
            "schemaVersion": QUEUE_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "manuscriptVersionId": resolved_version,
            "items": items,
            "counts": {
                "total": len(items),
                "byReviewStatus": dict(status_counts),
                "bySemanticKind": {kind: kind_counts.get(kind, 0) for kind in SEMANTIC_KINDS},
                "byEvidenceStatus": {status: evidence_counts.get(status, 0) for status in EVIDENCE_STATUSES},
            },
            "authority": {
                "candidateLayer": "review-only",
                "canonLayer": "separate-and-unchanged",
                "canonMutationAvailable": False,
            },
        }

    def get_candidate(
        self,
        project_id: str,
        revision_id: str,
        *,
        include_history: bool = True,
    ) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT * FROM semantic_distillation_candidates WHERE revision_id=? AND project_id=?",
            (revision_id, project_id),
        )
        if not row:
            return None
        return self._candidate_documents([row], include_history)[0]

    def review(
        self,
        project_id: str,
        revision_id: str,
        decision: str,
        rationale: str,
        actor_id: str = "human:operator",
        expected_decision_id: str | None = None,
    ) -> dict[str, Any]:
        if decision not in REVIEW_DECISIONS:
            raise DistillationStoreError("unsupported review decision")
        rationale = _text(rationale, "rationale", 8_000)
        actor_id = _text(actor_id, "actorId", 200)
        candidate = self.db.one(
            "SELECT * FROM semantic_distillation_candidates WHERE revision_id=? AND project_id=?",
            (revision_id, project_id),
        )
        if not candidate:
            raise KeyError(revision_id)
        current = self.db.one(
            """SELECT * FROM semantic_distillation_review_decisions
               WHERE candidate_revision_id=? ORDER BY rowid DESC LIMIT 1""",
            (revision_id,),
        )
        current_id = current["id"] if current else None
        if expected_decision_id != current_id:
            raise StaleDistillationReviewError(
                "review decision is stale; refresh the candidate before deciding again"
            )
        decision_id = new_id("distreview")
        now = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """INSERT INTO semantic_distillation_review_decisions(
                   id,candidate_revision_id,decision,rationale,supersedes_decision_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (decision_id, revision_id, decision, rationale, current_id, actor_id, now),
            )
            event_id = self.db.append_event(
                "semantic-distillation.candidate-reviewed",
                "semantic-distillation-candidate",
                candidate["candidate_id"],
                {
                    "candidateRevisionId": revision_id,
                    "batchId": candidate["batch_id"],
                    "decisionId": decision_id,
                    "decision": decision,
                    "projectedStatus": REVIEW_PROJECTIONS[decision],
                    "supersedesDecisionId": current_id,
                    "canonStatus": "not-canon",
                    "canonMutationPerformed": False,
                },
                actor_id=actor_id,
                causation_id=revision_id,
                correlation_id=candidate["batch_id"],
                connection=cx,
            )
        row = self.db.one("SELECT * FROM semantic_distillation_review_decisions WHERE id=?", (decision_id,))
        if not row:
            raise DistillationStoreError("review decision was not stored")
        return {**self._decision_document(row), "eventId": event_id}

    def get_batch(self, batch_id: str, *, include_payload: bool = True) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM semantic_distillation_batches WHERE id=?", (batch_id,))
        if not row:
            return None
        payload = json_load(row["payload_json"], {})
        if _payload_digest(payload) != row["payload_digest"]:
            raise DistillationStoreError("stored distillation batch digest mismatch")
        candidate_audit = payload.get("validation", {}).get("candidateAudit")
        provider_candidate_count = len(
            payload.get("inputs", {}).get("providerResult", {}).get("candidates", [])
        )
        result = {
            "schemaVersion": APPEND_VERSION,
            "batchId": row["id"],
            "projectId": row["project_id"],
            "manuscriptVersionId": row["manuscript_version_id"],
            "hierarchyUnitId": row["hierarchy_unit_id"],
            "requestId": row["request_id"],
            "providerCandidateCount": provider_candidate_count,
            "candidateCount": row["candidate_count"],
            "quarantinedCandidateCount": (
                candidate_audit["quarantinedCandidateCount"] if candidate_audit else 0
            ),
            "candidateAudit": candidate_audit,
            "provider": {"id": row["provider_id"], "version": row["provider_version"]},
            "model": {"id": row["model_id"], "version": row["model_version"]},
            "adapter": {"id": row["adapter_id"], "version": row["adapter_version"]},
            "promptTemplate": {"id": row["prompt_id"], "version": row["prompt_version"]},
            "payloadDigest": row["payload_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "candidateLayer": "review-only",
            "canonLayer": "unchanged",
            "canonMutationPerformed": False,
        }
        if include_payload:
            result["batch"] = payload
        return result

    def get_incremental_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT * FROM semantic_distillation_incremental_runs WHERE id=?",
            (run_id,),
        )
        if not row:
            return None
        plan = json_load(row["plan_json"], {})
        run = json_load(row["payload_json"], {})
        try:
            plan = validate_sealed_digest(plan, "planDigest")
            run = validate_sealed_digest(run, "runDigest")
        except Exception as error:
            raise DistillationStoreError("stored incremental distillation digest mismatch") from error
        if (
            row["plan_id"] != plan.get("planId")
            or row["plan_digest"] != plan.get("planDigest")
            or row["payload_digest"] != run.get("runDigest")
            or row["project_id"] != run.get("projectId")
            or row["base_manuscript_version_id"] != run.get("baseManuscriptVersionId")
            or row["target_manuscript_version_id"] != run.get("targetManuscriptVersionId")
            or row["reused_unit_count"] != run.get("summary", {}).get("reusedUnitCount")
            or row["recomputed_unit_count"] != run.get("summary", {}).get("recomputedUnitCount")
        ):
            raise DistillationStoreError("stored incremental distillation columns drifted")
        return {
            "runId": run_id,
            "plan": plan,
            "run": run,
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
            "candidateLayer": "append-only-current-version-revisions",
            "canonLayer": "unchanged",
            "acceptedHeadMutationPerformed": False,
        }

    def replay_incremental_run(self, run_id: str) -> dict[str, Any]:
        stored = self.get_incremental_run(run_id)
        if not stored:
            raise KeyError(run_id)
        batches: list[dict[str, Any]] = []
        for outcome in stored["run"]["units"]:
            target = self.get_batch(outcome["batchId"], include_payload=True)
            if not target:
                raise DistillationStoreError("incremental target batch is missing")
            batches.append(target["batch"])
        replay = self.append_incremental_run(
            stored["plan"],
            stored["run"],
            batches,
            stored["actorId"],
        )
        if replay.get("idempotentReplay") is not True:
            raise DistillationStoreError("incremental replay unexpectedly performed a write")
        return {
            "schemaVersion": INCREMENTAL_REPLAY_VERSION,
            "valid": True,
            "writePerformed": False,
            "runId": run_id,
            "runDigest": stored["run"]["runDigest"],
            "planId": stored["plan"]["planId"],
            "planDigest": stored["plan"]["planDigest"],
            "reusedUnitCount": stored["run"]["summary"]["reusedUnitCount"],
            "recomputedUnitCount": stored["run"]["summary"]["recomputedUnitCount"],
            "providerInvocationCount": stored["run"]["summary"]["providerInvocationCount"],
            "candidateLayer": "append-only-current-version-revisions",
            "canonLayer": "unchanged",
            "acceptedHeadMutationPerformed": False,
        }

    def recover_incremental_runs(self, project_id: str) -> dict[str, Any]:
        rows = self.db.all(
            "SELECT id FROM semantic_distillation_incremental_runs WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        reused = 0
        recomputed = 0
        for row in rows:
            replay = self.replay_incremental_run(row["id"])
            reused += replay["reusedUnitCount"]
            recomputed += replay["recomputedUnitCount"]
        return {
            "schemaVersion": INCREMENTAL_RECOVERY_VERSION,
            "valid": True,
            "writePerformed": False,
            "projectId": project_id,
            "runCount": len(rows),
            "reusedUnitCount": reused,
            "recomputedUnitCount": recomputed,
            "candidateLayer": "append-only-current-version-revisions",
            "canonLayer": "unchanged",
            "acceptedHeadMutationPerformed": False,
        }

    def replay(self, batch_id: str) -> dict[str, Any]:
        stored = self.get_batch(batch_id, include_payload=True)
        if not stored:
            raise KeyError(batch_id)
        batch = stored["batch"]
        _, source = self._validate_database_binding(batch)
        return replay_distillation_batch(batch, source)

    def recover(self, project_id: str) -> dict[str, Any]:
        batches = self.db.all(
            "SELECT id,payload_json,payload_digest,candidate_count FROM semantic_distillation_batches WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        candidate_count = 0
        decision_count = 0
        for row in batches:
            payload = json_load(row["payload_json"], {})
            if _payload_digest(payload) != row["payload_digest"]:
                raise DistillationStoreError(f"distillation batch digest mismatch: {row['id']}")
            replay = self.replay(row["id"])
            if replay["candidateCount"] != row["candidate_count"]:
                raise DistillationStoreError(f"distillation candidate count mismatch: {row['id']}")
            candidates = self.db.all(
                "SELECT * FROM semantic_distillation_candidates WHERE batch_id=? ORDER BY revision_id",
                (row["id"],),
            )
            if len(candidates) != row["candidate_count"]:
                raise DistillationStoreError(f"distillation candidate projection mismatch: {row['id']}")
            candidate_count += len(candidates)
            for candidate in self._candidate_documents(candidates, True):
                history = candidate["review"].get("history", [])
                parent = None
                for decision in history:
                    if decision["supersedesDecisionId"] != parent:
                        raise DistillationStoreError("distillation review lineage is not linear")
                    parent = decision["decisionId"]
                decision_count += len(history)
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "valid": True,
            "batchCount": len(batches),
            "candidateCount": candidate_count,
            "reviewDecisionCount": decision_count,
            "repairAvailable": False,
            "writePerformed": False,
            "canonLayer": "unchanged",
        }
