from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping, Sequence

from .db import Database, new_id, utc_now
from .hierarchy import HierarchyStore
from .revision_pass_store import RevisionPassStore, RevisionPassStoreError
from .revision_passes import (
    CANONICAL_PASSES,
    REQUEST_SCHEMA_VERSION,
    build_revision_pass_policy,
)


SERVICE_VERSION = "hapa-revision-pass-service/1.0.0"
STATUS_SCHEMA_VERSION = "hapa.revision-pass-workbench.v1"


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _text(value: Any, path: str, *, maximum: int = 8_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RevisionPassStoreError(
            "revision_pass_service_input_invalid",
            f"{path} must be non-empty text",
            status=400,
        )
    result = value.strip()
    if len(result) > maximum:
        raise RevisionPassStoreError(
            "revision_pass_service_input_invalid",
            f"{path} is too long",
            status=400,
        )
    return result


def _strings(value: Any, path: str, *, minimum: int = 0) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum:
        raise RevisionPassStoreError(
            "revision_pass_service_input_invalid",
            f"{path} must contain at least {minimum} item(s)",
            status=400,
        )
    items = [_text(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if len(items) != len(set(items)):
        raise RevisionPassStoreError(
            "revision_pass_service_input_invalid",
            f"{path} must not contain duplicates",
            status=400,
        )
    return items


class RevisionPassService:
    """Ergonomic UI/API/CLI boundary around the strict append-only pass store."""

    def __init__(self, db: Database):
        self.db = db
        self.store = RevisionPassStore(db)
        self.hierarchies = HierarchyStore(db)

    def _head(self, project_id: str) -> dict[str, Any]:
        row = self.db.one(
            """SELECT p.id AS project_id,p.current_manuscript_version_id AS version_id,
                      m.content_digest,m.content,m.branch_name,m.accepted
               FROM projects p LEFT JOIN manuscript_versions m
                 ON m.id=p.current_manuscript_version_id WHERE p.id=?""",
            (project_id,),
        )
        if not row:
            raise KeyError(project_id)
        if not row["version_id"] or not row["content_digest"] or not bool(row["accepted"]):
            raise RevisionPassStoreError(
                "revision_pass_accepted_head_missing",
                "Import writing before starting a revision-pass track.",
            )
        return {
            "projectId": row["project_id"],
            "versionId": row["version_id"],
            "digest": row["content_digest"],
            "branchName": row["branch_name"],
            "content": row["content"],
        }

    @staticmethod
    def _public_head(head: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "projectId": head["projectId"],
            "versionId": head["versionId"],
            "digest": head["digest"],
            "branchName": head["branchName"],
        }

    @staticmethod
    def _pass(pass_id: str) -> dict[str, Any]:
        try:
            return next(item for item in CANONICAL_PASSES if item["passId"] == pass_id)
        except StopIteration as error:
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid",
                "revision pass is unsupported",
                status=400,
            ) from error

    @staticmethod
    def _segment_targets(
        content: str,
        version_id: str,
        target_type: str,
    ) -> list[dict[str, Any]]:
        pattern = (
            re.compile(r"\S(?:.*?\S)?(?=\n\s*\n|\Z)", re.DOTALL)
            if target_type == "Paragraph"
            else re.compile(r"\S.*?(?:[.!?](?=\s|\Z)|\Z)", re.DOTALL)
        )
        targets: list[dict[str, Any]] = []
        for index, match in enumerate(pattern.finditer(content), start=1):
            text = match.group(0)
            if not text.strip():
                continue
            start, end = match.span()
            targets.append({
                "targetType": target_type,
                "targetId": f"{target_type.lower()}:{version_id}:{start}:{end}",
                "targetDigest": _digest_text(text),
                "label": f"{target_type} {index} · {text.strip()[:96]}",
                "startOffset": start,
                "endOffset": end,
            })
        return targets

    def targets(self, project_id: str, pass_id: str) -> list[dict[str, Any]]:
        head = self._head(project_id)
        pass_definition = self._pass(pass_id)
        allowed = set(pass_definition["allowedTargetTypes"])
        targets: list[dict[str, Any]] = []
        if "Manuscript" in allowed:
            targets.append({
                "targetType": "Manuscript",
                "targetId": head["versionId"],
                "targetDigest": head["digest"],
                "label": "Accepted manuscript head",
                "startOffset": 0,
                "endOffset": len(head["content"]),
            })

        hierarchy = self.hierarchies.inspect(project_id, head["versionId"])
        hierarchy_types = {
            "book": "Book",
            "part": "Part",
            "chapter": "Chapter",
            "scene": "Scene",
            "beat": "Beat",
        }
        for unit in hierarchy["units"]:
            target_type = hierarchy_types.get(unit["type"])
            if target_type in allowed:
                targets.append({
                    "targetType": target_type,
                    "targetId": unit["unitId"],
                    "targetDigest": unit["contentDigest"],
                    "label": f"{target_type} · {unit.get('title') or unit['unitId']}",
                    "startOffset": unit["startOffset"],
                    "endOffset": unit["endOffset"],
                })
            if "SourceSpan" in allowed and unit["type"] in {"span", "beat", "scene", "chapter"}:
                targets.append({
                    "targetType": "SourceSpan",
                    "targetId": unit["unitId"],
                    "targetDigest": unit["contentDigest"],
                    "label": f"Source span · {unit.get('title') or unit['unitId']}",
                    "startOffset": unit["startOffset"],
                    "endOffset": unit["endOffset"],
                })

        if "Paragraph" in allowed:
            targets.extend(self._segment_targets(head["content"], head["versionId"], "Paragraph"))
        if "Sentence" in allowed:
            targets.extend(self._segment_targets(head["content"], head["versionId"], "Sentence"))
        return targets

    def inspect(self, project_id: str) -> dict[str, Any]:
        head = self._head(project_id)
        try:
            projection = self.store.current(project_id, head["branchName"])
        except KeyError:
            projection = None
        current_pass_id = projection["currentPassId"] if projection else CANONICAL_PASSES[0]["passId"]
        needs_rebase = bool(
            projection
            and (
                projection["policy"]["baseVersionId"] != head["versionId"]
                or projection["policy"]["baseVersionDigest"] != head["digest"]
            )
        )
        eligible_targets = self.targets(project_id, current_pass_id)
        return {
            "schemaVersion": STATUS_SCHEMA_VERSION,
            "serviceVersion": SERVICE_VERSION,
            "projectId": project_id,
            "configured": projection is not None,
            "acceptedHead": self._public_head(head),
            "passOrder": [dict(item) for item in CANONICAL_PASSES],
            "projection": projection,
            "needsRebase": needs_rebase,
            "eligibleTargets": eligible_targets[:500],
            "eligibleTargetCount": len(eligible_targets),
            "eligibleTargetsTruncated": len(eligible_targets) > 500,
            "authority": {
                "proposalOnly": True,
                "acceptanceAuthority": False,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "providerInference": "not-invoked",
                "avatarParticipation": "not-invoked",
            },
        }

    def target_catalog(
        self,
        project_id: str,
        pass_id: str,
        *,
        offset: int = 0,
        limit: int = 500,
        query: str | None = None,
    ) -> dict[str, Any]:
        head = self._head(project_id)
        definition = self._pass(pass_id)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid", "target offset must be a non-negative integer", status=400
            )
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1_000:
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid", "target limit must be from 1 to 1000", status=400
            )
        items = self.targets(project_id, pass_id)
        normalized_query = (query or "").strip().casefold()
        if normalized_query:
            items = [item for item in items if normalized_query in item["label"].casefold()]
        total = len(items)
        return {
            "schemaVersion": "hapa.revision-pass-target-catalog.v1",
            "serviceVersion": SERVICE_VERSION,
            "projectId": project_id,
            "pass": dict(definition),
            "acceptedHead": self._public_head(head),
            "items": items[offset:offset + limit],
            "total": total,
            "offset": offset,
            "limit": limit,
            "truncated": offset + limit < total,
            "authority": {
                "discoveryOnly": True,
                "proposalOnly": True,
                "manuscriptMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "providerInference": "not-invoked",
                "avatarParticipation": "not-invoked",
            },
        }

    def start(
        self,
        project_id: str,
        *,
        initial_pass_id: str = "macro-architecture",
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        head = self._head(project_id)
        policy = build_revision_pass_policy(
            policy_id=new_id("revision-pass-policy"),
            project_id=project_id,
            base_version_id=head["versionId"],
            base_version_digest=head["digest"],
        )
        self.store.create_track(
            policy,
            branch_name=head["branchName"],
            initial_pass_id=initial_pass_id,
            actor_id=actor_id,
        )
        return self.inspect(project_id)

    def move(
        self,
        project_id: str,
        to_pass_id: str,
        *,
        expected_transition_id: str,
        reason: str,
        rebase: bool = False,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        head = self._head(project_id)
        projection = self.store.current(project_id, head["branchName"])
        current = self._pass(projection["currentPassId"])
        target = self._pass(to_pass_id)
        distance = int(target["ordinal"]) - int(current["ordinal"])
        if distance == 0 and not rebase:
            raise RevisionPassStoreError(
                "revision_pass_transition_noop",
                "Choose the next or previous pass, or explicitly rebase the current pass.",
            )
        if abs(distance) > 1:
            raise RevisionPassStoreError(
                "revision_pass_transition_skip",
                "Revision passes move one macro-to-micro step at a time.",
            )
        policy = None
        if rebase:
            policy = build_revision_pass_policy(
                policy_id=new_id("revision-pass-policy"),
                project_id=project_id,
                base_version_id=head["versionId"],
                base_version_digest=head["digest"],
            )
        self.store.transition(
            project_id,
            head["branchName"],
            to_pass_id,
            reason=reason,
            expected_transition_id=expected_transition_id,
            actor_id=actor_id,
            policy=policy,
        )
        return self.inspect(project_id)

    def evaluate(
        self,
        project_id: str,
        payload: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        allowed_fields = {
            "evaluationId", "transactionId", "expectedTransitionId",
            "expectedDecisionDigest", "boundedAction", "allowedOperations",
            "protectedInvariants", "rollbackReference", "owner", "suggestions",
        }
        unknown = sorted(set(payload) - allowed_fields)
        if unknown:
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid",
                "revision-pass evaluation has unsupported fields: " + ", ".join(unknown),
                status=400,
            )
        head = self._head(project_id)
        projection = self.store.current(project_id, head["branchName"])
        expected_transition = _text(payload.get("expectedTransitionId"), "expectedTransitionId", maximum=300)
        expected_tail = payload.get("expectedDecisionDigest")
        if expected_tail is not None:
            expected_tail = _text(expected_tail, "expectedDecisionDigest", maximum=64)
        if expected_transition != projection["currentTransition"]["transitionId"]:
            raise RevisionPassStoreError(
                "revision_pass_transition_stale",
                "Revision-pass state moved; refresh before evaluating.",
            )
        if expected_tail != projection["decisionTailDigest"]:
            raise RevisionPassStoreError(
                "revision_pass_decision_tail_stale",
                "Revision-pass decisions moved; refresh before evaluating.",
            )

        raw_suggestions = payload.get("suggestions")
        if not isinstance(raw_suggestions, list) or not 1 <= len(raw_suggestions) <= 100:
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid",
                "suggestions must contain from 1 to 100 bounded proposals",
                status=400,
            )
        requested_target_types = {
            raw.get("target", {}).get("targetType")
            for raw in raw_suggestions
            if isinstance(raw, dict) and isinstance(raw.get("target"), dict)
        }
        relevant_passes = {
            definition["passId"]
            for definition in CANONICAL_PASSES
            if requested_target_types.intersection(definition["allowedTargetTypes"])
        }
        catalog = {
            (item["targetType"], item["targetId"], item["targetDigest"]): item
            for pass_id in relevant_passes
            for item in self.targets(project_id, pass_id)
            if item["targetType"] in requested_target_types
        }
        suggestions: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_suggestions):
            if not isinstance(raw, dict) or set(raw) != {
                "actionId", "target", "operation", "summary", "exception",
            }:
                raise RevisionPassStoreError(
                    "revision_pass_service_input_invalid",
                    f"suggestions[{index}] must match the closed proposal contract",
                    status=400,
                )
            target = raw["target"]
            if not isinstance(target, dict) or set(target) != {"targetType", "targetId", "targetDigest"}:
                raise RevisionPassStoreError(
                    "revision_pass_service_input_invalid",
                    f"suggestions[{index}].target must be an exact stored target",
                    status=400,
                )
            key = (target.get("targetType"), target.get("targetId"), target.get("targetDigest"))
            if key not in catalog:
                raise RevisionPassStoreError(
                    "revision_pass_target_stale",
                    f"suggestions[{index}].target is not bound to the accepted manuscript head",
                )
            suggestions.append({
                "actionId": _text(raw["actionId"], f"suggestions[{index}].actionId", maximum=300),
                "target": dict(target),
                "operation": _text(raw["operation"], f"suggestions[{index}].operation", maximum=100),
                "summary": _text(raw["summary"], f"suggestions[{index}].summary"),
                "exception": raw["exception"],
            })

        policy = projection["policy"]
        request = {
            "schemaVersion": REQUEST_SCHEMA_VERSION,
            "evaluationId": _text(
                payload.get("evaluationId") or new_id("revision-pass-evaluation"),
                "evaluationId",
                maximum=300,
            ),
            "transactionId": _text(
                payload.get("transactionId") or new_id("revision-transaction"),
                "transactionId",
                maximum=300,
            ),
            "projectId": project_id,
            "baseVersionId": policy["baseVersionId"],
            "baseVersionDigest": policy["baseVersionDigest"],
            "policyDigest": policy["policyDigest"],
            "currentPassId": projection["currentPassId"],
            "boundedAction": _text(payload.get("boundedAction"), "boundedAction"),
            "allowedOperations": _strings(payload.get("allowedOperations"), "allowedOperations", minimum=1),
            "protectedInvariants": _strings(payload.get("protectedInvariants"), "protectedInvariants", minimum=1),
            "rollbackReference": _text(
                payload.get("rollbackReference") or policy["baseVersionId"],
                "rollbackReference",
                maximum=300,
            ),
            "owner": _text(payload.get("owner") or actor_id, "owner", maximum=300),
            "status": "proposed",
            "evaluatedAt": utc_now(),
            "previousDecisionDigest": projection["decisionTailDigest"],
            "suggestions": suggestions,
        }
        return self.store.evaluate_and_append(
            project_id,
            head["branchName"],
            request,
            expected_transition_id=expected_transition,
            expected_decision_digest=expected_tail,
            actor_id=actor_id,
        )

    def history(self, project_id: str, *, include_decisions: bool = True) -> dict[str, Any]:
        head = self._head(project_id)
        return self.store.history(
            project_id,
            branch_name=head["branchName"],
            include_evaluations=True,
            include_decisions=include_decisions,
        )

    def replay(self, project_id: str, evaluation_id: str) -> dict[str, Any]:
        head = self._head(project_id)
        return self.store.replay(project_id, head["branchName"], evaluation_id)

    def recover(self, project_id: str) -> dict[str, Any]:
        head = self._head(project_id)
        return self.store.recover(project_id, branch_name=head["branchName"])
