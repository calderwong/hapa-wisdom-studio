from __future__ import annotations

import copy
import re
import sqlite3
from datetime import datetime
from typing import Any, Mapping, Sequence

from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now


COMMAND_VERSION = "hapa.character-coreference-command.v1"
RESOLUTION_VERSION = "hapa.character-coreference-resolution.v1"
PROJECTION_VERSION = "hapa.character-coreference-projection.v1"
REPLAY_VERSION = "hapa.character-coreference-replay.v1"

OPERATIONS = ("merge", "keep-separate", "defer", "reverse")
EVIDENCE_ROLES = (
    "supports-same-character",
    "supports-distinct-character",
    "ambiguous",
    "reversal",
)
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
HEX_64_RE = re.compile(r"^[a-f0-9]{64}$")

AUTHORITY = {
    "layer": "character-coreference-projection",
    "sourceTruthPreserved": True,
    "aliasesDeleted": False,
    "storyObjectsMutated": False,
    "manuscriptHeadMutated": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
    "reversibleByAppend": True,
}

TRUTH_BOUNDARY = (
    "Character coreference is a reversible projection over immutable alias mentions and exact source spans. "
    "Confirmed merges require an explicit human decision and never rewrite an alias, Character object, manuscript "
    "head, or canon. Provider and deterministic uncertainty remains a separate active collision until a later "
    "human resolution cites new source evidence and explicitly supersedes it."
)


class CharacterCoreferenceError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _exact(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must match its closed contract",
            status=400,
        )
    return _copy(dict(value))


def _identifier(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be a bounded portable identifier",
            status=400,
        )
    return value


def _text(
    value: Any,
    path: str,
    *,
    maximum: int = 4_000,
    nullable: bool = False,
) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be bounded non-empty text",
            status=400,
        )
    return value


def _sha256(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not HEX_64_RE.fullmatch(value):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be a lowercase SHA-256 digest",
            status=400,
        )
    return value


def _timestamp(value: Any, path: str) -> str:
    text = _text(value, path, maximum=100)
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError as error:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be an ISO date-time",
            status=400,
        ) from error
    if parsed.tzinfo is None:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must include a timezone",
            status=400,
        )
    return str(text)


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be a number from zero to one",
            status=400,
        )
    return float(value)


def _id_array(
    value: Any,
    path: str,
    *,
    maximum: int = 64,
    canonical_order: bool = True,
) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must be a bounded identifier array",
            status=400,
        )
    result = [str(_identifier(item, f"{path}[]")) for item in value]
    if len(result) != len(set(result)):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must not contain duplicates",
            status=400,
        )
    if canonical_order and result != sorted(result):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            f"{path} must use canonical identifier order",
            status=400,
        )
    return result


def _validate_alias(value: Any, path: str) -> dict[str, Any]:
    alias = _exact(value, {"aliasId", "surfaceForm", "characterObjectId"}, path)
    _identifier(alias["aliasId"], f"{path}.aliasId")
    _text(alias["surfaceForm"], f"{path}.surfaceForm", maximum=240)
    _identifier(alias["characterObjectId"], f"{path}.characterObjectId", nullable=True)
    return alias


def _validate_evidence(value: Any, path: str) -> dict[str, Any]:
    evidence = _exact(
        value,
        {
            "evidenceId", "aliasId", "sourceType", "projectId", "sourceDocumentId",
            "sourceDocumentDigest", "manuscriptVersionId", "manuscriptDigest", "chunkId",
            "chunkDigest", "spanStartOffset", "spanEndOffset", "quote", "quoteDigest",
            "mentionStartOffset", "mentionEndOffset", "mentionText", "mentionDigest",
            "evidenceRole", "truthStatus", "recordDigest",
        },
        path,
    )
    for key in ("evidenceId", "aliasId", "projectId", "sourceDocumentId", "manuscriptVersionId", "chunkId"):
        _identifier(evidence[key], f"{path}.{key}")
    if evidence["sourceType"] != "manuscript-span" or evidence["truthStatus"] != "source-text":
        raise CharacterCoreferenceError(
            "coreference_evidence_invalid",
            "coreference evidence must remain exact manuscript source text",
            status=400,
        )
    for key in (
        "sourceDocumentDigest", "manuscriptDigest", "chunkDigest", "quoteDigest",
        "mentionDigest", "recordDigest",
    ):
        _sha256(evidence[key], f"{path}.{key}")
    for key in ("spanStartOffset", "spanEndOffset", "mentionStartOffset", "mentionEndOffset"):
        if isinstance(evidence[key], bool) or not isinstance(evidence[key], int) or evidence[key] < 0:
            raise CharacterCoreferenceError(
                "coreference_evidence_invalid",
                f"{path}.{key} must be a non-negative Unicode code-point offset",
                status=400,
            )
    if not (
        evidence["spanStartOffset"] < evidence["spanEndOffset"]
        and evidence["spanStartOffset"] <= evidence["mentionStartOffset"]
        < evidence["mentionEndOffset"] <= evidence["spanEndOffset"]
    ):
        raise CharacterCoreferenceError(
            "coreference_evidence_invalid",
            "mention offsets must form a non-empty subspan of the evidence quote",
            status=400,
        )
    _text(evidence["quote"], f"{path}.quote", maximum=4_000)
    _text(evidence["mentionText"], f"{path}.mentionText", maximum=240)
    if evidence["evidenceRole"] not in EVIDENCE_ROLES:
        raise CharacterCoreferenceError(
            "coreference_evidence_invalid",
            f"{path}.evidenceRole is unsupported",
            status=400,
        )
    expected = _digest({key: item for key, item in evidence.items() if key != "recordDigest"})
    if evidence["recordDigest"] != expected:
        raise CharacterCoreferenceError(
            "coreference_evidence_digest_mismatch",
            "coreference evidence digest mismatch",
            status=400,
        )
    return evidence


def _validate_provenance(value: Any, path: str = "provenance") -> dict[str, Any]:
    provenance = _exact(
        value,
        {
            "actorId", "actorType", "executionId", "runId", "providerId", "modelId",
            "invocationId", "method", "methodVersion", "truthStatus",
        },
        path,
    )
    _identifier(provenance["actorId"], f"{path}.actorId")
    for key in ("executionId", "runId", "providerId", "modelId", "invocationId"):
        _identifier(provenance[key], f"{path}.{key}", nullable=True)
    _identifier(provenance["method"], f"{path}.method")
    _identifier(provenance["methodVersion"], f"{path}.methodVersion")
    actor_type = provenance["actorType"]
    if actor_type not in {"human", "provider-model", "deterministic-extractor"}:
        raise CharacterCoreferenceError(
            "coreference_provenance_invalid",
            "coreference actor type is unsupported",
            status=400,
        )
    runtime_fields = ("executionId", "runId", "providerId", "modelId", "invocationId")
    if actor_type == "human":
        if not provenance["actorId"].startswith("human:") or any(
            provenance[key] is not None for key in ("providerId", "modelId", "invocationId")
        ) or provenance["truthStatus"] != "human-decision":
            raise CharacterCoreferenceError(
                "coreference_provenance_invalid",
                "human decisions require a human identity and cannot claim provider execution",
                status=400,
            )
    elif actor_type == "provider-model":
        if any(provenance[key] is None for key in runtime_fields) or provenance["truthStatus"] != "provider-hypothesis":
            raise CharacterCoreferenceError(
                "coreference_provenance_invalid",
                "provider hypotheses require complete execution, run, model, and invocation provenance",
                status=400,
            )
    else:
        if not provenance["actorId"].startswith("system:") or provenance["executionId"] is None:
            raise CharacterCoreferenceError(
                "coreference_provenance_invalid",
                "deterministic candidates require a system actor and execution identity",
                status=400,
            )
        if any(provenance[key] is not None for key in ("providerId", "modelId", "invocationId")):
            raise CharacterCoreferenceError(
                "coreference_provenance_invalid",
                "deterministic extraction cannot claim provider execution",
                status=400,
            )
        if provenance["truthStatus"] != "deterministic-candidate":
            raise CharacterCoreferenceError(
                "coreference_provenance_invalid",
                "deterministic extraction must remain candidate truth",
                status=400,
            )
    return provenance


