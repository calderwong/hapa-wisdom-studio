from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping

from .db import Database
from .memory import MemoryIntegrityError, MemoryStore
from .memory_operations import MemoryOperations
from .m6_status import m6_status_document
from .providers import ProviderRegistry
from .wisdom_candidates import WisdomCandidateError, WisdomCandidateStore
from .wisdom_specialists import WisdomSpecialistWorkbench


@dataclass(frozen=True)
class MemorySurfaceResult:
    status: int
    document: dict[str, Any]


def _parts(path: str) -> list[str]:
    return [urllib.parse.unquote(item) for item in path.strip("/").split("/")]


def _closed_query(
    query: Mapping[str, list[str]], allowed: set[str], label: str
) -> dict[str, str]:
    unknown = sorted(set(query) - allowed)
    repeated = sorted(key for key, values in query.items() if len(values) != 1)
    if unknown or repeated:
        raise MemoryIntegrityError(
            "memory_surface_contract_invalid",
            f"{label} query is not closed",
            status=400,
        )
    return {key: values[0] for key, values in query.items()}


def _bounded_int(value: str, label: str, *, minimum: int, maximum: int) -> int:
    try:
        result = int(value)
    except ValueError as error:
        raise MemoryIntegrityError(
            "memory_surface_contract_invalid", f"{label} must be an integer", status=400
        ) from error
    if not minimum <= result <= maximum:
        raise MemoryIntegrityError(
            "memory_surface_contract_invalid",
            f"{label} must be between {minimum} and {maximum}",
            status=400,
        )
    return result


def handle_memory_get(
    db: Database,
    path: str,
    query: Mapping[str, list[str]],
) -> MemorySurfaceResult | None:
    parts = _parts(path)
    if parts[:2] == ["v1", "memory"]:
        store = MemoryStore(db)
        operations = MemoryOperations(db)
        if len(parts) == 3 and parts[2] in {
            "doctor", "audit", "export", "replay", "rebuild-verification",
            "rollback-verification", "experience-overview", "m6-status",
        }:
            _closed_query(query, set(), f"memory {parts[2]}")
            document = {
                "doctor": operations.doctor,
                "audit": operations.audit,
                "export": operations.export_manifest,
                "replay": store.replay,
                "rebuild-verification": operations.rebuild_verification,
                "rollback-verification": operations.rollback_verification,
                "experience-overview": operations.experience_overview,
                "m6-status": m6_status_document,
            }[parts[2]]()
            return MemorySurfaceResult(200, document)
        if len(parts) == 3 and parts[2] == "inspector-overview":
            values = _closed_query(query, {"projectId"}, "memory inspector overview")
            return MemorySurfaceResult(
                200, operations.inspector_overview(values.get("projectId"))
            )
        if len(parts) == 3 and parts[2] == "inheritance-lab":
            values = _closed_query(query, {"packetId"}, "memory inheritance lab")
            return MemorySurfaceResult(
                200, operations.inheritance_lab_overview(values.get("packetId"))
            )
        if len(parts) == 3 and parts[2] == "wisdom-specialists":
            values = _closed_query(
                query, {"projectId", "cardIds"}, "Wisdom specialist overview"
            )
            card_ids = None
            if "cardIds" in values:
                card_ids = [item for item in values["cardIds"].split(",") if item]
            return MemorySurfaceResult(
                200,
                WisdomSpecialistWorkbench(db).overview(
                    values.get("projectId"), card_ids
                ),
            )
        if len(parts) == 3 and parts[2] == "inspector-annotations":
            values = _closed_query(
                query, {"targetType", "targetId", "limit"},
                "memory inspector annotation list",
            )
            return MemorySurfaceResult(
                200,
                store.inspector_annotations(
                    target_type=values.get("targetType"),
                    target_id=values.get("targetId"),
                    limit=_bounded_int(
                        values.get("limit", "200"), "limit", minimum=1, maximum=2_000
                    ),
                ),
            )
        if len(parts) == 4 and parts[2] == "imports":
            _closed_query(query, set(), "memory import coverage")
            return MemorySurfaceResult(200, store.coverage(parts[3]))
        if len(parts) == 5 and parts[2] == "imports" and parts[4] == "occurrences":
            values = _closed_query(query, {"offset", "limit"}, "memory import occurrence list")
            return MemorySurfaceResult(
                200,
                store.import_occurrences(
                    parts[3],
                    offset=_bounded_int(values.get("offset", "0"), "offset", minimum=0, maximum=10_000_000),
                    limit=_bounded_int(values.get("limit", "100"), "limit", minimum=1, maximum=500),
                ),
            )
        if len(parts) == 4 and parts[2] == "occurrences":
            _closed_query(query, set(), "memory occurrence")
            return MemorySurfaceResult(200, store.occurrence(parts[3]))
        if len(parts) == 5 and parts[2] == "occurrences" and parts[4] == "representations":
            _closed_query(query, set(), "memory occurrence representations")
            return MemorySurfaceResult(200, store.representations(parts[3]))
        if len(parts) == 4 and parts[2] == "conversations":
            values = _closed_query(query, {"offset", "limit"}, "memory occurrence list")
            return MemorySurfaceResult(
                200,
                store.occurrences(
                    parts[3],
                    offset=_bounded_int(values.get("offset", "0"), "offset", minimum=0, maximum=10_000_000),
                    limit=_bounded_int(values.get("limit", "100"), "limit", minimum=1, maximum=2_000),
                ),
            )
        if len(parts) == 3 and parts[2] == "query":
            values = _closed_query(query, {"q", "limit"}, "memory query")
            if not values.get("q"):
                raise MemoryIntegrityError(
                    "memory_surface_contract_invalid", "memory query requires q", status=400
                )
            return MemorySurfaceResult(
                200,
                store.query(
                    values["q"],
                    limit=_bounded_int(values.get("limit", "20"), "limit", minimum=1, maximum=200),
                ),
            )
        readers = {
            "reconciliations": store.assertion_reconciliation,
            "artifacts": store.artifact,
            "rgb-qualifications": store.role_qualification,
            "states": store.structured_state,
            "compactions": store.compaction_node,
            "inheritance-packets": store.inheritance_packet,
            "recollections": store.generated_recollection,
            "inspector-annotations": store.inspector_annotation,
        }
        if len(parts) == 4 and parts[2] in readers:
            _closed_query(query, set(), f"memory {parts[2]} inspection")
            return MemorySurfaceResult(200, readers[parts[2]](parts[3]))
        raise MemoryIntegrityError(
            "memory_surface_route_unknown", "memory read route does not exist", status=404
        )
    if parts[:2] == ["v1", "wisdom-candidates"]:
        candidates = WisdomCandidateStore(db)
        if len(parts) == 2:
            values = _closed_query(query, {"cardId", "limit"}, "Wisdom candidate list")
            limit = _bounded_int(values.get("limit", "200"), "limit", minimum=1, maximum=2_000)
            return MemorySurfaceResult(
                200,
                {"items": candidates.list(source_card_id=values.get("cardId"), limit=limit)},
            )
        if len(parts) == 3:
            _closed_query(query, set(), "Wisdom candidate inspection")
            document = candidates.get(parts[2])
            if document is None:
                raise WisdomCandidateError(
                    "wisdom_candidate_unknown", "candidate is unavailable", status=404
                )
            return MemorySurfaceResult(200, document)
        if len(parts) == 4 and parts[3] == "replay":
            _closed_query(query, set(), "Wisdom candidate replay")
            return MemorySurfaceResult(200, candidates.replay(parts[2]))
        raise WisdomCandidateError(
            "wisdom_candidate_route_unknown", "Wisdom candidate read route does not exist", status=404
        )
    return None


