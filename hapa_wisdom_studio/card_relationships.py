from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any, Iterable


RELATIONSHIP_SCHEMA_VERSION = "hapa.card-relationship-registry.v1"
RELATIONSHIP_RULE_VERSION = "hapa.wisdom-relationship-classification.v1"
RELATIONSHIP_CURATOR_ID = "codex-root"
RELATIONSHIP_REVIEWED_AT = "2026-07-13T06:00:00Z"
EXPECTED_CATALOG_SHA256 = "ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08"
EXPECTED_EDGE_SET_SHA256 = "d47383664374436eaeab35e70809df10178a3d995c2dea4d81e5c679088c236f"
RELATION_TYPES = (
    "requires",
    "recommended_precheck",
    "informs",
    "protects",
    "related",
    "reciprocal_system",
)

REQUIRES = frozenset(
    """
NAR-006>NAR-005 NAR-016>NAR-014 NAR-018>NAR-014 NAR-023>NAR-014
CHR-001>NAR-001 CHR-007>CHR-003 CHR-007>CHR-005 CHR-007>CHR-006 CHR-008>CHR-002
CHR-010>CHR-002 CHR-020>CHR-002 CHR-024>CHR-019 CHR-026>CHR-001
WLD-002>WLD-001 WLD-005>WLD-004 WLD-006>WLD-005 WLD-007>WLD-001 WLD-008>WLD-007
WLD-009>WLD-008 WLD-010>WLD-008 WLD-013>WLD-008 WLD-014>WLD-001 WLD-015>WLD-008
WLD-015>WLD-011 WLD-016>WLD-007 WLD-026>WLD-017 WLD-026>WLD-025 WLD-038>WLD-037
WLD-039>WLD-011 GEN-002>GEN-001 GEN-003>GEN-002 GEN-004>NAR-004 GEN-005>GEN-001
GEN-006>GEN-005 GEN-007>GEN-001 GEN-008>GEN-007 GEN-009>GEN-001 GEN-012>GEN-004
GEN-013>NAR-014 GEN-013>NAR-023 GEN-018>WLD-037 GEN-018>WLD-039 GEN-019>NAR-024
REV-003>NAR-001 REV-004>REV-002 REV-006>REV-004 REV-007>REV-006 REV-008>REV-001
REV-009>REV-008 REV-010>REV-008 REV-019>REV-018 REV-020>NAR-023 REV-020>NAR-027
REV-027>REV-026 REV-031>REV-009 REV-031>REV-029 REV-033>REV-032 REV-034>REV-030
""".split()
)

RECOMMENDED_PRECHECK = frozenset(
    """
NAR-003>NAR-002 NAR-008>NAR-007 NAR-010>NAR-009 NAR-012>NAR-007 CHR-003>CHR-002
CHR-012>CHR-019 WLD-013>WLD-010 GEN-007>GEN-004 REV-010>REV-009 REV-019>REV-026
""".split()
)

PROTECTS = frozenset(
    """
CHR-027>NAR-027 WLD-005>NAR-027 WLD-006>NAR-027 WLD-035>NAR-028 WLD-037>WLD-003
WLD-041>WLD-032 WLD-041>WLD-033 GEN-011>WLD-003 GEN-020>GEN-002 GEN-024>WLD-041
REV-005>GEN-004 REV-024>REV-023 REV-029>REV-023 REV-030>REV-016 REV-033>REV-016
REV-034>REV-001 REV-035>REV-023 REV-036>REV-003 REV-036>REV-030 REV-036>REV-032
""".split()
)

RELATED = frozenset(
    "NAR-005>NAR-003 NAR-021>GEN-016 CHR-011>CHR-002 CHR-019>NAR-009 GEN-021>NAR-017 GEN-022>NAR-013".split()
)