def validate_coreference_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _exact(
        value,
        {
            "schemaVersion", "resolutionId", "expectedParentResolutionId",
            "expectedParentRecordDigest", "operation", "aliases", "canonicalAliasId",
            "certainty", "confidence", "collisionKey", "supersedesResolutionIds",
            "reversesResolutionId", "evidence", "rationale", "provenance",
        },
        "coreferenceCommand",
    )
    if command["schemaVersion"] != COMMAND_VERSION:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            "coreference command version is unsupported",
            status=400,
        )
    _identifier(command["resolutionId"], "coreferenceCommand.resolutionId")
    _identifier(command["expectedParentResolutionId"], "coreferenceCommand.expectedParentResolutionId", nullable=True)
    _sha256(command["expectedParentRecordDigest"], "coreferenceCommand.expectedParentRecordDigest", nullable=True)
    if (command["expectedParentResolutionId"] is None) is not (command["expectedParentRecordDigest"] is None):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            "expected parent identity and digest must be supplied together",
            status=400,
        )
    if command["operation"] not in OPERATIONS:
        raise CharacterCoreferenceError(
            "coreference_operation_invalid",
            "coreference operation is unsupported",
            status=400,
        )
    if not isinstance(command["aliases"], list) or not 2 <= len(command["aliases"]) <= 16:
        raise CharacterCoreferenceError(
            "coreference_aliases_invalid",
            "a resolution requires two to sixteen aliases",
            status=400,
        )
    aliases = [
        _validate_alias(item, f"coreferenceCommand.aliases[{index}]")
        for index, item in enumerate(command["aliases"])
    ]
    alias_ids = [item["aliasId"] for item in aliases]
    if len(alias_ids) != len(set(alias_ids)) or alias_ids != sorted(alias_ids):
        raise CharacterCoreferenceError(
            "coreference_aliases_invalid",
            "aliases must have unique IDs in canonical order",
            status=400,
        )
    _identifier(command["canonicalAliasId"], "coreferenceCommand.canonicalAliasId", nullable=True)
    if command["certainty"] not in {"confirmed", "uncertain"}:
        raise CharacterCoreferenceError(
            "coreference_certainty_invalid",
            "coreference certainty is unsupported",
            status=400,
        )
    confidence = _confidence(command["confidence"], "coreferenceCommand.confidence")
    _identifier(command["collisionKey"], "coreferenceCommand.collisionKey", nullable=True)
    supersedes = _id_array(
        command["supersedesResolutionIds"],
        "coreferenceCommand.supersedesResolutionIds",
    )
    _identifier(command["reversesResolutionId"], "coreferenceCommand.reversesResolutionId", nullable=True)
    if not isinstance(command["evidence"], list) or not 2 <= len(command["evidence"]) <= 64:
        raise CharacterCoreferenceError(
            "coreference_evidence_invalid",
            "every resolution requires two to sixty-four source spans",
            status=400,
        )
    evidence = [
        _validate_evidence(item, f"coreferenceCommand.evidence[{index}]")
        for index, item in enumerate(command["evidence"])
    ]
    if len({item["evidenceId"] for item in evidence}) != len(evidence):
        raise CharacterCoreferenceError(
            "coreference_evidence_invalid",
            "evidence span IDs must be unique inside a resolution",
            status=400,
        )
    evidence_alias_ids = {item["aliasId"] for item in evidence}
    if evidence_alias_ids != set(alias_ids):
        raise CharacterCoreferenceError(
            "coreference_evidence_coverage_missing",
            "every and only the resolved aliases must carry source-span evidence",
            status=400,
        )
    provenance = _validate_provenance(command["provenance"])
    _text(command["rationale"], "coreferenceCommand.rationale", maximum=2_000)

    operation = command["operation"]
    evidence_roles = {item["evidenceRole"] for item in evidence}
    if operation == "merge":
        if (
            command["canonicalAliasId"] not in alias_ids
            or command["certainty"] != "confirmed"
            or confidence < 0.8
            or command["collisionKey"] is not None
            or command["reversesResolutionId"] is not None
            or evidence_roles != {"supports-same-character"}
            or provenance["actorType"] != "human"
        ):
            raise CharacterCoreferenceError(
                "coreference_merge_not_confirmed",
                "a merge requires high-confidence human confirmation and unambiguous same-character evidence",
                status=409,
            )
    elif operation == "keep-separate":
        if (
            command["canonicalAliasId"] is not None
            or command["certainty"] != "confirmed"
            or command["collisionKey"] is None
            or command["reversesResolutionId"] is not None
            or evidence_roles != {"supports-distinct-character"}
            or provenance["actorType"] != "human"
        ):
            raise CharacterCoreferenceError(
                "coreference_separation_invalid",
                "confirmed separation requires human distinct-character evidence and a collision key",
                status=409,
            )
    elif operation == "defer":
        if (
            command["canonicalAliasId"] is not None
            or command["certainty"] != "uncertain"
            or confidence >= 0.8
            or command["collisionKey"] is None
            or supersedes
            or command["reversesResolutionId"] is not None
            or "ambiguous" not in evidence_roles
            or evidence_roles - {"ambiguous", "supports-same-character", "supports-distinct-character"}
        ):
            raise CharacterCoreferenceError(
                "coreference_uncertainty_invalid",
                "uncertain collisions must remain deferred with explicit ambiguous evidence",
                status=409,
            )
    else:
        if (
            command["canonicalAliasId"] is not None
            or command["certainty"] != "confirmed"
            or command["collisionKey"] is not None
            or supersedes
            or command["reversesResolutionId"] is None
            or not evidence_roles.issubset({"supports-distinct-character", "reversal"})
            or "reversal" not in evidence_roles
            or provenance["actorType"] != "human"
        ):
            raise CharacterCoreferenceError(
                "coreference_reversal_invalid",
                "reversal requires human-confirmed reversal evidence and one merge target",
                status=409,
            )
    serialized = json_dump(command)
    if "/Users/" in serialized or "file://" in serialized:
        raise CharacterCoreferenceError(
            "coreference_private_path_rejected",
            "coreference contracts cannot disclose private custody paths",
            status=400,
        )
    return command


