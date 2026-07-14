from __future__ import annotations

import copy
import hashlib
import heapq
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load
from .hierarchy import HierarchyStore


STORE_VERSION = "hapa-causality-graph-store/1.0.0"
REQUEST_SCHEMA_VERSION = "hapa.causality-graph-append-request.v1"
GRAPH_SCHEMA_VERSION = "hapa.causality-graph.v1"
SOURCE_SCHEMA_VERSION = "hapa.causality-source-binding.v1"
ANCHOR_REF_SCHEMA_VERSION = "hapa.causality-evidence-anchor-ref.v1"
SELECTION_SCHEMA_VERSION = "hapa.causality-selection-sync.v1"
NODE_SCHEMA_VERSION = "hapa.causality-node.v1"
EDGE_SCHEMA_VERSION = "hapa.causality-edge.v1"
REPLAY_SCHEMA_VERSION = "hapa.causality-graph-replay.v1"
RECOVERY_SCHEMA_VERSION = "hapa.causality-graph-recovery.v1"

MAX_NODES = 64
MAX_EDGES = 256
MAX_SOURCE_RECORDS = 256
MAX_ANCHORS_PER_ITEM = 32

NODE_TYPES = (
    "cause",
    "decision",
    "constraint",
    "consequence",
    "enabling-condition",
    "prevention",
    "event",
    "state",
)
EDGE_TYPES = (
    "causes",
    "decides",
    "constrains",
    "produces-consequence",
    "enables",
    "prevents",
    "and-then",
)
EDGE_STRENGTHS = ("strong", "qualified", "weak")
SUPPORT_STATUSES = ("supported", "conflicting", "unsupported", "adjacency-only")
ANCHOR_ROLES = ("support", "counterevidence", "context", "adjacency")
SOURCE_TYPES = (
    "semantic-assertion",
    "semantic-distillation-candidate",
    "explicit-sealed-graph-input",
)
SOURCE_REVIEW_STATUS = {
    "semantic-assertion": "validated-assertion-not-canon",
    "semantic-distillation-candidate": "validated-candidate-not-canon",
    "explicit-sealed-graph-input": "explicitly-sealed-not-canon",
}
SOURCE_TRUTH_STATUSES = (
    "source-derived",
    "provider-inference",
    "human-asserted",
    "canon-fact",
    "hypothesis",
    "supported",
    "conflicting",
    "insufficient-evidence",
)
NODE_TRUTH_STATUSES = (
    "source-supported",
    "candidate-supported",
    "candidate-conflicting",
    "candidate-insufficient-evidence",
    "human-explicit-hypothesis",
)
EDGE_TRUTH_STATUSES = (
    "source-supported",
    "candidate-supported",
    "conflicting",
    "unsupported-causal-hypothesis",
    "explicit-adjacency-only",
    "human-explicit-hypothesis",
)
PROPAGATION_SOURCE_NODE_TYPES = {
    "cause", "decision", "constraint", "enabling-condition", "prevention"
}

AUTHORITY = {
    "layer": "causal-analysis-candidate",
    "canonStatus": "not-canon",
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "promotionAllowed": False,
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_STABLE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]{1,199}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_FORBIDDEN_RAW_PROSE_KEYS = {
    "text", "quote", "excerpt", "content", "sourceText", "rawProse",
    "statement", "summary", "description", "rationale",
}


