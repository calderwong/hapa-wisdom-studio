from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .character_coreference import _build_projection
from .db import Database, json_load
from .story import StoryStudio


PROFILE_LIST_FIELDS = (
    "goals",
    "needs",
    "fears",
    "identityCommitments",
    "copingStrategies",
)
ARC_FIELDS = ("openingState", "pressure", "turningPoint", "change", "residue")
PROFILE_FIELDS = frozenset((*PROFILE_LIST_FIELDS, "arc"))

RELATIONSHIP_FACETS = {
    "status": ("status", "rank", "power", "authority", "leader", "subordinate", "rival"),
    "obligation": ("obligation", "owe", "owes", "debt", "duty", "promise", "bound"),
    "attachment": ("attachment", "love", "loves", "friend", "family", "kin", "parent", "sibling", "trust"),
}


class CharacterWorkspaceError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self), "details": self.details}


def _text(value: Any, field: str, *, maximum: int = 4_000) -> str:
    if not isinstance(value, str):
        raise CharacterWorkspaceError("character_profile_invalid", f"{field} must be text")
    checked = value.strip()
    if len(checked) > maximum:
        raise CharacterWorkspaceError(
            "character_profile_invalid",
            f"{field} exceeds {maximum} characters",
        )
    return checked


def _text_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or len(value) > 40:
        raise CharacterWorkspaceError(
            "character_profile_invalid",
            f"{field} must be an array of at most 40 text entries",
        )
    result = [_text(item, f"{field}[]", maximum=800) for item in value]
    return [item for item in result if item]


def _normalized_profile(payload: Mapping[str, Any]) -> dict[str, Any]:
    arc = payload.get("arc") if isinstance(payload.get("arc"), Mapping) else {}
    return {
        **{
            field: [str(item) for item in payload.get(field, []) if isinstance(item, str)]
            if isinstance(payload.get(field), list)
            else []
            for field in PROFILE_LIST_FIELDS
        },
        "arc": {field: str(arc.get(field, "")) for field in ARC_FIELDS},
    }


