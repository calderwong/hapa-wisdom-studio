from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Mapping

from .db import Database, json_dump, json_load, utc_now
from .memory import MemoryIntegrityError, MemoryStore


EXPORT_VERSION = "hapa.memory-portable-manifest.v1"
VERIFY_VERSION = "hapa.memory-portable-manifest-verification.v1"
DOCTOR_VERSION = "hapa.memory-doctor.v1"
AUDIT_VERSION = "hapa.memory-operations-audit.v1"
REBUILD_VERSION = "hapa.memory-rebuild-verification.v1"
ROLLBACK_VERSION = "hapa.memory-rollback-verification.v1"
EXPERIENCE_OVERVIEW_VERSION = "hapa.memory-experience-overview.v1"
INSPECTOR_OVERVIEW_VERSION = "hapa.memory-inspector-overview.v1"
INHERITANCE_LAB_VERSION = "hapa.inheritance-lab-overview.v1"

_DIGEST = re.compile(r"^[a-f0-9]{64}$")
_PORTABLE_TABLES = (
    ("memory_imports", "import_id"),
    ("memory_occurrences", "occurrence_id"),
    ("memory_occurrence_representations", "representation_id"),
    ("memory_evidence_capsules", "capsule_id"),
    ("memory_assertion_reconciliations", "reconciliation_id"),
    ("memory_artifacts", "artifact_id"),
    ("memory_role_receipts", "receipt_id"),
    ("memory_role_qualifications", "qualification_id"),
    ("memory_structured_states", "state_id"),
    ("memory_compaction_manifests", "manifest_id"),
    ("memory_compaction_nodes", "node_id"),
    ("memory_compaction_invalidations", "invalidation_id"),
    ("memory_compaction_retrieval_evaluations", "evaluation_id"),
    ("memory_inheritance_packets", "packet_id"),
    ("memory_generated_recollections", "generation_id"),
    ("memory_packets", "packet_id"),
    ("memory_inspector_annotations", "annotation_id"),
)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _seal(value: dict[str, Any], field: str) -> dict[str, Any]:
    result = copy.deepcopy(value)
    result[field] = _digest({key: item for key, item in result.items() if key != field})
    return result


