from __future__ import annotations

import copy
import hashlib
import re
from collections import defaultdict
from typing import Any, Mapping, Sequence

from .db import Database, json_dump, json_load, new_id, utc_now
from .hierarchy import HierarchyError, HierarchyStore
from .storyboard import StoryboardStore


STORE_VERSION = "hapa-reverse-outline-store/1.0.0"
PROJECTION_SCHEMA_VERSION = "hapa.reverse-outline-projection.v1"
CARD_SCHEMA_VERSION = "hapa.reverse-outline-card.v1"
SOURCE_BINDING_SCHEMA_VERSION = "hapa.reverse-outline-source-binding.v1"
PLAN_REQUEST_SCHEMA_VERSION = "hapa.reverse-outline-plan-request.v1"
PLAN_SCHEMA_VERSION = "hapa.reverse-outline-plan.v1"
PLAN_EVENT_REQUEST_SCHEMA_VERSION = "hapa.reverse-outline-plan-event-request.v1"
PLAN_EVENT_SCHEMA_VERSION = "hapa.reverse-outline-plan-event.v1"
PLAN_REPLAY_SCHEMA_VERSION = "hapa.reverse-outline-plan-replay.v1"

CARD_TYPES = {"scene": "scene-card", "beat": "beat"}
PLAN_ACTIONS = {"undo": "undone", "cancel": "cancelled"}
UNKNOWN_PREFIX = "Unknown —"
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")

AUTHORITY = {
    "layer": "reverse-outline-proposal",
    "proposalOnly": True,
    "sourceHierarchyMutationRequested": False,
    "sourceHierarchyMutationPerformed": False,
    "manuscriptMutationRequested": False,
    "manuscriptMutationPerformed": False,
    "acceptedHeadMutationRequested": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationRequested": False,
    "canonMutationPerformed": False,
    "providerInvocation": "not-invoked",
    "avatarParticipation": "not-invoked",
    "applicationBoundary": "A plan may inform a later explicit branch/diff workflow; it cannot apply prose or move the accepted head.",
}


