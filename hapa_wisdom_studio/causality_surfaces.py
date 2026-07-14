from __future__ import annotations

from typing import Any, Mapping

from .causality_graph import (
    AUTHORITY,
    REQUEST_SCHEMA_VERSION,
    CausalityGraphError,
    CausalityGraphStore,
    build_append_request,
)


CAUSALITY_SURFACE_ACTOR = "human:authenticated-operator"

_CLIENT_FIELDS = {
    "schemaVersion",
    "requestId",
    "idempotencyKey",
    "graphId",
    "revisionId",
    "manuscriptVersionId",
    "manuscriptDigest",
    "hierarchyManifestId",
    "hierarchyProjectionDigest",
    "expectedParentRevisionId",
    "expectedParentRecordDigest",
    "sourceRecords",
    "nodes",
    "edges",
    "createdAt",
}
_SERVER_OWNED_FIELDS = {
    "projectId",
    "actorId",
    "authority",
    "requestDigest",
    "canonStatus",
    "canonMutationRequested",
    "canonMutationPerformed",
    "acceptedHeadMutationRequested",
    "acceptedHeadMutationPerformed",
    "promotionAllowed",
}


def build_surface_append_request(
    project_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the sealed store request while keeping authority server-owned."""

    if not isinstance(value, Mapping):
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            "causality graph append input must be an object",
            status=400,
        )
    supplied = set(value)
    authority_spoof = sorted(supplied & _SERVER_OWNED_FIELDS)
    if authority_spoof:
        raise CausalityGraphError(
            "causality_graph_authority_spoof_forbidden",
            "project scope, actor attribution, authority, and request sealing are server-owned",
            status=403,
            details={"forbiddenFields": authority_spoof},
        )
    unknown = sorted(supplied - _CLIENT_FIELDS)
    missing = sorted(_CLIENT_FIELDS - supplied)
    if unknown or missing:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            "causality graph append input must use its closed client contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": unknown},
        )
    if value["schemaVersion"] != REQUEST_SCHEMA_VERSION:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            "causality graph append schemaVersion is unsupported",
            status=400,
        )
    return build_append_request(
        request_id=value["requestId"],
        idempotency_key=value["idempotencyKey"],
        graph_id=value["graphId"],
        revision_id=value["revisionId"],
        project_id=project_id,
        manuscript_version_id=value["manuscriptVersionId"],
        manuscript_digest=value["manuscriptDigest"],
        hierarchy_manifest_id=value["hierarchyManifestId"],
        hierarchy_projection_digest=value["hierarchyProjectionDigest"],
        expected_parent_revision_id=value["expectedParentRevisionId"],
        expected_parent_record_digest=value["expectedParentRecordDigest"],
        source_records=value["sourceRecords"],
        nodes=value["nodes"],
        edges=value["edges"],
        authority=AUTHORITY,
        actor_id=CAUSALITY_SURFACE_ACTOR,
        created_at=value["createdAt"],
    )


def append_causality_graph_from_request(
    store: CausalityGraphStore,
    project_id: str,
    value: Mapping[str, Any],
) -> dict[str, Any]:
    return store.append(build_surface_append_request(project_id, value))


def scoped_causality_graph(
    store: CausalityGraphStore,
    project_id: str,
    graph_id: str,
) -> dict[str, Any]:
    try:
        return store.get(project_id, graph_id)
    except KeyError as error:
        raise CausalityGraphError(
            "causality_graph_unknown",
            "causality graph does not belong to the project",
            status=404,
        ) from error


def scoped_causality_replay(
    store: CausalityGraphStore,
    project_id: str,
    graph_id: str,
) -> dict[str, Any]:
    try:
        return store.replay(project_id, graph_id)
    except KeyError as error:
        raise CausalityGraphError(
            "causality_graph_unknown",
            "causality graph does not belong to the project",
            status=404,
        ) from error


__all__ = [
    "CAUSALITY_SURFACE_ACTOR",
    "append_causality_graph_from_request",
    "build_surface_append_request",
    "scoped_causality_graph",
    "scoped_causality_replay",
]