def validate_profile(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise CharacterWorkspaceError("character_profile_invalid", "profile must be an object")
    unknown = sorted(set(value) - PROFILE_FIELDS)
    if unknown:
        raise CharacterWorkspaceError(
            "character_profile_invalid",
            "profile has unsupported fields",
            details={"unsupportedFields": unknown},
        )
    profile = {field: _text_list(value.get(field, []), field) for field in PROFILE_LIST_FIELDS}
    raw_arc = value.get("arc", {})
    if not isinstance(raw_arc, Mapping):
        raise CharacterWorkspaceError("character_profile_invalid", "arc must be an object")
    unknown_arc = sorted(set(raw_arc) - set(ARC_FIELDS))
    if unknown_arc:
        raise CharacterWorkspaceError(
            "character_profile_invalid",
            "arc has unsupported fields",
            details={"unsupportedFields": unknown_arc},
        )
    profile["arc"] = {field: _text(raw_arc.get(field, ""), f"arc.{field}") for field in ARC_FIELDS}
    return profile


class CharacterWorkspace:
    """One projection over durable Character, edge, identity, and knowledge records.

    Only the Character Story Object profile is writable here. Linked stores remain
    exact read-only projections and retain their original authority labels.
    """

    def __init__(self, db: Database):
        self.db = db
        self.story = StoryStudio(db)

    def _assert_project(self, project_id: str) -> None:
        if self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise CharacterWorkspaceError("character_project_unknown", "project was not found", status=404)

    def _character_row(self, project_id: str, character_id: str) -> dict[str, Any]:
        row = self.db.one(
            """SELECT o.*,r.revision_number,r.payload_json,r.source_refs_json,r.truth_status,
               r.confidence,r.derived_by,r.actor_id AS revision_actor_id,r.created_at AS revision_created_at
               FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=? AND o.id=? AND o.object_type='character'""",
            (project_id, character_id),
        )
        if row is None:
            raise CharacterWorkspaceError("character_unknown", "character does not belong to the project", status=404)
        row["payload"] = json_load(row.pop("payload_json"), {})
        row["sourceRefs"] = json_load(row.pop("source_refs_json"), [])
        return row

    @staticmethod
    def _summary(row: Mapping[str, Any]) -> dict[str, Any]:
        payload = row.get("payload", {})
        profile = _normalized_profile(payload)
        return {
            "characterId": row["id"],
            "name": payload.get("name") or row["stable_key"],
            "role": payload.get("role", "unknown"),
            "currentRevisionId": row["current_revision_id"],
            "revisionNumber": row["revision_number"],
            "truthStatus": row["truth_status"],
            "confidence": row["confidence"],
            "derivedBy": row["derived_by"],
            "mentionCount": payload.get("mentionCount"),
            "profileCompletion": sum(bool(profile[field]) for field in PROFILE_LIST_FIELDS)
            + sum(bool(value) for value in profile["arc"].values()),
        }

    def list(self, project_id: str) -> dict[str, Any]:
        self._assert_project(project_id)
        items = [self._summary(item) for item in self.story.story_objects(project_id, "character")]
        return {
            "schemaVersion": "hapa.character-workspace-list.v1",
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "authority": {
                "profileMutation": "append-only-human-asserted-story-object-revision",
                "linkedStores": "read-only-original-authority",
                "sourceMutation": False,
                "canonMutation": False,
            },
        }

    @staticmethod
    def _relationship_facet(label: str) -> str:
        normalized = " ".join(label.lower().replace("_", " ").replace("-", " ").split())
        for facet, terms in RELATIONSHIP_FACETS.items():
            if any(term in normalized for term in terms):
                return facet
        return "relationship"

    @staticmethod
    def _time_references(evidence: list[Any]) -> list[dict[str, Any]]:
        references: list[dict[str, Any]] = []
        allowed = {
            "manuscriptVersionId", "hierarchyUnitId", "eventId", "occurrenceId",
            "startOffset", "endOffset", "effectiveAt", "effectiveUntil",
        }
        for item in evidence:
            if not isinstance(item, Mapping):
                continue
            reference = {key: deepcopy(item[key]) for key in allowed if key in item}
            if reference:
                references.append(reference)
        return references

    def relationship_network(self, project_id: str) -> dict[str, Any]:
        """Project-wide, read-only relationship projection with exact lineage.

        The table-first network never invents an edge, a temporal placement, or a
        perspective judgment. Navigation facets are derived only from the stored
        relationship label and are explicitly not story truth.
        """
        self._assert_project(project_id)
        rows = self.story.story_objects(project_id, "character")
        nodes = [self._summary(row) for row in rows]
        node_by_id = {item["characterId"]: item for item in nodes}
        edge_rows = self.db.all(
            "SELECT * FROM story_edges WHERE project_id=? ORDER BY created_at,id",
            (project_id,),
        )
        superseded = {
            row["supersedes_edge_id"] for row in edge_rows if row.get("supersedes_edge_id")
        }
        edges: list[dict[str, Any]] = []
        for row in edge_rows:
            source = node_by_id.get(row["source_object_id"])
            target = node_by_id.get(row["target_object_id"])
            if source is None or target is None:
                continue
            evidence = json_load(row["evidence_json"], [])
            if not isinstance(evidence, list):
                evidence = []
            edges.append({
                "relationshipId": row["id"],
                "relationship": row["relationship"],
                "navigationFacet": self._relationship_facet(row["relationship"]),
                "navigationFacetAuthority": "deterministic-label-facet-not-story-truth",
                "sourceCharacterId": source["characterId"],
                "sourceLabel": source["name"],
                "sourceRevisionId": source["currentRevisionId"],
                "targetCharacterId": target["characterId"],
                "targetLabel": target["name"],
                "targetRevisionId": target["currentRevisionId"],
                "status": row["status"],
                "current": row["id"] not in superseded and row["status"] == "active",
                "supersedesRelationshipId": row.get("supersedes_edge_id"),
                "evidence": evidence,
                "timeReferences": self._time_references(evidence),
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
                "authority": "story-edge-record",
            })

        perspectives: dict[tuple[str, str], dict[str, Any]] = {}
        belief_entries: list[dict[str, Any]] = []
        for node in nodes:
            knowledge = self._knowledge(project_id, node["characterId"])
            for entry in knowledge.get("entries", []):
                access = entry.get("access") or {}
                perspective = access.get("perspective") or {}
                perspective_id = perspective.get("perspectiveId")
                if not isinstance(perspective_id, str) or not perspective_id:
                    continue
                key = (node["characterId"], perspective_id)
                perspectives[key] = {
                    "perspectiveId": perspective_id,
                    "characterId": node["characterId"],
                    "characterLabel": node["name"],
                }
                belief_entries.append({
                    "perspectiveId": perspective_id,
                    "characterId": node["characterId"],
                    "characterLabel": node["name"],
                    "modelId": entry.get("modelId"),
                    "modelRevisionId": entry.get("modelRevisionId"),
                    "modelRecordDigest": entry.get("modelRecordDigest"),
                    "claim": entry.get("claim"),
                    "access": access,
                    "truthBoundary": entry.get("truthBoundary"),
                })

        facets = {facet: sum(edge["navigationFacet"] == facet for edge in edges) for facet in (*RELATIONSHIP_FACETS, "relationship")}
        return {
            "schemaVersion": "hapa.character-relationship-network.v1",
            "projectId": project_id,
            "nodes": nodes,
            "edges": edges,
            "perspectives": sorted(perspectives.values(), key=lambda item: (item["characterLabel"], item["perspectiveId"])),
            "beliefEntries": sorted(belief_entries, key=lambda item: (item["characterLabel"], item["perspectiveId"], str(item.get("modelRevisionId")))),
            "counts": {
                "characters": len(nodes),
                "relationships": len(edges),
                "currentRelationships": sum(edge["current"] for edge in edges),
                "historicalRelationships": sum(not edge["current"] for edge in edges),
                "perspectives": len(perspectives),
                "beliefEntries": len(belief_entries),
                "facets": facets,
            },
            "authority": {
                "readOnly": True,
                "relationshipSource": "story-edge-records-only",
                "perspectiveSource": "latest-knowledge-model-revisions-only",
                "facetClassification": "navigation-only-not-story-truth",
                "missingTimeMeans": "not-recorded-never-timeless",
                "relationshipMutation": False,
                "knowledgeMutation": False,
                "canonMutation": False,
            },
        }

    def _revision_history(self, character_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT * FROM story_object_revisions WHERE story_object_id=?
               ORDER BY revision_number DESC""",
            (character_id,),
        )
        return [
            {
                "revisionId": row["id"],
                "revisionNumber": row["revision_number"],
                "parentRevisionId": row["parent_revision_id"],
                "payload": json_load(row["payload_json"], {}),
                "sourceRefs": json_load(row["source_refs_json"], []),
                "truthStatus": row["truth_status"],
                "confidence": row["confidence"],
                "derivedBy": row["derived_by"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            }
            for row in rows
        ]

    def _relationships(self, project_id: str, character_id: str, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT * FROM story_edges WHERE project_id=? AND status='active'
               AND (source_object_id=? OR target_object_id=?) ORDER BY created_at,id""",
            (project_id, character_id, character_id),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            outgoing = row["source_object_id"] == character_id
            counterpart_id = row["target_object_id"] if outgoing else row["source_object_id"]
            counterpart = self.db.one(
                """SELECT o.id,o.object_type,o.stable_key,r.payload_json,r.truth_status
                   FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
                   WHERE o.project_id=? AND o.id=?""",
                (project_id, counterpart_id),
            )
            if counterpart is None:
                continue
            counterpart_payload = json_load(counterpart["payload_json"], {})
            items.append({
                "relationshipId": row["id"],
                "relationship": row["relationship"],
                "direction": "outgoing" if outgoing else "incoming",
                "counterpart": {
                    "objectId": counterpart_id,
                    "objectType": counterpart["object_type"],
                    "label": counterpart_payload.get("name") or counterpart_payload.get("title") or counterpart["stable_key"],
                    "truthStatus": counterpart["truth_status"],
                },
                "status": row["status"],
                "evidence": json_load(row["evidence_json"], []),
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
                "authority": "story-edge-record",
            })
        for index, relation in enumerate(payload.get("relationships", []) if isinstance(payload.get("relationships"), list) else []):
            items.append({
                "relationshipId": f"payload:{character_id}:{index}",
                "relationship": relation.get("relationship", "unspecified") if isinstance(relation, Mapping) else str(relation),
                "direction": "profile-reference",
                "counterpart": relation.get("counterpart") if isinstance(relation, Mapping) else None,
                "status": "embedded-profile-reference",
                "evidence": [],
                "actorId": None,
                "createdAt": None,
                "authority": "character-payload-reference-not-story-edge",
            })
        return items

    def _coreference(self, project_id: str, character_id: str) -> dict[str, Any]:
        exists = self.db.one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='character_coreference_resolutions'"
        )
        if exists is None:
            return {"available": False, "state": "not-recorded", "aliases": [], "clusters": []}
        rows = self.db.all(
            "SELECT record_json FROM character_coreference_resolutions WHERE project_id=? ORDER BY resolution_number",
            (project_id,),
        )
        try:
            projection = _build_projection(project_id, [json_load(row["record_json"], {}) for row in rows])
            aliases = [item for item in projection["aliases"] if item.get("characterObjectId") == character_id]
            alias_ids = {item["aliasId"] for item in aliases}
            clusters = [item for item in projection["clusters"] if alias_ids.intersection(item["aliasIds"])]
            return {
                "available": bool(rows),
                "state": "resolved-projection" if rows else "no-resolutions-recorded",
                "aliases": aliases,
                "clusters": clusters,
                "uncertainCollisions": [item for item in projection["uncertainCollisions"] if alias_ids.intersection(item["aliasIds"])],
                "headResolutionId": projection["headResolutionId"],
                "projectionDigest": projection["projectionDigest"],
                "truthBoundary": projection["truthBoundary"],
                "authority": projection["authority"],
            }
        except Exception as error:
            return {"available": False, "state": "integrity-error", "aliases": [], "clusters": [], "error": str(error)}

    def _knowledge(self, project_id: str, character_id: str) -> dict[str, Any]:
        exists = self.db.one(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_state_revisions'"
        )
        if exists is None:
            return {"available": False, "state": "not-recorded", "models": [], "entries": []}
        rows = self.db.all(
            """SELECT r.record_json FROM knowledge_state_revisions r
               JOIN (SELECT model_id,MAX(sequence) AS sequence FROM knowledge_state_revisions
                     WHERE project_id=? GROUP BY model_id) h
               ON h.model_id=r.model_id AND h.sequence=r.sequence
               WHERE r.project_id=? ORDER BY r.model_id""",
            (project_id, project_id),
        )
        entries: list[dict[str, Any]] = []
        models: list[dict[str, Any]] = []
        for row in rows:
            record = json_load(row["record_json"], {})
            identities = {
                item.get("identityBindingId"): item
                for item in record.get("identityBindings", [])
                if character_id in item.get("characterObjectIds", [])
            }
            if not identities:
                continue
            claims = {item.get("claimId"): item for item in record.get("claims", [])}
            matched = [
                access for access in record.get("accessStates", [])
                if access.get("perspective", {}).get("identityBindingId") in identities
            ]
            models.append({
                "modelId": record.get("modelId"),
                "revisionId": record.get("revisionId"),
                "recordDigest": record.get("recordDigest"),
                "modelVersion": record.get("modelVersion"),
                "createdAt": record.get("createdAt"),
                "truthBoundary": record.get("truthBoundary"),
                "authority": record.get("authority"),
                "identityBindings": list(identities.values()),
            })
            entries.extend({
                "modelId": record.get("modelId"),
                "modelRevisionId": record.get("revisionId"),
                "modelRecordDigest": record.get("recordDigest"),
                "claim": claims.get(access.get("claimId")),
                "access": access,
                "truthBoundary": record.get("truthBoundary"),
            } for access in matched)
        return {
            "available": bool(rows),
            "state": "linked-character-state" if entries else ("models-present-no-character-binding" if rows else "not-recorded"),
            "models": models,
            "entries": entries,
        }

    def get(self, project_id: str, character_id: str) -> dict[str, Any]:
        current = self._character_row(project_id, character_id)
        payload = current["payload"]
        return {
            "schemaVersion": "hapa.character-workspace.v1",
            "projectId": project_id,
            "character": self._summary(current),
            "profile": _normalized_profile(payload),
            "currentPayload": payload,
            "sourceEvidence": {
                "state": "available" if current["sourceRefs"] else "not-recorded",
                "refs": current["sourceRefs"],
                "boundary": "References retain their recorded truth state; this surface does not promote them to canon.",
            },
            "revisionHistory": self._revision_history(character_id),
            "relationships": self._relationships(project_id, character_id, payload),
            "coreference": self._coreference(project_id, character_id),
            "knowledge": self._knowledge(project_id, character_id),
            "authority": {
                "profileMutation": "append-only-human-asserted-story-object-revision",
                "linkedStores": "read-only-original-authority",
                "sourceMutation": False,
                "relationshipMutation": False,
                "knowledgeMutation": False,
                "coreferenceMutation": False,
                "canonMutation": False,
            },
        }

    def append_profile_revision(
        self,
        project_id: str,
        character_id: str,
        expected_revision_id: Any,
        profile_value: Any,
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        if not isinstance(expected_revision_id, str) or not expected_revision_id:
            raise CharacterWorkspaceError(
                "character_profile_invalid",
                "expectedRevisionId is required",
            )
        current = self._character_row(project_id, character_id)
        if current["current_revision_id"] != expected_revision_id:
            raise CharacterWorkspaceError(
                "character_profile_stale",
                "character profile changed; reload before saving",
                status=409,
                details={"expectedRevisionId": expected_revision_id, "currentRevisionId": current["current_revision_id"]},
            )
        profile = validate_profile(profile_value)
        payload = deepcopy(current["payload"])
        payload.update(profile)
        before_revision_id = current["current_revision_id"]
        with self.db.transaction() as cx:
            self.story._append_story_object(
                project_id,
                "character",
                current["stable_key"],
                payload,
                current["sourceRefs"],
                "human-asserted",
                current["confidence"],
                actor_id,
                "human-character-profile-edit",
                cx,
            )
        result = self.get(project_id, character_id)
        result["changed"] = result["character"]["currentRevisionId"] != before_revision_id
        return result