class CausalityGraphError(ValueError):
    """A causal graph input, lineage record, or ownership binding failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class StaleCausalityGraphError(CausalityGraphError):
    def __init__(self, message: str = "causality graph parent binding is stale"):
        super().__init__("causality_graph_stale_parent", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _without(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = _copy(dict(value))
    result.pop(field, None)
    return result


def _sealed_digest(value: Mapping[str, Any], field: str) -> str:
    return _digest_document(_without(value, field))


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _stable_key(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _STABLE_KEY_RE.fullmatch(value):
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be a lowercase path-safe semantic key without prose",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 100:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be an ISO-8601 timestamp",
            status=400,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must be an ISO-8601 timestamp",
            status=400,
        ) from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must include a timezone offset",
            status=400,
        )
    return value


def _nullable_identifier(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, label)


def _nullable_digest(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _digest(value, label)


def _unique_identifiers(value: Any, label: str, *, minimum: int = 1) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum or len(value) > 256:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            f"{label} must contain between {minimum} and 256 identifiers",
            status=400,
        )
    result = [_identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise CausalityGraphError(
            "causality_graph_duplicate_id",
            f"{label} contains duplicate identifiers",
            status=400,
        )
    return result


def _assert_no_raw_prose(value: Any, path: str = "graph") -> None:
    if isinstance(value, Mapping):
        forbidden = sorted(set(value) & _FORBIDDEN_RAW_PROSE_KEYS)
        if forbidden:
            raise CausalityGraphError(
                "causality_graph_raw_prose_forbidden",
                "Causality graph and event records may contain references and digests, not raw prose",
                status=400,
                details={"path": path, "forbiddenFields": forbidden},
            )
        for key, item in value.items():
            _assert_no_raw_prose(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_no_raw_prose(item, f"{path}[{index}]")


def _require_sorted(values: Sequence[str], label: str) -> None:
    if list(values) != sorted(values):
        raise CausalityGraphError(
            "causality_graph_noncanonical_order",
            f"{label} must use deterministic identifier order",
            status=400,
        )


def seal_source_record(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "sourceBindingId", "sourceType", "recordId",
            "revisionId", "recordDigest", "projectId", "manuscriptVersionId",
            "hierarchyUnitId", "reviewStatus", "truthStatus", "sealStatus",
            "sealedBy", "sealedAt",
        },
        "sourceRecord",
    )
    if item["schemaVersion"] != SOURCE_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "sourceRecord.schemaVersion is unsupported", status=400)
    for field in (
        "sourceBindingId", "recordId", "revisionId", "projectId",
        "manuscriptVersionId", "hierarchyUnitId", "sealedBy",
    ):
        _identifier(item[field], f"sourceRecord.{field}")
    _digest(item["recordDigest"], "sourceRecord.recordDigest")
    _timestamp(item["sealedAt"], "sourceRecord.sealedAt")
    source_type = item["sourceType"]
    if source_type not in SOURCE_TYPES:
        raise CausalityGraphError("causality_graph_input_invalid", "sourceRecord.sourceType is unsupported", status=400)
    if item["reviewStatus"] != SOURCE_REVIEW_STATUS[source_type]:
        raise CausalityGraphError("causality_graph_source_unsealed", "sourceRecord review status is not a sealed non-canon input", status=409)
    if item["truthStatus"] not in SOURCE_TRUTH_STATUSES:
        raise CausalityGraphError("causality_graph_input_invalid", "sourceRecord.truthStatus is unsupported", status=400)
    if item["sealStatus"] != "sealed":
        raise CausalityGraphError("causality_graph_source_unsealed", "sourceRecord must be sealed", status=409)
    item["bindingDigest"] = _digest_document(item)
    return item


def validate_source_record(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "sourceBindingId", "sourceType", "recordId",
            "revisionId", "recordDigest", "projectId", "manuscriptVersionId",
            "hierarchyUnitId", "reviewStatus", "truthStatus", "sealStatus",
            "sealedBy", "sealedAt", "bindingDigest",
        },
        "sourceRecord",
    )
    supplied = item.pop("bindingDigest")
    rebuilt = seal_source_record(item)
    if _digest(supplied, "sourceRecord.bindingDigest") != rebuilt["bindingDigest"]:
        raise CausalityGraphError("causality_graph_digest_drift", "sourceRecord binding digest drifted", status=409)
    return rebuilt


def seal_evidence_anchor_reference(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "anchorId", "anchorDigest", "anchorOrigin",
            "projectId", "manuscriptVersionId", "manuscriptDigest",
            "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitId", "unitDigest", "truthStatus", "role",
            "sealStatus", "sealedBy", "sealedAt",
        },
        "evidenceAnchor",
    )
    if item["schemaVersion"] != ANCHOR_REF_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "evidenceAnchor.schemaVersion is unsupported", status=400)
    for field in (
        "anchorId", "projectId", "manuscriptVersionId", "hierarchyManifestId",
        "hierarchyUnitId", "sealedBy",
    ):
        _identifier(item[field], f"evidenceAnchor.{field}")
    for field in ("anchorDigest", "manuscriptDigest", "hierarchyProjectionDigest", "unitDigest"):
        _digest(item[field], f"evidenceAnchor.{field}")
    _timestamp(item["sealedAt"], "evidenceAnchor.sealedAt")
    if item["anchorOrigin"] not in {"stored-evidence-anchor", "explicit-sealed-anchor-reference"}:
        raise CausalityGraphError("causality_graph_input_invalid", "evidenceAnchor.anchorOrigin is unsupported", status=400)
    if item["truthStatus"] != "source-text":
        raise CausalityGraphError("causality_graph_input_invalid", "evidenceAnchor.truthStatus must remain source-text", status=400)
    if item["role"] not in ANCHOR_ROLES:
        raise CausalityGraphError("causality_graph_input_invalid", "evidenceAnchor.role is unsupported", status=400)
    if item["sealStatus"] != "sealed":
        raise CausalityGraphError("causality_graph_anchor_unsealed", "evidenceAnchor must be sealed", status=409)
    item["anchorRefDigest"] = _digest_document(item)
    return item


def validate_evidence_anchor_reference(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "anchorId", "anchorDigest", "anchorOrigin",
            "projectId", "manuscriptVersionId", "manuscriptDigest",
            "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitId", "unitDigest", "truthStatus", "role",
            "sealStatus", "sealedBy", "sealedAt", "anchorRefDigest",
        },
        "evidenceAnchor",
    )
    supplied = item.pop("anchorRefDigest")
    rebuilt = seal_evidence_anchor_reference(item)
    if _digest(supplied, "evidenceAnchor.anchorRefDigest") != rebuilt["anchorRefDigest"]:
        raise CausalityGraphError("causality_graph_digest_drift", "evidenceAnchor reference digest drifted", status=409)
    return rebuilt


def seal_selection_sync(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "projectId", "manuscriptVersionId",
            "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitIds", "storyObjectIds",
        },
        "selectionSync",
    )
    if item["schemaVersion"] != SELECTION_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "selectionSync.schemaVersion is unsupported", status=400)
    for field in ("projectId", "manuscriptVersionId", "hierarchyManifestId"):
        _identifier(item[field], f"selectionSync.{field}")
    _digest(item["hierarchyProjectionDigest"], "selectionSync.hierarchyProjectionDigest")
    item["hierarchyUnitIds"] = sorted(_unique_identifiers(item["hierarchyUnitIds"], "selectionSync.hierarchyUnitIds"))
    item["storyObjectIds"] = sorted(_unique_identifiers(item["storyObjectIds"], "selectionSync.storyObjectIds"))
    item["selectionDigest"] = _digest_document(item)
    return item


def validate_selection_sync(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "projectId", "manuscriptVersionId",
            "hierarchyManifestId", "hierarchyProjectionDigest",
            "hierarchyUnitIds", "storyObjectIds", "selectionDigest",
        },
        "selectionSync",
    )
    supplied = item.pop("selectionDigest")
    rebuilt = seal_selection_sync(item)
    if _digest(supplied, "selectionSync.selectionDigest") != rebuilt["selectionDigest"]:
        raise CausalityGraphError("causality_graph_digest_drift", "selectionSync digest drifted", status=409)
    _require_sorted(rebuilt["hierarchyUnitIds"], "selectionSync.hierarchyUnitIds")
    _require_sorted(rebuilt["storyObjectIds"], "selectionSync.storyObjectIds")
    return rebuilt


def seal_causality_node(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "nodeId", "stableKey", "nodeType",
            "sourceBindingIds", "evidenceAnchors", "selectionSync", "truthStatus",
        },
        "node",
    )
    if item["schemaVersion"] != NODE_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "node.schemaVersion is unsupported", status=400)
    _identifier(item["nodeId"], "node.nodeId")
    _stable_key(item["stableKey"], "node.stableKey")
    if item["nodeType"] not in NODE_TYPES:
        raise CausalityGraphError("causality_graph_input_invalid", "node.nodeType is unsupported", status=400)
    if item["truthStatus"] not in NODE_TRUTH_STATUSES:
        raise CausalityGraphError("causality_graph_input_invalid", "node.truthStatus is unsupported", status=400)
    item["sourceBindingIds"] = sorted(_unique_identifiers(item["sourceBindingIds"], "node.sourceBindingIds"))
    if not isinstance(item["evidenceAnchors"], list) or not 1 <= len(item["evidenceAnchors"]) <= MAX_ANCHORS_PER_ITEM:
        raise CausalityGraphError("causality_graph_input_invalid", "node.evidenceAnchors must contain sealed references", status=400)
    anchors = [validate_evidence_anchor_reference(anchor) for anchor in item["evidenceAnchors"]]
    anchor_ids = [anchor["anchorId"] for anchor in anchors]
    if len(anchor_ids) != len(set(anchor_ids)):
        raise CausalityGraphError("causality_graph_duplicate_id", "node repeats an evidence anchor ID", status=400)
    item["evidenceAnchors"] = sorted(anchors, key=lambda anchor: anchor["anchorId"])
    item["selectionSync"] = validate_selection_sync(item["selectionSync"])
    item["nodeDigest"] = _digest_document(item)
    return item


def validate_causality_node(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "nodeId", "stableKey", "nodeType",
            "sourceBindingIds", "evidenceAnchors", "selectionSync", "truthStatus",
            "nodeDigest",
        },
        "node",
    )
    supplied = item.pop("nodeDigest")
    rebuilt = seal_causality_node(item)
    if _digest(supplied, "node.nodeDigest") != rebuilt["nodeDigest"]:
        raise CausalityGraphError("causality_graph_digest_drift", "node digest drifted", status=409)
    _require_sorted(rebuilt["sourceBindingIds"], "node.sourceBindingIds")
    _require_sorted([anchor["anchorId"] for anchor in rebuilt["evidenceAnchors"]], "node.evidenceAnchors")
    return rebuilt


def seal_causality_edge(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "edgeId", "stableKey", "sourceNodeId",
            "targetNodeId", "relationType", "strength", "supportStatus",
            "sourceBindingIds", "evidenceAnchors", "selectionSync", "truthStatus",
        },
        "edge",
    )
    if item["schemaVersion"] != EDGE_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.schemaVersion is unsupported", status=400)
    for field in ("edgeId", "sourceNodeId", "targetNodeId"):
        _identifier(item[field], f"edge.{field}")
    _stable_key(item["stableKey"], "edge.stableKey")
    if item["relationType"] not in EDGE_TYPES:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.relationType is unsupported", status=400)
    if item["strength"] not in EDGE_STRENGTHS:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.strength is unsupported", status=400)
    if item["supportStatus"] not in SUPPORT_STATUSES:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.supportStatus is unsupported", status=400)
    if item["truthStatus"] not in EDGE_TRUTH_STATUSES:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.truthStatus is unsupported", status=400)
    item["sourceBindingIds"] = sorted(_unique_identifiers(item["sourceBindingIds"], "edge.sourceBindingIds"))
    if not isinstance(item["evidenceAnchors"], list) or not 1 <= len(item["evidenceAnchors"]) <= MAX_ANCHORS_PER_ITEM:
        raise CausalityGraphError("causality_graph_input_invalid", "edge.evidenceAnchors must contain sealed references", status=400)
    anchors = [validate_evidence_anchor_reference(anchor) for anchor in item["evidenceAnchors"]]
    anchor_ids = [anchor["anchorId"] for anchor in anchors]
    if len(anchor_ids) != len(set(anchor_ids)):
        raise CausalityGraphError("causality_graph_duplicate_id", "edge repeats an evidence anchor ID", status=400)
    item["evidenceAnchors"] = sorted(anchors, key=lambda anchor: anchor["anchorId"])
    item["selectionSync"] = validate_selection_sync(item["selectionSync"])

    roles = {anchor["role"] for anchor in anchors}
    if item["relationType"] == "and-then":
        if (
            item["strength"] != "weak"
            or item["supportStatus"] != "adjacency-only"
            or item["truthStatus"] != "explicit-adjacency-only"
            or "adjacency" not in roles
        ):
            raise CausalityGraphError(
                "causality_graph_adjacency_misrepresented",
                "and-then must remain explicitly weak adjacency-only evidence",
                status=400,
            )
    elif item["supportStatus"] == "adjacency-only" or item["truthStatus"] == "explicit-adjacency-only":
        raise CausalityGraphError(
            "causality_graph_adjacency_misrepresented",
            "adjacency-only status is reserved for and-then edges",
            status=400,
        )
    if item["supportStatus"] == "supported" and "support" not in roles:
        raise CausalityGraphError("causality_graph_evidence_invalid", "supported edges require a support anchor", status=400)
    if item["supportStatus"] == "conflicting" and "counterevidence" not in roles:
        raise CausalityGraphError("causality_graph_evidence_invalid", "conflicting edges require a counterevidence anchor", status=400)
    if item["supportStatus"] == "unsupported" and item["truthStatus"] != "unsupported-causal-hypothesis":
        raise CausalityGraphError("causality_graph_evidence_invalid", "unsupported edges must remain unsupported hypotheses", status=400)
    item["edgeDigest"] = _digest_document(item)
    return item


def validate_causality_edge(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion", "edgeId", "stableKey", "sourceNodeId",
            "targetNodeId", "relationType", "strength", "supportStatus",
            "sourceBindingIds", "evidenceAnchors", "selectionSync", "truthStatus",
            "edgeDigest",
        },
        "edge",
    )
    supplied = item.pop("edgeDigest")
    rebuilt = seal_causality_edge(item)
    if _digest(supplied, "edge.edgeDigest") != rebuilt["edgeDigest"]:
        raise CausalityGraphError("causality_graph_digest_drift", "edge digest drifted", status=409)
    _require_sorted(rebuilt["sourceBindingIds"], "edge.sourceBindingIds")
    _require_sorted([anchor["anchorId"] for anchor in rebuilt["evidenceAnchors"]], "edge.evidenceAnchors")
    return rebuilt


def build_append_request(
    *,
    request_id: str,
    idempotency_key: str,
    graph_id: str,
    revision_id: str,
    project_id: str,
    manuscript_version_id: str,
    manuscript_digest: str,
    hierarchy_manifest_id: str,
    hierarchy_projection_digest: str,
    expected_parent_revision_id: str | None,
    expected_parent_record_digest: str | None,
    source_records: Sequence[Mapping[str, Any]],
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    actor_id: str,
    created_at: str,
    authority: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    request = {
        "schemaVersion": REQUEST_SCHEMA_VERSION,
        "requestId": request_id,
        "idempotencyKey": idempotency_key,
        "graphId": graph_id,
        "revisionId": revision_id,
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "hierarchyManifestId": hierarchy_manifest_id,
        "hierarchyProjectionDigest": hierarchy_projection_digest,
        "expectedParentRevisionId": expected_parent_revision_id,
        "expectedParentRecordDigest": expected_parent_record_digest,
        "sourceRecords": sorted(
            [validate_source_record(item) for item in source_records],
            key=lambda item: item["sourceBindingId"],
        ),
        "nodes": sorted(
            [validate_causality_node(item) for item in nodes],
            key=lambda item: item["nodeId"],
        ),
        "edges": sorted(
            [validate_causality_edge(item) for item in edges],
            key=lambda item: item["edgeId"],
        ),
        "authority": _copy(dict(authority or AUTHORITY)),
        "actorId": actor_id,
        "createdAt": created_at,
        "requestDigest": "",
    }
    request["requestDigest"] = _sealed_digest(request, "requestDigest")
    return validate_append_request(request)


def validate_append_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "requestId", "idempotencyKey", "graphId",
            "revisionId", "projectId", "manuscriptVersionId", "manuscriptDigest",
            "hierarchyManifestId", "hierarchyProjectionDigest",
            "expectedParentRevisionId", "expectedParentRecordDigest",
            "sourceRecords", "nodes", "edges", "authority", "actorId",
            "createdAt", "requestDigest",
        },
        "request",
    )
    _assert_no_raw_prose(request, "request")
    if request["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise CausalityGraphError("causality_graph_input_invalid", "request.schemaVersion is unsupported", status=400)
    for field in (
        "requestId", "idempotencyKey", "graphId", "revisionId", "projectId",
        "manuscriptVersionId", "hierarchyManifestId", "actorId",
    ):
        _identifier(request[field], f"request.{field}")
    for field in ("manuscriptDigest", "hierarchyProjectionDigest"):
        _digest(request[field], f"request.{field}")
    _nullable_identifier(request["expectedParentRevisionId"], "request.expectedParentRevisionId")
    _nullable_digest(request["expectedParentRecordDigest"], "request.expectedParentRecordDigest")
    if (request["expectedParentRevisionId"] is None) != (request["expectedParentRecordDigest"] is None):
        raise CausalityGraphError("causality_graph_input_invalid", "request parent ID and digest must both be null or both be present", status=400)
    _timestamp(request["createdAt"], "request.createdAt")
    authority = _closed(request["authority"], set(AUTHORITY), "request.authority")
    if authority != AUTHORITY:
        raise CausalityGraphError(
            "causality_graph_canon_promotion_forbidden",
            "Causality graph requests cannot promote canon or mutate the accepted manuscript head",
            status=403,
        )
    if not isinstance(request["sourceRecords"], list) or not 1 <= len(request["sourceRecords"]) <= MAX_SOURCE_RECORDS:
        raise CausalityGraphError("causality_graph_input_invalid", "request.sourceRecords is outside its bounded contract", status=400)
    if not isinstance(request["nodes"], list) or not 1 <= len(request["nodes"]) <= MAX_NODES:
        raise CausalityGraphError("causality_graph_input_invalid", "request.nodes is outside its bounded contract", status=400)
    if not isinstance(request["edges"], list) or len(request["edges"]) > MAX_EDGES:
        raise CausalityGraphError("causality_graph_input_invalid", "request.edges is outside its bounded contract", status=400)
    request["sourceRecords"] = [validate_source_record(item) for item in request["sourceRecords"]]
    request["nodes"] = [validate_causality_node(item) for item in request["nodes"]]
    request["edges"] = [validate_causality_edge(item) for item in request["edges"]]
    identities = (
        (request["sourceRecords"], "sourceBindingId", "request.sourceRecords"),
        (request["nodes"], "nodeId", "request.nodes"),
        (request["edges"], "edgeId", "request.edges"),
    )
    for items, key, label in identities:
        values = [item[key] for item in items]
        if len(values) != len(set(values)):
            raise CausalityGraphError("causality_graph_duplicate_id", f"{label} contains duplicate IDs", status=400)
        _require_sorted(values, label)
    expected_request_digest = _sealed_digest(request, "requestDigest")
    if _digest(request["requestDigest"], "request.requestDigest") != expected_request_digest:
        raise CausalityGraphError("causality_graph_digest_drift", "request digest drifted", status=409)
    return request


def _edge_problem(edge: Mapping[str, Any]) -> str | None:
    if edge["supportStatus"] == "unsupported":
        return "unsupported-causal-link"
    if edge["relationType"] == "and-then":
        return "weak-and-then-adjacency"
    if edge["strength"] == "weak":
        return "weak-evidence-link"
    if edge["supportStatus"] == "conflicting":
        return "conflicting-causal-link"
    return None


def _cycle_diagnostics(nodes: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    node_ids = sorted(node["nodeId"] for node in nodes)
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for edge in sorted(edges, key=lambda item: item["edgeId"]):
        adjacency[edge["sourceNodeId"]].append(edge["targetNodeId"])
    for targets in adjacency.values():
        targets.sort()

    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    components: list[list[str]] = []

    def visit(node_id: str) -> None:
        nonlocal index
        indices[node_id] = index
        lowlinks[node_id] = index
        index += 1
        stack.append(node_id)
        on_stack.add(node_id)
        for target_id in adjacency[node_id]:
            if target_id not in indices:
                visit(target_id)
                lowlinks[node_id] = min(lowlinks[node_id], lowlinks[target_id])
            elif target_id in on_stack:
                lowlinks[node_id] = min(lowlinks[node_id], indices[target_id])
        if lowlinks[node_id] == indices[node_id]:
            component: list[str] = []
            while stack:
                current = stack.pop()
                on_stack.remove(current)
                component.append(current)
                if current == node_id:
                    break
            components.append(sorted(component))

    for node_id in node_ids:
        if node_id not in indices:
            visit(node_id)

    result: list[dict[str, Any]] = []
    for component in sorted(components, key=lambda item: tuple(item)):
        members = set(component)
        internal = sorted(
            [
                edge for edge in edges
                if edge["sourceNodeId"] in members and edge["targetNodeId"] in members
            ],
            key=lambda item: item["edgeId"],
        )
        cyclic = len(component) > 1 or any(
            edge["sourceNodeId"] == edge["targetNodeId"] for edge in internal
        )
        if not cyclic:
            continue
        material = {
            "nodeIds": component,
            "edgeIds": [edge["edgeId"] for edge in internal],
            "relationTypes": sorted({edge["relationType"] for edge in internal}),
            "containsWeakAdjacency": any(edge["relationType"] == "and-then" for edge in internal),
            "truthStatus": "diagnostic-preserved-not-resolved",
        }
        record = {"cycleId": f"cgcycle-{_digest_document(material)[:24]}", **material}
        record["cycleDigest"] = _digest_document(record)
        result.append(record)
    return result


def _contradiction_diagnostics(edges: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for edge in edges:
        grouped[(edge["sourceNodeId"], edge["targetNodeId"])].append(edge)
        if edge["supportStatus"] == "conflicting":
            material = {
                "diagnosticType": "conflicting-support-status",
                "sourceNodeId": edge["sourceNodeId"],
                "targetNodeId": edge["targetNodeId"],
                "edgeIds": [edge["edgeId"]],
                "relationTypes": [edge["relationType"]],
                "truthStatus": "diagnostic-preserved-not-resolved",
            }
            record = {"contradictionId": f"cgcontra-{_digest_document(material)[:24]}", **material}
            record["contradictionDigest"] = _digest_document(record)
            records.append(record)

    prevention_conflicts = {"causes", "enables", "produces-consequence"}
    for (source_id, target_id), pair_edges in sorted(grouped.items()):
        relations = {edge["relationType"] for edge in pair_edges}
        if "prevents" not in relations or not (relations & prevention_conflicts):
            continue
        conflicting = sorted(
            [
                edge for edge in pair_edges
                if edge["relationType"] == "prevents" or edge["relationType"] in prevention_conflicts
            ],
            key=lambda item: item["edgeId"],
        )
        material = {
            "diagnosticType": "direct-relation-contradiction",
            "sourceNodeId": source_id,
            "targetNodeId": target_id,
            "edgeIds": [edge["edgeId"] for edge in conflicting],
            "relationTypes": sorted({edge["relationType"] for edge in conflicting}),
            "truthStatus": "diagnostic-preserved-not-resolved",
        }
        record = {"contradictionId": f"cgcontra-{_digest_document(material)[:24]}", **material}
        record["contradictionDigest"] = _digest_document(record)
        records.append(record)
    return sorted(records, key=lambda item: item["contradictionId"])


def _path_record(
    source_id: str,
    target_id: str,
    node_ids: tuple[str, ...],
    path_edges: tuple[Mapping[str, Any], ...],
) -> dict[str, Any]:
    first_problem = None
    for index, edge in enumerate(path_edges, start=1):
        code = _edge_problem(edge)
        if code:
            first_problem = {
                "edgeId": edge["edgeId"],
                "pathEdgeOrdinal": index,
                "diagnosticCode": code,
                "relationType": edge["relationType"],
                "strength": edge["strength"],
                "supportStatus": edge["supportStatus"],
            }
            break
    material = {
        "sourceNodeId": source_id,
        "targetNodeId": target_id,
        "nodeIds": list(node_ids),
        "edgeIds": [edge["edgeId"] for edge in path_edges],
        "relationTypes": [edge["relationType"] for edge in path_edges],
        "firstWeakOrUnsupported": first_problem,
    }
    record = {"pathId": f"cgpath-{_digest_document(material)[:24]}", **material}
    record["pathDigest"] = _digest_document(record)
    return record


def _propagation_paths(nodes: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    nodes_by_id = {node["nodeId"]: node for node in nodes}
    adjacency: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for edge in edges:
        adjacency[edge["sourceNodeId"]].append(edge)
    for source_id in adjacency:
        adjacency[source_id].sort(key=lambda item: item["edgeId"])

    paths: list[dict[str, Any]] = []
    source_ids = sorted(
        node["nodeId"] for node in nodes if node["nodeType"] in PROPAGATION_SOURCE_NODE_TYPES
    )
    for source_id in source_ids:
        frontier: list[tuple[int, int, tuple[str, ...], tuple[str, ...], str, tuple[Mapping[str, Any], ...]]] = []
        heapq.heappush(frontier, (0, 0, tuple(), (source_id,), source_id, tuple()))
        best: dict[str, tuple[int, int, tuple[str, ...]]] = {}
        while frontier:
            problem_count, length, edge_ids, node_path, current, path_edges = heapq.heappop(frontier)
            cost = (problem_count, length, edge_ids)
            if current in best and best[current] <= cost:
                continue
            best[current] = cost
            if current != source_id:
                paths.append(_path_record(source_id, current, node_path, path_edges))
            for edge in adjacency.get(current, []):
                target = edge["targetNodeId"]
                if target not in nodes_by_id or target in node_path:
                    continue
                problem = 1 if _edge_problem(edge) else 0
                heapq.heappush(
                    frontier,
                    (
                        problem_count + problem,
                        length + 1,
                        edge_ids + (edge["edgeId"],),
                        node_path + (target,),
                        target,
                        path_edges + (edge,),
                    ),
                )
    return sorted(paths, key=lambda item: (item["sourceNodeId"], item["targetNodeId"], item["pathId"]))


def compute_graph_diagnostics(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    cycles = _cycle_diagnostics(nodes, edges)
    contradictions = _contradiction_diagnostics(edges)
    paths = _propagation_paths(nodes, edges)
    first_problem = None
    for path in paths:
        if path["firstWeakOrUnsupported"]:
            first_problem = {"pathId": path["pathId"], **path["firstWeakOrUnsupported"]}
            break
    diagnostics = {
        "schemaVersion": "hapa.causality-graph-diagnostics.v1",
        "cycleCount": len(cycles),
        "cycles": cycles,
        "contradictionCount": len(contradictions),
        "contradictions": contradictions,
        "propagationPathCount": len(paths),
        "propagationPaths": paths,
        "firstWeakOrUnsupportedLink": first_problem,
        "pathSelectionPolicy": "fewest-weak-or-unsupported-then-shortest-then-edge-id",
        "diagnosticDisposition": "preserve-cycles-contradictions-and-gaps-no-silent-deletion",
        "diagnosticsDigest": "",
    }
    diagnostics["diagnosticsDigest"] = _sealed_digest(diagnostics, "diagnosticsDigest")
    return diagnostics


def _selection_index(nodes: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    items = [
        {
            "targetKind": kind,
            "targetId": item[f"{kind}Id"],
            "selectionSync": _copy(item["selectionSync"]),
        }
        for kind, collection in (("node", nodes), ("edge", edges))
        for item in collection
    ]
    items.sort(key=lambda item: (item["targetKind"], item["targetId"]))
    result = {
        "schemaVersion": "hapa.causality-selection-index.v1",
        "items": items,
        "indexDigest": "",
    }
    result["indexDigest"] = _sealed_digest(result, "indexDigest")
    return result


def _request_from_graph_record(record: Mapping[str, Any]) -> dict[str, Any]:
    request = record["request"]
    return {
        "schemaVersion": request["schemaVersion"],
        "requestId": request["requestId"],
        "idempotencyKey": request["idempotencyKey"],
        "graphId": record["graphId"],
        "revisionId": record["revisionId"],
        "projectId": record["projectId"],
        "manuscriptVersionId": record["manuscriptVersionId"],
        "manuscriptDigest": record["manuscriptDigest"],
        "hierarchyManifestId": record["hierarchyManifestId"],
        "hierarchyProjectionDigest": record["hierarchyProjectionDigest"],
        "expectedParentRevisionId": record["parentRevisionId"],
        "expectedParentRecordDigest": record["parentRecordDigest"],
        "sourceRecords": _copy(record["sourceRecords"]),
        "nodes": _copy(record["nodes"]),
        "edges": _copy(record["edges"]),
        "authority": _copy(record["authority"]),
        "actorId": record["actorId"],
        "createdAt": record["createdAt"],
        "requestDigest": request["requestDigest"],
    }


class CausalityGraphStore:
    """Immutable project/version causal graphs with deterministic diagnostics.

    Inputs are sealed references only. The store never reads lexical order to
    invent causation, never stores source prose, and never exposes a canon or
    accepted-head mutation path.
    """

    def __init__(self, db: Database):
        self.db = db
        self.hierarchies = HierarchyStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS causality_graphs (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              created_at TEXT NOT NULL,
              UNIQUE(project_id, manuscript_version_id, id)
            );
            CREATE INDEX IF NOT EXISTS idx_causality_graphs_project
              ON causality_graphs(project_id, manuscript_version_id, created_at);

            CREATE TABLE IF NOT EXISTS causality_graph_revisions (
              revision_id TEXT PRIMARY KEY,
              graph_id TEXT NOT NULL REFERENCES causality_graphs(id),
              sequence INTEGER NOT NULL CHECK(sequence > 0),
              parent_revision_id TEXT REFERENCES causality_graph_revisions(revision_id),
              parent_record_digest TEXT,
              project_id TEXT NOT NULL REFERENCES projects(id),
              manuscript_version_id TEXT NOT NULL REFERENCES manuscript_versions(id),
              manuscript_digest TEXT NOT NULL CHECK(length(manuscript_digest) = 64),
              hierarchy_manifest_id TEXT NOT NULL,
              hierarchy_projection_digest TEXT NOT NULL CHECK(length(hierarchy_projection_digest) = 64),
              request_id TEXT NOT NULL,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest) = 64),
              event_id TEXT NOT NULL REFERENCES events(id),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(graph_id, sequence),
              UNIQUE(graph_id, request_id),
              UNIQUE(graph_id, idempotency_key),
              UNIQUE(parent_revision_id)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_causality_graph_root
              ON causality_graph_revisions(graph_id) WHERE parent_revision_id IS NULL;
            CREATE INDEX IF NOT EXISTS idx_causality_graph_tail
              ON causality_graph_revisions(graph_id, sequence DESC);

            CREATE TRIGGER IF NOT EXISTS causality_graphs_no_update
            BEFORE UPDATE ON causality_graphs
            BEGIN SELECT RAISE(ABORT, 'causality graph identities are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS causality_graphs_no_delete
            BEFORE DELETE ON causality_graphs
            BEGIN SELECT RAISE(ABORT, 'causality graph identities are durable'); END;
            CREATE TRIGGER IF NOT EXISTS causality_graph_revisions_no_update
            BEFORE UPDATE ON causality_graph_revisions
            BEGIN SELECT RAISE(ABORT, 'causality graph revisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS causality_graph_revisions_no_delete
            BEFORE DELETE ON causality_graph_revisions
            BEGIN SELECT RAISE(ABORT, 'causality graph revisions are durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(connection: Any, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row is not None else None

    def _table_exists(self, table_name: str) -> bool:
        return bool(self.db.one("SELECT 1 AS present FROM sqlite_master WHERE type='table' AND name=?", (table_name,)))

    def _project_binding(self, request: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        project = self.db.one("SELECT * FROM projects WHERE id=?", (request["projectId"],))
        if not project:
            raise CausalityGraphError("causality_graph_project_unknown", "causality graph project does not exist", status=404)
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (request["manuscriptVersionId"], request["projectId"]),
        )
        if not version:
            raise CausalityGraphError("causality_graph_cross_project_reference", "manuscript version does not belong to the graph project")
        if version["content_digest"] != request["manuscriptDigest"]:
            raise CausalityGraphError("causality_graph_digest_drift", "manuscript digest is stale")
        hierarchy = self.hierarchies.inspect(request["projectId"], request["manuscriptVersionId"])
        if hierarchy["manifestId"] != request["hierarchyManifestId"]:
            raise CausalityGraphError("causality_graph_stale_hierarchy", "hierarchy manifest is stale")
        if hierarchy["projectionDigest"] != request["hierarchyProjectionDigest"]:
            raise CausalityGraphError("causality_graph_stale_hierarchy", "hierarchy projection is stale")
        return version, {unit["unitId"]: unit for unit in hierarchy["units"]}

    def _validate_source_binding(self, source: Mapping[str, Any], request: Mapping[str, Any], units: Mapping[str, Mapping[str, Any]]) -> None:
        if (
            source["projectId"] != request["projectId"]
            or source["manuscriptVersionId"] != request["manuscriptVersionId"]
        ):
            raise CausalityGraphError("causality_graph_cross_project_reference", "source record crosses the graph project or manuscript version")
        if source["hierarchyUnitId"] not in units:
            raise CausalityGraphError("causality_graph_stale_hierarchy", "source record hierarchy unit is not active")
        if source["sourceType"] == "semantic-assertion":
            row = self.db.one(
                """SELECT a.project_id,r.semantic_id,r.id,r.manuscript_version_id,
                          r.payload_digest,r.truth_status
                   FROM semantic_assertions a JOIN semantic_assertion_revisions r
                     ON r.semantic_id=a.id
                   WHERE a.id=? AND r.id=?""",
                (source["recordId"], source["revisionId"]),
            )
            if not row:
                raise CausalityGraphError("causality_graph_source_unsealed", "semantic assertion revision is not a stored immutable input")
            if (
                row["project_id"] != source["projectId"]
                or row["manuscript_version_id"] != source["manuscriptVersionId"]
                or row["payload_digest"] != source["recordDigest"]
                or row["truth_status"] != source["truthStatus"]
            ):
                raise CausalityGraphError("causality_graph_digest_drift", "semantic assertion binding drifted")
        elif source["sourceType"] == "semantic-distillation-candidate":
            row = self.db.one(
                """SELECT candidate_id,revision_id,project_id,manuscript_version_id,
                          hierarchy_unit_id,payload_digest,evidence_status
                   FROM semantic_distillation_candidates
                   WHERE candidate_id=? AND revision_id=?""",
                (source["recordId"], source["revisionId"]),
            )
            if not row:
                raise CausalityGraphError("causality_graph_source_unsealed", "semantic candidate revision is not a stored immutable input")
            if (
                row["project_id"] != source["projectId"]
                or row["manuscript_version_id"] != source["manuscriptVersionId"]
                or row["hierarchy_unit_id"] != source["hierarchyUnitId"]
                or row["payload_digest"] != source["recordDigest"]
                or row["evidence_status"] != source["truthStatus"]
            ):
                raise CausalityGraphError("causality_graph_digest_drift", "semantic candidate binding drifted")

    def _validate_anchor_binding(self, anchor: Mapping[str, Any], request: Mapping[str, Any], units: Mapping[str, Mapping[str, Any]]) -> None:
        if (
            anchor["projectId"] != request["projectId"]
            or anchor["manuscriptVersionId"] != request["manuscriptVersionId"]
            or anchor["manuscriptDigest"] != request["manuscriptDigest"]
            or anchor["hierarchyManifestId"] != request["hierarchyManifestId"]
            or anchor["hierarchyProjectionDigest"] != request["hierarchyProjectionDigest"]
        ):
            raise CausalityGraphError("causality_graph_cross_project_reference", "evidence anchor crosses the graph source binding")
        unit = units.get(anchor["hierarchyUnitId"])
        if not unit or unit["contentDigest"] != anchor["unitDigest"]:
            raise CausalityGraphError("causality_graph_stale_hierarchy", "evidence anchor hierarchy binding is stale")
        if anchor["anchorOrigin"] == "stored-evidence-anchor":
            if not self._table_exists("evidence_anchors"):
                raise CausalityGraphError("causality_graph_anchor_unsealed", "stored evidence-anchor registry is unavailable")
            row = self.db.one("SELECT * FROM evidence_anchors WHERE id=?", (anchor["anchorId"],))
            if not row:
                raise CausalityGraphError("causality_graph_anchor_unsealed", "stored evidence anchor does not exist")
            document = json_load(row["record_json"], None)
            if (
                not isinstance(document, dict)
                or document.get("recordDigest") != anchor["anchorDigest"]
                or _sealed_digest(document, "recordDigest") != anchor["anchorDigest"]
                or row["record_digest"] != anchor["anchorDigest"]
                or row["project_id"] != anchor["projectId"]
                or row["manuscript_version_id"] != anchor["manuscriptVersionId"]
                or row["manuscript_digest"] != anchor["manuscriptDigest"]
                or row["hierarchy_unit_id"] != anchor["hierarchyUnitId"]
                or row["unit_digest"] != anchor["unitDigest"]
                or (document.get("hierarchy") or {}).get("manifestId") != anchor["hierarchyManifestId"]
                or (document.get("hierarchy") or {}).get("projectionDigest") != anchor["hierarchyProjectionDigest"]
            ):
                raise CausalityGraphError("causality_graph_digest_drift", "stored evidence anchor binding drifted")

    def _validate_selection_binding(self, selection: Mapping[str, Any], request: Mapping[str, Any], units: Mapping[str, Mapping[str, Any]]) -> None:
        if (
            selection["projectId"] != request["projectId"]
            or selection["manuscriptVersionId"] != request["manuscriptVersionId"]
            or selection["hierarchyManifestId"] != request["hierarchyManifestId"]
            or selection["hierarchyProjectionDigest"] != request["hierarchyProjectionDigest"]
        ):
            raise CausalityGraphError("causality_graph_cross_project_reference", "selection sync crosses the graph source binding")
        unknown_units = sorted(set(selection["hierarchyUnitIds"]) - set(units))
        if unknown_units:
            raise CausalityGraphError("causality_graph_stale_hierarchy", "selection sync contains inactive hierarchy units", details={"hierarchyUnitIds": unknown_units})
        placeholders = ",".join("?" for _ in selection["storyObjectIds"])
        rows = self.db.all(
            f"SELECT id FROM story_objects WHERE project_id=? AND id IN ({placeholders})",
            (request["projectId"], *selection["storyObjectIds"]),
        )
        found = {row["id"] for row in rows}
        unknown_objects = sorted(set(selection["storyObjectIds"]) - found)
        if unknown_objects:
            raise CausalityGraphError("causality_graph_cross_project_reference", "selection sync contains unknown or cross-project story objects", details={"storyObjectIds": unknown_objects})

    def _validate_graph_bindings(self, request: Mapping[str, Any], units: Mapping[str, Mapping[str, Any]]) -> None:
        source_by_id = {item["sourceBindingId"]: item for item in request["sourceRecords"]}
        node_by_id = {item["nodeId"]: item for item in request["nodes"]}
        for source in request["sourceRecords"]:
            self._validate_source_binding(source, request, units)
        used_sources: set[str] = set()
        for kind, items in (("node", request["nodes"]), ("edge", request["edges"])):
            for item in items:
                self._validate_selection_binding(item["selectionSync"], request, units)
                unknown_sources = sorted(set(item["sourceBindingIds"]) - set(source_by_id))
                if unknown_sources:
                    raise CausalityGraphError("causality_graph_source_unsealed", f"{kind} references unknown sealed source records", details={"sourceBindingIds": unknown_sources})
                used_sources.update(item["sourceBindingIds"])
                for source_id in item["sourceBindingIds"]:
                    if source_by_id[source_id]["hierarchyUnitId"] not in item["selectionSync"]["hierarchyUnitIds"]:
                        raise CausalityGraphError("causality_graph_selection_invalid", f"{kind} selection does not include its source hierarchy unit")
                for anchor in item["evidenceAnchors"]:
                    self._validate_anchor_binding(anchor, request, units)
                    if anchor["hierarchyUnitId"] not in item["selectionSync"]["hierarchyUnitIds"]:
                        raise CausalityGraphError("causality_graph_selection_invalid", f"{kind} selection does not include its evidence-anchor unit")
        orphan_sources = sorted(set(source_by_id) - used_sources)
        if orphan_sources:
            raise CausalityGraphError("causality_graph_source_unsealed", "request contains unused source bindings", details={"sourceBindingIds": orphan_sources})

        for edge in request["edges"]:
            source_node = node_by_id.get(edge["sourceNodeId"])
            target_node = node_by_id.get(edge["targetNodeId"])
            if not source_node or not target_node:
                raise CausalityGraphError("causality_graph_endpoint_unknown", "edge endpoint does not exist in this graph", status=400)
            edge_units = set(edge["selectionSync"]["hierarchyUnitIds"])
            edge_objects = set(edge["selectionSync"]["storyObjectIds"])
            for endpoint in (source_node, target_node):
                if not edge_units.intersection(endpoint["selectionSync"]["hierarchyUnitIds"]):
                    raise CausalityGraphError("causality_graph_selection_invalid", "edge selection cannot map to both endpoint hierarchy units")
                if not edge_objects.intersection(endpoint["selectionSync"]["storyObjectIds"]):
                    raise CausalityGraphError("causality_graph_selection_invalid", "edge selection cannot map to both endpoint story objects")

    @staticmethod
    def _graph_record(request: Mapping[str, Any], sequence: int) -> dict[str, Any]:
        nodes = _copy(request["nodes"])
        edges = _copy(request["edges"])
        record = {
            "schemaVersion": GRAPH_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "graphId": request["graphId"],
            "revisionId": request["revisionId"],
            "sequence": sequence,
            "parentRevisionId": request["expectedParentRevisionId"],
            "parentRecordDigest": request["expectedParentRecordDigest"],
            "projectId": request["projectId"],
            "manuscriptVersionId": request["manuscriptVersionId"],
            "manuscriptDigest": request["manuscriptDigest"],
            "hierarchyManifestId": request["hierarchyManifestId"],
            "hierarchyProjectionDigest": request["hierarchyProjectionDigest"],
            "sourceRecords": _copy(request["sourceRecords"]),
            "nodes": nodes,
            "edges": edges,
            "selectionIndex": _selection_index(nodes, edges),
            "diagnostics": compute_graph_diagnostics(nodes, edges),
            "authority": _copy(AUTHORITY),
            "request": {
                "schemaVersion": request["schemaVersion"],
                "requestId": request["requestId"],
                "idempotencyKey": request["idempotencyKey"],
                "requestDigest": request["requestDigest"],
            },
            "actorId": request["actorId"],
            "createdAt": request["createdAt"],
            "recordDigest": "",
        }
        record["recordDigest"] = _sealed_digest(record, "recordDigest")
        return record

    def _stored_record(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        if not isinstance(record, dict) or record.get("schemaVersion") != GRAPH_SCHEMA_VERSION:
            raise CausalityGraphError("causality_graph_store_tampered", "stored graph revision is not a supported document")
        graph_fields = {
            "schemaVersion", "storeVersion", "graphId", "revisionId", "sequence",
            "parentRevisionId", "parentRecordDigest", "projectId", "manuscriptVersionId",
            "manuscriptDigest", "hierarchyManifestId", "hierarchyProjectionDigest",
            "sourceRecords", "nodes", "edges", "selectionIndex", "diagnostics",
            "authority", "request", "actorId", "createdAt", "recordDigest",
        }
        if set(record) != graph_fields:
            raise CausalityGraphError("causality_graph_store_tampered", "stored graph revision escaped its closed contract")
        try:
            request = validate_append_request(_request_from_graph_record(record))
            expected_record = self._graph_record(request, record["sequence"])
            calculated = _sealed_digest(record, "recordDigest")
        except (CausalityGraphError, KeyError, TypeError) as error:
            raise CausalityGraphError(
                "causality_graph_store_tampered",
                "stored graph revision contains invalid sealed material",
            ) from error
        if (
            record != expected_record
            or record.get("recordDigest") != calculated
            or row["record_digest"] != calculated
            or record.get("graphId") != row["graph_id"]
            or record.get("revisionId") != row["revision_id"]
            or record.get("sequence") != row["sequence"]
            or record.get("parentRevisionId") != row["parent_revision_id"]
            or record.get("parentRecordDigest") != row["parent_record_digest"]
            or record.get("projectId") != row["project_id"]
            or record.get("manuscriptVersionId") != row["manuscript_version_id"]
            or record.get("manuscriptDigest") != row["manuscript_digest"]
            or record.get("hierarchyManifestId") != row["hierarchy_manifest_id"]
            or record.get("hierarchyProjectionDigest") != row["hierarchy_projection_digest"]
            or (record.get("request") or {}).get("requestId") != row["request_id"]
            or (record.get("request") or {}).get("idempotencyKey") != row["idempotency_key"]
            or (record.get("request") or {}).get("requestDigest") != row["request_digest"]
            or record.get("actorId") != row["actor_id"]
            or record.get("createdAt") != row["created_at"]
            or record.get("authority") != AUTHORITY
            or record.get("diagnostics") != compute_graph_diagnostics(record.get("nodes", []), record.get("edges", []))
            or record.get("selectionIndex") != _selection_index(record.get("nodes", []), record.get("edges", []))
        ):
            raise CausalityGraphError("causality_graph_store_tampered", "stored graph revision failed closed replay")
        _assert_no_raw_prose(record, "storedGraph")
        return record

    def append(self, value: Mapping[str, Any]) -> dict[str, Any]:
        request = validate_append_request(value)
        _, units = self._project_binding(request)
        self._validate_graph_bindings(request, units)

        with self.db.transaction() as connection:
            idempotent = self._one(
                connection,
                "SELECT * FROM causality_graph_revisions WHERE graph_id=? AND idempotency_key=?",
                (request["graphId"], request["idempotencyKey"]),
            )
            if idempotent:
                if idempotent["request_digest"] != request["requestDigest"]:
                    raise CausalityGraphError("causality_graph_idempotency_conflict", "idempotency key already binds a different request")
                record = self._stored_record(idempotent)
                return {"graph": record, "eventId": idempotent["event_id"], "idempotentReplay": True}

            revision_collision = self._one(
                connection,
                "SELECT * FROM causality_graph_revisions WHERE revision_id=?",
                (request["revisionId"],),
            )
            if revision_collision:
                raise CausalityGraphError("causality_graph_duplicate_id", "revision ID already belongs to another immutable request")

            graph = self._one(connection, "SELECT * FROM causality_graphs WHERE id=?", (request["graphId"],))
            tail = self._one(
                connection,
                "SELECT * FROM causality_graph_revisions WHERE graph_id=? ORDER BY sequence DESC LIMIT 1",
                (request["graphId"],),
            )
            if graph:
                if graph["project_id"] != request["projectId"] or graph["manuscript_version_id"] != request["manuscriptVersionId"]:
                    raise CausalityGraphError("causality_graph_cross_project_reference", "graph identity belongs to another project or manuscript version")
                if not tail:
                    raise CausalityGraphError("causality_graph_store_tampered", "graph identity has no immutable root revision")
                if (
                    request["expectedParentRevisionId"] != tail["revision_id"]
                    or request["expectedParentRecordDigest"] != tail["record_digest"]
                ):
                    raise StaleCausalityGraphError()
                sequence = int(tail["sequence"]) + 1
            else:
                if tail:
                    raise CausalityGraphError("causality_graph_store_tampered", "graph revision exists without its identity")
                if request["expectedParentRevisionId"] is not None or request["expectedParentRecordDigest"] is not None:
                    raise StaleCausalityGraphError("new causality graph must bind a null parent")
                sequence = 1
                connection.execute(
                    "INSERT INTO causality_graphs(id,project_id,manuscript_version_id,created_at) VALUES(?,?,?,?)",
                    (request["graphId"], request["projectId"], request["manuscriptVersionId"], request["createdAt"]),
                )

            record = self._graph_record(request, sequence)
            event_id = self.db.append_event(
                "causality-graph.revision-appended",
                "causality-graph",
                request["graphId"],
                {
                    "projectId": request["projectId"],
                    "manuscriptVersionId": request["manuscriptVersionId"],
                    "graphRevisionId": request["revisionId"],
                    "sequence": sequence,
                    "parentRevisionId": request["expectedParentRevisionId"],
                    "recordDigest": record["recordDigest"],
                    "nodeCount": len(record["nodes"]),
                    "edgeCount": len(record["edges"]),
                    "cycleCount": record["diagnostics"]["cycleCount"],
                    "contradictionCount": record["diagnostics"]["contradictionCount"],
                    "firstWeakOrUnsupportedEdgeId": (record["diagnostics"]["firstWeakOrUnsupportedLink"] or {}).get("edgeId"),
                    "canonStatus": "unchanged-not-canon",
                    "canonMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                    "rawProseStored": False,
                },
                actor_id=request["actorId"],
                causation_id=request["requestId"],
                correlation_id=request["graphId"],
                connection=connection,
            )
            connection.execute(
                """INSERT INTO causality_graph_revisions(
                   revision_id,graph_id,sequence,parent_revision_id,parent_record_digest,
                   project_id,manuscript_version_id,manuscript_digest,hierarchy_manifest_id,
                   hierarchy_projection_digest,request_id,idempotency_key,request_digest,
                   record_json,record_digest,event_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    request["revisionId"], request["graphId"], sequence,
                    request["expectedParentRevisionId"], request["expectedParentRecordDigest"],
                    request["projectId"], request["manuscriptVersionId"], request["manuscriptDigest"],
                    request["hierarchyManifestId"], request["hierarchyProjectionDigest"],
                    request["requestId"], request["idempotencyKey"], request["requestDigest"],
                    json_dump(record), record["recordDigest"], event_id, request["actorId"], request["createdAt"],
                ),
            )
        return {"graph": record, "eventId": event_id, "idempotentReplay": False}

    def get(self, project_id: str, graph_id: str, revision_id: str | None = None) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(graph_id, "graphId")
        params: tuple[Any, ...]
        if revision_id:
            _identifier(revision_id, "revisionId")
            query = "SELECT * FROM causality_graph_revisions WHERE project_id=? AND graph_id=? AND revision_id=?"
            params = (project_id, graph_id, revision_id)
        else:
            query = "SELECT * FROM causality_graph_revisions WHERE project_id=? AND graph_id=? ORDER BY sequence DESC LIMIT 1"
            params = (project_id, graph_id)
        row = self.db.one(query, params)
        if not row:
            raise KeyError(graph_id if revision_id is None else revision_id)
        return _copy(self._stored_record(row))

    def list(self, project_id: str) -> dict[str, Any]:
        """Return deterministic, body-free head revisions for one project."""

        _identifier(project_id, "projectId")
        if not self.db.one("SELECT 1 AS present FROM projects WHERE id=?", (project_id,)):
            raise CausalityGraphError(
                "causality_graph_project_unknown",
                "causality graph project does not exist",
                status=404,
            )
        rows = self.db.all(
            """SELECT revision.*
               FROM causality_graph_revisions revision
               WHERE revision.project_id=?
                 AND revision.sequence=(
                   SELECT MAX(candidate.sequence)
                   FROM causality_graph_revisions candidate
                   WHERE candidate.graph_id=revision.graph_id
                 )
               ORDER BY revision.created_at DESC, revision.graph_id""",
            (project_id,),
        )
        return {"items": [_copy(self._stored_record(row)) for row in rows]}

    def replay(self, project_id: str, graph_id: str) -> dict[str, Any]:
        _identifier(project_id, "projectId")
        _identifier(graph_id, "graphId")
        identity = self.db.one("SELECT * FROM causality_graphs WHERE id=? AND project_id=?", (graph_id, project_id))
        if not identity:
            raise KeyError(graph_id)
        rows = self.db.all(
            "SELECT * FROM causality_graph_revisions WHERE graph_id=? AND project_id=? ORDER BY sequence",
            (graph_id, project_id),
        )
        if not rows:
            raise CausalityGraphError("causality_graph_store_tampered", "graph has no immutable revisions")
        revisions: list[dict[str, Any]] = []
        parent_id = None
        parent_digest = None
        for expected_sequence, row in enumerate(rows, start=1):
            record = self._stored_record(row)
            request = _request_from_graph_record(record)
            _, units = self._project_binding(request)
            self._validate_graph_bindings(request, units)
            if (
                record["sequence"] != expected_sequence
                or record["parentRevisionId"] != parent_id
                or record["parentRecordDigest"] != parent_digest
            ):
                raise CausalityGraphError("causality_graph_store_tampered", "graph revision parent chain does not replay")
            revisions.append(
                {
                    "revisionId": record["revisionId"],
                    "sequence": record["sequence"],
                    "parentRevisionId": record["parentRevisionId"],
                    "recordDigest": record["recordDigest"],
                    "requestDigest": record["request"]["requestDigest"],
                    "diagnosticsDigest": record["diagnostics"]["diagnosticsDigest"],
                }
            )
            parent_id = record["revisionId"]
            parent_digest = record["recordDigest"]
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "graphId": graph_id,
            "projectId": project_id,
            "manuscriptVersionId": identity["manuscript_version_id"],
            "revisionCount": len(revisions),
            "revisions": revisions,
            "headRevisionId": revisions[-1]["revisionId"],
            "headRecordDigest": revisions[-1]["recordDigest"],
            "appendOnlyChainValid": True,
            "recordDigestsValid": True,
            "requestDigestsValid": True,
            "diagnosticsReplayValid": True,
            "selectionSyncValid": True,
            "sourceBindingsValid": True,
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "rawProseStored": False,
            "deterministic": True,
            "replayDigest": "",
        }
        result["replayDigest"] = _sealed_digest(result, "replayDigest")
        return result

    def recover(self, project_id: str, graph_id: str) -> dict[str, Any]:
        try:
            replay = self.replay(project_id, graph_id)
            valid = True
            failure_code = None
            head_revision_id = replay["headRevisionId"]
            head_record_digest = replay["headRecordDigest"]
            replay_digest = replay["replayDigest"]
        except (CausalityGraphError, KeyError) as error:
            valid = False
            failure_code = error.code if isinstance(error, CausalityGraphError) else "causality_graph_unknown"
            head_revision_id = None
            head_record_digest = None
            replay_digest = None
        result = {
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "graphId": graph_id,
            "projectId": project_id,
            "valid": valid,
            "failureCode": failure_code,
            "headRevisionId": head_revision_id,
            "headRecordDigest": head_record_digest,
            "replayDigest": replay_digest,
            "mutationPerformed": False,
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "recoveryDigest": "",
        }
        result["recoveryDigest"] = _sealed_digest(result, "recoveryDigest")
        return result