def validate_coreference_resolution(value: Mapping[str, Any]) -> dict[str, Any]:
    resolution = _exact(
        value,
        {
            "schemaVersion", "resolutionId", "projectId", "resolutionNumber",
            "parentResolutionId", "parentRecordDigest", "commandDigest", "operation",
            "aliases", "canonicalAliasId", "certainty", "confidence", "collisionKey",
            "supersedesResolutionIds", "reversesResolutionId", "evidence", "rationale",
            "provenance", "authority", "truthBoundary", "createdAt", "recordDigest",
        },
        "coreferenceResolution",
    )
    if resolution["schemaVersion"] != RESOLUTION_VERSION:
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            "coreference resolution version is unsupported",
            status=400,
        )
    _identifier(resolution["resolutionId"], "coreferenceResolution.resolutionId")
    _identifier(resolution["projectId"], "coreferenceResolution.projectId")
    if (
        isinstance(resolution["resolutionNumber"], bool)
        or not isinstance(resolution["resolutionNumber"], int)
        or resolution["resolutionNumber"] < 1
    ):
        raise CharacterCoreferenceError(
            "coreference_contract_invalid",
            "resolutionNumber must be positive",
            status=400,
        )
    _identifier(resolution["parentResolutionId"], "coreferenceResolution.parentResolutionId", nullable=True)
    _sha256(resolution["parentRecordDigest"], "coreferenceResolution.parentRecordDigest", nullable=True)
    _sha256(resolution["commandDigest"], "coreferenceResolution.commandDigest")
    command = {
        "schemaVersion": COMMAND_VERSION,
        "resolutionId": resolution["resolutionId"],
        "expectedParentResolutionId": resolution["parentResolutionId"],
        "expectedParentRecordDigest": resolution["parentRecordDigest"],
        "operation": resolution["operation"],
        "aliases": resolution["aliases"],
        "canonicalAliasId": resolution["canonicalAliasId"],
        "certainty": resolution["certainty"],
        "confidence": resolution["confidence"],
        "collisionKey": resolution["collisionKey"],
        "supersedesResolutionIds": resolution["supersedesResolutionIds"],
        "reversesResolutionId": resolution["reversesResolutionId"],
        "evidence": resolution["evidence"],
        "rationale": resolution["rationale"],
        "provenance": resolution["provenance"],
    }
    validate_coreference_command(command)
    if resolution["commandDigest"] != _digest(command):
        raise CharacterCoreferenceError(
            "coreference_command_digest_mismatch",
            "stored coreference command digest mismatch",
            status=400,
        )
    if resolution["authority"] != AUTHORITY or resolution["truthBoundary"] != TRUTH_BOUNDARY:
        raise CharacterCoreferenceError(
            "coreference_authority_invalid",
            "coreference authority or truth boundary cannot be widened",
            status=400,
        )
    _timestamp(resolution["createdAt"], "coreferenceResolution.createdAt")
    _sha256(resolution["recordDigest"], "coreferenceResolution.recordDigest")
    expected = _digest({key: item for key, item in resolution.items() if key != "recordDigest"})
    if resolution["recordDigest"] != expected:
        raise CharacterCoreferenceError(
            "coreference_resolution_digest_mismatch",
            "coreference resolution digest mismatch",
            status=400,
        )
    return resolution


class _UnionFind:
    def __init__(self, identifiers: Sequence[str]):
        self.parent = {identifier: identifier for identifier in identifiers}

    def find(self, identifier: str) -> str:
        parent = self.parent[identifier]
        if parent != identifier:
            self.parent[identifier] = self.find(parent)
        return self.parent[identifier]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            self.parent[right_root] = left_root
        else:
            self.parent[left_root] = right_root