RATIONALE_CODES = {
    "requires": "required_input_or_pass_artifact",
    "recommended_precheck": "upstream_precheck_nonblocking",
    "informs": "interpretive_or_mechanism_context",
    "protects": "sentinel_protection_coupling",
    "related": "retrieval_learning_adjacency",
    "reciprocal_system": "coupled_activation_component",
}


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def classification_manifest_sha256() -> str:
    return _digest({
        "version": RELATIONSHIP_RULE_VERSION,
        "requires": sorted(REQUIRES),
        "recommendedPrecheck": sorted(RECOMMENDED_PRECHECK),
        "protects": sorted(PROTECTS),
        "related": sorted(RELATED),
        "default": "informs",
        "cyclicOverride": "reciprocal_system",
    })


def _split_dependencies(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip() and part.strip().lower() != "none"]


def _strongly_connected_components(nodes: Iterable[str], adjacency: dict[str, list[str]]) -> list[list[str]]:
    """Return deterministic Tarjan components sorted by their Card IDs."""

    index = 0
    stack: list[str] = []
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(adjacency.get(node, [])):
            if target not in indices:
                visit(target)
                lowlinks[node] = min(lowlinks[node], lowlinks[target])
            elif target in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[target])
        if lowlinks[node] == indices[node]:
            component: list[str] = []
            while True:
                item = stack.pop()
                on_stack.remove(item)
                component.append(item)
                if item == node:
                    break
            components.append(sorted(component))

    for node in sorted(set(nodes)):
        if node not in indices:
            visit(node)
    return sorted(components, key=lambda item: tuple(item))


def requires_dag_audit(nodes: Iterable[str], edges: Iterable[dict[str, Any]]) -> dict[str, Any]:
    node_set = set(nodes)
    adjacency: dict[str, list[str]] = {node: [] for node in node_set}
    indegree = {node: 0 for node in node_set}
    requires = [edge for edge in edges if edge.get("relation") == "requires"]
    for edge in requires:
        prerequisite = edge["targetCardId"]
        dependent = edge["sourceCardId"]
        adjacency.setdefault(prerequisite, []).append(dependent)
        indegree[dependent] = indegree.get(dependent, 0) + 1
        indegree.setdefault(prerequisite, 0)
    ready = sorted(node for node, degree in indegree.items() if degree == 0)
    emitted: list[str] = []
    depth = {node: 0 for node in node_set}
    while ready:
        node = ready.pop(0)
        emitted.append(node)
        for dependent in sorted(adjacency.get(node, [])):
            depth[dependent] = max(depth.get(dependent, 0), depth.get(node, 0) + 1)
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                ready.append(dependent)
                ready.sort()
    involved = {
        endpoint
        for edge in requires
        for endpoint in (edge["sourceCardId"], edge["targetCardId"])
    }
    return {
        "edgeCount": len(requires),
        "involvedCardCount": len(involved),
        "nodeCount": len(node_set),
        "emittedNodeCount": len(emitted),
        "acyclic": len(emitted) == len(node_set),
        "maximumDependencyDepth": max(depth.values(), default=0),
        "policy": "Only curator-classified requires edges may gate; all other relation types remain retrievable and nonblocking.",
    }