def handle_memory_post(
    db: Database,
    providers: ProviderRegistry,
    path: str,
    query: Mapping[str, list[str]],
    body: Mapping[str, Any],
    *,
    actor_id: str,
) -> MemorySurfaceResult | None:
    parts = _parts(path)
    if parts[:2] == ["v1", "memory"]:
        _closed_query(query, set(), "memory mutation")
        store = MemoryStore(db)
        operations = MemoryOperations(db)
        if len(parts) == 3 and parts[2] == "export-verifications":
            if set(body) != {"manifest"}:
                raise MemoryIntegrityError(
                    "memory_surface_contract_invalid",
                    "export verification requires exactly manifest",
                    status=400,
                )
            return MemorySurfaceResult(200, operations.verify_export(body["manifest"]))
        operations_map = {
            "capsules": store.create_capsule,
            "reconciliations": store.reconcile_assertions,
            "artifacts": store.append_artifact,
            "rgb-qualifications": lambda value: store.qualify_rgb(value, providers),
            "states": store.compile_structured_state,
            "compactions": store.compile_compaction_node,
            "compaction-invalidations": store.invalidate_compaction,
            "compaction-expansions": store.expand_compaction,
            "compaction-evaluations": store.evaluate_compaction_retrieval,
            "inheritance-packets": lambda value: store.compile_inheritance_packet(value, providers),
            "recollections": lambda value: store.generate_recollection(value, providers),
            "context-packets": store.compile_orientation_packet,
            "inspector-annotations": lambda value: store.append_inspector_annotation(
                value, actor_id=actor_id
            ),
        }
        if len(parts) == 3 and parts[2] in operations_map:
            return MemorySurfaceResult(201, operations_map[parts[2]](body))
        raise MemoryIntegrityError(
            "memory_surface_route_unknown", "memory mutation route does not exist", status=404
        )
    if parts[:2] == ["v1", "wisdom-candidates"]:
        _closed_query(query, set(), "Wisdom candidate mutation")
        candidates = WisdomCandidateStore(db)
        if len(parts) == 2:
            return MemorySurfaceResult(201, candidates.propose(body))
        if len(parts) == 4 and parts[3] == "decision":
            if body.get("candidateId") != parts[2]:
                raise WisdomCandidateError(
                    "wisdom_candidate_input_invalid", "candidate route and body IDs differ", status=400
                )
            request = dict(body)
            request["actorId"] = actor_id
            return MemorySurfaceResult(201, candidates.decide(request))
        raise WisdomCandidateError(
            "wisdom_candidate_route_unknown", "Wisdom candidate mutation route does not exist", status=404
        )
    return None


__all__ = ["MemorySurfaceResult", "handle_memory_get", "handle_memory_post"]