def _history_state(history: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_id: dict[str, Mapping[str, Any]] = {}
    aliases: dict[str, dict[str, Any]] = {}
    reversals_by_merge: dict[str, Mapping[str, Any]] = {}
    for resolution in history:
        resolution_id = resolution["resolutionId"]
        if resolution_id in by_id:
            raise CharacterCoreferenceError(
                "coreference_history_invalid",
                "coreference resolution IDs must be unique",
            )
        for alias in resolution["aliases"]:
            prior = aliases.get(alias["aliasId"])
            if prior is not None and prior != alias:
                raise CharacterCoreferenceError(
                    "coreference_alias_identity_drift",
                    "an alias ID cannot change surface form or Character binding",
                )
            aliases[alias["aliasId"]] = _copy(alias)
        if resolution["operation"] == "reverse":
            target_id = resolution["reversesResolutionId"]
            target = by_id.get(str(target_id))
            if target is None or target["operation"] != "merge":
                raise CharacterCoreferenceError(
                    "coreference_reversal_target_invalid",
                    "a reversal must target an earlier merge",
                )
            if target_id in reversals_by_merge:
                raise CharacterCoreferenceError(
                    "coreference_merge_already_reversed",
                    "a merge can be reversed only once",
                )
            if [item["aliasId"] for item in resolution["aliases"]] != [
                item["aliasId"] for item in target["aliases"]
            ]:
                raise CharacterCoreferenceError(
                    "coreference_reversal_scope_mismatch",
                    "a reversal must preserve the exact alias scope of its merge",
                )
            reversals_by_merge[str(target_id)] = resolution
        for superseded_id in resolution["supersedesResolutionIds"]:
            target = by_id.get(superseded_id)
            allowed_target = (
                target is not None
                and (
                    (
                        resolution["operation"] == "merge"
                        and target["operation"] in {"keep-separate", "defer"}
                    )
                    or (
                        resolution["operation"] == "keep-separate"
                        and target["operation"] == "defer"
                    )
                )
            )
            if not allowed_target:
                raise CharacterCoreferenceError(
                    "coreference_supersession_invalid",
                    "a merge may supersede an earlier collision; confirmed separation may supersede only deferral",
                )
            if not {item["aliasId"] for item in target["aliases"]}.issubset(
                item["aliasId"] for item in resolution["aliases"]
            ):
                raise CharacterCoreferenceError(
                    "coreference_supersession_invalid",
                    "a merge must include the complete scope of every collision it supersedes",
                )
        by_id[resolution_id] = resolution

    reversed_merge_ids = set(reversals_by_merge)
    active_merges = [
        item for item in history
        if item["operation"] == "merge" and item["resolutionId"] not in reversed_merge_ids
    ]
    active_superseded_ids = {
        target_id
        for superseder in [
            *active_merges,
            *(item for item in history if item["operation"] == "keep-separate"),
        ]
        for target_id in superseder["supersedesResolutionIds"]
    }
    active_constraints = [
        item for item in history
        if item["operation"] in {"keep-separate", "defer"}
        and item["resolutionId"] not in active_superseded_ids
    ]

    union = _UnionFind(sorted(aliases))
    for merge in active_merges:
        alias_ids = [item["aliasId"] for item in merge["aliases"]]
        for alias_id in alias_ids[1:]:
            union.union(alias_ids[0], alias_id)
    for constraint in active_constraints:
        alias_ids = [item["aliasId"] for item in constraint["aliases"]]
        roots = [union.find(alias_id) for alias_id in alias_ids]
        if len(roots) != len(set(roots)):
            raise CharacterCoreferenceError(
                "coreference_separation_conflict",
                "an active uncertainty or separation constraint cannot be collapsed by an active merge",
            )
    components: dict[str, list[str]] = {}
    for alias_id in sorted(aliases):
        components.setdefault(union.find(alias_id), []).append(alias_id)
    return {
        "byId": by_id,
        "aliases": aliases,
        "activeMerges": active_merges,
        "activeConstraints": active_constraints,
        "reversalsByMerge": reversals_by_merge,
        "components": components,
        "union": union,
    }


def _constraint_summary(resolution: Mapping[str, Any], status: str) -> dict[str, Any]:
    return {
        "resolutionId": resolution["resolutionId"],
        "collisionKey": resolution["collisionKey"],
        "aliasIds": [item["aliasId"] for item in resolution["aliases"]],
        "confidence": resolution["confidence"],
        "evidenceRecordDigests": [item["recordDigest"] for item in resolution["evidence"]],
        "resolutionRecordDigest": resolution["recordDigest"],
        "status": status,
    }


def _build_projection(project_id: str, history: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    state = _history_state(history)
    aliases = [state["aliases"][alias_id] for alias_id in sorted(state["aliases"])]
    clusters: list[dict[str, Any]] = []
    singleton_alias_ids: list[str] = []
    for alias_ids in sorted(state["components"].values(), key=lambda item: tuple(item)):
        if len(alias_ids) == 1:
            singleton_alias_ids.append(alias_ids[0])
            continue
        related_merges = [
            merge for merge in state["activeMerges"]
            if set(item["aliasId"] for item in merge["aliases"]).issubset(alias_ids)
        ]
        canonical_source = max(related_merges, key=lambda item: item["resolutionNumber"])
        clusters.append({
            "clusterId": f"corefcluster-{_digest(alias_ids)[:20]}",
            "canonicalAliasId": canonical_source["canonicalAliasId"],
            "canonicalSelectionResolutionId": canonical_source["resolutionId"],
            "aliasIds": alias_ids,
            "mergeResolutionIds": [item["resolutionId"] for item in related_merges],
            "status": "resolved-merge-not-canon",
        })
    separation_constraints = [
        _constraint_summary(item, "separate-confirmed")
        for item in state["activeConstraints"]
        if item["operation"] == "keep-separate"
    ]
    uncertain_collisions = [
        _constraint_summary(item, "separate-unresolved")
        for item in state["activeConstraints"]
        if item["operation"] == "defer"
    ]
    reversed_merges = [
        {
            "mergeResolutionId": merge_id,
            "reversalResolutionId": reversal["resolutionId"],
            "aliasIds": [item["aliasId"] for item in state["byId"][merge_id]["aliases"]],
            "mergeRecordDigest": state["byId"][merge_id]["recordDigest"],
            "reversalRecordDigest": reversal["recordDigest"],
        }
        for merge_id, reversal in sorted(
            state["reversalsByMerge"].items(),
            key=lambda item: item[1]["resolutionNumber"],
        )
    ]
    head = history[-1] if history else None
    projection = {
        "schemaVersion": PROJECTION_VERSION,
        "projectId": project_id,
        "headResolutionId": head["resolutionId"] if head else None,
        "headRecordDigest": head["recordDigest"] if head else None,
        "resolutionCount": len(history),
        "evidenceSpanCount": sum(len(item["evidence"]) for item in history),
        "aliases": aliases,
        "clusters": clusters,
        "singletonAliasIds": sorted(singleton_alias_ids),
        "separationConstraints": separation_constraints,
        "uncertainCollisions": uncertain_collisions,
        "reversedMerges": reversed_merges,
        "authority": _copy(AUTHORITY),
        "truthBoundary": TRUTH_BOUNDARY,
    }
    projection["projectionDigest"] = _digest(projection)
    return validate_coreference_projection(projection)


def _validate_constraint_summary(value: Any, path: str, expected_status: str) -> dict[str, Any]:
    item = _exact(
        value,
        {
            "resolutionId", "collisionKey", "aliasIds", "confidence", "evidenceRecordDigests",
            "resolutionRecordDigest", "status",
        },
        path,
    )
    _identifier(item["resolutionId"], f"{path}.resolutionId")
    _identifier(item["collisionKey"], f"{path}.collisionKey")
    alias_ids = _id_array(item["aliasIds"], f"{path}.aliasIds")
    if len(alias_ids) < 2:
        raise CharacterCoreferenceError("coreference_projection_invalid", "collision scope requires at least two aliases")
    _confidence(item["confidence"], f"{path}.confidence")
    if not isinstance(item["evidenceRecordDigests"], list) or not item["evidenceRecordDigests"]:
        raise CharacterCoreferenceError("coreference_projection_invalid", "collision evidence digests are required")
    for digest in item["evidenceRecordDigests"]:
        _sha256(digest, f"{path}.evidenceRecordDigests[]")
    _sha256(item["resolutionRecordDigest"], f"{path}.resolutionRecordDigest")
    if item["status"] != expected_status:
        raise CharacterCoreferenceError("coreference_projection_invalid", "collision projection status is invalid")
    return item


def validate_coreference_projection(value: Mapping[str, Any]) -> dict[str, Any]:
    projection = _exact(
        value,
        {
            "schemaVersion", "projectId", "headResolutionId", "headRecordDigest",
            "resolutionCount", "evidenceSpanCount", "aliases", "clusters",
            "singletonAliasIds", "separationConstraints", "uncertainCollisions",
            "reversedMerges", "authority", "truthBoundary", "projectionDigest",
        },
        "coreferenceProjection",
    )
    if projection["schemaVersion"] != PROJECTION_VERSION:
        raise CharacterCoreferenceError("coreference_projection_invalid", "projection version is unsupported", status=400)
    _identifier(projection["projectId"], "coreferenceProjection.projectId")
    _identifier(projection["headResolutionId"], "coreferenceProjection.headResolutionId", nullable=True)
    _sha256(projection["headRecordDigest"], "coreferenceProjection.headRecordDigest", nullable=True)
    if (projection["headResolutionId"] is None) is not (projection["headRecordDigest"] is None):
        raise CharacterCoreferenceError("coreference_projection_invalid", "projection head ID and digest must be paired")
    for key in ("resolutionCount", "evidenceSpanCount"):
        if isinstance(projection[key], bool) or not isinstance(projection[key], int) or projection[key] < 0:
            raise CharacterCoreferenceError("coreference_projection_invalid", f"{key} must be non-negative")
    if not isinstance(projection["aliases"], list):
        raise CharacterCoreferenceError("coreference_projection_invalid", "projection aliases must be an array")
    aliases = [_validate_alias(item, f"coreferenceProjection.aliases[{index}]") for index, item in enumerate(projection["aliases"])]
    alias_ids = [item["aliasId"] for item in aliases]
    if alias_ids != sorted(set(alias_ids)):
        raise CharacterCoreferenceError("coreference_projection_invalid", "projection aliases must be unique and ordered")
    if not isinstance(projection["clusters"], list):
        raise CharacterCoreferenceError("coreference_projection_invalid", "projection clusters must be an array")
    clustered: set[str] = set()
    for index, raw in enumerate(projection["clusters"]):
        cluster = _exact(
            raw,
            {
                "clusterId", "canonicalAliasId", "canonicalSelectionResolutionId", "aliasIds",
                "mergeResolutionIds", "status",
            },
            f"coreferenceProjection.clusters[{index}]",
        )
        for key in ("clusterId", "canonicalAliasId", "canonicalSelectionResolutionId"):
            _identifier(cluster[key], f"coreferenceProjection.clusters[{index}].{key}")
        members = _id_array(cluster["aliasIds"], f"coreferenceProjection.clusters[{index}].aliasIds")
        merges = _id_array(cluster["mergeResolutionIds"], f"coreferenceProjection.clusters[{index}].mergeResolutionIds", canonical_order=False)
        if len(members) < 2 or not merges or cluster["canonicalAliasId"] not in members:
            raise CharacterCoreferenceError("coreference_projection_invalid", "cluster membership or provenance is invalid")
        if clustered.intersection(members):
            raise CharacterCoreferenceError("coreference_projection_invalid", "an alias cannot appear in multiple clusters")
        clustered.update(members)
        if cluster["status"] != "resolved-merge-not-canon":
            raise CharacterCoreferenceError("coreference_projection_invalid", "cluster truth status is invalid")
    singleton_ids = _id_array(projection["singletonAliasIds"], "coreferenceProjection.singletonAliasIds")
    if clustered.intersection(singleton_ids) or clustered.union(singleton_ids) != set(alias_ids):
        raise CharacterCoreferenceError("coreference_projection_invalid", "every alias must appear in exactly one cluster or singleton")
    if not isinstance(projection["separationConstraints"], list) or not isinstance(projection["uncertainCollisions"], list):
        raise CharacterCoreferenceError("coreference_projection_invalid", "collision projections must be arrays")
    for index, item in enumerate(projection["separationConstraints"]):
        _validate_constraint_summary(item, f"coreferenceProjection.separationConstraints[{index}]", "separate-confirmed")
    for index, item in enumerate(projection["uncertainCollisions"]):
        _validate_constraint_summary(item, f"coreferenceProjection.uncertainCollisions[{index}]", "separate-unresolved")
    if not isinstance(projection["reversedMerges"], list):
        raise CharacterCoreferenceError("coreference_projection_invalid", "reversed merges must be an array")
    for index, raw in enumerate(projection["reversedMerges"]):
        item = _exact(
            raw,
            {"mergeResolutionId", "reversalResolutionId", "aliasIds", "mergeRecordDigest", "reversalRecordDigest"},
            f"coreferenceProjection.reversedMerges[{index}]",
        )
        _identifier(item["mergeResolutionId"], f"coreferenceProjection.reversedMerges[{index}].mergeResolutionId")
        _identifier(item["reversalResolutionId"], f"coreferenceProjection.reversedMerges[{index}].reversalResolutionId")
        if len(_id_array(item["aliasIds"], f"coreferenceProjection.reversedMerges[{index}].aliasIds")) < 2:
            raise CharacterCoreferenceError("coreference_projection_invalid", "reversed merge aliases are missing")
        _sha256(item["mergeRecordDigest"], f"coreferenceProjection.reversedMerges[{index}].mergeRecordDigest")
        _sha256(item["reversalRecordDigest"], f"coreferenceProjection.reversedMerges[{index}].reversalRecordDigest")
    if projection["authority"] != AUTHORITY or projection["truthBoundary"] != TRUTH_BOUNDARY:
        raise CharacterCoreferenceError("coreference_authority_invalid", "projection authority cannot be widened")
    _sha256(projection["projectionDigest"], "coreferenceProjection.projectionDigest")
    expected = _digest({key: item for key, item in projection.items() if key != "projectionDigest"})
    if projection["projectionDigest"] != expected:
        raise CharacterCoreferenceError("coreference_projection_digest_mismatch", "projection digest mismatch", status=400)
    return projection


def validate_coreference_replay(value: Mapping[str, Any]) -> dict[str, Any]:
    replay = _exact(
        value,
        {
            "schemaVersion", "projectId", "healthy", "headResolutionId", "headRecordDigest",
            "resolutionCount", "projection", "observations", "authority", "truthBoundary",
            "replayDigest",
        },
        "coreferenceReplay",
    )
    if replay["schemaVersion"] != REPLAY_VERSION:
        raise CharacterCoreferenceError("coreference_replay_invalid", "replay version is unsupported", status=400)
    _identifier(replay["projectId"], "coreferenceReplay.projectId")
    if not isinstance(replay["healthy"], bool):
        raise CharacterCoreferenceError("coreference_replay_invalid", "replay health must be boolean", status=400)
    _identifier(replay["headResolutionId"], "coreferenceReplay.headResolutionId", nullable=True)
    _sha256(replay["headRecordDigest"], "coreferenceReplay.headRecordDigest", nullable=True)
    if (replay["headResolutionId"] is None) is not (replay["headRecordDigest"] is None):
        raise CharacterCoreferenceError(
            "coreference_replay_invalid",
            "replay head ID and digest must be paired",
            status=400,
        )
    if isinstance(replay["resolutionCount"], bool) or not isinstance(replay["resolutionCount"], int) or replay["resolutionCount"] < 0:
        raise CharacterCoreferenceError("coreference_replay_invalid", "replay resolution count is invalid", status=400)
    if replay["projection"] is not None:
        validate_coreference_projection(replay["projection"])
    if not isinstance(replay["observations"], list) or not replay["observations"]:
        raise CharacterCoreferenceError("coreference_replay_invalid", "replay observations are required", status=400)
    for index, raw in enumerate(replay["observations"]):
        item = _exact(raw, {"code", "passed", "detail"}, f"coreferenceReplay.observations[{index}]")
        _identifier(item["code"], f"coreferenceReplay.observations[{index}].code")
        if not isinstance(item["passed"], bool):
            raise CharacterCoreferenceError("coreference_replay_invalid", "replay observation state is invalid", status=400)
        _text(item["detail"], f"coreferenceReplay.observations[{index}].detail", maximum=1_000)
    if replay["healthy"] and (
        replay["projection"] is None
        or any(not item["passed"] for item in replay["observations"])
    ):
        raise CharacterCoreferenceError(
            "coreference_replay_invalid",
            "a healthy replay requires a projection and only passing observations",
            status=400,
        )
    if replay["authority"] != AUTHORITY or replay["truthBoundary"] != TRUTH_BOUNDARY:
        raise CharacterCoreferenceError("coreference_authority_invalid", "replay authority cannot be widened")
    _sha256(replay["replayDigest"], "coreferenceReplay.replayDigest")
    expected = _digest({key: item for key, item in replay.items() if key != "replayDigest"})
    if replay["replayDigest"] != expected:
        raise CharacterCoreferenceError("coreference_replay_digest_mismatch", "replay digest mismatch", status=400)
    return replay


class CharacterCoreferenceStore:
    """Append-only, source-bound Character alias resolution stream.

    The store owns only its resolution stream and its rebuildable head pointer.
    Story Objects, manuscript versions, accepted heads, and canon are read-only
    inputs to validation and are never mutated here.
    """

    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS character_coreference_resolutions (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT,
              id TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL REFERENCES projects(id),
              resolution_number INTEGER NOT NULL CHECK(resolution_number > 0),
              parent_resolution_id TEXT REFERENCES character_coreference_resolutions(id),
              parent_record_digest TEXT,
              operation TEXT NOT NULL CHECK(operation IN ('merge','keep-separate','defer','reverse')),
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id, resolution_number),
              UNIQUE(parent_resolution_id)
            );
            CREATE INDEX IF NOT EXISTS idx_character_coreference_resolution_project
              ON character_coreference_resolutions(project_id, resolution_number);

            CREATE TABLE IF NOT EXISTS character_coreference_streams (
              project_id TEXT PRIMARY KEY REFERENCES projects(id),
              head_resolution_id TEXT REFERENCES character_coreference_resolutions(id),
              head_record_digest TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS character_coreference_resolutions_no_update
            BEFORE UPDATE ON character_coreference_resolutions
            BEGIN SELECT RAISE(ABORT, 'Character coreference resolutions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS character_coreference_resolutions_no_delete
            BEFORE DELETE ON character_coreference_resolutions
            BEGIN SELECT RAISE(ABORT, 'Character coreference resolutions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS character_coreference_stream_identity_immutable
            BEFORE UPDATE ON character_coreference_streams
            WHEN OLD.project_id IS NOT NEW.project_id OR OLD.created_at IS NOT NEW.created_at
            BEGIN SELECT RAISE(ABORT, 'Character coreference stream identity is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS character_coreference_streams_no_delete
            BEFORE DELETE ON character_coreference_streams
            BEGIN SELECT RAISE(ABORT, 'Character coreference streams are durable projections'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _one(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None:
        row = connection.execute(query, params).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _all(
        connection: sqlite3.Connection,
        query: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        return [dict(row) for row in connection.execute(query, params).fetchall()]

    def _assert_project(self, connection: sqlite3.Connection, project_id: str) -> None:
        _identifier(project_id, "projectId")
        if self._one(connection, "SELECT id FROM projects WHERE id=?", (project_id,)) is None:
            raise CharacterCoreferenceError(
                "coreference_project_unknown",
                "coreference project does not exist",
                status=404,
            )

    def _validate_character_bindings(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        aliases: Sequence[Mapping[str, Any]],
    ) -> None:
        for alias in aliases:
            object_id = alias["characterObjectId"]
            if object_id is None:
                continue
            row = self._one(
                connection,
                "SELECT id FROM story_objects WHERE id=? AND project_id=? AND object_type='character'",
                (object_id, project_id),
            )
            if row is None:
                raise CharacterCoreferenceError(
                    "coreference_character_binding_invalid",
                    "alias Character binding does not identify a Character object in this project",
                    status=404,
                )

    def _validate_source_evidence(
        self,
        connection: sqlite3.Connection,
        project_id: str,
        aliases: Sequence[Mapping[str, Any]],
        evidence: Sequence[Mapping[str, Any]],
    ) -> None:
        aliases_by_id = {item["aliasId"]: item for item in aliases}
        for span in evidence:
            if span["projectId"] != project_id:
                raise CharacterCoreferenceError(
                    "coreference_evidence_project_mismatch",
                    "coreference evidence cannot cross project custody",
                    status=400,
                )
            alias = aliases_by_id[span["aliasId"]]
            if span["mentionText"] != alias["surfaceForm"]:
                raise CharacterCoreferenceError(
                    "coreference_alias_mention_mismatch",
                    "evidence mention text must exactly preserve the alias surface form",
                    status=400,
                )
            version = self._one(
                connection,
                """SELECT m.*,d.id AS bound_source_document_id,d.content_digest AS source_document_digest,
                          d.project_id AS source_project_id
                   FROM manuscript_versions m JOIN source_documents d ON d.id=m.source_document_id
                   WHERE m.id=? AND m.project_id=?""",
                (span["manuscriptVersionId"], project_id),
            )
            if version is None:
                raise CharacterCoreferenceError(
                    "coreference_evidence_version_unknown",
                    "evidence manuscript version does not belong to this project",
                    status=404,
                )
            content = str(version["content"])
            if (
                version["content_digest"] != span["manuscriptDigest"]
                or digest_text(content) != span["manuscriptDigest"]
                or version["bound_source_document_id"] != span["sourceDocumentId"]
                or version["source_document_digest"] != span["sourceDocumentDigest"]
                or span["sourceDocumentDigest"] != span["manuscriptDigest"]
                or version["source_project_id"] != project_id
            ):
                raise CharacterCoreferenceError(
                    "coreference_evidence_source_drift",
                    "evidence manuscript or source-document binding failed digest replay",
                )
            chunk = self._one(
                connection,
                "SELECT * FROM chunks WHERE id=? AND project_id=? AND manuscript_version_id=?",
                (span["chunkId"], project_id, span["manuscriptVersionId"]),
            )
            if chunk is None:
                raise CharacterCoreferenceError(
                    "coreference_evidence_chunk_unknown",
                    "evidence chunk does not belong to the manuscript version",
                    status=404,
                )
            if (
                chunk["content_digest"] != span["chunkDigest"]
                or digest_text(str(chunk["content"])) != span["chunkDigest"]
                or content[int(chunk["start_offset"]):int(chunk["end_offset"])] != str(chunk["content"])
            ):
                raise CharacterCoreferenceError(
                    "coreference_evidence_chunk_drift",
                    "evidence chunk failed exact source replay",
                )
            start, end = span["spanStartOffset"], span["spanEndOffset"]
            mention_start, mention_end = span["mentionStartOffset"], span["mentionEndOffset"]
            if start < int(chunk["start_offset"]) or end > int(chunk["end_offset"]):
                raise CharacterCoreferenceError(
                    "coreference_evidence_scope_mismatch",
                    "evidence span falls outside its declared chunk",
                    status=400,
                )
            if content[start:end] != span["quote"] or digest_text(span["quote"]) != span["quoteDigest"]:
                raise CharacterCoreferenceError(
                    "coreference_evidence_quote_mismatch",
                    "evidence quote does not match its exact manuscript offsets",
                    status=400,
                )
            if (
                content[mention_start:mention_end] != span["mentionText"]
                or digest_text(span["mentionText"]) != span["mentionDigest"]
            ):
                raise CharacterCoreferenceError(
                    "coreference_evidence_mention_mismatch",
                    "alias mention does not match its exact manuscript subspan",
                    status=400,
                )

    def _load_history(
        self,
        project_id: str,
        *,
        connection: sqlite3.Connection | None = None,
        validate_source: bool = True,
    ) -> list[dict[str, Any]]:
        cx = connection or self.db.connection
        rows = self._all(
            cx,
            "SELECT * FROM character_coreference_resolutions WHERE project_id=? ORDER BY resolution_number",
            (project_id,),
        )
        history: list[dict[str, Any]] = []
        parent_id: str | None = None
        parent_digest: str | None = None
        for index, row in enumerate(rows, start=1):
            document = json_load(row["record_json"], {})
            if not isinstance(document, dict):
                raise CharacterCoreferenceError("coreference_history_invalid", "stored resolution is not JSON")
            checked = validate_coreference_resolution(document)
            if (
                checked["projectId"] != project_id
                or checked["resolutionId"] != row["id"]
                or checked["resolutionNumber"] != row["resolution_number"]
                or checked["resolutionNumber"] != index
                or checked["parentResolutionId"] != parent_id
                or checked["parentRecordDigest"] != parent_digest
                or checked["recordDigest"] != row["record_digest"]
                or checked["commandDigest"] != row["command_digest"]
                or checked["operation"] != row["operation"]
                or checked["provenance"]["actorId"] != row["actor_id"]
                or checked["createdAt"] != row["created_at"]
            ):
                raise CharacterCoreferenceError(
                    "coreference_history_invalid",
                    "stored resolution row differs from its sealed record or linear parent",
                )
            if validate_source:
                self._validate_character_bindings(cx, project_id, checked["aliases"])
                self._validate_source_evidence(cx, project_id, checked["aliases"], checked["evidence"])
            history.append(checked)
            parent_id = checked["resolutionId"]
            parent_digest = checked["recordDigest"]
        _history_state(history)
        return history

    @staticmethod
    def _cluster_for_alias(projection: Mapping[str, Any], alias_id: str) -> str:
        for cluster in projection["clusters"]:
            if alias_id in cluster["aliasIds"]:
                return cluster["clusterId"]
        return f"singleton:{alias_id}"

    def append(
        self,
        project_id: str,
        command: Mapping[str, Any],
    ) -> dict[str, Any]:
        project_id = str(_identifier(project_id, "projectId"))
        checked = validate_coreference_command(command)
        command_digest = _digest(checked)
        existing = self.db.one(
            "SELECT project_id,command_digest,record_json FROM character_coreference_resolutions WHERE id=?",
            (checked["resolutionId"],),
        )
        if existing is not None:
            if existing["project_id"] != project_id or existing["command_digest"] != command_digest:
                raise CharacterCoreferenceError(
                    "coreference_idempotency_conflict",
                    "resolution ID is already bound to a different command",
                )
            resolution = validate_coreference_resolution(json_load(existing["record_json"], {}))
            return {
                "resolution": resolution,
                "projection": self.projection(project_id),
                "idempotent": True,
            }

        with self.db.transaction() as cx:
            self._assert_project(cx, project_id)
            history = self._load_history(project_id, connection=cx, validate_source=True)
            stream = self._one(
                cx,
                "SELECT * FROM character_coreference_streams WHERE project_id=?",
                (project_id,),
            )
            head = history[-1] if history else None
            expected_head_id = head["resolutionId"] if head else None
            expected_head_digest = head["recordDigest"] if head else None
            if (
                (stream is None and history)
                or (stream is not None and (
                    stream["head_resolution_id"] != expected_head_id
                    or stream["head_record_digest"] != expected_head_digest
                ))
            ):
                raise CharacterCoreferenceError(
                    "coreference_projection_head_drift",
                    "coreference stream head does not match immutable history",
                )
            if (
                checked["expectedParentResolutionId"] != expected_head_id
                or checked["expectedParentRecordDigest"] != expected_head_digest
            ):
                raise CharacterCoreferenceError(
                    "coreference_parent_conflict",
                    "coreference command expected parent is stale",
                )
            self._validate_character_bindings(cx, project_id, checked["aliases"])
            self._validate_source_evidence(cx, project_id, checked["aliases"], checked["evidence"])
            state = _history_state(history)
            for alias in checked["aliases"]:
                prior = state["aliases"].get(alias["aliasId"])
                if prior is not None and prior != alias:
                    raise CharacterCoreferenceError(
                        "coreference_alias_identity_drift",
                        "an alias ID cannot change surface form or Character binding",
                    )
            alias_ids = [item["aliasId"] for item in checked["aliases"]]
            alias_set = set(alias_ids)
            if checked["operation"] == "merge":
                if alias_set.issubset(state["aliases"]):
                    roots = {state["union"].find(alias_id) for alias_id in alias_ids}
                    if len(roots) == 1:
                        raise CharacterCoreferenceError(
                            "coreference_merge_redundant",
                            "all aliases already belong to one active cluster",
                        )
                conflicting_constraints = {
                    item["resolutionId"]
                    for item in state["activeConstraints"]
                    if len(alias_set.intersection(alias["aliasId"] for alias in item["aliases"])) >= 2
                }
                supplied_supersessions = set(checked["supersedesResolutionIds"])
                if supplied_supersessions != conflicting_constraints:
                    raise CharacterCoreferenceError(
                        "coreference_uncertain_collision_active",
                        "a confirmed merge must explicitly supersede every and only active collision in its scope",
                    )
            elif checked["operation"] in {"keep-separate", "defer"}:
                known_ids = [alias_id for alias_id in alias_ids if alias_id in state["aliases"]]
                roots = [state["union"].find(alias_id) for alias_id in known_ids]
                if len(roots) != len(set(roots)):
                    raise CharacterCoreferenceError(
                        "coreference_collision_requires_reversal",
                        "aliases in an active merge must be reversed before they can be kept separate",
                    )
                if checked["operation"] == "keep-separate":
                    deferred_collisions = {
                        item["resolutionId"]
                        for item in state["activeConstraints"]
                        if item["operation"] == "defer"
                        and len(alias_set.intersection(alias["aliasId"] for alias in item["aliases"])) >= 2
                    }
                    if set(checked["supersedesResolutionIds"]) != deferred_collisions:
                        raise CharacterCoreferenceError(
                            "coreference_uncertain_collision_active",
                            "confirmed separation must explicitly supersede every and only active deferral in its scope",
                        )
                elif any(
                    item["operation"] == "keep-separate"
                    and len(alias_set.intersection(alias["aliasId"] for alias in item["aliases"])) >= 2
                    for item in state["activeConstraints"]
                ):
                    raise CharacterCoreferenceError(
                        "coreference_collision_already_resolved",
                        "a deferred candidate cannot reopen a human-confirmed separation",
                    )
                if any(
                    set(alias["aliasId"] for alias in item["aliases"]) == alias_set
                    and item["operation"] == checked["operation"]
                    for item in state["activeConstraints"]
                ):
                    raise CharacterCoreferenceError(
                        "coreference_collision_duplicate",
                        "this active collision already has an equivalent resolution",
                    )
            else:
                target = state["byId"].get(str(checked["reversesResolutionId"]))
                if (
                    target is None
                    or target["operation"] != "merge"
                    or target["resolutionId"] in state["reversalsByMerge"]
                    or [item["aliasId"] for item in target["aliases"]] != alias_ids
                ):
                    raise CharacterCoreferenceError(
                        "coreference_reversal_target_invalid",
                        "reversal target must be one active merge with the exact alias scope",
                    )

            now = utc_now()
            resolution = {
                "schemaVersion": RESOLUTION_VERSION,
                "resolutionId": checked["resolutionId"],
                "projectId": project_id,
                "resolutionNumber": len(history) + 1,
                "parentResolutionId": expected_head_id,
                "parentRecordDigest": expected_head_digest,
                "commandDigest": command_digest,
                "operation": checked["operation"],
                "aliases": _copy(checked["aliases"]),
                "canonicalAliasId": checked["canonicalAliasId"],
                "certainty": checked["certainty"],
                "confidence": checked["confidence"],
                "collisionKey": checked["collisionKey"],
                "supersedesResolutionIds": _copy(checked["supersedesResolutionIds"]),
                "reversesResolutionId": checked["reversesResolutionId"],
                "evidence": _copy(checked["evidence"]),
                "rationale": checked["rationale"],
                "provenance": _copy(checked["provenance"]),
                "authority": _copy(AUTHORITY),
                "truthBoundary": TRUTH_BOUNDARY,
                "createdAt": now,
            }
            resolution["recordDigest"] = _digest(resolution)
            resolution = validate_coreference_resolution(resolution)
            candidate_history = [*history, resolution]
            candidate_projection = _build_projection(project_id, candidate_history)
            if checked["operation"] == "reverse":
                prior_projection = _build_projection(project_id, history)
                if len({self._cluster_for_alias(candidate_projection, alias_id) for alias_id in alias_ids}) == 1:
                    raise CharacterCoreferenceError(
                        "coreference_reversal_not_effective",
                        "reversal would leave every target alias in the same active cluster",
                    )
                if len({self._cluster_for_alias(prior_projection, alias_id) for alias_id in alias_ids}) != 1:
                    raise CharacterCoreferenceError(
                        "coreference_reversal_target_invalid",
                        "reversal target aliases are not currently merged",
                    )
            cx.execute(
                """INSERT INTO character_coreference_resolutions(
                   id,project_id,resolution_number,parent_resolution_id,parent_record_digest,operation,
                   command_digest,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    resolution["resolutionId"], project_id, resolution["resolutionNumber"],
                    resolution["parentResolutionId"], resolution["parentRecordDigest"],
                    resolution["operation"], resolution["commandDigest"], json_dump(resolution),
                    resolution["recordDigest"], resolution["provenance"]["actorId"], now,
                ),
            )
            if stream is None:
                cx.execute(
                    """INSERT INTO character_coreference_streams(
                       project_id,head_resolution_id,head_record_digest,created_at,updated_at
                       ) VALUES(?,?,?,?,?)""",
                    (project_id, resolution["resolutionId"], resolution["recordDigest"], now, now),
                )
            else:
                cx.execute(
                    """UPDATE character_coreference_streams
                       SET head_resolution_id=?,head_record_digest=?,updated_at=? WHERE project_id=?""",
                    (resolution["resolutionId"], resolution["recordDigest"], now, project_id),
                )
            self.db.append_event(
                "character-coreference.resolution-appended",
                "character-coreference",
                project_id,
                {
                    "resolutionId": resolution["resolutionId"],
                    "resolutionNumber": resolution["resolutionNumber"],
                    "operation": resolution["operation"],
                    "aliasIds": alias_ids,
                    "evidenceRecordDigests": [item["recordDigest"] for item in resolution["evidence"]],
                    "recordDigest": resolution["recordDigest"],
                    "projectionDigest": candidate_projection["projectionDigest"],
                    "truthStatus": resolution["provenance"]["truthStatus"],
                    "authority": _copy(AUTHORITY),
                },
                actor_id=resolution["provenance"]["actorId"],
                causation_id=resolution["reversesResolutionId"],
                correlation_id=project_id,
                connection=cx,
            )
        return {"resolution": resolution, "projection": candidate_projection, "idempotent": False}

    def get_resolution(self, project_id: str, resolution_id: str) -> dict[str, Any] | None:
        _identifier(project_id, "projectId")
        _identifier(resolution_id, "resolutionId")
        row = self.db.one(
            "SELECT record_json FROM character_coreference_resolutions WHERE project_id=? AND id=?",
            (project_id, resolution_id),
        )
        if row is None:
            return None
        return validate_coreference_resolution(json_load(row["record_json"], {}))

    def history(self, project_id: str) -> list[dict[str, Any]]:
        self._assert_project(self.db.connection, project_id)
        return self._load_history(project_id, validate_source=True)

    def projection(self, project_id: str) -> dict[str, Any]:
        self._assert_project(self.db.connection, project_id)
        history = self._load_history(project_id, validate_source=True)
        projection = _build_projection(project_id, history)
        stream = self.db.one(
            "SELECT * FROM character_coreference_streams WHERE project_id=?",
            (project_id,),
        )
        if history:
            if stream is None or (
                stream["head_resolution_id"] != projection["headResolutionId"]
                or stream["head_record_digest"] != projection["headRecordDigest"]
            ):
                raise CharacterCoreferenceError(
                    "coreference_projection_head_drift",
                    "coreference stream head does not match replayed history",
                )
        elif stream is not None:
            raise CharacterCoreferenceError(
                "coreference_projection_head_drift",
                "empty coreference history cannot have a stream head",
            )
        return projection

    def replay(self, project_id: str) -> dict[str, Any]:
        project_id = str(_identifier(project_id, "projectId"))
        resolution_count = self.db.one(
            "SELECT COUNT(*) AS count FROM character_coreference_resolutions WHERE project_id=?",
            (project_id,),
        )
        count = int((resolution_count or {}).get("count", 0))
        stream = self.db.one(
            "SELECT * FROM character_coreference_streams WHERE project_id=?",
            (project_id,),
        )
        projection: dict[str, Any] | None = None
        observations: list[dict[str, Any]] = []
        healthy = True
        try:
            self._assert_project(self.db.connection, project_id)
            history = self._load_history(project_id, validate_source=True)
            projection = _build_projection(project_id, history)
            observations.extend([
                {
                    "code": "linear-history",
                    "passed": True,
                    "detail": "Every immutable resolution and parent digest replayed in order.",
                },
                {
                    "code": "source-evidence",
                    "passed": True,
                    "detail": "Every alias mention and quote replayed against its manuscript and chunk digests.",
                },
            ])
            expected_head_id = projection["headResolutionId"]
            expected_head_digest = projection["headRecordDigest"]
            head_matches = (
                (not history and stream is None)
                or (
                    history
                    and stream is not None
                    and stream["head_resolution_id"] == expected_head_id
                    and stream["head_record_digest"] == expected_head_digest
                )
            )
            observations.append({
                "code": "projection-head",
                "passed": bool(head_matches),
                "detail": (
                    "The rebuildable stream head matches immutable history."
                    if head_matches else
                    "The mutable stream head drifted from immutable history."
                ),
            })
            healthy = bool(head_matches)
        except CharacterCoreferenceError as error:
            healthy = False
            observations.append({
                "code": error.code,
                "passed": False,
                "detail": str(error),
            })
        replay = {
            "schemaVersion": REPLAY_VERSION,
            "projectId": project_id,
            "healthy": healthy,
            "headResolutionId": projection["headResolutionId"] if projection else (stream or {}).get("head_resolution_id"),
            "headRecordDigest": projection["headRecordDigest"] if projection else (stream or {}).get("head_record_digest"),
            "resolutionCount": count,
            "projection": projection,
            "observations": observations,
            "authority": _copy(AUTHORITY),
            "truthBoundary": TRUTH_BOUNDARY,
        }
        replay["replayDigest"] = _digest(replay)
        return validate_coreference_replay(replay)


__all__ = [
    "AUTHORITY",
    "COMMAND_VERSION",
    "CharacterCoreferenceError",
    "CharacterCoreferenceStore",
    "PROJECTION_VERSION",
    "REPLAY_VERSION",
    "RESOLUTION_VERSION",
    "TRUTH_BOUNDARY",
    "validate_coreference_command",
    "validate_coreference_projection",
    "validate_coreference_replay",
    "validate_coreference_resolution",
]
