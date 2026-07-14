from __future__ import annotations

import copy
import re
from collections import Counter
from typing import Any, Iterable, Mapping

from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now


COMMAND_VERSION = "hapa.semantic-review-command.v1"
RECORD_VERSION = "hapa.semantic-review-record.v1"
PROJECTION_VERSION = "hapa.semantic-review-projection.v1"
REPLAY_VERSION = "hapa.semantic-review-replay.v1"
RECOVERY_VERSION = "hapa.semantic-review-recovery.v1"

SOURCE_KINDS = (
    "story-object-revision",
    "semantic-assertion-revision",
    "semantic-distillation-candidate",
    "review-derived-candidate",
)
CANDIDATE_CLASSES = ("story-object", "relationship", "card-answer")
OPERATIONS = ("accept", "reject", "correct", "merge", "split", "supersede")
DISPOSITIONS = {
    "accept": "accepted-non-canon",
    "reject": "rejected",
    "correct": "corrected",
    "merge": "merged",
    "split": "split",
    "supersede": "superseded",
}
CARD_ANSWER_STATUSES = (
    "supported",
    "conflicting",
    "insufficient-evidence",
    "not-applicable",
)
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,239}$")

AUTHORITY = {
    "layer": "semantic-candidate-review",
    "humanDecisionRequired": True,
    "candidateHistoryPreserved": True,
    "storyObjectMutationPerformed": False,
    "semanticSourceMutationPerformed": False,
    "cardAnswerMutationPerformed": False,
    "canonMutationPerformed": False,
    "acceptedHeadMutationPerformed": False,
    "externalMutationPerformed": False,
}

TRUTH_BOUNDARY = (
    "The semantic review workbench appends human decisions over immutable candidate revisions. "
    "Accepted and derived results remain non-canon review candidates. Corrections, merges, splits, "
    "and supersessions preserve every source revision and never mutate Story Objects, semantic "
    "assertions, Card answers, canon, source prose, or the accepted manuscript head."
)


class SemanticReviewError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _exact(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticReviewError("semantic_review_contract_invalid", f"{path} must be an object", status=400)
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise SemanticReviewError(
            "semantic_review_contract_invalid",
            f"{path} does not match its closed contract (missing={missing}; extra={extra})",
            status=400,
        )
    return value


def _text(value: Any, path: str, maximum: int = 20_000, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SemanticReviewError("semantic_review_contract_invalid", f"{path} must be non-empty text", status=400)
    if len(value) > maximum:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path} exceeds {maximum} characters", status=400
        )
    return value.strip()


def _identifier(value: Any, path: str, *, nullable: bool = False) -> str | None:
    result = _text(value, path, 240, nullable=nullable)
    if result is not None and not IDENTIFIER.fullmatch(result):
        raise SemanticReviewError("semantic_review_contract_invalid", f"{path} is not a valid identifier", status=400)
    return result


def _sha(value: Any, path: str, *, nullable: bool = False) -> str | None:
    result = _text(value, path, 64, nullable=nullable)
    if result is not None and not HEX_64.fullmatch(result):
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path} must be a lowercase SHA-256 digest", status=400
        )
    return result


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path} must be between zero and one", status=400
        )
    return float(value)


def _human_actor(value: Any) -> str:
    actor = str(_identifier(value, "actorId"))
    if not actor.startswith("human:"):
        raise SemanticReviewError(
            "semantic_review_authority_invalid", "semantic review decisions require a human actor", status=403
        )
    return actor


def _string_list(value: Any, path: str, *, maximum: int = 256) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path} must be an array with at most {maximum} items", status=400
        )
    result = [str(_sha(item, f"{path}[{index}]")) for index, item in enumerate(value)]
    if result != sorted(set(result)):
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path} must be sorted and unique", status=400
        )
    return result


def _details(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SemanticReviewError("semantic_review_contract_invalid", f"{path} must be an object", status=400)
    kind = value.get("kind")
    if kind == "story-object":
        item = _exact(value, {"kind", "storyObjectType", "label"}, path)
        _text(item["storyObjectType"], f"{path}.storyObjectType", 240)
        _text(item["label"], f"{path}.label", 500)
    elif kind == "relationship":
        item = _exact(
            value,
            {"kind", "relationshipType", "sourceLabel", "targetLabel", "direction"},
            path,
        )
        _text(item["relationshipType"], f"{path}.relationshipType", 240)
        _text(item["sourceLabel"], f"{path}.sourceLabel", 500)
        _text(item["targetLabel"], f"{path}.targetLabel", 500)
        if item["direction"] not in {"directed", "undirected", "unknown"}:
            raise SemanticReviewError(
                "semantic_review_contract_invalid", f"{path}.direction is unsupported", status=400
            )
    elif kind == "card-answer":
        item = _exact(value, {"kind", "cardId", "cardRevisionId", "status"}, path)
        _identifier(item["cardId"], f"{path}.cardId")
        _identifier(item["cardRevisionId"], f"{path}.cardRevisionId")
        if item["status"] not in CARD_ANSWER_STATUSES:
            raise SemanticReviewError(
                "semantic_review_contract_invalid", f"{path}.status is unsupported", status=400
            )
    else:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.kind must name a supported candidate class", status=400
        )
    return item


