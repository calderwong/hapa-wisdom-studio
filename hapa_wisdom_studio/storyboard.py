from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now
from .hierarchy import HierarchyError, HierarchyStore


ARTIFACT_SCHEMA_VERSION = "hapa.story-artifact.v1"
REVISION_SCHEMA_VERSION = "hapa.story-artifact-revision.v1"
RECOVERY_SCHEMA_VERSION = "hapa.story-artifact-recovery.v1"
STORE_VERSION = "hapa-storyboard-store/1.0.0"

ARTIFACT_TYPES = ("storyboard", "scene-card", "beat")
DECISION_STATES = (
    "draft",
    "proposed",
    "accepted",
    "rejected",
    "deferred",
    "superseded",
)

PAYLOAD_FIELDS: dict[str, tuple[str, ...]] = {
    "storyboard": (
        "title",
        "logline",
        "dramaticQuestion",
        "thematicThroughline",
        "sequenceStrategy",
        "endingPromise",
        "notes",
    ),
    "scene-card": (
        "title",
        "goal",
        "pressure",
        "conflict",
        "decision",
        "stateChange",
        "residue",
        "readerYield",
        "causalLinks",
        "involvedCharacterIds",
    ),
    "beat": (
        "title",
        "goal",
        "pressure",
        "conflict",
        "purpose",
        "characterIntent",
        "action",
        "obstacle",
        "turn",
        "decision",
        "stateChange",
        "residue",
        "readerYield",
        "causalLinks",
        "involvedCharacterIds",
    ),
}

TEXT_FIELDS = {
    field
    for fields in PAYLOAD_FIELDS.values()
    for field in fields
    if field not in {"causalLinks", "involvedCharacterIds"}
}
CAUSAL_RELATIONS = {
    "causes",
    "enables",
    "complicates",
    "foreshadows",
    "pays-off",
    "echoes",
}
PROVENANCE_ORIGINS = {"human", "verified-provider", "deterministic", "import"}
_UNSET = object()


class StoryboardError(ValueError):
    """A storyboard write or replay that cannot preserve the store contract."""


class StaleStoryArtifactError(StoryboardError):
    """The caller attempted to append to a non-current revision."""


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_key(value: str, label: str = "stable key") -> str:
    result = re.sub(r"\s+", " ", str(value).strip().lower())
    if not result:
        raise StoryboardError(f"{label} is required")
    if len(result) > 200:
        raise StoryboardError(f"{label} exceeds 200 characters")
    return result


def stable_story_artifact_id(project_id: str, artifact_type: str, stable_key: str) -> str:
    if artifact_type not in ARTIFACT_TYPES:
        raise StoryboardError(f"unsupported story artifact type: {artifact_type}")
    key = _canonical_key(stable_key)
    material = "\x1f".join((project_id, artifact_type, key))
    return f"{artifact_type}-{_sha256(material)[:24]}"


def stable_alternative_group_id(project_id: str, alternative_group_key: str) -> str:
    key = _canonical_key(alternative_group_key, "alternative group key")
    return f"story-alt-{_sha256(project_id + chr(31) + key)[:24]}"