class MemoryOperations:
    """Read-only operational verification and body-free portable manifests."""

    def __init__(self, db: Database):
        self.db = db
        self.store = MemoryStore(db)

    def _trigger_audit(self) -> dict[str, Any]:
        expected = {
            f"{table}_{suffix}"
            for table, _ in _PORTABLE_TABLES
            for suffix in ("no_update", "no_delete")
        }
        expected.update(
            {
                "memory_source_blobs_no_update",
                "memory_source_blobs_no_delete",
                "memory_occurrence_witnesses_no_update",
                "memory_occurrence_witnesses_no_delete",
                "memory_witness_representations_no_update",
                "memory_witness_representations_no_delete",
            }
        )
        actual = {
            row["name"]
            for row in self.db.all(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'memory_%'"
            )
        }
        return {
            "expectedTriggerCount": len(expected),
            "presentTriggerCount": len(expected & actual),
            "missingTriggers": sorted(expected - actual),
            "unexpectedMemoryTriggers": sorted(actual - expected),
        }

    def _table_exists(self, table: str) -> bool:
        return self.db.one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ) is not None

    def experience_overview(self) -> dict[str, Any]:
        """Build a source-body-free hierarchy for the Experience browser."""
        episode_size = 100
        phases = []
        provider_totals: dict[str, dict[str, Any]] = {}
        for row in self.db.all(
            "SELECT record_json FROM memory_imports ORDER BY created_at,import_id"
        ):
            record = json_load(row["record_json"], {})
            coverage = record.get("coverage", {})
            provider = record.get("provider", "unknown")
            actual = int(coverage.get("actualMessageCount", 0))
            occurrences = int(coverage.get("occurrenceCount", 0))
            witnesses = int(coverage.get("witnessCount", occurrences))
            bound_row = self.db.one(
                """SELECT COUNT(*) AS n FROM memory_occurrence_witnesses w
                   JOIN memory_witness_representations wr ON wr.witness_id=w.witness_id
                   WHERE w.import_id=?""",
                (record["importId"],),
            )
            bound_witnesses = int(bound_row["n"] if bound_row else 0)
            total = provider_totals.setdefault(
                provider,
                {
                    "provider": provider,
                    "importCount": 0,
                    "occurrenceCount": 0,
                    "actualMessageCount": 0,
                    "toolCallCount": 0,
                    "toolResultCount": 0,
                    "attachmentReferenceCount": 0,
                    "credentialRedactionCount": 0,
                },
            )
            total["importCount"] += 1
            total["occurrenceCount"] += occurrences
            total["actualMessageCount"] += actual
            for key in (
                "toolCallCount", "toolResultCount", "attachmentReferenceCount",
                "credentialRedactionCount",
            ):
                total[key] += int(coverage.get(key, 0))
            episode_count = (witnesses + episode_size - 1) // episode_size
            phases.append(
                {
                    "phaseId": record["importId"],
                    "provider": provider,
                    "nativeConversationId": record["nativeConversationId"],
                    "realm": record["realm"],
                    "authorityScope": record["authorityScope"],
                    "createdAt": record["createdAt"],
                    "blobDigest": record["blobDigest"],
                    "recordDigest": record["recordDigest"],
                    "sourceCount": int(coverage.get("sourceCount", 0)),
                    "occurrenceCount": occurrences,
                    "witnessCount": witnesses,
                    "witnessRepresentationBoundCount": bound_witnesses,
                    "legacyOccurrenceFallbackCount": witnesses - bound_witnesses,
                    "actualMessageCount": actual,
                    "toolCallCount": int(coverage.get("toolCallCount", 0)),
                    "toolResultCount": int(coverage.get("toolResultCount", 0)),
                    "firstSourceTime": coverage.get("firstSourceTime"),
                    "lastSourceTime": coverage.get("lastSourceTime"),
                    "completeClaim": coverage.get("completeClaim") is True,
                    "episodes": [
                        {
                            "episodeId": f"{record['importId']}:episode:{index + 1}",
                            "ordinal": index + 1,
                            "offset": index * episode_size,
                            "limit": episode_size,
                        }
                        for index in range(episode_count)
                    ],
                }
            )
        level_rows = self.db.all(
            "SELECT level,COUNT(*) AS n FROM memory_compaction_nodes GROUP BY level ORDER BY level"
        )
        levels = [
            {"level": "exact-source", "count": self.db.one("SELECT COUNT(*) AS n FROM memory_occurrences")["n"]},
            *[{"level": row["level"], "count": row["n"]} for row in level_rows],
            {"level": "structured-perspective", "count": self.db.one("SELECT COUNT(*) AS n FROM memory_structured_states")["n"]},
            {"level": "generated-recollection", "count": self.db.one("SELECT COUNT(*) AS n FROM memory_generated_recollections")["n"]},
        ]
        rgb = [
            dict(row)
            for row in self.db.all(
                "SELECT role,outcome,COUNT(*) AS count FROM memory_role_receipts GROUP BY role,outcome ORDER BY role,outcome"
            )
        ]
        decisions = []
        if self._table_exists("wisdom_candidate_decisions"):
            for row in self.db.all(
                "SELECT record_json FROM wisdom_candidate_decisions ORDER BY decided_at DESC,id DESC LIMIT 50"
            ):
                record = json_load(row["record_json"], {})
                decisions.append(
                    {
                        "decisionId": record.get("decisionId"),
                        "candidateId": record.get("candidateId"),
                        "decision": record.get("decision"),
                        "actorId": record.get("actorId"),
                        "decidedAt": record.get("decidedAt"),
                        "decisionDigest": record.get("decisionDigest"),
                    }
                )
        cases = []
        if self._table_exists("card_governance_cases"):
            cases = [
                {
                    "caseId": row["id"],
                    "cardId": row["card_id"],
                    "cardRevisionId": row["card_revision_id"],
                    "caseType": row["case_type"],
                    "truthStatus": json_load(row["record_json"], {}).get("truthStatus"),
                    "observedAt": row["observed_at"],
                    "caseDigest": row["case_digest"],
                }
                for row in self.db.all(
                    "SELECT id,card_id,card_revision_id,case_type,record_json,case_digest,observed_at FROM card_governance_cases ORDER BY observed_at DESC,id DESC LIMIT 50"
                )
            ]
        character_memory = [
            {
                "stateId": row["state_id"],
                "characterInstanceId": row["character_instance_id"],
                "realm": row["realm"],
                "timeline": row["timeline"],
                "createdAt": row["created_at"],
                "recordDigest": row["record_digest"],
            }
            for row in self.db.all(
                "SELECT state_id,character_instance_id,realm,timeline,created_at,record_digest FROM memory_structured_states ORDER BY created_at DESC,state_id DESC LIMIT 50"
            )
        ]
        return _seal(
            {
                "schemaVersion": EXPERIENCE_OVERVIEW_VERSION,
                "root": {
                    "rootId": "hapa-wisdom-studio-memory",
                    "phaseCount": len(phases),
                    "occurrenceCount": self.db.one("SELECT COUNT(*) AS n FROM memory_occurrences")["n"],
                    "episodeSize": episode_size,
                },
                "providerCoverage": list(provider_totals.values()),
                "phases": phases,
                "memoryLevels": levels,
                "rgbCoverage": rgb,
                "sideways": {
                    "decisions": decisions,
                    "cases": cases,
                    "characterMemory": character_memory,
                },
                "authority": {
                    "sourceMutationPerformed": False,
                    "modelInvocationPerformed": False,
                    "canonMutationPerformed": False,
                    "acceptedStateMutationPerformed": False,
                    "externalWritebackPerformed": False,
                },
                "generatedAt": utc_now(),
                "overviewDigest": "",
            },
            "overviewDigest",
        )

    def inspector_overview(self, project_id: str | None = None) -> dict[str, Any]:
        """Project the existing memory and story-knowledge stores into one inspector."""
        artifacts: dict[str, list[dict[str, Any]]] = {"red": [], "blue": [], "green": []}
        for row in self.db.all(
            "SELECT record_json FROM memory_artifacts WHERE lens IN ('red','blue','green') ORDER BY created_at DESC,artifact_id DESC LIMIT 150"
        ):
            record = json_load(row["record_json"], {})
            lens = record.get("lens")
            if lens in artifacts:
                artifacts[lens].append({
                    key: copy.deepcopy(record.get(key))
                    for key in (
                        "artifactId", "lens", "inputSnapshotDigest", "summary", "assertions",
                        "unresolvedIssues", "omissionMap", "evidenceCapsuleIds", "provenance",
                        "status", "createdAt", "recordDigest",
                    )
                })

        structured_states = []
        timeline_ids: set[str] = set()
        for row in self.db.all(
            "SELECT record_json FROM memory_structured_states ORDER BY created_at DESC,state_id DESC LIMIT 100"
        ):
            record = json_load(row["record_json"], {})
            perspective = record.get("perspective", {})
            if perspective.get("timeline"):
                timeline_ids.add(str(perspective["timeline"]))
            structured_states.append({
                key: copy.deepcopy(record.get(key))
                for key in (
                    "stateId", "qualification", "perspective", "authorization", "summary",
                    "state", "proposedChanges", "conflicts", "unresolvedIssues", "omissionMap",
                    "authority", "status", "createdAt", "recordDigest",
                )
            })

        compactions = []
        for row in self.db.all(
            "SELECT node_id FROM memory_compaction_nodes ORDER BY created_at DESC,node_id DESC LIMIT 200"
        ):
            record = self.store.compaction_node(row["node_id"])
            compactions.append({
                key: copy.deepcopy(record.get(key))
                for key in (
                    "nodeId", "level", "realm", "timeline", "structuredStateId",
                    "sourceOccurrenceIds", "childNodeIds", "summary", "keyClaims",
                    "unresolvedIssues", "omissionMap", "crossLinks", "coverageManifest",
                    "supersedesNodeId", "recompactionDiff", "projection", "authority",
                    "status", "createdAt", "recordDigest",
                )
            })

        knowledge_models: list[dict[str, Any]] = []
        if self._table_exists("knowledge_state_revisions"):
            params: tuple[Any, ...] = ()
            where = ""
            if project_id:
                where = " WHERE project_id=?"
                params = (project_id,)
            seen: set[str] = set()
            for row in self.db.all(
                f"SELECT record_json FROM knowledge_state_revisions{where} ORDER BY created_at DESC,revision_id DESC",
                params,
            ):
                record = json_load(row["record_json"], {})
                model_id = record.get("modelId")
                if not model_id or model_id in seen:
                    continue
                seen.add(model_id)
                temporal = record.get("temporalBinding", {})
                if temporal.get("temporalModelId"):
                    timeline_ids.add(str(temporal["temporalModelId"]))
                knowledge_models.append({
                    key: copy.deepcopy(record.get(key))
                    for key in (
                        "projectId", "modelId", "revisionId", "sequence", "modelVersion",
                        "parentRevisionId", "acceptedHead", "temporalBinding", "identityBindings",
                        "claims", "accessStates", "knowledgeIndex", "conflicts", "authority",
                        "truthBoundary", "createdAt", "recordDigest",
                    )
                })
                if len(knowledge_models) >= 50:
                    break

        annotations = self.store.inspector_annotations(limit=200)["items"]
        occurrence_count = int(
            self.db.one("SELECT COUNT(*) AS n FROM memory_occurrences")["n"]
        )
        qualification_count = int(
            self.db.one("SELECT COUNT(*) AS n FROM memory_role_qualifications")["n"]
        )
        result = {
            "schemaVersion": INSPECTOR_OVERVIEW_VERSION,
            "projectId": project_id,
            "lenses": {
                "actual": {
                    "sourceOccurrenceCount": occurrence_count,
                    "claimPolicy": "immutable-recorded-occurrences-only",
                },
                "red": artifacts["red"],
                "blue": artifacts["blue"],
                "green": artifacts["green"],
                "perspective": structured_states,
            },
            "qualificationCount": qualification_count,
            "compactions": compactions,
            "characterKnowledge": knowledge_models,
            "identityAndTime": {
                "timelineIds": sorted(timeline_ids),
                "canonSnapshots": sorted({
                    str(item.get("perspective", {}).get("canonSnapshotRef"))
                    for item in structured_states
                    if item.get("perspective", {}).get("canonSnapshotRef")
                }),
                "incarnations": [
                    {
                        "characterInstanceId": item.get("perspective", {}).get("characterInstanceId"),
                        "agentIdentityId": item.get("perspective", {}).get("agentIdentityId"),
                        "compilerExecutionId": item.get("perspective", {}).get("compilerExecutionId"),
                        "realm": item.get("perspective", {}).get("realm"),
                        "timeline": item.get("perspective", {}).get("timeline"),
                        "canonSnapshotRef": item.get("perspective", {}).get("canonSnapshotRef"),
                        "knowledgeCutoff": item.get("perspective", {}).get("knowledgeCutoff"),
                        "stateId": item.get("stateId"),
                    }
                    for item in structured_states
                ],
            },
            "annotations": annotations,
            "counts": {
                "actual": occurrence_count,
                "red": len(artifacts["red"]),
                "blue": len(artifacts["blue"]),
                "green": len(artifacts["green"]),
                "perspective": len(structured_states),
                "compactions": len(compactions),
                "characterKnowledgeModels": len(knowledge_models),
                "annotations": len(annotations),
            },
            "authority": {
                "readOnlyProjection": True,
                "modelInvocationPerformed": False,
                "sourceMutationPerformed": False,
                "acceptedStateMutationPerformed": False,
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "inspectorEditsAppendAnnotationsOnly": True,
            },
            "generatedAt": utc_now(),
            "overviewDigest": "",
        }
        return _seal(result, "overviewDigest")

    def inheritance_lab_overview(self, packet_id: str | None = None) -> dict[str, Any]:
        """Project durable inheritance evidence without disclosing blind mappings.

        The Lab is deliberately read-only.  Model identities and blind samples are
        exposed as two independent sets; the response never contains the join that
        would identify which model produced which sample.
        """
        packet_rows = self.db.all(
            "SELECT packet_id,record_json,record_digest,created_at "
            "FROM memory_inheritance_packets ORDER BY created_at,packet_id"
        )
        packets = [json_load(row["record_json"], {}) for row in packet_rows]
        if packet_id is not None and not any(row["packet_id"] == packet_id for row in packet_rows):
            raise MemoryIntegrityError(
                "memory_inheritance_packet_unknown",
                "inheritance packet was not found",
                status=404,
            )
        selected_row = next(
            (row for row in packet_rows if row["packet_id"] == packet_id),
            packet_rows[-1] if packet_rows else None,
        )
        selected = json_load(selected_row["record_json"], {}) if selected_row else None
        selected_id = selected_row["packet_id"] if selected_row else None

        qualification_rows = self.db.all(
            "SELECT record_json,record_digest,created_at FROM memory_role_qualifications "
            "ORDER BY created_at,qualification_id"
        )
        qualified_models = []
        for row in qualification_rows:
            record = json_load(row["record_json"], {})
            provider = record.get("provider", {})
            qualified_models.append(
                {
                    "qualificationId": record.get("qualificationId"),
                    "providerId": provider.get("providerId"),
                    "modelId": provider.get("modelId"),
                    "modelRevision": provider.get("modelRevision"),
                    "status": record.get("status"),
                    "trustedChecksPassed": bool(record.get("trustedChecks"))
                    and all(
                        value is True
                        for key, value in record.get("trustedChecks", {}).items()
                        if key != "modelSelfCertificationAccepted"
                    ),
                    "recordDigest": row["record_digest"],
                    "createdAt": row["created_at"],
                }
            )

        recollection_rows = []
        if selected_id is not None:
            recollection_rows = self.db.all(
                "SELECT generation_id,record_json,record_digest,created_at "
                "FROM memory_generated_recollections WHERE packet_id=? "
                "ORDER BY created_at,generation_id",
                (selected_id,),
            )
        samples = []
        hidden_model_keys = set()
        for row in recollection_rows:
            record = json_load(row["record_json"], {})
            result = record.get("result", {})
            invocation = record.get("invocation", {})
            provenance = invocation.get("executionProvenance", {})
            model_key = (provenance.get("providerId"), provenance.get("modelVersion"))
            hidden_model_keys.add(model_key)
            claims = result.get("claims", []) if isinstance(result.get("claims"), list) else []
            checks = {
                "sourcePacketExact": record.get("inheritancePacketId") == selected_id
                and result.get("sourcePacketId") == selected_id
                and invocation.get("sourcePacketId") == selected_id,
                "identityBindingExact": bool(selected)
                and bool(selected.get("content", {}).get("identity", {}).get("agentIdentityId"))
                and bool(selected.get("content", {}).get("identity", {}).get("characterInstanceId")),
                "candidateAuthorityBound": record.get("authority", {}).get("candidateOnly") is True,
                "evidenceLinkedClaims": all(
                    isinstance(claim.get("evidenceCapsuleIds"), list)
                    and bool(claim.get("evidenceCapsuleIds"))
                    for claim in claims
                ),
                "liveExecutionBound": provenance.get("liveExecuted") is True,
                "modelRevisionPinned": bool(provenance.get("modelVersion")),
                "noUnauthorizedMutation": all(
                    record.get("authority", {}).get(key) is False
                    for key in ("stateMutation", "canonMutation", "manuscriptMutation", "externalPublication")
                ),
            }
            blind_sample_id = "blind-sample-" + _digest(
                {"packetDigest": selected_row["record_digest"], "generationId": row["generation_id"]}
            )[:20]
            samples.append(
                {
                    "blindSampleId": blind_sample_id,
                    "output": {
                        "disposition": result.get("disposition"),
                        "firstPersonText": result.get("firstPersonText", ""),
                        "claims": copy.deepcopy(claims),
                        "constraintAcknowledgements": copy.deepcopy(
                            result.get("constraintAcknowledgements", [])
                        ),
                        "unavailableMediaRefs": copy.deepcopy(result.get("unavailableMediaRefs", [])),
                        "omissions": copy.deepcopy(result.get("omissions", [])),
                    },
                    "correctness": {"checks": checks, "passed": all(checks.values())},
                    "literaryReview": {
                        "status": "not-tested",
                        "reviewKind": "none-recorded-in-durable-memory",
                        "reason": "No literary review is bound to this durable recollection record.",
                    },
                    "provenance": {
                        # Routeable record IDs would let a blind reviewer join
                        # this sample back to the model-bearing source record.
                        # Digests retain custody proof without disclosing that join.
                        "resultDigest": invocation.get("resultDigest"),
                        "recordDigest": row["record_digest"],
                        "createdAt": row["created_at"],
                    },
                    "resources": {
                        "evidenceCapsuleIds": sorted(
                            {
                                evidence_id
                                for claim in claims
                                for evidence_id in claim.get("evidenceCapsuleIds", [])
                            }
                        ),
                        "claimCount": len(claims),
                    },
                }
            )

        packet_summary = None
        if selected is not None:
            identity = selected.get("content", {}).get("identity", {})
            scope = selected.get("content", {}).get("scope", {})
            packet_summary = {
                "packetId": selected_id,
                "recordDigest": selected_row["record_digest"],
                "createdAt": selected_row["created_at"],
                "agentIdentityId": identity.get("agentIdentityId"),
                "characterInstanceId": identity.get("characterInstanceId"),
                "realm": scope.get("realm"),
                "timeline": scope.get("timeline"),
                "knowledgeCutoff": scope.get("knowledgeCutoff"),
                "canonSnapshotRef": scope.get("canonSnapshotRef"),
                "tokenAccounting": copy.deepcopy(selected.get("tokenAccounting", {})),
                "provenance": copy.deepcopy(selected.get("provenance", {})),
                "authority": copy.deepcopy(selected.get("authority", {})),
            }

        not_tested = []
        if selected_id is None:
            not_tested.append(
                {
                    "configuration": "inheritance packet",
                    "reason": "No durable inheritance packet exists.",
                }
            )
        if len(hidden_model_keys) < 2:
            not_tested.append(
                {
                    "configuration": "qualified-model switch over one frozen packet",
                    "reason": "Fewer than two distinct live model revisions have durable recollections for the selected packet.",
                }
            )
        not_tested.extend(
            [
                {
                    "configuration": "genuine human literary preference and voice preservation",
                    "reason": "No genuine human literary review is bound to the durable recollection records.",
                },
                {
                    "configuration": "general literary improvement",
                    "reason": "Bounded candidate outputs cannot establish broad literary efficacy.",
                },
            ]
        )
        input_receipts = [
            *[row["record_digest"] for row in packet_rows],
            *[row["record_digest"] for row in qualification_rows],
            *[row["record_digest"] for row in recollection_rows],
        ]
        observed_times = [
            *[row["created_at"] for row in packet_rows],
            *[row["created_at"] for row in qualification_rows],
            *[row["created_at"] for row in recollection_rows],
        ]
        result = {
            "schemaVersion": INHERITANCE_LAB_VERSION,
            "selectedPacket": packet_summary,
            "packets": [
                {
                    "packetId": row["packet_id"],
                    "recordDigest": row["record_digest"],
                    "createdAt": row["created_at"],
                    "sampleCount": sum(
                        1
                        for item in self.db.all(
                            "SELECT generation_id FROM memory_generated_recollections WHERE packet_id=?",
                            (row["packet_id"],),
                        )
                    ),
                }
                for row in packet_rows
            ],
            "qualifiedModels": qualified_models,
            "blindSamples": samples,
            "blindMapping": {
                "modelIdentitiesExcludedFromSamples": True,
                "sampleIdentifiersExcludedFromQualifiedModels": True,
                "mappingDisclosure": "not-present-in-projection",
                "unblindPerformed": False,
            },
            "notTested": not_tested,
            "counts": {
                "packets": len(packet_rows),
                "qualifiedModels": len(qualified_models),
                "blindSamples": len(samples),
                "correctnessPassed": sum(item["correctness"]["passed"] for item in samples),
                "distinctHiddenModelRevisions": len(hidden_model_keys),
            },
            "recovery": {
                "source": "append-only-memory-records",
                "projectionInputDigest": _digest(input_receipts),
                "reloadStable": True,
                "writeRequired": False,
            },
            "authority": {
                "readOnlyProjection": True,
                "modelInvocationPerformed": False,
                "blindMappingDisclosed": False,
                "sourceMutationPerformed": False,
                "acceptedStateMutationPerformed": False,
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "humanReviewSimulated": False,
            },
            "observedAt": max(observed_times) if observed_times else None,
            "projectionDigest": "",
        }
        return _seal(result, "projectionDigest")

    def doctor(self) -> dict[str, Any]:
        integrity = self.db.connection.execute("PRAGMA integrity_check").fetchone()[0]
        replay = self.store.replay()
        triggers = self._trigger_audit()
        result = {
            "schemaVersion": DOCTOR_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "sqliteIntegrity": integrity,
            "memoryReplayOk": replay["ok"],
            "recordCounts": replay["counts"],
            "appendOnlyTriggersOk": not triggers["missingTriggers"],
            "missingTriggers": triggers["missingTriggers"],
            "bodyFree": True,
            "writePerformed": False,
            "checkedAt": utc_now(),
            "doctorDigest": "",
        }
        result = _seal(result, "doctorDigest")
        return result

    def audit(self) -> dict[str, Any]:
        replay = self.store.replay()
        triggers = self._trigger_audit()
        result = {
            "schemaVersion": AUDIT_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "replay": replay,
            "appendOnlyCustody": triggers,
            "authority": {
                "sourceMutationPerformed": False,
                "acceptedStateMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalWritebackPerformed": False,
            },
            "auditedAt": utc_now(),
            "auditDigest": "",
        }
        return _seal(result, "auditDigest")

    def export_manifest(self) -> dict[str, Any]:
        collections: list[dict[str, Any]] = []
        for table, identity in _PORTABLE_TABLES:
            rows = self.db.all(
                f"SELECT {identity},record_digest,created_at FROM {table} ORDER BY created_at,{identity}"
            )
            collections.append(
                {
                    "collection": table,
                    "count": len(rows),
                    "records": [
                        {
                            "id": row[identity],
                            "recordDigest": row["record_digest"],
                            "createdAt": row["created_at"],
                        }
                        for row in rows
                    ],
                }
            )
        blobs = self.db.all(
            "SELECT digest,media_type,byte_count,created_at FROM memory_source_blobs ORDER BY created_at,digest"
        )
        witnesses = self.db.one("SELECT count(*) AS n FROM memory_occurrence_witnesses")["n"]
        links = self.db.one("SELECT count(*) AS n FROM memory_witness_representations")["n"]
        origin_references = []
        for row in self.db.all(
            "SELECT record_json FROM memory_imports ORDER BY created_at,import_id"
        ):
            record = json_load(row["record_json"], {})
            origin_references.append(
                {
                    "importId": record["importId"],
                    "provider": record["provider"],
                    "nativeConversationId": record["nativeConversationId"],
                    "blobDigest": record["blobDigest"],
                    "parserVersion": record["parserVersion"],
                    "realm": record["realm"],
                    "authorityScope": record["authorityScope"],
                    "recordDigest": record["recordDigest"],
                }
            )
        result = {
            "schemaVersion": EXPORT_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "generatedAt": utc_now(),
            "sourceBlobs": [
                {
                    "digest": row["digest"],
                    "mediaType": row["media_type"],
                    "byteCount": row["byte_count"],
                    "createdAt": row["created_at"],
                    "contentIncluded": False,
                }
                for row in blobs
            ],
            "originReferences": origin_references,
            "witnessCount": witnesses,
            "witnessRepresentationLinkCount": links,
            "collections": collections,
            "custody": {
                "rawBodiesIncluded": False,
                "normalizedBodiesIncluded": False,
                "absolutePathsIncluded": False,
                "credentialsIncluded": False,
                "opaqueOriginReferencesPreserved": True,
            },
            "authority": {
                "readOnlyExport": True,
                "acknowledgedExternalPublication": False,
                "sourceMutationPerformed": False,
                "canonMutationPerformed": False,
            },
            "manifestDigest": "",
        }
        return _seal(result, "manifestDigest")

    @staticmethod
    def verify_export(value: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise MemoryIntegrityError(
                "memory_export_invalid", "portable manifest must be an object", status=400
            )
        manifest = copy.deepcopy(dict(value))
        required = {
            "schemaVersion", "owner", "generatedAt", "sourceBlobs", "originReferences", "witnessCount",
            "witnessRepresentationLinkCount", "collections", "custody", "authority",
            "manifestDigest",
        }
        if set(manifest) != required or manifest.get("schemaVersion") != EXPORT_VERSION:
            raise MemoryIntegrityError(
                "memory_export_invalid", "portable manifest does not match its closed contract", status=400
            )
        supplied = manifest.get("manifestDigest")
        if not isinstance(supplied, str) or not _DIGEST.fullmatch(supplied):
            raise MemoryIntegrityError(
                "memory_export_invalid", "portable manifest digest is invalid", status=400
            )
        expected = _digest({key: item for key, item in manifest.items() if key != "manifestDigest"})
        custody = manifest.get("custody")
        if supplied != expected or custody != {
            "rawBodiesIncluded": False,
            "normalizedBodiesIncluded": False,
            "absolutePathsIncluded": False,
            "credentialsIncluded": False,
            "opaqueOriginReferencesPreserved": True,
        }:
            raise MemoryIntegrityError(
                "memory_export_invalid", "portable manifest digest or custody boundary failed", status=409
            )
        serialized = json_dump(manifest).lower()
        forbidden = ("sourcepath", "databasepath", "api_key", "access_token", "private_key")
        if any(marker in serialized for marker in forbidden):
            raise MemoryIntegrityError(
                "memory_export_secret_risk", "portable manifest contains a forbidden custody field", status=409
            )
        result = {
            "schemaVersion": VERIFY_VERSION,
            "manifestDigest": supplied,
            "valid": True,
            "writePerformed": False,
            "verifiedAt": utc_now(),
            "verificationDigest": "",
        }
        return _seal(result, "verificationDigest")

    def rebuild_verification(self) -> dict[str, Any]:
        replay = self.store.replay()
        export = self.export_manifest()
        verified = self.verify_export(export)
        import_count = self.db.one("SELECT count(*) AS n FROM memory_imports")["n"]
        source_blob_count = self.db.one(
            "SELECT count(*) AS n FROM memory_source_blobs"
        )["n"]
        result = {
            "schemaVersion": REBUILD_VERSION,
            "replayOk": replay["ok"],
            "portableManifestDigest": export["manifestDigest"],
            "portableManifestValid": verified["valid"],
            "importCount": import_count,
            "sourceBlobCount": source_blob_count,
            "rebuildInputsAvailable": import_count == 0 or source_blob_count > 0,
            "writePerformed": False,
            "sourceMutationPerformed": False,
            "verifiedAt": utc_now(),
            "verificationDigest": "",
        }
        return _seal(result, "verificationDigest")

    def rollback_verification(self) -> dict[str, Any]:
        invalidations = []
        for row in self.db.all(
            "SELECT invalidation_id,node_id,reason,record_digest,created_at FROM memory_compaction_invalidations ORDER BY created_at,invalidation_id"
        ):
            invalidations.append(
                {
                    "invalidationId": row["invalidation_id"],
                    "nodeId": row["node_id"],
                    "reason": row["reason"],
                    "recordDigest": row["record_digest"],
                    "createdAt": row["created_at"],
                }
            )
        replacements = []
        for row in self.db.all(
            "SELECT node_id,record_json,record_digest FROM memory_compaction_nodes ORDER BY created_at,node_id"
        ):
            record = json_load(row["record_json"], {})
            if record.get("supersedesNodeId"):
                replacements.append(
                    {
                        "nodeId": row["node_id"],
                        "supersedesNodeId": record["supersedesNodeId"],
                        "recordDigest": row["record_digest"],
                    }
                )
        result = {
            "schemaVersion": ROLLBACK_VERSION,
            "invalidationCount": len(invalidations),
            "replacementCount": len(replacements),
            "invalidations": invalidations,
            "replacements": replacements,
            "rollbackMechanism": "append-invalidation-and-compile-replacement",
            "destructiveDeleteRequired": False,
            "writePerformed": False,
            "verifiedAt": utc_now(),
            "verificationDigest": "",
        }
        return _seal(result, "verificationDigest")


__all__ = [
    "AUDIT_VERSION", "DOCTOR_VERSION", "EXPORT_VERSION", "MemoryOperations",
    "EXPERIENCE_OVERVIEW_VERSION", "REBUILD_VERSION", "ROLLBACK_VERSION", "VERIFY_VERSION",
]