def _source_reference(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"sourceKind", "revisionId", "revisionDigest"}, path)
    if item["sourceKind"] not in SOURCE_KINDS:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.sourceKind is unsupported", status=400
        )
    _identifier(item["revisionId"], f"{path}.revisionId")
    _sha(item["revisionDigest"], f"{path}.revisionDigest")
    return item


def _output(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        {"candidateId", "revisionId", "details", "statement", "confidence", "sourceAnchorDigests"},
        path,
    )
    _identifier(item["candidateId"], f"{path}.candidateId")
    _identifier(item["revisionId"], f"{path}.revisionId")
    _details(item["details"], f"{path}.details")
    _text(item["statement"], f"{path}.statement", 20_000)
    _confidence(item["confidence"], f"{path}.confidence")
    _string_list(item["sourceAnchorDigests"], f"{path}.sourceAnchorDigests")
    return item


def _operation(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"operationId", "operation", "sourceCandidates", "outputs", "rationale"}, path)
    _identifier(item["operationId"], f"{path}.operationId")
    if item["operation"] not in OPERATIONS:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.operation is unsupported", status=400
        )
    if not isinstance(item["sourceCandidates"], list) or not item["sourceCandidates"]:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.sourceCandidates must not be empty", status=400
        )
    sources = [
        _source_reference(raw, f"{path}.sourceCandidates[{index}]")
        for index, raw in enumerate(item["sourceCandidates"])
    ]
    source_keys = [(source["sourceKind"], source["revisionId"]) for source in sources]
    if source_keys != sorted(set(source_keys)):
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.sourceCandidates must be sorted and unique", status=400
        )
    if not isinstance(item["outputs"], list):
        raise SemanticReviewError("semantic_review_contract_invalid", f"{path}.outputs must be an array", status=400)
    outputs = [_output(raw, f"{path}.outputs[{index}]") for index, raw in enumerate(item["outputs"])]
    output_ids = [output["revisionId"] for output in outputs]
    if output_ids != sorted(set(output_ids)):
        raise SemanticReviewError(
            "semantic_review_contract_invalid", f"{path}.outputs must be sorted by unique revisionId", status=400
        )
    operation = item["operation"]
    valid_cardinality = (
        (operation in {"accept", "reject"} and len(sources) == 1 and not outputs)
        or (operation in {"correct", "supersede"} and len(sources) == 1 and len(outputs) == 1)
        or (operation == "merge" and len(sources) >= 2 and len(outputs) == 1)
        or (operation == "split" and len(sources) == 1 and len(outputs) >= 2)
    )
    if not valid_cardinality:
        raise SemanticReviewError(
            "semantic_review_operation_invalid", f"{path} has invalid source/output cardinality", status=400
        )
    _text(item["rationale"], f"{path}.rationale", 4_000)
    return item


def validate_semantic_review_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = copy.deepcopy(
        _exact(
            value,
            {
                "schemaVersion",
                "reviewId",
                "expectedParentReviewId",
                "expectedParentRecordDigest",
                "operations",
                "rationale",
            },
            "semanticReviewCommand",
        )
    )
    if command["schemaVersion"] != COMMAND_VERSION:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", "unsupported semantic review command version", status=400
        )
    _identifier(command["reviewId"], "semanticReviewCommand.reviewId")
    _identifier(command["expectedParentReviewId"], "semanticReviewCommand.expectedParentReviewId", nullable=True)
    _sha(command["expectedParentRecordDigest"], "semanticReviewCommand.expectedParentRecordDigest", nullable=True)
    if (command["expectedParentReviewId"] is None) is not (command["expectedParentRecordDigest"] is None):
        raise SemanticReviewError(
            "semantic_review_parent_invalid", "parent ID and digest must be supplied together", status=400
        )
    if not isinstance(command["operations"], list) or not command["operations"] or len(command["operations"]) > 128:
        raise SemanticReviewError(
            "semantic_review_contract_invalid", "semanticReviewCommand.operations must contain 1 through 128 items", status=400
        )
    operations = [
        _operation(raw, f"semanticReviewCommand.operations[{index}]")
        for index, raw in enumerate(command["operations"])
    ]
    operation_ids = [item["operationId"] for item in operations]
    if operation_ids != sorted(set(operation_ids)):
        raise SemanticReviewError(
            "semantic_review_contract_invalid", "operations must be sorted by unique operationId", status=400
        )
    source_keys = [
        (source["sourceKind"], source["revisionId"])
        for operation in operations
        for source in operation["sourceCandidates"]
    ]
    if len(source_keys) != len(set(source_keys)):
        raise SemanticReviewError(
            "semantic_review_operation_invalid", "a source candidate may be decided only once per review", status=400
        )
    output_ids = [output["revisionId"] for operation in operations for output in operation["outputs"]]
    if len(output_ids) != len(set(output_ids)):
        raise SemanticReviewError(
            "semantic_review_operation_invalid", "derived revision IDs must be unique across the review", status=400
        )
    _text(command["rationale"], "semanticReviewCommand.rationale", 4_000)
    serialized = json_dump(command)
    if "/Users/" in serialized or "file://" in serialized:
        raise SemanticReviewError(
            "semantic_review_private_path_rejected", "semantic review commands cannot expose private paths", status=400
        )
    return command


def _authority() -> dict[str, Any]:
    return copy.deepcopy(AUTHORITY)


def _origin(source_kind: str, *, review_id: str | None = None, operation_id: str | None = None,
            source_revision_ids: Iterable[str] = ()) -> dict[str, Any]:
    return {
        "type": source_kind,
        "reviewId": review_id,
        "operationId": operation_id,
        "sourceRevisionIds": sorted(source_revision_ids),
    }