def _string_list(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise StoryboardError(f"{label} must be an array of non-empty strings")
    result = [item.strip() for item in value]
    if len(result) != len(set(result)):
        raise StoryboardError(f"{label} must not contain duplicates")
    return result


def _validate_payload(artifact_type: str, payload: Any) -> dict[str, Any]:
    if artifact_type not in ARTIFACT_TYPES:
        raise StoryboardError(f"unsupported story artifact type: {artifact_type}")
    if not isinstance(payload, dict):
        raise StoryboardError("story artifact payload must be an object")
    normalized = copy.deepcopy(payload)
    # Beat v1 originally exposed intent/obstacle/turn but did not give generated
    # storyboards first-class goal/pressure/conflict slots.  Keep old manual
    # callers readable without inferring those missing facts.  New generators
    # must supply the fields explicitly; legacy records become honest unknowns.
    if artifact_type == "beat":
        for field in ("goal", "pressure", "conflict"):
            normalized.setdefault(
                field,
                f"Unknown — legacy Beat predates the explicit {field} field.",
            )
    required = set(PAYLOAD_FIELDS[artifact_type])
    missing = sorted(required - set(normalized))
    unknown = sorted(set(normalized) - required)
    if missing:
        raise StoryboardError(f"{artifact_type} payload is missing fields: {', '.join(missing)}")
    if unknown:
        raise StoryboardError(f"{artifact_type} payload has unsupported fields: {', '.join(unknown)}")
    for field in required & TEXT_FIELDS:
        if not isinstance(normalized[field], str):
            raise StoryboardError(f"{artifact_type}.{field} must be a string")
        normalized[field] = normalized[field].strip()
    if not normalized.get("title"):
        raise StoryboardError(f"{artifact_type}.title is required")
    if artifact_type in {"scene-card", "beat"}:
        normalized["involvedCharacterIds"] = _string_list(
            normalized["involvedCharacterIds"],
            f"{artifact_type}.involvedCharacterIds",
        )
        causal = normalized["causalLinks"]
        if not isinstance(causal, list):
            raise StoryboardError(f"{artifact_type}.causalLinks must be an array")
        clean_links: list[dict[str, str]] = []
        for index, item in enumerate(causal):
            if not isinstance(item, dict) or set(item) != {"relation", "artifactId", "description"}:
                raise StoryboardError(
                    f"{artifact_type}.causalLinks[{index}] requires relation, artifactId, and description"
                )
            relation = str(item.get("relation", "")).strip()
            artifact_id = str(item.get("artifactId", "")).strip()
            description = str(item.get("description", "")).strip()
            if relation not in CAUSAL_RELATIONS:
                raise StoryboardError(f"unsupported causal relation: {relation}")
            if not artifact_id or not description:
                raise StoryboardError("causal link artifactId and description are required")
            clean_links.append({
                "relation": relation,
                "artifactId": artifact_id,
                "description": description,
            })
        normalized["causalLinks"] = clean_links
    return normalized


def _normalize_provenance(value: Any, actor_id: str) -> dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise StoryboardError("provenance must be an object")
    supported = {
        "origin",
        "method",
        "notes",
        "providerId",
        "modelId",
        "providerInvocationId",
    }
    unknown = sorted(set(value) - supported)
    if unknown:
        raise StoryboardError(f"provenance has unsupported fields: {', '.join(unknown)}")
    origin = str(value.get("origin", "human")).strip()
    if origin not in PROVENANCE_ORIGINS:
        raise StoryboardError(f"unsupported provenance origin: {origin}")
    result = {
        "schemaVersion": "hapa.story-artifact-provenance.v1",
        "origin": origin,
        "actorId": actor_id,
        "method": str(value.get("method", "manual-storyboarding")).strip(),
        "notes": str(value.get("notes", "")).strip(),
        "providerId": str(value.get("providerId", "")).strip() or None,
        "modelId": str(value.get("modelId", "")).strip() or None,
        "providerInvocationId": str(value.get("providerInvocationId", "")).strip() or None,
    }
    if not result["method"]:
        raise StoryboardError("provenance method is required")
    if origin == "verified-provider" and not all(
        result[field] for field in ("providerId", "modelId", "providerInvocationId")
    ):
        raise StoryboardError(
            "verified-provider provenance requires providerId, modelId, and providerInvocationId"
        )
    return result


def _sealed_revision_document(
    *,
    artifact_id: str,
    revision_id: str,
    revision_number: int,
    parent_revision_id: str | None,
    decision_state: str,
    payload: Mapping[str, Any],
    links: Mapping[str, Any],
    provenance: Mapping[str, Any],
    actor_id: str,
    created_at: str,
) -> dict[str, Any]:
    return {
        "schemaVersion": REVISION_SCHEMA_VERSION,
        "artifactId": artifact_id,
        "revisionId": revision_id,
        "revisionNumber": revision_number,
        "parentRevisionId": parent_revision_id,
        "decisionState": decision_state,
        "payload": copy.deepcopy(dict(payload)),
        "links": copy.deepcopy(dict(links)),
        "provenance": copy.deepcopy(dict(provenance)),
        "actorId": actor_id,
        "createdAt": created_at,
    }


def _record_digest(document: Mapping[str, Any]) -> str:
    return _sha256(json_dump(document))


class StoryboardStore:
    def __init__(self, db: Database):
        self.db = db
        self.hierarchies = HierarchyStore(db)

    def _project_head(self, project_id: str, connection: Any | None = None) -> str | None:
        cx = connection or self.db.connection
        row = cx.execute(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        ).fetchone()
        if not row:
            raise KeyError(project_id)
        return row["current_manuscript_version_id"]

    @staticmethod
    def _head_projection_digest(connection: Any, manifest_id: str) -> str:
        correction = connection.execute(
            "SELECT after_digest FROM hierarchy_corrections WHERE manifest_id=? ORDER BY correction_number DESC LIMIT 1",
            (manifest_id,),
        ).fetchone()
        if correction:
            return str(correction["after_digest"])
        manifest = connection.execute(
            "SELECT base_projection_digest FROM hierarchy_manifests WHERE id=?",
            (manifest_id,),
        ).fetchone()
        if not manifest:
            raise StoryboardError("hierarchy manifest disappeared during validation")
        return str(manifest["base_projection_digest"])

    def _prepare_hierarchy_links(
        self,
        project_id: str,
        source_unit_ids: Sequence[str] | None,
        manuscript_version_id: str | None,
        expected_projection_digest: str | None,
    ) -> dict[str, Any]:
        unit_ids = _string_list(list(source_unit_ids or []), "sourceUnitIds")
        if not unit_ids:
            if manuscript_version_id or expected_projection_digest:
                raise StoryboardError(
                    "manuscriptVersionId and hierarchyProjectionDigest require sourceUnitIds"
                )
            return {
                "manifestId": None,
                "manuscriptVersionId": None,
                "projectionDigest": None,
                "sourceUnitIds": [],
            }
        try:
            projection = self.hierarchies.inspect(project_id, manuscript_version_id)
        except (KeyError, HierarchyError) as error:
            raise StoryboardError(f"source hierarchy is unavailable: {error}") from error
        if expected_projection_digest and expected_projection_digest != projection["projectionDigest"]:
            raise StoryboardError("stale hierarchy projection; reload source units before writing")
        active = {unit["unitId"] for unit in projection["units"]}
        missing = sorted(set(unit_ids) - active)
        if missing:
            raise StoryboardError(
                "sourceUnitIds are not active in the requested hierarchy projection: "
                + ", ".join(missing)
            )
        return {
            "manifestId": projection["manifestId"],
            "manuscriptVersionId": projection["manuscriptVersionId"],
            "projectionDigest": projection["projectionDigest"],
            "sourceUnitIds": unit_ids,
        }

    def _normalize_links(
        self,
        project_id: str,
        *,
        source_unit_ids: Sequence[str] | None = None,
        manuscript_version_id: str | None = None,
        hierarchy_projection_digest: str | None = None,
        story_object_ids: Sequence[str] | None = None,
        card_refs: Sequence[Mapping[str, Any]] | None = None,
        run_ids: Sequence[str] | None = None,
        parent_artifact_id: str | None = None,
        alternative_artifact_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        hierarchy = self._prepare_hierarchy_links(
            project_id,
            source_unit_ids,
            manuscript_version_id,
            hierarchy_projection_digest,
        )
        objects = _string_list(list(story_object_ids or []), "storyObjectIds")
        runs = _string_list(list(run_ids or []), "runIds")
        alternatives = _string_list(list(alternative_artifact_ids or []), "alternativeArtifactIds")
        refs: list[dict[str, str]] = []
        seen_cards: set[tuple[str, str]] = set()
        if card_refs is not None and not isinstance(card_refs, (list, tuple)):
            raise StoryboardError("cardRefs must be an array")
        for index, item in enumerate(card_refs or []):
            if not isinstance(item, Mapping) or set(item) != {"cardId", "cardRevisionId"}:
                raise StoryboardError(
                    f"cardRefs[{index}] requires exactly cardId and cardRevisionId"
                )
            card_id = str(item.get("cardId", "")).strip()
            revision_id = str(item.get("cardRevisionId", "")).strip()
            if not card_id or not revision_id:
                raise StoryboardError("cardRefs require non-empty Card and revision IDs")
            pair = (card_id, revision_id)
            if pair in seen_cards:
                raise StoryboardError("cardRefs must not contain duplicates")
            seen_cards.add(pair)
            refs.append({"cardId": card_id, "cardRevisionId": revision_id})
        return {
            "schemaVersion": "hapa.story-artifact-links.v1",
            "hierarchy": hierarchy,
            "storyObjectIds": objects,
            "cardRefs": refs,
            "runIds": runs,
            "parentArtifactId": str(parent_artifact_id).strip() if parent_artifact_id else None,
            "alternativeArtifactIds": alternatives,
        }

    def _validate_links(
        self,
        connection: Any,
        project_id: str,
        artifact_id: str,
        artifact_type: str,
        alternative_group_id: str | None,
        payload: Mapping[str, Any],
        links: Mapping[str, Any],
    ) -> None:
        hierarchy = links["hierarchy"]
        if hierarchy["manifestId"]:
            manifest = connection.execute(
                "SELECT project_id,manuscript_version_id FROM hierarchy_manifests WHERE id=?",
                (hierarchy["manifestId"],),
            ).fetchone()
            if not manifest or manifest["project_id"] != project_id:
                raise StoryboardError("hierarchy manifest does not belong to the project")
            if manifest["manuscript_version_id"] != hierarchy["manuscriptVersionId"]:
                raise StoryboardError("hierarchy manuscript version changed during validation")
            if self._head_projection_digest(connection, hierarchy["manifestId"]) != hierarchy["projectionDigest"]:
                raise StoryboardError("stale hierarchy projection; reload source units before writing")

        object_ids = set(links["storyObjectIds"])
        involved = set(payload.get("involvedCharacterIds", []))
        if not involved.issubset(object_ids):
            missing = sorted(involved - object_ids)
            raise StoryboardError(
                "involvedCharacterIds must also be declared in storyObjectIds: "
                + ", ".join(missing)
            )
        for object_id in object_ids:
            row = connection.execute(
                "SELECT project_id FROM story_objects WHERE id=?",
                (object_id,),
            ).fetchone()
            if not row or row["project_id"] != project_id:
                raise StoryboardError(f"story object is missing or belongs to another project: {object_id}")

        for ref in links["cardRefs"]:
            row = connection.execute(
                "SELECT card_id FROM card_revisions WHERE id=?",
                (ref["cardRevisionId"],),
            ).fetchone()
            if not row or row["card_id"] != ref["cardId"]:
                raise StoryboardError(
                    f"Card revision does not belong to {ref['cardId']}: {ref['cardRevisionId']}"
                )

        for run_id in links["runIds"]:
            row = connection.execute(
                "SELECT project_id FROM analysis_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if not row or row["project_id"] != project_id:
                raise StoryboardError(f"run is missing or belongs to another project: {run_id}")

        parent_id = links["parentArtifactId"]
        if parent_id == artifact_id:
            raise StoryboardError("an artifact cannot parent itself")
        if parent_id:
            parent = connection.execute(
                "SELECT project_id,artifact_type FROM story_artifacts WHERE id=?",
                (parent_id,),
            ).fetchone()
            if not parent or parent["project_id"] != project_id:
                raise StoryboardError("parent artifact is missing or belongs to another project")
            allowed_parents = {
                "storyboard": set(),
                "scene-card": {"storyboard"},
                "beat": {"storyboard", "scene-card"},
            }[artifact_type]
            if parent["artifact_type"] not in allowed_parents:
                raise StoryboardError(
                    f"{artifact_type} cannot use {parent['artifact_type']} as its parent"
                )

        alternatives = links["alternativeArtifactIds"]
        if artifact_id in alternatives:
            raise StoryboardError("an artifact cannot be its own alternative")
        if alternatives and not alternative_group_id:
            raise StoryboardError("alternativeArtifactIds require alternativeGroupKey")
        for alternative_id in alternatives:
            alternative = connection.execute(
                "SELECT project_id,artifact_type,alternative_group_id FROM story_artifacts WHERE id=?",
                (alternative_id,),
            ).fetchone()
            if not alternative or alternative["project_id"] != project_id:
                raise StoryboardError(
                    f"alternative artifact is missing or belongs to another project: {alternative_id}"
                )
            if alternative["artifact_type"] != artifact_type:
                raise StoryboardError("alternatives must share one artifact type")
            if alternative["alternative_group_id"] != alternative_group_id:
                raise StoryboardError("alternatives must share one alternative group identity")

        for causal in payload.get("causalLinks", []):
            target_id = causal["artifactId"]
            if target_id == artifact_id:
                raise StoryboardError("an artifact cannot causally link to itself")
            target = connection.execute(
                "SELECT project_id FROM story_artifacts WHERE id=?",
                (target_id,),
            ).fetchone()
            if not target or target["project_id"] != project_id:
                raise StoryboardError(
                    f"causal artifact is missing or belongs to another project: {target_id}"
                )

    @staticmethod
    def _revision_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schemaVersion": REVISION_SCHEMA_VERSION,
            "revisionId": row["id"],
            "artifactId": row["artifact_id"],
            "revisionNumber": int(row["revision_number"]),
            "parentRevisionId": row["parent_revision_id"],
            "decisionState": row["decision_state"],
            "payload": json_load(row["payload_json"], {}),
            "links": json_load(row["links_json"], {}),
            "provenance": json_load(row["provenance_json"], {}),
            "recordDigest": row["record_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def _artifact_document(
        self,
        artifact: Mapping[str, Any],
        revision: Mapping[str, Any],
        *,
        history: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        result = {
            "ok": True,
            "schemaVersion": ARTIFACT_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "artifactId": artifact["id"],
            "projectId": artifact["project_id"],
            "artifactType": artifact["artifact_type"],
            "stableKey": artifact["stable_key"],
            "alternativeGroupId": artifact["alternative_group_id"],
            "currentRevisionId": artifact["current_revision_id"],
            "createdAt": artifact["created_at"],
            "updatedAt": artifact["updated_at"],
            "revision": self._revision_from_row(revision),
        }
        if history is not None:
            result["history"] = [self._revision_from_row(item) for item in history]
        return result

    def create(
        self,
        project_id: str,
        artifact_type: str,
        stable_key: str,
        payload: Mapping[str, Any],
        *,
        decision_state: str = "draft",
        source_unit_ids: Sequence[str] | None = None,
        manuscript_version_id: str | None = None,
        hierarchy_projection_digest: str | None = None,
        story_object_ids: Sequence[str] | None = None,
        card_refs: Sequence[Mapping[str, Any]] | None = None,
        run_ids: Sequence[str] | None = None,
        parent_artifact_id: str | None = None,
        alternative_artifact_ids: Sequence[str] | None = None,
        alternative_group_key: str | None = None,
        provenance: Mapping[str, Any] | None = None,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        artifact_type = str(artifact_type).strip()
        key = _canonical_key(stable_key)
        artifact_id = stable_story_artifact_id(project_id, artifact_type, key)
        if decision_state not in DECISION_STATES:
            raise StoryboardError(f"unsupported decision state: {decision_state}")
        clean_payload = _validate_payload(artifact_type, payload)
        clean_provenance = _normalize_provenance(provenance, actor_id)
        links = self._normalize_links(
            project_id,
            source_unit_ids=source_unit_ids,
            manuscript_version_id=manuscript_version_id,
            hierarchy_projection_digest=hierarchy_projection_digest,
            story_object_ids=story_object_ids,
            card_refs=card_refs,
            run_ids=run_ids,
            parent_artifact_id=parent_artifact_id,
            alternative_artifact_ids=alternative_artifact_ids,
        )
        alternative_group_id = (
            stable_alternative_group_id(project_id, alternative_group_key)
            if alternative_group_key
            else None
        )
        head_before = self._project_head(project_id)
        revision_id = new_id("storyrev")
        created_at = utc_now()
        sealed = _sealed_revision_document(
            artifact_id=artifact_id,
            revision_id=revision_id,
            revision_number=1,
            parent_revision_id=None,
            decision_state=decision_state,
            payload=clean_payload,
            links=links,
            provenance=clean_provenance,
            actor_id=actor_id,
            created_at=created_at,
        )
        digest = _record_digest(sealed)
        with self.db.transaction() as cx:
            if self._project_head(project_id, cx) != head_before:
                raise StoryboardError("manuscript head changed while preparing the artifact")
            if cx.execute("SELECT 1 FROM story_artifacts WHERE id=?", (artifact_id,)).fetchone():
                raise StoryboardError(
                    f"story artifact already exists for {artifact_type}/{key}: {artifact_id}"
                )
            self._validate_links(
                cx,
                project_id,
                artifact_id,
                artifact_type,
                alternative_group_id,
                clean_payload,
                links,
            )
            cx.execute(
                """INSERT INTO story_artifacts(
                   id,project_id,artifact_type,stable_key,alternative_group_id,
                   current_revision_id,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    artifact_id,
                    project_id,
                    artifact_type,
                    key,
                    alternative_group_id,
                    None,
                    created_at,
                    created_at,
                ),
            )
            cx.execute(
                """INSERT INTO story_artifact_revisions(
                   id,artifact_id,revision_number,parent_revision_id,decision_state,
                   payload_json,links_json,provenance_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    revision_id,
                    artifact_id,
                    1,
                    None,
                    decision_state,
                    json_dump(clean_payload),
                    json_dump(links),
                    json_dump(clean_provenance),
                    digest,
                    actor_id,
                    created_at,
                ),
            )
            cx.execute(
                "UPDATE story_artifacts SET current_revision_id=? WHERE id=?",
                (revision_id, artifact_id),
            )
            if self._project_head(project_id, cx) != head_before:
                raise StoryboardError("story artifact creation attempted to change the manuscript head")
            self.db.append_event(
                "story-artifact.created",
                "story-artifact",
                artifact_id,
                {
                    "projectId": project_id,
                    "artifactType": artifact_type,
                    "stableKey": key,
                    "revisionId": revision_id,
                    "decisionState": decision_state,
                    "recordDigest": digest,
                    "manuscriptHeadUnchanged": True,
                },
                actor_id=actor_id,
                connection=cx,
            )
        result = self.get(project_id, artifact_id)
        if not result:
            raise StoryboardError("created story artifact could not be read")
        result["manuscriptHeadUnchanged"] = True
        result["projectionDigest"] = self.projection_digest(project_id)
        return result

    def revise(
        self,
        project_id: str,
        artifact_id: str,
        expected_parent_revision_id: str,
        *,
        payload: Mapping[str, Any] | None = None,
        decision_state: str | None = None,
        source_unit_ids: Sequence[str] | None = None,
        manuscript_version_id: str | None = None,
        hierarchy_projection_digest: str | None = None,
        story_object_ids: Sequence[str] | None = None,
        card_refs: Sequence[Mapping[str, Any]] | None = None,
        run_ids: Sequence[str] | None = None,
        parent_artifact_id: str | None | object = _UNSET,
        alternative_artifact_ids: Sequence[str] | None = None,
        provenance: Mapping[str, Any] | None = None,
        actor_id: str = "human",
    ) -> dict[str, Any]:
        if not expected_parent_revision_id:
            raise StoryboardError("expectedParentRevisionId is required")
        head_before = self._project_head(project_id)
        prepared_links: dict[str, Any] | None = None
        links_changed = any(
            value is not None
            for value in (
                source_unit_ids,
                manuscript_version_id,
                hierarchy_projection_digest,
                story_object_ids,
                card_refs,
                run_ids,
                alternative_artifact_ids,
            )
        ) or parent_artifact_id is not _UNSET
        if links_changed:
            snapshot = self.db.one(
                """SELECT r.links_json FROM story_artifacts a
                   JOIN story_artifact_revisions r ON r.id=? AND r.artifact_id=a.id
                   WHERE a.id=? AND a.project_id=?""",
                (expected_parent_revision_id, artifact_id, project_id),
            )
            prior_links = json_load(snapshot["links_json"], {}) if snapshot else {}
            prior_hierarchy = prior_links.get("hierarchy", {})
            resolved_source_ids = (
                source_unit_ids
                if source_unit_ids is not None
                else prior_hierarchy.get("sourceUnitIds", [])
            )
            clearing_source = source_unit_ids is not None and not source_unit_ids
            prepared_links = self._normalize_links(
                project_id,
                source_unit_ids=resolved_source_ids,
                manuscript_version_id=(
                    manuscript_version_id
                    if manuscript_version_id is not None or clearing_source
                    else prior_hierarchy.get("manuscriptVersionId")
                ),
                hierarchy_projection_digest=(
                    hierarchy_projection_digest
                    if hierarchy_projection_digest is not None or clearing_source
                    else prior_hierarchy.get("projectionDigest")
                ),
                story_object_ids=(
                    story_object_ids
                    if story_object_ids is not None
                    else prior_links.get("storyObjectIds", [])
                ),
                card_refs=(
                    card_refs if card_refs is not None else prior_links.get("cardRefs", [])
                ),
                run_ids=run_ids if run_ids is not None else prior_links.get("runIds", []),
                parent_artifact_id=(
                    parent_artifact_id
                    if parent_artifact_id is not _UNSET
                    else prior_links.get("parentArtifactId")
                ),
                alternative_artifact_ids=(
                    alternative_artifact_ids
                    if alternative_artifact_ids is not None
                    else prior_links.get("alternativeArtifactIds", [])
                ),
            )
        with self.db.transaction() as cx:
            artifact = cx.execute(
                "SELECT * FROM story_artifacts WHERE id=? AND project_id=?",
                (artifact_id, project_id),
            ).fetchone()
            if not artifact:
                raise KeyError(artifact_id)
            if artifact["current_revision_id"] != expected_parent_revision_id:
                raise StaleStoryArtifactError(
                    "stale story artifact parent; reload the current revision before appending"
                )
            prior = cx.execute(
                "SELECT * FROM story_artifact_revisions WHERE id=? AND artifact_id=?",
                (expected_parent_revision_id, artifact_id),
            ).fetchone()
            if not prior:
                raise StoryboardError("current story artifact revision is missing")
            clean_payload = _validate_payload(
                artifact["artifact_type"],
                payload if payload is not None else json_load(prior["payload_json"], {}),
            )
            clean_links = prepared_links or json_load(prior["links_json"], {})
            clean_provenance = _normalize_provenance(
                provenance if provenance is not None else {
                    key: value
                    for key, value in json_load(prior["provenance_json"], {}).items()
                    if key in {
                        "origin",
                        "method",
                        "notes",
                        "providerId",
                        "modelId",
                        "providerInvocationId",
                    }
                },
                actor_id,
            )
            state = decision_state or prior["decision_state"]
            if state not in DECISION_STATES:
                raise StoryboardError(f"unsupported decision state: {state}")
            self._validate_links(
                cx,
                project_id,
                artifact_id,
                artifact["artifact_type"],
                artifact["alternative_group_id"],
                clean_payload,
                clean_links,
            )
            revision_number = int(prior["revision_number"]) + 1
            revision_id = new_id("storyrev")
            created_at = utc_now()
            sealed = _sealed_revision_document(
                artifact_id=artifact_id,
                revision_id=revision_id,
                revision_number=revision_number,
                parent_revision_id=expected_parent_revision_id,
                decision_state=state,
                payload=clean_payload,
                links=clean_links,
                provenance=clean_provenance,
                actor_id=actor_id,
                created_at=created_at,
            )
            digest = _record_digest(sealed)
            cx.execute(
                """INSERT INTO story_artifact_revisions(
                   id,artifact_id,revision_number,parent_revision_id,decision_state,
                   payload_json,links_json,provenance_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    revision_id,
                    artifact_id,
                    revision_number,
                    expected_parent_revision_id,
                    state,
                    json_dump(clean_payload),
                    json_dump(clean_links),
                    json_dump(clean_provenance),
                    digest,
                    actor_id,
                    created_at,
                ),
            )
            updated = cx.execute(
                """UPDATE story_artifacts SET current_revision_id=?,updated_at=?
                   WHERE id=? AND current_revision_id=?""",
                (revision_id, created_at, artifact_id, expected_parent_revision_id),
            )
            if updated.rowcount != 1:
                raise StaleStoryArtifactError(
                    "stale story artifact parent; no revision was appended"
                )
            if self._project_head(project_id, cx) != head_before:
                raise StoryboardError("story artifact revision attempted to change the manuscript head")
            self.db.append_event(
                "story-artifact.revised",
                "story-artifact",
                artifact_id,
                {
                    "projectId": project_id,
                    "revisionId": revision_id,
                    "revisionNumber": revision_number,
                    "parentRevisionId": expected_parent_revision_id,
                    "decisionState": state,
                    "recordDigest": digest,
                    "manuscriptHeadUnchanged": True,
                },
                actor_id=actor_id,
                connection=cx,
            )
        result = self.get(project_id, artifact_id)
        if not result:
            raise StoryboardError("revised story artifact could not be read")
        result["manuscriptHeadUnchanged"] = True
        result["projectionDigest"] = self.projection_digest(project_id)
        return result

    def get(
        self,
        project_id: str,
        artifact_id: str,
        revision_number: int | None = None,
        include_history: bool = False,
    ) -> dict[str, Any] | None:
        artifact = self.db.one(
            "SELECT * FROM story_artifacts WHERE id=? AND project_id=?",
            (artifact_id, project_id),
        )
        if not artifact:
            return None
        if revision_number is None:
            revision = self.db.one(
                "SELECT * FROM story_artifact_revisions WHERE id=?",
                (artifact["current_revision_id"],),
            )
        else:
            revision = self.db.one(
                "SELECT * FROM story_artifact_revisions WHERE artifact_id=? AND revision_number=?",
                (artifact_id, int(revision_number)),
            )
        if not revision:
            return None
        history = None
        if include_history:
            history = self.db.all(
                "SELECT * FROM story_artifact_revisions WHERE artifact_id=? ORDER BY revision_number",
                (artifact_id,),
            )
        return self._artifact_document(artifact, revision, history=history)

    def list(
        self,
        project_id: str,
        artifact_type: str | None = None,
        decision_state: str | None = None,
        alternative_group_id: str | None = None,
    ) -> dict[str, Any]:
        self._project_head(project_id)
        clauses = ["a.project_id=?"]
        params: list[Any] = [project_id]
        if artifact_type:
            if artifact_type not in ARTIFACT_TYPES:
                raise StoryboardError(f"unsupported story artifact type: {artifact_type}")
            clauses.append("a.artifact_type=?")
            params.append(artifact_type)
        if decision_state:
            if decision_state not in DECISION_STATES:
                raise StoryboardError(f"unsupported decision state: {decision_state}")
            clauses.append("r.decision_state=?")
            params.append(decision_state)
        if alternative_group_id:
            clauses.append("a.alternative_group_id=?")
            params.append(alternative_group_id)
        rows = self.db.all(
            """SELECT a.*,r.id AS revision_row_id,r.artifact_id,r.revision_number,
               r.parent_revision_id,r.decision_state,r.payload_json,r.links_json,
               r.provenance_json,r.record_digest,r.actor_id,r.created_at AS revision_created_at
               FROM story_artifacts a JOIN story_artifact_revisions r ON r.id=a.current_revision_id
               WHERE """
            + " AND ".join(clauses)
            + " ORDER BY a.artifact_type,a.stable_key,a.id",
            tuple(params),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            revision_row = {
                "id": row.pop("revision_row_id"),
                "artifact_id": row.pop("artifact_id"),
                "revision_number": row.pop("revision_number"),
                "parent_revision_id": row.pop("parent_revision_id"),
                "decision_state": row.pop("decision_state"),
                "payload_json": row.pop("payload_json"),
                "links_json": row.pop("links_json"),
                "provenance_json": row.pop("provenance_json"),
                "record_digest": row.pop("record_digest"),
                "actor_id": row.pop("actor_id"),
                "created_at": row.pop("revision_created_at"),
            }
            items.append(self._artifact_document(row, revision_row))
        return {
            "ok": True,
            "schemaVersion": "hapa.story-artifact-list.v1",
            "projectId": project_id,
            "count": len(items),
            "projectionDigest": self.projection_digest(project_id),
            "items": items,
        }

    def _replay_artifact(
        self,
        artifact: Mapping[str, Any],
        revisions: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        failures: list[str] = []
        prior_id: str | None = None
        for expected_number, row in enumerate(revisions, start=1):
            if int(row["revision_number"]) != expected_number:
                failures.append(
                    f"revision number {row['revision_number']} is not expected {expected_number}"
                )
            if row["parent_revision_id"] != prior_id:
                failures.append(
                    f"revision {row['id']} does not extend {prior_id or 'the root'}"
                )
            revision = self._revision_from_row(row)
            sealed = _sealed_revision_document(
                artifact_id=revision["artifactId"],
                revision_id=revision["revisionId"],
                revision_number=revision["revisionNumber"],
                parent_revision_id=revision["parentRevisionId"],
                decision_state=revision["decisionState"],
                payload=revision["payload"],
                links=revision["links"],
                provenance=revision["provenance"],
                actor_id=revision["actorId"],
                created_at=revision["createdAt"],
            )
            actual = _record_digest(sealed)
            if actual != revision["recordDigest"]:
                failures.append(f"revision {row['id']} record digest mismatch")
            prior_id = str(row["id"])
        expected_head = prior_id
        pointer_valid = artifact["current_revision_id"] == expected_head
        if not revisions:
            failures.append("artifact has no revisions")
        return {
            "artifactId": artifact["id"],
            "revisionCount": len(revisions),
            "chainVerified": not failures,
            "failures": failures,
            "storedHeadRevisionId": artifact["current_revision_id"],
            "expectedHeadRevisionId": expected_head,
            "headPointerValid": pointer_valid,
        }

    def _projection_document(
        self,
        project_id: str,
        artifacts: Sequence[Mapping[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        records = list(artifacts) if artifacts is not None else self.db.all(
            "SELECT * FROM story_artifacts WHERE project_id=? ORDER BY artifact_type,stable_key,id",
            (project_id,),
        )
        return [
            {
                "artifactId": row["id"],
                "artifactType": row["artifact_type"],
                "stableKey": row["stable_key"],
                "alternativeGroupId": row["alternative_group_id"],
                "currentRevisionId": row["current_revision_id"],
            }
            for row in records
        ]

    def projection_digest(self, project_id: str) -> str:
        self._project_head(project_id)
        return _sha256(json_dump(self._projection_document(project_id)))

    def recover(
        self,
        project_id: str,
        repair: bool = False,
        actor_id: str = "system:storyboard-recovery",
    ) -> dict[str, Any]:
        head_before = self._project_head(project_id)
        artifacts = self.db.all(
            "SELECT * FROM story_artifacts WHERE project_id=? ORDER BY artifact_type,stable_key,id",
            (project_id,),
        )
        reports: list[dict[str, Any]] = []
        for artifact in artifacts:
            revisions = self.db.all(
                "SELECT * FROM story_artifact_revisions WHERE artifact_id=? ORDER BY revision_number",
                (artifact["id"],),
            )
            reports.append(self._replay_artifact(artifact, revisions))
        corrupt_chains = [item["artifactId"] for item in reports if not item["chainVerified"]]
        repairable = [
            item
            for item in reports
            if item["chainVerified"]
            and not item["headPointerValid"]
            and item["expectedHeadRevisionId"]
        ]
        repaired: list[str] = []
        if repair and repairable:
            with self.db.transaction() as cx:
                if self._project_head(project_id, cx) != head_before:
                    raise StoryboardError("manuscript head changed during storyboard recovery")
                for item in repairable:
                    cx.execute(
                        "UPDATE story_artifacts SET current_revision_id=? WHERE id=? AND project_id=?",
                        (item["expectedHeadRevisionId"], item["artifactId"], project_id),
                    )
                    repaired.append(item["artifactId"])
                if self._project_head(project_id, cx) != head_before:
                    raise StoryboardError("storyboard recovery attempted to change the manuscript head")
                self.db.append_event(
                    "story-artifact.projection-recovered",
                    "project",
                    project_id,
                    {
                        "repairedArtifactIds": repaired,
                        "repairScope": "current-head-pointers-only",
                        "manuscriptHeadUnchanged": True,
                    },
                    actor_id=actor_id,
                    connection=cx,
                )
            for item in reports:
                if item["artifactId"] in repaired:
                    item["storedHeadRevisionId"] = item["expectedHeadRevisionId"]
                    item["headPointerValid"] = True
        dangling = [item["artifactId"] for item in reports if not item["headPointerValid"]]
        digest = self.projection_digest(project_id)
        return {
            "ok": not corrupt_chains and not dangling,
            "schemaVersion": RECOVERY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "artifactCount": len(artifacts),
            "revisionCount": sum(item["revisionCount"] for item in reports),
            "verified": not corrupt_chains and not dangling,
            "corruptChainArtifactIds": corrupt_chains,
            "invalidHeadPointerArtifactIds": dangling,
            "repairRequested": bool(repair),
            "repairScope": "current-head-pointers-only",
            "repairedArtifactIds": repaired,
            "manuscriptHeadUnchanged": self._project_head(project_id) == head_before,
            "projectionDigest": digest,
            "artifacts": reports,
        }