def classify_catalog_relationships(
    rows: list[dict[str, str]], catalog_sha256: str | None = None
) -> dict[str, Any]:
    """Apply the frozen, provenance-bearing v1 curation to source relationships.

    The CSV's ``Dependencies`` column is an untyped source assertion. This
    function preserves that fact separately from the curator classification and
    fails closed if the catalog or source-edge set changes.
    """

    if catalog_sha256 is not None and catalog_sha256 != EXPECTED_CATALOG_SHA256:
        raise ValueError(
            "Card relationship classification is pinned to catalog "
            f"{EXPECTED_CATALOG_SHA256}; received {catalog_sha256}"
        )

    card_ids = [(row.get("Card ID") or "").strip() for row in rows]
    known = {card_id for card_id in card_ids if card_id}
    adjacency: dict[str, list[str]] = {card_id: [] for card_id in known}
    raw_edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for source_ordinal, row in enumerate(rows, start=1):
        source_id = (row.get("Card ID") or "").strip()
        for target_ordinal, target_id in enumerate(_split_dependencies(row.get("Dependencies") or ""), start=1):
            key = (source_id, target_id)
            if key in seen:
                raise ValueError(f"duplicate Card relationship: {source_id} -> {target_id}")
            if not source_id or target_id not in known:
                raise ValueError(f"unknown Card relationship endpoint: {source_id} -> {target_id}")
            if source_id == target_id:
                raise ValueError(f"self-referential Card relationship: {source_id}")
            seen.add(key)
            adjacency[source_id].append(target_id)
            raw_edges.append({
                "sourceCardId": source_id,
                "targetCardId": target_id,
                "sourceOrdinal": source_ordinal,
                "targetOrdinal": target_ordinal,
            })

    edge_set_sha256 = _digest([[edge["sourceCardId"], edge["targetCardId"]] for edge in raw_edges])
    if edge_set_sha256 != EXPECTED_EDGE_SET_SHA256:
        raise ValueError(
            "Card relationship source-edge set drifted; append a reviewed classification version before import"
        )

    components = _strongly_connected_components(known, adjacency)
    cyclic = [component for component in components if len(component) > 1]
    component_ids = {
        card_id: f"scc-{index:03d}"
        for index, component in enumerate(cyclic, start=1)
        for card_id in component
    }
    component_members = {f"scc-{index:03d}": component for index, component in enumerate(cyclic, start=1)}

    names = {
        (row.get("Card ID") or "").strip(): (row.get("Card Name") or "").strip()
        for row in rows
    }
    manifest_sha256 = classification_manifest_sha256()
    edges: list[dict[str, Any]] = []
    for raw in raw_edges:
        source_id = raw["sourceCardId"]
        target_id = raw["targetCardId"]
        edge_key = f"{source_id}>{target_id}"
        source_component = component_ids.get(source_id)
        same_cyclic_component = source_component is not None and source_component == component_ids.get(target_id)
        if same_cyclic_component:
            relation = "reciprocal_system"
            cycle_disposition = "removed-from-hard-gate-dag"
            rationale = (
                f"{source_id} ({names[source_id]}) and {target_id} ({names[target_id]}) belong to reviewed "
                f"cyclic component {source_component}; preserve the source link as coupled system context, never a gate."
            )
        elif edge_key in REQUIRES:
            relation = "requires"
            cycle_disposition = "hard-gate-dag"
            rationale = (
                f"{source_id} ({names[source_id]}) uses {target_id} ({names[target_id]}) as a "
                "curator-designated required input or prior-pass artifact."
            )
        elif edge_key in RECOMMENDED_PRECHECK:
            relation = "recommended_precheck"
            cycle_disposition = "acyclic-non-gating"
            rationale = (
                f"Review {target_id} ({names[target_id]}) before {source_id} ({names[source_id]}) when relevant, "
                "but absence of that review must not block the active Card."
            )
        elif edge_key in PROTECTS:
            relation = "protects"
            cycle_disposition = "sentinel-non-gating"
            rationale = (
                f"Use {source_id} ({names[source_id]}) as a Sentinel check protecting the concern represented by "
                f"{target_id} ({names[target_id]}); record regressions without creating a prerequisite gate."
            )
        elif edge_key in RELATED:
            relation = "related"
            cycle_disposition = "retrieval-only"
            rationale = (
                f"Retrieve {source_id} ({names[source_id]}) with {target_id} ({names[target_id]}) for adjacent learning; "
                "the source does not support ordering or gating them."
            )
        else:
            relation = "informs"
            cycle_disposition = "interpretive-non-gating"
            rationale = (
                f"{target_id} ({names[target_id]}) supplies interpretive or mechanism context for "
                f"{source_id} ({names[source_id]}) without becoming a required pass."
            )
        edge = {
            "edgeId": f"cardrel-{source_id.lower()}-{target_id.lower()}",
            **raw,
            "relation": relation,
            "hardGate": relation == "requires",
            "sourceField": "Dependencies",
            "sourceTruth": "catalog-asserted-untyped-link",
            "sourceCatalogSha256": catalog_sha256 or EXPECTED_CATALOG_SHA256,
            "sourceEdgeSetSha256": edge_set_sha256,
            "classificationStatus": "curator-classified",
            "classificationVersion": RELATIONSHIP_RULE_VERSION,
            "classificationManifestSha256": manifest_sha256,
            "rationaleCode": RATIONALE_CODES[relation],
            "rationale": rationale,
            "curatorId": RELATIONSHIP_CURATOR_ID,
            "curator": {
                "actorId": RELATIONSHIP_CURATOR_ID,
                "role": "relationship-curator",
                "authority": "origin-custody-curation",
            },
            "curatorBasis": "explicit frozen v1 classification over the source link and graph audit",
            "truthStatus": "curator-classified",
            "reviewedAt": RELATIONSHIP_REVIEWED_AT,
            "cyclicComponentId": source_component if same_cyclic_component else None,
            "cyclicComponentSize": len(component_members[source_component]) if same_cyclic_component else 0,
            "cycleDisposition": cycle_disposition,
            "sentinelCardId": source_id if relation == "protects" else None,
        }
        edge["classificationDigest"] = _digest(edge)
        edges.append(edge)

    relation_counts = Counter(edge["relation"] for edge in edges)
    components_document = [
        {
            "componentId": component_id,
            "cardIds": members,
            "cardCount": len(members),
            "edgeCount": sum(
                1 for edge in edges
                if edge["sourceCardId"] in members and edge["targetCardId"] in members
            ),
            "reviewStatus": "reviewed",
            "disposition": "reciprocal_system",
            "curatorId": RELATIONSHIP_CURATOR_ID,
            "truthStatus": "curator-classified",
        }
        for component_id, members in component_members.items()
    ]
    return {
        "schemaVersion": RELATIONSHIP_SCHEMA_VERSION,
        "registryId": "hapa-wisdom-card-relationships",
        "classificationRuleVersion": RELATIONSHIP_RULE_VERSION,
        "classificationManifestSha256": manifest_sha256,
        "authority": {
            "sourceField": "Dependencies",
            "sourceSemantics": "untyped",
            "curatorId": RELATIONSHIP_CURATOR_ID,
            "truthStatus": "curator-classified",
            "classificationIsRecoveredSourceFact": False,
            "correctionPolicy": "append a new provenance-bearing classification/Card revision; never mutate prior revisions",
        },
        "sourceCatalogSha256": catalog_sha256 or EXPECTED_CATALOG_SHA256,
        "sourceEdgeSetSha256": edge_set_sha256,
        "relationshipTypes": list(RELATION_TYPES),
        "relationshipCount": len(edges),
        "relationCounts": {relation: relation_counts.get(relation, 0) for relation in RELATION_TYPES},
        "hardGateCount": sum(1 for edge in edges if edge["hardGate"]),
        "requiresDag": requires_dag_audit(known, edges),
        "cyclicComponentAudit": {
            "componentCount": len(components_document),
            "cardCount": sum(item["cardCount"] for item in components_document),
            "edgeCount": sum(item["edgeCount"] for item in components_document),
            "allReviewed": all(item["reviewStatus"] == "reviewed" for item in components_document),
            "sizeDistribution": dict(sorted(Counter(item["cardCount"] for item in components_document).items())),
            "components": components_document,
        },
        "items": edges,
    }


def edges_by_source(registry: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for edge in registry.get("items", []):
        result.setdefault(edge["sourceCardId"], []).append(edge)
    return result