def _binding(
    project_id: str,
    manuscript_version_id: str | None,
    manuscript_digest: str | None,
    *,
    hierarchy_manifest_id: str | None = None,
    hierarchy_projection_digest: str | None = None,
    hierarchy_unit_id: str | None = None,
    hierarchy_unit_digest: str | None = None,
) -> dict[str, Any]:
    return {
        "projectId": project_id,
        "manuscriptVersionId": manuscript_version_id,
        "manuscriptDigest": manuscript_digest,
        "hierarchyManifestId": hierarchy_manifest_id,
        "hierarchyProjectionDigest": hierarchy_projection_digest,
        "hierarchyUnitId": hierarchy_unit_id,
        "hierarchyUnitDigest": hierarchy_unit_digest,
        "bindingStatus": "exact-manuscript-version" if manuscript_version_id and manuscript_digest else "revision-only",
    }


def _candidate_class(details: Mapping[str, Any]) -> str:
    return str(details["kind"])


def _candidate_document(
    *,
    candidate_id: str,
    revision_id: str,
    revision_digest: str,
    source_kind: str,
    project_id: str,
    details: Mapping[str, Any],
    statement: str,
    confidence: float,
    truth_status: str,
    source_anchor_digests: Iterable[str],
    source_bindings: Iterable[Mapping[str, Any]],
    origin: Mapping[str, Any],
) -> dict[str, Any]:
    bindings = sorted(
        (copy.deepcopy(dict(binding)) for binding in source_bindings),
        key=lambda item: json_dump(item),
    )
    return {
        "candidateId": candidate_id,
        "revisionId": revision_id,
        "revisionDigest": revision_digest,
        "sourceKind": source_kind,
        "projectId": project_id,
        "candidateClass": _candidate_class(details),
        "details": copy.deepcopy(dict(details)),
        "statement": statement,
        "confidence": float(confidence),
        "truthStatus": truth_status,
        "sourceAnchorDigests": sorted(set(source_anchor_digests)),
        "sourceBindings": bindings,
        "origin": copy.deepcopy(dict(origin)),
        "authority": _authority(),
    }


def _derived_digest(candidate: Mapping[str, Any]) -> str:
    material = {key: value for key, value in candidate.items() if key != "revisionDigest"}
    return _digest(material)


def _label(payload: Mapping[str, Any], fallback: str) -> str:
    for key in ("name", "title", "label", "summary", "description", "event"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:500]
    return fallback[:500]


def _statement(payload: Mapping[str, Any], fallback: str) -> str:
    for key in ("summary", "description", "event", "statement", "name", "title"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:20_000]
    return fallback[:20_000]


def _claim_story_object_type(claim_type: str) -> str:
    lowered = claim_type.lower()
    for needles, result in (
        (("character", "person", "entity"), "character"),
        (("scene", "beat"), "scene"),
        (("plot", "causal", "event", "action"), "plot_point"),
        (("time", "chronolog", "timeline"), "timeline_event"),
        (("world", "system", "place", "location"), "world"),
    ):
        if any(needle in lowered for needle in needles):
            return result
    return "semantic_claim"