class ReverseOutlineError(ValueError):
    """A reverse-outline projection or proposal violated its closed contract."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class StaleReverseOutlineError(ReverseOutlineError):
    def __init__(self, message: str = "reverse-outline source binding is stale"):
        super().__init__("reverse_outline_source_stale", message)


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_document(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _record_digest(value: Mapping[str, Any]) -> str:
    return _digest_document({key: item for key, item in value.items() if key != "recordDigest"})


def _closed(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must be an object",
            status=400,
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must use its closed contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must be a safe stable identifier",
            status=400,
        )
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _text(value: Any, label: str, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum or any(
        ord(character) < 32 and character not in "\t\n\r" for character in result
    ):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} exceeds its safe text contract",
            status=400,
        )
    return result


def _identifier_list(value: Any, label: str, *, maximum: int = 500) -> list[str]:
    if (
        not isinstance(value, list)
        or not value
        or len(value) > maximum
    ):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must be a non-empty bounded identifier list",
            status=400,
        )
    result = [_identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            f"{label} must not contain duplicate identifiers",
            status=400,
        )
    return result


def _unknown(label: str) -> str:
    return f"{UNKNOWN_PREFIX} no current {label} is bound to this exact source unit."


def _clean_value(value: Any, label: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return _unknown(label)


def _combine(payload: Mapping[str, Any], fields: Sequence[tuple[str, str]], label: str) -> str:
    values = [
        f"{heading}: {str(payload.get(field)).strip()}"
        for field, heading in fields
        if isinstance(payload.get(field), str) and str(payload[field]).strip()
    ]
    return "\n".join(values) if values else _unknown(label)


def _artifact_rank(item: Mapping[str, Any]) -> tuple[int, int, str]:
    revision = item.get("revision") or {}
    state_rank = {
        "accepted": 0,
        "proposed": 1,
        "draft": 2,
        "deferred": 3,
        "superseded": 4,
        "rejected": 5,
    }
    return (
        state_rank.get(str(revision.get("decisionState")), 9),
        -int(revision.get("revisionNumber") or 0),
        str(item.get("artifactId") or ""),
    )


def _card_fields(artifact: Mapping[str, Any] | None) -> dict[str, str]:
    payload = ((artifact or {}).get("revision") or {}).get("payload") or {}
    return {
        "goal": _clean_value(payload.get("goal"), "goal"),
        "conflictPressure": _combine(
            payload,
            (("pressure", "Pressure"), ("conflict", "Conflict")),
            "conflict or pressure",
        ),
        "decisionChange": _combine(
            payload,
            (("decision", "Decision"), ("stateChange", "Change")),
            "decision or state change",
        ),
        "residue": _clean_value(payload.get("residue"), "residue"),
        "readerYield": _clean_value(payload.get("readerYield"), "reader yield"),
    }


def _artifact_lineage(artifact: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not artifact:
        return None
    revision = artifact.get("revision") or {}
    links = revision.get("links") or {}
    hierarchy = links.get("hierarchy") or {}
    provenance = revision.get("provenance") or {}
    return {
        "artifactId": artifact.get("artifactId"),
        "artifactType": artifact.get("artifactType"),
        "stableKey": artifact.get("stableKey"),
        "currentRevisionId": artifact.get("currentRevisionId"),
        "revisionNumber": revision.get("revisionNumber"),
        "decisionState": revision.get("decisionState"),
        "recordDigest": revision.get("recordDigest"),
        "actorId": revision.get("actorId"),
        "createdAt": revision.get("createdAt"),
        "origin": provenance.get("origin"),
        "method": provenance.get("method"),
        "sourceUnitIds": list(hierarchy.get("sourceUnitIds") or []),
        "sourceManuscriptVersionId": hierarchy.get("manuscriptVersionId"),
        "sourceHierarchyProjectionDigest": hierarchy.get("projectionDigest"),
        "cardRefs": _copy(links.get("cardRefs") or []),
        "runIds": list(links.get("runIds") or []),
    }


class ReverseOutlineStore:
    def __init__(self, db: Database):
        self.db = db
        self.hierarchies = HierarchyStore(db)
        self.storyboards = StoryboardStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS reverse_outline_plans (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              schema_version TEXT NOT NULL,
              request_json TEXT NOT NULL,
              plan_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reverse_outline_plans_project
              ON reverse_outline_plans(project_id, sequence);

            CREATE TABLE IF NOT EXISTS reverse_outline_plan_events (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              plan_id TEXT NOT NULL REFERENCES reverse_outline_plans(id),
              event_number INTEGER NOT NULL CHECK(event_number > 0),
              parent_event_id TEXT REFERENCES reverse_outline_plan_events(id),
              event_type TEXT NOT NULL CHECK(event_type IN ('proposed','undone','cancelled')),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(plan_id,event_number),
              UNIQUE(parent_event_id)
            );
            CREATE INDEX IF NOT EXISTS idx_reverse_outline_events_plan
              ON reverse_outline_plan_events(plan_id,event_number);

            CREATE TRIGGER IF NOT EXISTS reverse_outline_plans_no_update
            BEFORE UPDATE ON reverse_outline_plans
            BEGIN SELECT RAISE(ABORT, 'reverse-outline plans are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reverse_outline_plans_no_delete
            BEFORE DELETE ON reverse_outline_plans
            BEGIN SELECT RAISE(ABORT, 'reverse-outline plans are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reverse_outline_events_no_update
            BEFORE UPDATE ON reverse_outline_plan_events
            BEGIN SELECT RAISE(ABORT, 'reverse-outline plan events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reverse_outline_events_no_delete
            BEFORE DELETE ON reverse_outline_plan_events
            BEGIN SELECT RAISE(ABORT, 'reverse-outline plan events are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _project_head(self, project_id: str, connection: Any | None = None) -> dict[str, Any]:
        cx = connection or self.db.connection
        row = cx.execute(
            """SELECT p.current_manuscript_version_id,m.content_digest
               FROM projects p LEFT JOIN manuscript_versions m
               ON m.id=p.current_manuscript_version_id WHERE p.id=?""",
            (project_id,),
        ).fetchone()
        if not row:
            raise KeyError(project_id)
        if not row["current_manuscript_version_id"] or not row["content_digest"]:
            raise ReverseOutlineError(
                "reverse_outline_source_unavailable",
                "project has no accepted manuscript head",
                status=409,
            )
        return {
            "manuscriptVersionId": str(row["current_manuscript_version_id"]),
            "manuscriptDigest": str(row["content_digest"]),
        }

    def _hierarchy_tail(
        self,
        project_id: str,
        manuscript_version_id: str,
        connection: Any | None = None,
    ) -> dict[str, Any]:
        """Read the exact hierarchy correction tail without starting a transaction."""

        cx = connection or self.db.connection
        manifest = cx.execute(
            """SELECT id,base_manifest_json FROM hierarchy_manifests
               WHERE project_id=? AND manuscript_version_id=?""",
            (project_id, manuscript_version_id),
        ).fetchone()
        if not manifest:
            raise ReverseOutlineError(
                "reverse_outline_source_unavailable",
                "accepted manuscript has no hierarchy manifest",
                status=409,
            )
        correction = cx.execute(
            """SELECT id,correction_number,after_digest FROM hierarchy_corrections
               WHERE manifest_id=? ORDER BY correction_number DESC LIMIT 1""",
            (manifest["id"],),
        ).fetchone()
        if correction:
            return {
                "hierarchyManifestId": str(manifest["id"]),
                "hierarchyProjectionDigest": str(correction["after_digest"]),
                "hierarchyRevisionNumber": int(correction["correction_number"]) + 1,
                "hierarchyCurrentCorrectionId": str(correction["id"]),
            }
        base = json_load(str(manifest["base_manifest_json"]), {})
        projection_digest = base.get("projectionDigest")
        if not isinstance(projection_digest, str) or not _DIGEST_RE.fullmatch(projection_digest):
            raise ReverseOutlineError(
                "reverse_outline_lineage_invalid",
                "hierarchy base projection digest is invalid",
                status=409,
            )
        return {
            "hierarchyManifestId": str(manifest["id"]),
            "hierarchyProjectionDigest": projection_digest,
            "hierarchyRevisionNumber": 1,
            "hierarchyCurrentCorrectionId": None,
        }

    @staticmethod
    def _source_binding(
        project_id: str,
        projection: Mapping[str, Any],
        unit: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "schemaVersion": SOURCE_BINDING_SCHEMA_VERSION,
            "projectId": project_id,
            "manuscriptVersionId": projection["manuscriptVersionId"],
            "manuscriptDigest": projection["manuscriptDigest"],
            "hierarchyManifestId": projection["manifestId"],
            "hierarchyProjectionDigest": projection["projectionDigest"],
            "hierarchyRevisionNumber": projection["revisionNumber"],
            "hierarchyCurrentCorrectionId": projection["currentCorrectionId"],
            "unitId": unit["unitId"],
            "unitType": unit["type"],
            "parentUnitId": unit["parentUnitId"],
            "ordinal": unit["ordinal"],
            "title": unit["title"],
            "startOffset": unit["startOffset"],
            "endOffset": unit["endOffset"],
            "contentDigest": unit["contentDigest"],
            "sourceChunkIds": list(unit.get("sourceChunkIds") or []),
        }

    def projection(self, project_id: str) -> dict[str, Any]:
        head = self._project_head(project_id)
        try:
            hierarchy = self.hierarchies.inspect(project_id, head["manuscriptVersionId"])
        except (HierarchyError, KeyError) as error:
            raise ReverseOutlineError(
                "reverse_outline_source_unavailable",
                f"accepted hierarchy is unavailable: {error}",
                status=409,
            ) from error
        if hierarchy["manuscriptDigest"] != head["manuscriptDigest"]:
            raise ReverseOutlineError(
                "reverse_outline_source_drift",
                "accepted manuscript and hierarchy digests differ",
            )

        listing = self.storyboards.list(project_id)
        artifacts = [
            item for item in listing["items"]
            if item.get("artifactType") in {"scene-card", "beat"}
        ]
        exact_artifacts: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        active_ids = {str(unit["unitId"]) for unit in hierarchy["units"]}
        for artifact in artifacts:
            revision = artifact.get("revision") or {}
            artifact_hierarchy = (revision.get("links") or {}).get("hierarchy") or {}
            source_ids = artifact_hierarchy.get("sourceUnitIds") or []
            exact_projection = (
                artifact_hierarchy.get("manuscriptVersionId") == hierarchy["manuscriptVersionId"]
                and artifact_hierarchy.get("projectionDigest") == hierarchy["projectionDigest"]
            )
            if exact_projection and len(source_ids) == 1 and source_ids[0] in active_ids:
                exact_artifacts[(str(artifact["artifactType"]), str(source_ids[0]))].append(artifact)

        units = [
            unit for unit in hierarchy["units"] if unit.get("type") in CARD_TYPES
        ]
        units.sort(key=lambda item: (int(item["startOffset"]), int(item["endOffset"]), str(item["unitId"])))
        cards: list[dict[str, Any]] = []
        mapped_artifact_ids: set[str] = set()
        for unit in units:
            artifact_type = CARD_TYPES[str(unit["type"])]
            matches = sorted(exact_artifacts.get((artifact_type, str(unit["unitId"])), []), key=_artifact_rank)
            selected = matches[0] if matches else None
            mapped_artifact_ids.update(str(item["artifactId"]) for item in matches)
            binding = self._source_binding(project_id, hierarchy, unit)
            fields = _card_fields(selected)
            card = {
                "schemaVersion": CARD_SCHEMA_VERSION,
                "cardId": f"reverse-outline:{unit['unitId']}",
                "cardType": artifact_type,
                "granularity": unit["type"],
                "title": ((selected or {}).get("revision") or {}).get("payload", {}).get("title") or unit["title"],
                "sourceOrder": unit["ordinal"],
                "reorderEligible": True,
                "analysisStatus": "artifact-backed" if selected else "explicit-unknowns",
                "fields": fields,
                "sourceBinding": binding,
                "artifactLineage": _artifact_lineage(selected),
                "alternativeArtifactLineage": [
                    _artifact_lineage(item) for item in matches[1:]
                ],
            }
            card["cardDigest"] = _digest_document(card)
            cards.append(card)

        by_parent: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for card in cards:
            source = card["sourceBinding"]
            by_parent[(str(source["parentUnitId"]), str(source["unitType"]))].append(card)
        unit_map = {str(unit["unitId"]): unit for unit in hierarchy["units"]}
        groups: list[dict[str, Any]] = []
        for (parent_id, unit_type), group_cards in sorted(
            by_parent.items(),
            key=lambda item: min(int(card["sourceBinding"]["startOffset"]) for card in item[1]),
        ):
            group_id = "outline-group-" + _digest_document(
                [project_id, head["manuscriptVersionId"], parent_id, unit_type]
            )[:20]
            order = [str(card["sourceBinding"]["unitId"]) for card in group_cards]
            groups.append({
                "groupId": group_id,
                "parentUnitId": parent_id,
                "parentTitle": unit_map.get(parent_id, {}).get("title", "Source container"),
                "unitType": unit_type,
                "cardType": CARD_TYPES[unit_type],
                "sourceOrderUnitIds": order,
                "cardIds": [str(card["cardId"]) for card in group_cards],
                "startOffset": min(int(card["sourceBinding"]["startOffset"]) for card in group_cards),
                "endOffset": max(int(card["sourceBinding"]["endOffset"]) for card in group_cards),
            })

        planning_only: list[dict[str, Any]] = []
        for artifact in sorted(
            (item for item in artifacts if str(item["artifactId"]) not in mapped_artifact_ids),
            key=lambda item: (str(item["artifactType"]), _artifact_rank(item)),
        ):
            revision = artifact.get("revision") or {}
            hierarchy_link = (revision.get("links") or {}).get("hierarchy") or {}
            source_ids = list(hierarchy_link.get("sourceUnitIds") or [])
            bindings = [
                self._source_binding(project_id, hierarchy, unit_map[unit_id])
                for unit_id in source_ids if unit_id in unit_map
            ]
            planning_card = {
                "schemaVersion": CARD_SCHEMA_VERSION,
                "cardId": f"reverse-outline-artifact:{artifact['artifactId']}",
                "cardType": artifact["artifactType"],
                "granularity": "planning-artifact",
                "title": (revision.get("payload") or {}).get("title") or artifact["stableKey"],
                "reorderEligible": False,
                "analysisStatus": "planning-only-not-exactly-one-active-source-unit",
                "fields": _card_fields(artifact),
                "sourceBindings": bindings,
                "artifactLineage": _artifact_lineage(artifact),
            }
            planning_card["cardDigest"] = _digest_document(planning_card)
            planning_only.append(planning_card)

        document = {
            "schemaVersion": PROJECTION_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "source": {
                "manuscriptVersionId": head["manuscriptVersionId"],
                "manuscriptDigest": head["manuscriptDigest"],
                "hierarchyManifestId": hierarchy["manifestId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                "hierarchyRevisionNumber": hierarchy["revisionNumber"],
                "hierarchyCurrentCorrectionId": hierarchy["currentCorrectionId"],
                "offsetBasis": "unicode-code-points-from-manuscript-start",
            },
            "counts": {
                "sceneCards": sum(card["cardType"] == "scene-card" for card in cards),
                "beatCards": sum(card["cardType"] == "beat" for card in cards),
                "artifactBackedCards": sum(card["analysisStatus"] == "artifact-backed" for card in cards),
                "explicitUnknownCards": sum(card["analysisStatus"] == "explicit-unknowns" for card in cards),
                "planningOnlyCards": len(planning_only),
                "orderGroups": len(groups),
            },
            "groups": groups,
            "cards": cards,
            "planningOnlyCards": planning_only,
            "authority": _copy(AUTHORITY),
        }
        document["projectionDigest"] = _digest_document(document)
        return {"ok": True, **document}

    @staticmethod
    def _validate_request(value: Mapping[str, Any]) -> dict[str, Any]:
        request = _closed(
            value,
            {
                "schemaVersion", "planId", "rationale",
                "expectedManuscriptVersionId", "expectedManuscriptDigest",
                "expectedHierarchyProjectionDigest", "groups",
            },
            "reverseOutlinePlanRequest",
        )
        if request["schemaVersion"] != PLAN_REQUEST_SCHEMA_VERSION:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                "reverseOutlinePlanRequest.schemaVersion is unsupported",
                status=400,
            )
        request["planId"] = _identifier(request["planId"], "planId")
        request["rationale"] = _text(request["rationale"], "rationale", 4_000)
        request["expectedManuscriptVersionId"] = _identifier(
            request["expectedManuscriptVersionId"], "expectedManuscriptVersionId"
        )
        request["expectedManuscriptDigest"] = _digest(
            request["expectedManuscriptDigest"], "expectedManuscriptDigest"
        )
        request["expectedHierarchyProjectionDigest"] = _digest(
            request["expectedHierarchyProjectionDigest"],
            "expectedHierarchyProjectionDigest",
        )
        if not isinstance(request["groups"], list) or not 1 <= len(request["groups"]) <= 32:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                "groups must contain one through 32 reorder scopes",
                status=400,
            )
        clean_groups: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for index, raw in enumerate(request["groups"]):
            group = _closed(
                raw,
                {"parentUnitId", "unitType", "originalUnitIds", "proposedUnitIds"},
                f"groups[{index}]",
            )
            parent_id = _identifier(group["parentUnitId"], f"groups[{index}].parentUnitId")
            unit_type = str(group["unitType"])
            if unit_type not in CARD_TYPES:
                raise ReverseOutlineError(
                    "reverse_outline_input_invalid",
                    f"groups[{index}].unitType must be scene or beat",
                    status=400,
                )
            key = (parent_id, unit_type)
            if key in seen:
                raise ReverseOutlineError(
                    "reverse_outline_input_invalid",
                    "groups may identify each parent/type scope only once",
                    status=400,
                )
            seen.add(key)
            original = _identifier_list(group["originalUnitIds"], f"groups[{index}].originalUnitIds")
            proposed = _identifier_list(group["proposedUnitIds"], f"groups[{index}].proposedUnitIds")
            if len(original) != len(proposed) or set(original) != set(proposed):
                raise ReverseOutlineError(
                    "reverse_outline_membership_changed",
                    "a reorder proposal must preserve exact source-unit membership",
                    status=400,
                )
            if original == proposed:
                raise ReverseOutlineError(
                    "reverse_outline_no_change",
                    "a reorder proposal must change at least one source position",
                    status=400,
                )
            clean_groups.append({
                "parentUnitId": parent_id,
                "unitType": unit_type,
                "originalUnitIds": original,
                "proposedUnitIds": proposed,
            })
        request["groups"] = clean_groups
        return request

    def create_plan(
        self,
        project_id: str,
        request: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        clean = self._validate_request(request)
        _identifier(actor_id, "actorId")
        projection = self.projection(project_id)
        source = projection["source"]
        expected = (
            clean["expectedManuscriptVersionId"],
            clean["expectedManuscriptDigest"],
            clean["expectedHierarchyProjectionDigest"],
        )
        current = (
            source["manuscriptVersionId"],
            source["manuscriptDigest"],
            source["hierarchyProjectionDigest"],
        )
        if expected != current:
            raise StaleReverseOutlineError(
                "accepted manuscript or hierarchy changed; reload the reverse outline before proposing order"
            )
        available_groups = {
            (str(group["parentUnitId"]), str(group["unitType"])): group
            for group in projection["groups"]
        }
        cards = {
            str(card["sourceBinding"]["unitId"]): card
            for card in projection["cards"]
        }
        sealed_groups: list[dict[str, Any]] = []
        moves: list[dict[str, Any]] = []
        for group in clean["groups"]:
            key = (group["parentUnitId"], group["unitType"])
            active = available_groups.get(key)
            if not active:
                raise StaleReverseOutlineError("a proposed parent/type order group is no longer active")
            if group["originalUnitIds"] != active["sourceOrderUnitIds"]:
                raise StaleReverseOutlineError("originalUnitIds no longer match the exact source order")
            bindings = [_copy(cards[unit_id]["sourceBinding"]) for unit_id in group["originalUnitIds"]]
            sealed_groups.append({
                **_copy(group),
                "groupId": active["groupId"],
                "parentTitle": active["parentTitle"],
                "sourceBindings": bindings,
            })
            old_positions = {unit_id: index for index, unit_id in enumerate(group["originalUnitIds"], start=1)}
            for new_position, unit_id in enumerate(group["proposedUnitIds"], start=1):
                old_position = old_positions[unit_id]
                if old_position != new_position:
                    binding = cards[unit_id]["sourceBinding"]
                    moves.append({
                        "unitId": unit_id,
                        "unitType": group["unitType"],
                        "parentUnitId": group["parentUnitId"],
                        "fromPosition": old_position,
                        "toPosition": new_position,
                        "startOffset": binding["startOffset"],
                        "endOffset": binding["endOffset"],
                        "contentDigest": binding["contentDigest"],
                    })
        if not moves:
            raise ReverseOutlineError(
                "reverse_outline_no_change",
                "the proposed order has no effective moves",
                status=400,
            )

        now = utc_now()
        plan = {
            "schemaVersion": PLAN_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "planId": clean["planId"],
            "projectId": project_id,
            "branchPlan": {
                "branchKey": f"reverse-outline/{clean['planId']}",
                "initialStatus": "proposed",
                "applicationStatus": "not-applied",
                "reversibleBy": ["undo", "cancel"],
            },
            "rationale": clean["rationale"],
            "source": _copy(source),
            "groups": sealed_groups,
            "moves": moves,
            "projectionDigest": projection["projectionDigest"],
            "authority": _copy(AUTHORITY),
            "actorId": actor_id,
            "createdAt": now,
            "recordDigest": "",
        }
        plan["recordDigest"] = _record_digest(plan)
        request_document = {**_copy(clean), "projectId": project_id, "actorId": actor_id}
        event = self._event_document(
            plan,
            event_number=1,
            parent=None,
            event_type="proposed",
            rationale=clean["rationale"],
            actor_id=actor_id,
            created_at=now,
        )
        head_before = self._project_head(project_id)
        with self.db.transaction() as cx:
            if self._project_head(project_id, cx) != head_before:
                raise StaleReverseOutlineError("accepted manuscript changed while the proposal was sealing")
            hierarchy_tail = self._hierarchy_tail(
                project_id,
                head_before["manuscriptVersionId"],
                cx,
            )
            expected_hierarchy_tail = {
                key: source[key]
                for key in (
                    "hierarchyManifestId",
                    "hierarchyProjectionDigest",
                    "hierarchyRevisionNumber",
                    "hierarchyCurrentCorrectionId",
                )
            }
            if hierarchy_tail != expected_hierarchy_tail:
                raise StaleReverseOutlineError(
                    "hierarchy correction tail changed while the proposal was sealing"
                )
            if cx.execute("SELECT 1 FROM reverse_outline_plans WHERE id=?", (plan["planId"],)).fetchone():
                raise ReverseOutlineError(
                    "reverse_outline_plan_exists",
                    "planId already identifies an immutable reverse-outline plan",
                    status=409,
                )
            cx.execute(
                """INSERT INTO reverse_outline_plans(
                   id,project_id,schema_version,request_json,plan_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    plan["planId"], project_id, PLAN_SCHEMA_VERSION,
                    json_dump(request_document), json_dump(plan), plan["recordDigest"],
                    actor_id, now,
                ),
            )
            self._insert_event(cx, event)
            if self._project_head(project_id, cx) != head_before:
                raise ReverseOutlineError(
                    "reverse_outline_authority_violation",
                    "reverse-outline planning attempted to change the accepted manuscript head",
                )
            self.db.append_event(
                "reverse-outline.plan-proposed",
                "reverse-outline-plan",
                plan["planId"],
                {
                    "projectId": project_id,
                    "recordDigest": plan["recordDigest"],
                    "eventId": event["eventId"],
                    "eventDigest": event["recordDigest"],
                    "moveCount": len(moves),
                    "manuscriptVersionId": source["manuscriptVersionId"],
                    "hierarchyProjectionDigest": source["hierarchyProjectionDigest"],
                    "manuscriptMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                },
                actor_id=actor_id,
                connection=cx,
            )
        return self.get_plan(project_id, plan["planId"], include_events=True) or {}

    @staticmethod
    def _event_document(
        plan: Mapping[str, Any],
        *,
        event_number: int,
        parent: Mapping[str, Any] | None,
        event_type: str,
        rationale: str,
        actor_id: str,
        created_at: str,
    ) -> dict[str, Any]:
        event = {
            "schemaVersion": PLAN_EVENT_SCHEMA_VERSION,
            "eventId": new_id("outline-event"),
            "planId": plan["planId"],
            "eventNumber": event_number,
            "parentEventId": parent.get("eventId") if parent else None,
            "parentEventDigest": parent.get("recordDigest") if parent else None,
            "eventType": event_type,
            "priorStatus": parent.get("status") if parent else None,
            "status": "proposed" if event_type == "proposed" else event_type,
            "rationale": rationale,
            "planRecordDigest": plan["recordDigest"],
            "authority": _copy(AUTHORITY),
            "actorId": actor_id,
            "createdAt": created_at,
            "recordDigest": "",
        }
        event["recordDigest"] = _record_digest(event)
        return event

    @staticmethod
    def _insert_event(connection: Any, event: Mapping[str, Any]) -> None:
        connection.execute(
            """INSERT INTO reverse_outline_plan_events(
               id,plan_id,event_number,parent_event_id,event_type,record_json,
               record_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                event["eventId"], event["planId"], event["eventNumber"],
                event["parentEventId"], event["eventType"], json_dump(dict(event)),
                event["recordDigest"], event["actorId"], event["createdAt"],
            ),
        )

    def append_plan_action(
        self,
        project_id: str,
        plan_id: str,
        action: str,
        *,
        expected_current_event_id: str,
        expected_current_event_digest: str,
        rationale: str,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        plan_id = _identifier(plan_id, "planId")
        if action not in PLAN_ACTIONS:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                "action must be undo or cancel",
                status=400,
            )
        _identifier(expected_current_event_id, "expectedCurrentEventId")
        _digest(expected_current_event_digest, "expectedCurrentEventDigest")
        rationale = _text(rationale, "rationale", 4_000)
        _identifier(actor_id, "actorId")
        row = self.db.one(
            "SELECT * FROM reverse_outline_plans WHERE id=? AND project_id=?",
            (plan_id, project_id),
        )
        if not row:
            raise ReverseOutlineError(
                "reverse_outline_plan_unknown",
                "reverse-outline plan does not belong to the project",
                status=404,
            )
        plan = json_load(row["plan_json"], {})
        current_row = self.db.one(
            "SELECT * FROM reverse_outline_plan_events WHERE plan_id=? ORDER BY event_number DESC LIMIT 1",
            (plan_id,),
        )
        if not current_row:
            raise ReverseOutlineError("reverse_outline_lineage_invalid", "reverse-outline plan has no event head")
        parent = json_load(current_row["record_json"], {})
        if (
            parent.get("eventId") != expected_current_event_id
            or parent.get("recordDigest") != expected_current_event_digest
        ):
            raise ReverseOutlineError(
                "reverse_outline_event_stale",
                "reverse-outline plan event head changed; reload before undo or cancel",
            )
        if parent.get("status") != "proposed":
            raise ReverseOutlineError(
                "reverse_outline_plan_terminal",
                f"reverse-outline plan is already {parent.get('status')}",
            )
        now = utc_now()
        event = self._event_document(
            plan,
            event_number=int(parent["eventNumber"]) + 1,
            parent=parent,
            event_type=PLAN_ACTIONS[action],
            rationale=rationale,
            actor_id=actor_id,
            created_at=now,
        )
        head_before = self._project_head(project_id)
        with self.db.transaction() as cx:
            latest = cx.execute(
                "SELECT id,record_digest FROM reverse_outline_plan_events WHERE plan_id=? ORDER BY event_number DESC LIMIT 1",
                (plan_id,),
            ).fetchone()
            if not latest or latest["id"] != expected_current_event_id or latest["record_digest"] != expected_current_event_digest:
                raise ReverseOutlineError(
                    "reverse_outline_event_stale",
                    "reverse-outline plan event head changed; no action was appended",
                )
            self._insert_event(cx, event)
            if self._project_head(project_id, cx) != head_before:
                raise ReverseOutlineError(
                    "reverse_outline_authority_violation",
                    "reverse-outline plan action attempted to change the accepted manuscript head",
                )
            self.db.append_event(
                f"reverse-outline.plan-{event['eventType']}",
                "reverse-outline-plan",
                plan_id,
                {
                    "projectId": project_id,
                    "eventId": event["eventId"],
                    "eventDigest": event["recordDigest"],
                    "parentEventId": event["parentEventId"],
                    "status": event["status"],
                    "manuscriptMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                },
                actor_id=actor_id,
                connection=cx,
            )
        return self.get_plan(project_id, plan_id, include_events=True) or {}

    @staticmethod
    def _plan_document(
        row: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        *,
        include_events: bool,
    ) -> dict[str, Any]:
        plan = json_load(str(row["plan_json"]), {})
        event_documents = [json_load(str(item["record_json"]), {}) for item in events]
        current = event_documents[-1] if event_documents else None
        result = {
            "ok": True,
            "schemaVersion": PLAN_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "plan": plan,
            "state": {
                "status": current.get("status") if current else "invalid-no-events",
                "currentEventId": current.get("eventId") if current else None,
                "currentEventDigest": current.get("recordDigest") if current else None,
                "eventCount": len(event_documents),
                "reversible": bool(current and current.get("status") == "proposed"),
            },
            "authority": _copy(AUTHORITY),
        }
        if include_events:
            result["events"] = event_documents
        return result

    def get_plan(
        self,
        project_id: str,
        plan_id: str,
        *,
        include_events: bool = True,
    ) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT * FROM reverse_outline_plans WHERE id=? AND project_id=?",
            (plan_id, project_id),
        )
        if not row:
            return None
        events = self.db.all(
            "SELECT * FROM reverse_outline_plan_events WHERE plan_id=? ORDER BY event_number",
            (plan_id,),
        )
        return self._plan_document(row, events, include_events=include_events)

    def list_plans(self, project_id: str) -> dict[str, Any]:
        self._project_head(project_id)
        rows = self.db.all(
            "SELECT * FROM reverse_outline_plans WHERE project_id=? ORDER BY sequence DESC",
            (project_id,),
        )
        items = []
        for row in rows:
            events = self.db.all(
                "SELECT * FROM reverse_outline_plan_events WHERE plan_id=? ORDER BY event_number",
                (row["id"],),
            )
            items.append(self._plan_document(row, events, include_events=False))
        return {
            "ok": True,
            "schemaVersion": "hapa.reverse-outline-plan-list.v1",
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "count": len(items),
            "items": items,
            "authority": _copy(AUTHORITY),
        }

    def replay_plan(self, project_id: str, plan_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM reverse_outline_plans WHERE id=? AND project_id=?",
            (plan_id, project_id),
        )
        if not row:
            raise ReverseOutlineError(
                "reverse_outline_plan_unknown",
                "reverse-outline plan does not belong to the project",
                status=404,
            )
        plan = json_load(row["plan_json"], {})
        failures: list[str] = []
        if plan.get("recordDigest") != row["record_digest"] or _record_digest(plan) != row["record_digest"]:
            failures.append("plan record digest mismatch")
        event_rows = self.db.all(
            "SELECT * FROM reverse_outline_plan_events WHERE plan_id=? ORDER BY event_number",
            (plan_id,),
        )
        prior: dict[str, Any] | None = None
        events: list[dict[str, Any]] = []
        for expected_number, event_row in enumerate(event_rows, start=1):
            event = json_load(event_row["record_json"], {})
            events.append(event)
            if int(event.get("eventNumber") or 0) != expected_number:
                failures.append(f"event {event_row['id']} number mismatch")
            if event.get("parentEventId") != (prior.get("eventId") if prior else None):
                failures.append(f"event {event_row['id']} parent mismatch")
            if event.get("parentEventDigest") != (prior.get("recordDigest") if prior else None):
                failures.append(f"event {event_row['id']} parent digest mismatch")
            if event.get("planRecordDigest") != row["record_digest"]:
                failures.append(f"event {event_row['id']} plan digest mismatch")
            if event.get("recordDigest") != event_row["record_digest"] or _record_digest(event) != event_row["record_digest"]:
                failures.append(f"event {event_row['id']} record digest mismatch")
            prior = event
        if not events or events[0].get("eventType") != "proposed":
            failures.append("event chain does not begin with proposed")
        if len(events) > 2:
            failures.append("event chain extends past its terminal action")
        current_head = self._project_head(project_id)
        current_hierarchy = self._hierarchy_tail(
            project_id,
            current_head["manuscriptVersionId"],
        )
        source_still_current = (
            plan.get("source", {}).get("manuscriptVersionId") == current_head["manuscriptVersionId"]
            and plan.get("source", {}).get("manuscriptDigest") == current_head["manuscriptDigest"]
            and plan.get("source", {}).get("hierarchyManifestId")
            == current_hierarchy["hierarchyManifestId"]
            and plan.get("source", {}).get("hierarchyProjectionDigest")
            == current_hierarchy["hierarchyProjectionDigest"]
            and plan.get("source", {}).get("hierarchyRevisionNumber")
            == current_hierarchy["hierarchyRevisionNumber"]
            and plan.get("source", {}).get("hierarchyCurrentCorrectionId")
            == current_hierarchy["hierarchyCurrentCorrectionId"]
        )
        return {
            "ok": not failures,
            "schemaVersion": PLAN_REPLAY_SCHEMA_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "planId": plan_id,
            "planRecordDigest": row["record_digest"],
            "eventCount": len(events),
            "currentStatus": events[-1].get("status") if events else "invalid-no-events",
            "appendOnlyChainValid": not failures,
            "recordDigestsValid": not any("digest mismatch" in item for item in failures),
            "failures": failures,
            "sourceStillCurrent": source_still_current,
            "historicalPlansRemainReadableWhenSourceAdvances": True,
            "manuscriptMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "deterministic": True,
            "authority": _copy(AUTHORITY),
        }


def plan_action_from_request(
    store: ReverseOutlineStore,
    project_id: str,
    plan_id: str,
    value: Mapping[str, Any],
    *,
    actor_id: str = "human:operator",
) -> dict[str, Any]:
    request = _closed(
        value,
        {
            "schemaVersion", "action", "expectedCurrentEventId",
            "expectedCurrentEventDigest", "rationale",
        },
        "reverseOutlinePlanEventRequest",
    )
    if request["schemaVersion"] != PLAN_EVENT_REQUEST_SCHEMA_VERSION:
        raise ReverseOutlineError(
            "reverse_outline_input_invalid",
            "reverseOutlinePlanEventRequest.schemaVersion is unsupported",
            status=400,
        )
    return store.append_plan_action(
        project_id,
        plan_id,
        str(request["action"]),
        expected_current_event_id=request["expectedCurrentEventId"],
        expected_current_event_digest=request["expectedCurrentEventDigest"],
        rationale=request["rationale"],
        actor_id=actor_id,
    )