class SemanticReviewWorkbench:
    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS semantic_review_records(
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT UNIQUE NOT NULL,
              project_id TEXT NOT NULL REFERENCES projects(id),
              record_number INTEGER NOT NULL,
              parent_id TEXT REFERENCES semantic_review_records(id),
              command_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,record_number),
              UNIQUE(parent_id)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_review_project
              ON semantic_review_records(project_id,record_number);
            CREATE TRIGGER IF NOT EXISTS semantic_review_records_no_update
            BEFORE UPDATE ON semantic_review_records
            BEGIN SELECT RAISE(ABORT,'Semantic review records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS semantic_review_records_no_delete
            BEFORE DELETE ON semantic_review_records
            BEGIN SELECT RAISE(ABORT,'Semantic review records are append-only'); END;
            """
        )
        self.db.connection.commit()

    def _version_digest(self, project_id: str, version_id: str | None) -> str | None:
        if version_id is None:
            return None
        row = self.db.one(
            "SELECT content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not row:
            raise SemanticReviewError(
                "semantic_review_source_binding_invalid", "candidate manuscript version does not belong to the project"
            )
        return row["content_digest"]

    def _story_object_candidates(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT r.*,o.project_id,o.object_type,o.stable_key
               FROM story_object_revisions r
               JOIN story_objects o ON o.id=r.story_object_id
               WHERE o.project_id=? ORDER BY r.created_at,r.id""",
            (project_id,),
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            payload = json_load(row["payload_json"], None)
            refs = json_load(row["source_refs_json"], None)
            if not isinstance(payload, dict) or not isinstance(refs, list):
                raise SemanticReviewError(
                    "semantic_review_source_tampered", "stored Story Object revision JSON is invalid"
                )
            version_ids = sorted(
                {
                    ref.get("manuscriptVersionId")
                    for ref in refs
                    if isinstance(ref, dict) and isinstance(ref.get("manuscriptVersionId"), str)
                }
            )
            bindings = [
                _binding(project_id, version_id, self._version_digest(project_id, version_id))
                for version_id in version_ids
            ] or [_binding(project_id, None, None)]
            revision_material = {
                "revisionId": row["id"],
                "storyObjectId": row["story_object_id"],
                "revisionNumber": row["revision_number"],
                "parentRevisionId": row["parent_revision_id"],
                "payload": payload,
                "sourceRefs": refs,
                "truthStatus": row["truth_status"],
                "confidence": row["confidence"],
                "derivedBy": row["derived_by"],
                "actorId": row["actor_id"],
                "createdAt": row["created_at"],
            }
            label = _label(payload, row["stable_key"])
            result.append(
                _candidate_document(
                    candidate_id=row["story_object_id"],
                    revision_id=row["id"],
                    revision_digest=_digest(revision_material),
                    source_kind="story-object-revision",
                    project_id=project_id,
                    details={"kind": "story-object", "storyObjectType": row["object_type"], "label": label},
                    statement=_statement(payload, label),
                    confidence=float(row["confidence"] if row["confidence"] is not None else 0.5),
                    truth_status=row["truth_status"],
                    source_anchor_digests=(_digest(ref) for ref in refs),
                    source_bindings=bindings,
                    origin=_origin("story-object-revision"),
                )
            )
        return result

    def _semantic_assertion_candidates(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT r.*,a.project_id,a.assertion_type,b.manuscript_version_id
               FROM semantic_assertion_revisions r
               JOIN semantic_assertions a ON a.id=r.semantic_id
               JOIN semantic_batches b ON b.id=r.batch_id
               WHERE a.project_id=? ORDER BY r.created_at,r.id""",
            (project_id,),
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            payload = json_load(row["payload_json"], None)
            if not isinstance(payload, dict) or _digest(payload) != row["payload_digest"]:
                raise SemanticReviewError(
                    "semantic_review_source_tampered", "stored semantic assertion revision digest does not replay"
                )
            assertion_type = row["assertion_type"]
            raw_details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
            if assertion_type == "claim":
                claim_type = str(raw_details.get("claimType") or "semantic-claim")
                details = {
                    "kind": "story-object",
                    "storyObjectType": _claim_story_object_type(claim_type),
                    "label": str(payload.get("predicate") or claim_type)[:500],
                }
            elif assertion_type == "relationship":
                details = {
                    "kind": "relationship",
                    "relationshipType": str(raw_details.get("relationship") or payload.get("predicate") or "relationship")[:240],
                    "sourceLabel": str(raw_details.get("sourceObjectId") or payload.get("subject", {}).get("id") or "unknown-source")[:500],
                    "targetLabel": str(raw_details.get("targetObjectId") or "unknown-target")[:500],
                    "direction": str(raw_details.get("direction") or "unknown"),
                }
            elif assertion_type == "card-answer":
                details = {
                    "kind": "card-answer",
                    "cardId": str(raw_details.get("cardId")),
                    "cardRevisionId": str(raw_details.get("cardRevisionId")),
                    "status": str(raw_details.get("status")),
                }
            else:
                raise SemanticReviewError(
                    "semantic_review_source_tampered", "stored semantic assertion type is unsupported"
                )
            anchors = [
                anchor
                for field in ("evidence", "counterevidence")
                for anchor in payload.get(field, [])
                if isinstance(anchor, dict)
            ]
            version_id = row["manuscript_version_id"]
            result.append(
                _candidate_document(
                    candidate_id=row["semantic_id"],
                    revision_id=row["id"],
                    revision_digest=row["payload_digest"],
                    source_kind="semantic-assertion-revision",
                    project_id=project_id,
                    details=details,
                    statement=str(payload.get("statement") or "Semantic candidate")[:20_000],
                    confidence=float(row["confidence"]),
                    truth_status=row["truth_status"],
                    source_anchor_digests=(_digest(anchor) for anchor in anchors),
                    source_bindings=[
                        _binding(project_id, version_id, self._version_digest(project_id, version_id))
                    ],
                    origin=_origin("semantic-assertion-revision"),
                )
            )
        return result

    def _distillation_candidates(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT c.*,b.payload_digest AS batch_digest
               FROM semantic_distillation_candidates c
               JOIN semantic_distillation_batches b ON b.id=c.batch_id
               WHERE c.project_id=? ORDER BY c.created_at,c.revision_id""",
            (project_id,),
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            payload = json_load(row["payload_json"], None)
            if not isinstance(payload, dict) or _digest(payload) != row["payload_digest"]:
                raise SemanticReviewError(
                    "semantic_review_source_tampered", "stored distillation candidate digest does not replay"
                )
            semantic_kind = str(payload.get("semanticKind"))
            subject = payload.get("subject") if isinstance(payload.get("subject"), dict) else {}
            target = payload.get("object") if isinstance(payload.get("object"), dict) else {}
            if semantic_kind in {"relationship", "causal", "chronology", "reader-effect"}:
                details = {
                    "kind": "relationship",
                    "relationshipType": semantic_kind,
                    "sourceLabel": str(subject.get("label") or "unknown-source")[:500],
                    "targetLabel": str(target.get("label") or "unknown-target")[:500],
                    "direction": "directed" if semantic_kind != "relationship" else "unknown",
                }
            else:
                object_type = "world-system" if semantic_kind == "world-system" else str(subject.get("kind") or "entity")
                details = {
                    "kind": "story-object",
                    "storyObjectType": object_type,
                    "label": str(subject.get("label") or payload.get("candidateKey") or "semantic candidate")[:500],
                }
            source = payload.get("sourceBinding") if isinstance(payload.get("sourceBinding"), dict) else {}
            version_id = source.get("manuscriptVersionId")
            version_digest = self._version_digest(project_id, version_id)
            if source.get("projectId") != project_id or source.get("manuscriptDigest") != version_digest:
                raise SemanticReviewError(
                    "semantic_review_source_binding_invalid", "distillation candidate project/version binding is stale"
                )
            bindings = [
                _binding(
                    project_id,
                    version_id,
                    version_digest,
                    hierarchy_manifest_id=source.get("hierarchyManifestId"),
                    hierarchy_projection_digest=source.get("hierarchyProjectionDigest"),
                    hierarchy_unit_id=source.get("hierarchyUnitId"),
                    hierarchy_unit_digest=source.get("unitDigest"),
                )
            ]
            anchors = [payload.get("scopeAnchor"), *payload.get("evidence", []), *payload.get("counterevidence", [])]
            result.append(
                _candidate_document(
                    candidate_id=row["candidate_id"],
                    revision_id=row["revision_id"],
                    revision_digest=row["payload_digest"],
                    source_kind="semantic-distillation-candidate",
                    project_id=project_id,
                    details=details,
                    statement=str(payload.get("statement") or "Semantic candidate")[:20_000],
                    confidence=float(row["confidence"]),
                    truth_status="provider-candidate-non-canon",
                    source_anchor_digests=(_digest(anchor) for anchor in anchors if isinstance(anchor, dict)),
                    source_bindings=bindings,
                    origin=_origin("semantic-distillation-candidate"),
                )
            )
        return result

    def _base_catalog(self, project_id: str) -> dict[tuple[str, str], dict[str, Any]]:
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise SemanticReviewError("semantic_review_project_unknown", "project does not exist", status=404)
        catalog: dict[tuple[str, str], dict[str, Any]] = {}
        for candidate in (
            self._story_object_candidates(project_id)
            + self._semantic_assertion_candidates(project_id)
            + self._distillation_candidates(project_id)
        ):
            key = (candidate["sourceKind"], candidate["revisionId"])
            if key in catalog:
                raise SemanticReviewError(
                    "semantic_review_source_collision", "candidate source identity is not unique"
                )
            catalog[key] = candidate
        return catalog

    @staticmethod
    def _source_ref(candidate: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "sourceKind": candidate["sourceKind"],
            "revisionId": candidate["revisionId"],
            "revisionDigest": candidate["revisionDigest"],
        }

    def _resolve_operation_sources(
        self,
        operation: Mapping[str, Any],
        catalog: Mapping[tuple[str, str], dict[str, Any]],
    ) -> list[dict[str, Any]]:
        resolved: list[dict[str, Any]] = []
        for reference in operation["sourceCandidates"]:
            key = (reference["sourceKind"], reference["revisionId"])
            candidate = catalog.get(key)
            if candidate is None:
                raise SemanticReviewError(
                    "semantic_review_candidate_unknown", f"candidate revision does not exist: {reference['revisionId']}", status=404
                )
            if candidate["revisionDigest"] != reference["revisionDigest"]:
                raise SemanticReviewError(
                    "semantic_review_candidate_stale", f"candidate revision digest is stale: {reference['revisionId']}"
                )
            resolved.append(copy.deepcopy(candidate))
        return resolved

    def _validate_output_details(
        self,
        project_id: str,
        operation: Mapping[str, Any],
        sources: list[dict[str, Any]],
    ) -> None:
        source_classes = {candidate["candidateClass"] for candidate in sources}
        if len(source_classes) != 1:
            raise SemanticReviewError(
                "semantic_review_operation_invalid", "merge sources must share one candidate class", status=400
            )
        for output in operation["outputs"]:
            if output["details"]["kind"] not in source_classes:
                raise SemanticReviewError(
                    "semantic_review_operation_invalid", "derived candidates cannot change candidate class", status=400
                )
            details = output["details"]
            if details["kind"] == "relationship":
                for label in (details["sourceLabel"], details["targetLabel"]):
                    if not label.strip():
                        raise SemanticReviewError(
                            "semantic_review_operation_invalid", "relationship endpoints must remain explicit", status=400
                        )
            elif details["kind"] == "card-answer":
                card = self.db.one("SELECT current_revision_id FROM cards WHERE id=?", (details["cardId"],))
                revision = self.db.one("SELECT card_id FROM card_revisions WHERE id=?", (details["cardRevisionId"],))
                if not card or not revision or revision["card_id"] != details["cardId"]:
                    raise SemanticReviewError(
                        "semantic_review_card_binding_invalid", "derived Card answer cites an unknown Card revision"
                    )

    def _derive_candidates(
        self,
        project_id: str,
        review_id: str,
        operation: Mapping[str, Any],
        sources: list[dict[str, Any]],
        existing_revision_ids: set[str],
    ) -> list[dict[str, Any]]:
        if not operation["outputs"]:
            return []
        self._validate_output_details(project_id, operation, sources)
        available_anchors = {digest for source in sources for digest in source["sourceAnchorDigests"]}
        bindings_by_digest = {
            json_dump(binding): binding for source in sources for binding in source["sourceBindings"]
        }
        non_null_versions = {
            (binding["manuscriptVersionId"], binding["manuscriptDigest"])
            for binding in bindings_by_digest.values()
            if binding["manuscriptVersionId"] is not None
        }
        if len(non_null_versions) > 1:
            raise SemanticReviewError(
                "semantic_review_source_binding_invalid",
                "one derived candidate cannot merge different manuscript versions",
            )
        derived: list[dict[str, Any]] = []
        source_revision_ids = [candidate["revisionId"] for candidate in sources]
        for output in operation["outputs"]:
            if output["revisionId"] in existing_revision_ids:
                raise SemanticReviewError(
                    "semantic_review_revision_conflict", "derived revisionId is already in use"
                )
            if not set(output["sourceAnchorDigests"]).issubset(available_anchors):
                raise SemanticReviewError(
                    "semantic_review_evidence_invalid",
                    "derived candidate source anchors must be inherited from its source candidates",
                )
            candidate = _candidate_document(
                candidate_id=output["candidateId"],
                revision_id=output["revisionId"],
                revision_digest="",
                source_kind="review-derived-candidate",
                project_id=project_id,
                details=output["details"],
                statement=output["statement"],
                confidence=float(output["confidence"]),
                truth_status="human-reviewed-candidate-non-canon",
                source_anchor_digests=output["sourceAnchorDigests"],
                source_bindings=bindings_by_digest.values(),
                origin=_origin(
                    "review-derived-candidate",
                    review_id=review_id,
                    operation_id=operation["operationId"],
                    source_revision_ids=source_revision_ids,
                ),
            )
            candidate["revisionDigest"] = _derived_digest(candidate)
            existing_revision_ids.add(candidate["revisionId"])
            derived.append(candidate)
        return derived

    def _record_rows(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT * FROM semantic_review_records WHERE project_id=? ORDER BY record_number",
            (project_id,),
        )

    def _validate_record_row(
        self,
        row: Mapping[str, Any],
        expected_number: int,
        parent_id: str | None,
        parent_digest: str | None,
    ) -> dict[str, Any]:
        record = json_load(row["record_json"], None)
        if not isinstance(record, dict):
            raise SemanticReviewError("semantic_review_record_tampered", "stored review record JSON is invalid")
        supplied_digest = record.get("recordDigest")
        material = {key: value for key, value in record.items() if key != "recordDigest"}
        if supplied_digest != _digest(material) or supplied_digest != row["record_digest"]:
            raise SemanticReviewError("semantic_review_record_tampered", "stored review record digest does not replay")
        required = {
            "schemaVersion",
            "projectId",
            "recordNumber",
            "parentReviewId",
            "parentRecordDigest",
            "commandDigest",
            "command",
            "actorId",
            "resolvedSourceCandidates",
            "derivedCandidates",
            "authority",
            "createdAt",
            "recordDigest",
        }
        if set(record) != required or record["schemaVersion"] != RECORD_VERSION:
            raise SemanticReviewError("semantic_review_record_tampered", "stored review record contract drifted")
        command = validate_semantic_review_command(record["command"])
        if (
            record["projectId"] != row["project_id"]
            or record["recordNumber"] != expected_number
            or row["record_number"] != expected_number
            or record["parentReviewId"] != parent_id
            or row["parent_id"] != parent_id
            or record["parentRecordDigest"] != parent_digest
            or record["commandDigest"] != _digest(command)
            or row["command_digest"] != record["commandDigest"]
            or record["actorId"] != row["actor_id"]
            or record["createdAt"] != row["created_at"]
            or record["authority"] != AUTHORITY
        ):
            raise SemanticReviewError("semantic_review_record_tampered", "stored review record columns or lineage drifted")
        _human_actor(record["actorId"])
        return record

    def _rebuild(self, project_id: str) -> dict[str, Any]:
        catalog = self._base_catalog(project_id)
        review_history: dict[tuple[str, str], list[dict[str, Any]]] = {key: [] for key in catalog}
        records: list[dict[str, Any]] = []
        parent_id: str | None = None
        parent_digest: str | None = None
        for number, row in enumerate(self._record_rows(project_id), start=1):
            record = self._validate_record_row(row, number, parent_id, parent_digest)
            command = record["command"]
            resolved_sources: dict[tuple[str, str], dict[str, Any]] = {}
            derived_candidates: list[dict[str, Any]] = []
            existing_ids = {key[1] for key in catalog}
            for operation in command["operations"]:
                sources = self._resolve_operation_sources(operation, catalog)
                for source in sources:
                    resolved_sources[(source["sourceKind"], source["revisionId"])] = source
                derived = self._derive_candidates(
                    project_id, command["reviewId"], operation, sources, existing_ids
                )
                derived_candidates.extend(derived)
                history_item = {
                    "reviewId": command["reviewId"],
                    "recordDigest": record["recordDigest"],
                    "operationId": operation["operationId"],
                    "operation": operation["operation"],
                    "disposition": DISPOSITIONS[operation["operation"]],
                    "rationale": operation["rationale"],
                    "actorId": record["actorId"],
                    "createdAt": record["createdAt"],
                    "outputRevisionIds": [item["revisionId"] for item in derived],
                }
                for source in sources:
                    review_history.setdefault((source["sourceKind"], source["revisionId"]), []).append(
                        copy.deepcopy(history_item)
                    )
                for candidate in derived:
                    key = (candidate["sourceKind"], candidate["revisionId"])
                    catalog[key] = candidate
                    review_history[key] = []
            expected_sources = sorted(resolved_sources.values(), key=lambda item: (item["sourceKind"], item["revisionId"]))
            expected_derived = sorted(derived_candidates, key=lambda item: item["revisionId"])
            if record["resolvedSourceCandidates"] != expected_sources or record["derivedCandidates"] != expected_derived:
                raise SemanticReviewError(
                    "semantic_review_record_tampered", "stored review source or derived-candidate projection drifted"
                )
            records.append(record)
            parent_id = command["reviewId"]
            parent_digest = record["recordDigest"]
        return {
            "catalog": catalog,
            "reviewHistory": review_history,
            "records": records,
            "headReviewId": parent_id,
            "headRecordDigest": parent_digest,
        }

    def append_review(
        self,
        project_id: str,
        value: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        project_id = str(_identifier(project_id, "projectId"))
        actor_id = _human_actor(actor_id)
        command = validate_semantic_review_command(value)
        command_digest = _digest(command)
        existing = self.db.one("SELECT * FROM semantic_review_records WHERE id=?", (command["reviewId"],))
        if existing:
            if (
                existing["project_id"] != project_id
                or existing["command_digest"] != command_digest
                or existing["actor_id"] != actor_id
            ):
                raise SemanticReviewError(
                    "semantic_review_idempotency_conflict", "reviewId belongs to another decision"
                )
            record = json_load(existing["record_json"], None)
            if not isinstance(record, dict):
                raise SemanticReviewError("semantic_review_record_tampered", "stored review record JSON is invalid")
            return {**record, "idempotentReplay": True}

        with self.db.transaction() as cx:
            rebuilt = self._rebuild(project_id)
            if (
                command["expectedParentReviewId"],
                command["expectedParentRecordDigest"],
            ) != (rebuilt["headReviewId"], rebuilt["headRecordDigest"]):
                raise SemanticReviewError(
                    "semantic_review_parent_conflict", "review parent is stale; refresh the queue before deciding"
                )
            catalog = rebuilt["catalog"]
            resolved_sources: dict[tuple[str, str], dict[str, Any]] = {}
            derived_candidates: list[dict[str, Any]] = []
            existing_ids = {key[1] for key in catalog}
            for operation in command["operations"]:
                sources = self._resolve_operation_sources(operation, catalog)
                for source in sources:
                    resolved_sources[(source["sourceKind"], source["revisionId"])] = source
                derived_candidates.extend(
                    self._derive_candidates(
                        project_id, command["reviewId"], operation, sources, existing_ids
                    )
                )
            now = utc_now()
            record = {
                "schemaVersion": RECORD_VERSION,
                "projectId": project_id,
                "recordNumber": len(rebuilt["records"]) + 1,
                "parentReviewId": rebuilt["headReviewId"],
                "parentRecordDigest": rebuilt["headRecordDigest"],
                "commandDigest": command_digest,
                "command": command,
                "actorId": actor_id,
                "resolvedSourceCandidates": sorted(
                    resolved_sources.values(), key=lambda item: (item["sourceKind"], item["revisionId"])
                ),
                "derivedCandidates": sorted(derived_candidates, key=lambda item: item["revisionId"]),
                "authority": _authority(),
                "createdAt": now,
            }
            record["recordDigest"] = _digest(record)
            cx.execute(
                """INSERT INTO semantic_review_records(
                   id,project_id,record_number,parent_id,command_digest,record_json,record_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    command["reviewId"],
                    project_id,
                    record["recordNumber"],
                    record["parentReviewId"],
                    command_digest,
                    json_dump(record),
                    record["recordDigest"],
                    actor_id,
                    now,
                ),
            )
            event_id = self.db.append_event(
                "semantic-review.appended",
                "semantic-review",
                project_id,
                {
                    "reviewId": command["reviewId"],
                    "recordNumber": record["recordNumber"],
                    "recordDigest": record["recordDigest"],
                    "commandDigest": command_digest,
                    "parentReviewId": record["parentReviewId"],
                    "operationCounts": dict(Counter(item["operation"] for item in command["operations"])),
                    "sourceCandidateCount": len(record["resolvedSourceCandidates"]),
                    "derivedCandidateCount": len(record["derivedCandidates"]),
                    "canonMutationPerformed": False,
                    "acceptedHeadMutationPerformed": False,
                },
                actor_id=actor_id,
                causation_id=record["parentReviewId"],
                correlation_id=command["reviewId"],
                connection=cx,
            )
        return {**record, "eventId": event_id, "idempotentReplay": False}

    @staticmethod
    def _project_item(candidate: Mapping[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
        latest = history[-1] if history else None
        return {
            **copy.deepcopy(dict(candidate)),
            "review": {
                "status": latest["disposition"] if latest else "pending-human-review",
                "latestDecision": copy.deepcopy(latest),
                "decisionCount": len(history),
                "history": copy.deepcopy(history),
                "canonStatus": "not-canon",
                "canonMutationPerformed": False,
            },
        }

    def projection(
        self,
        project_id: str,
        *,
        candidate_class: str | None = None,
        story_object_type: str | None = None,
        relationship_type: str | None = None,
        review_status: str | None = None,
        source_kind: str | None = None,
        current_version_only: bool = False,
    ) -> dict[str, Any]:
        if candidate_class is not None and candidate_class not in CANDIDATE_CLASSES:
            raise SemanticReviewError("semantic_review_filter_invalid", "unsupported candidate class", status=400)
        if source_kind is not None and source_kind not in SOURCE_KINDS:
            raise SemanticReviewError("semantic_review_filter_invalid", "unsupported source kind", status=400)
        if review_status is not None and review_status not in {"pending-human-review", *DISPOSITIONS.values()}:
            raise SemanticReviewError("semantic_review_filter_invalid", "unsupported review status", status=400)
        if story_object_type is not None:
            _text(story_object_type, "storyObjectType", 240)
        if relationship_type is not None:
            _text(relationship_type, "relationshipType", 240)
        rebuilt = self._rebuild(str(_identifier(project_id, "projectId")))
        project = self.db.one(
            """SELECT p.current_manuscript_version_id,v.content_digest
               FROM projects p LEFT JOIN manuscript_versions v ON v.id=p.current_manuscript_version_id
               WHERE p.id=?""",
            (project_id,),
        )
        current_version_id = project["current_manuscript_version_id"] if project else None
        items = [
            self._project_item(candidate, rebuilt["reviewHistory"].get(key, []))
            for key, candidate in rebuilt["catalog"].items()
        ]
        for item in items:
            item["currentVersionBound"] = any(
                binding["manuscriptVersionId"] == current_version_id for binding in item["sourceBindings"]
            )
        def selected(item: Mapping[str, Any]) -> bool:
            details = item["details"]
            return (
                (candidate_class is None or item["candidateClass"] == candidate_class)
                and (story_object_type is None or details.get("storyObjectType") == story_object_type)
                and (relationship_type is None or details.get("relationshipType") == relationship_type)
                and (review_status is None or item["review"]["status"] == review_status)
                and (source_kind is None or item["sourceKind"] == source_kind)
                and (not current_version_only or item["currentVersionBound"])
            )
        items = sorted(
            (item for item in items if selected(item)),
            key=lambda item: (item["candidateClass"], item["sourceKind"], item["revisionId"]),
        )
        class_counts = Counter(item["candidateClass"] for item in items)
        story_counts = Counter(
            item["details"]["storyObjectType"]
            for item in items
            if item["candidateClass"] == "story-object"
        )
        relationship_counts = Counter(
            item["details"]["relationshipType"]
            for item in items
            if item["candidateClass"] == "relationship"
        )
        status_counts = Counter(item["review"]["status"] for item in items)
        source_counts = Counter(item["sourceKind"] for item in items)
        document = {
            "schemaVersion": PROJECTION_VERSION,
            "projectId": project_id,
            "currentManuscriptVersionId": current_version_id,
            "currentManuscriptDigest": project["content_digest"] if project else None,
            "reviewHead": {
                "reviewId": rebuilt["headReviewId"],
                "recordDigest": rebuilt["headRecordDigest"],
            },
            "reviewCount": len(rebuilt["records"]),
            "items": items,
            "counts": {
                "total": len(items),
                "byCandidateClass": dict(sorted(class_counts.items())),
                "byStoryObjectType": dict(sorted(story_counts.items())),
                "byRelationshipType": dict(sorted(relationship_counts.items())),
                "byReviewStatus": dict(sorted(status_counts.items())),
                "bySourceKind": dict(sorted(source_counts.items())),
            },
            "coverage": {
                "storyObjectTypes": sorted(story_counts),
                "relationshipTypes": sorted(relationship_counts),
                "cardAnswerCandidateCount": class_counts.get("card-answer", 0),
            },
            "authority": _authority(),
            "truthBoundary": TRUTH_BOUNDARY,
        }
        document["projectionDigest"] = _digest(document)
        return document

    def queue(self, project_id: str, **filters: Any) -> dict[str, Any]:
        return self.projection(project_id, **filters)

    def replay(self, project_id: str, review_id: str) -> dict[str, Any]:
        rebuilt = self._rebuild(str(_identifier(project_id, "projectId")))
        record = next((item for item in rebuilt["records"] if item["command"]["reviewId"] == review_id), None)
        if record is None:
            raise SemanticReviewError("semantic_review_unknown", "review record does not exist", status=404)
        return {
            "schemaVersion": REPLAY_VERSION,
            "projectId": project_id,
            "reviewId": review_id,
            "recordNumber": record["recordNumber"],
            "recordDigest": record["recordDigest"],
            "valid": True,
            "writePerformed": False,
            "sourceCandidateCount": len(record["resolvedSourceCandidates"]),
            "derivedCandidateCount": len(record["derivedCandidates"]),
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        projection = self.projection(str(_identifier(project_id, "projectId")))
        return {
            "schemaVersion": RECOVERY_VERSION,
            "projectId": project_id,
            "valid": True,
            "writePerformed": False,
            "reviewCount": projection["reviewCount"],
            "candidateCount": projection["counts"]["total"],
            "projectionDigest": projection["projectionDigest"],
            "headReviewId": projection["reviewHead"]["reviewId"],
            "headRecordDigest": projection["reviewHead"]["recordDigest"],
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }


__all__ = [
    "AUTHORITY",
    "CANDIDATE_CLASSES",
    "COMMAND_VERSION",
    "DISPOSITIONS",
    "OPERATIONS",
    "PROJECTION_VERSION",
    "RECORD_VERSION",
    "RECOVERY_VERSION",
    "REPLAY_VERSION",
    "SOURCE_KINDS",
    "SemanticReviewError",
    "SemanticReviewWorkbench",
    "TRUTH_BOUNDARY",
    "validate_semantic_review_command",
]
