from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .db import Database, json_dump, json_load, utc_now


POLICY_VERSION = "hapa.tool-authority-policy.v1"
TARGET_VERSION = "hapa.tool-authority-target.v1"
IDENTITY_VERSION = "hapa.tool-authority-resolved-identity.v1"
HUMAN_AUTHORIZATION_VERSION = "hapa.tool-authority-human-authorization.v1"
AUDIT_RECORD_VERSION = "hapa.tool-authority-audit-record.v1"
AUDIT_LIST_VERSION = "hapa.tool-authority-audit-list.v1"
AUDIT_REPLAY_VERSION = "hapa.tool-authority-audit-replay.v1"
AUDIT_RECOVERY_VERSION = "hapa.tool-authority-audit-recovery.v1"
STORE_VERSION = "hapa-tool-authority/1.0.0"

ACTIONS = (
    "read",
    "propose",
    "branch",
    "merge",
    "publish",
    "external-mutation",
)

SCOPES = (
    "studio",
    "project",
    "mode-run",
    "avatar-binding",
    "avatar-execution",
    "partial-merge",
    "rewrite-variant",
    "revision-branch",
    "accepted-head",
    "card-publication",
    "lore-publication",
    "external-ticket",
    "external-node",
)

RESOURCE_TYPES = (
    "authority-policy",
    "authority-audit",
    "mode-run",
    "avatar-binding",
    "avatar-execution",
    "partial-merge",
    "rewrite-variant",
    "revision-branch",
    "branch-diff",
    "rollback-proposal",
    "accepted-head",
    "card-publication",
    "lore-publication",
    "external-ticket",
    "external-node",
)

OPERATIONS = (
    "inspect",
    "list",
    "replay",
    "recover",
    "evaluate",
    "recommend",
    "enhance",
    "storyboard",
    "generate",
    "update",
    "bind",
    "disable",
    "start",
    "approve",
    "cancel",
    "create",
    "revise",
    "capture",
    "edit",
    "rollback",
    "accept",
    "reject",
    "publish",
    "mutate",
)

ROLES = (
    "human-operator",
    "creative-director",
    "writer-implementer",
    "revision-architect",
    "router-card-scout",
    "continuity-librarian",
    "card-advocate",
    "critic",
    "developmental-editor",
    "storyboard-artist",
    "blind-evaluator",
    "avatar-executor",
    "system-service",
    "unresolved",
)

_ALL_READ_SCOPES = SCOPES
_HUMAN_PROPOSE_SCOPES = (
    "studio",
    "project",
    "mode-run",
    "avatar-binding",
    "avatar-execution",
    "partial-merge",
    "rewrite-variant",
    "revision-branch",
    "accepted-head",
)

# The matrix is intentionally positive-only. Missing role/action/scope triples
# are denied, and an authorization document can never add a missing rule.
POLICY_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "human-operator": {
        "read": _ALL_READ_SCOPES,
        "propose": _HUMAN_PROPOSE_SCOPES,
        "branch": ("mode-run", "revision-branch"),
        "merge": ("accepted-head",),
        "publish": ("card-publication", "lore-publication"),
        "external-mutation": (
            "avatar-execution",
            "external-ticket",
            "external-node",
        ),
    },
    "creative-director": {
        "read": _ALL_READ_SCOPES,
        "propose": _HUMAN_PROPOSE_SCOPES,
        "branch": ("mode-run", "revision-branch"),
        "merge": ("accepted-head",),
        "publish": ("card-publication", "lore-publication"),
        "external-mutation": (
            "avatar-execution",
            "external-ticket",
            "external-node",
        ),
    },
    "writer-implementer": {
        "read": ("project", "mode-run", "rewrite-variant", "revision-branch", "accepted-head"),
        "propose": ("mode-run", "rewrite-variant", "revision-branch"),
        "branch": ("mode-run", "revision-branch"),
    },
    "revision-architect": {
        "read": ("project", "mode-run", "partial-merge", "rewrite-variant", "revision-branch", "accepted-head"),
        "propose": ("mode-run", "rewrite-variant", "revision-branch"),
        "branch": ("mode-run", "revision-branch"),
    },
    "router-card-scout": {"read": ("project", "mode-run"), "propose": ("mode-run",)},
    "continuity-librarian": {
        "read": ("project", "mode-run", "revision-branch", "accepted-head"),
        "propose": ("mode-run", "revision-branch"),
    },
    "card-advocate": {"read": ("project", "mode-run"), "propose": ("mode-run",)},
    "critic": {"read": ("project", "mode-run"), "propose": ("mode-run",)},
    "developmental-editor": {
        "read": ("project", "mode-run", "revision-branch"),
        "propose": ("mode-run", "revision-branch"),
    },
    "storyboard-artist": {"read": ("project", "mode-run"), "propose": ("mode-run",)},
    "blind-evaluator": {"read": ("project", "mode-run"), "propose": ("mode-run",)},
    "avatar-executor": {
        "read": ("avatar-binding", "avatar-execution"),
        "propose": ("avatar-execution",),
    },
    "system-service": {
        "read": ("studio", "project", "mode-run", "revision-branch", "accepted-head"),
        "propose": ("mode-run", "revision-branch"),
        "branch": ("mode-run", "revision-branch"),
    },
    "unresolved": {},
}

_COMPATIBILITY: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = {
    ("read", "studio"): (("authority-policy", "authority-audit"), ("inspect", "list", "replay", "recover")),
    ("read", "project"): (("authority-audit",), ("inspect", "list", "replay", "recover")),
    ("read", "mode-run"): (("mode-run",), ("inspect", "list", "replay", "recover")),
    ("read", "avatar-binding"): (("avatar-binding",), ("inspect", "list", "replay", "recover")),
    ("read", "avatar-execution"): (("avatar-execution",), ("inspect", "list", "replay", "recover")),
    ("read", "partial-merge"): (("partial-merge",), ("inspect", "list", "replay", "recover")),
    ("read", "rewrite-variant"): (("rewrite-variant",), ("inspect", "list", "replay", "recover")),
    ("read", "revision-branch"): (("revision-branch", "branch-diff", "rollback-proposal"), ("inspect", "list", "replay", "recover")),
    ("read", "accepted-head"): (("accepted-head",), ("inspect", "list", "replay", "recover")),
    ("read", "card-publication"): (("card-publication",), ("inspect", "list", "replay", "recover")),
    ("read", "lore-publication"): (("lore-publication",), ("inspect", "list", "replay", "recover")),
    ("read", "external-ticket"): (("external-ticket",), ("inspect", "list", "replay", "recover")),
    ("read", "external-node"): (("external-node",), ("inspect", "list", "replay", "recover")),
    ("propose", "mode-run"): (("mode-run",), ("evaluate", "recommend", "storyboard", "update")),
    ("branch", "mode-run"): (("mode-run",), ("enhance", "generate")),
    ("propose", "avatar-binding"): (("avatar-binding",), ("bind", "disable")),
    ("propose", "avatar-execution"): (("avatar-execution",), ("create", "revise")),
    ("propose", "partial-merge"): (("partial-merge",), ("create", "revise")),
    ("propose", "rewrite-variant"): (("rewrite-variant",), ("capture", "edit", "rollback")),
    ("propose", "revision-branch"): (("branch-diff", "rollback-proposal"), ("create", "revise")),
    ("branch", "revision-branch"): (("revision-branch",), ("create", "revise")),
    ("propose", "accepted-head"): (("accepted-head",), ("reject",)),
    ("merge", "accepted-head"): (("accepted-head",), ("accept",)),
    ("publish", "card-publication"): (("card-publication",), ("publish",)),
    ("publish", "lore-publication"): (("lore-publication",), ("publish",)),
    ("external-mutation", "avatar-execution"): (("avatar-execution",), ("start", "approve", "cancel")),
    ("external-mutation", "external-ticket"): (("external-ticket",), ("create", "revise", "mutate")),
    ("external-mutation", "external-node"): (("external-node",), ("mutate",)),
}

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")
_HUMAN_ROLES = {"human-operator", "creative-director"}
_HUMAN_AUTH_ACTIONS = {"publish", "external-mutation"}


class ToolAuthorityError(RuntimeError):
    """A closed authority request or immutable audit record failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 403,
        audit_record: Mapping[str, Any] | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.audit_record = _copy(audit_record) if audit_record is not None else None
        self.details = _copy(details or {})
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": _copy(self.details),
            "auditRecordId": self.audit_record.get("recordId") if self.audit_record else None,
        }


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _canonical_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any], field: str) -> str:
    material = _copy(value)
    material[field] = ""
    return _canonical_digest(material)


def _text(value: Any, path: str, *, maximum: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"{path} must be a non-empty bounded string",
            status=400,
        )
    return value.strip()


def _identifier(value: Any, path: str) -> str:
    result = _text(value, path)
    if not _IDENTIFIER_RE.fullmatch(result):
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"{path} must be a stable identifier",
            status=400,
        )
    return result


def _optional_identifier(value: Any, path: str) -> str | None:
    return None if value is None else _identifier(value, path)


def _digest(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    result = _text(value, path, maximum=64)
    if not _DIGEST_RE.fullmatch(result):
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"{path} must be a lowercase SHA-256 digest",
            status=400,
        )
    return result


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ToolAuthorityError(
            "tool_authority_contract_invalid", f"{path} must be an object", status=400
        )
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"{path} is not closed",
            status=400,
            details={"missingFields": missing, "unsupportedFields": unknown},
        )
    return value


def _parse_time(value: Any, path: str) -> tuple[str, datetime]:
    text = _text(value, path, maximum=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid", f"{path} must be an ISO date-time", status=400
        ) from error
    if parsed.tzinfo is None:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid", f"{path} must include a timezone", status=400
        )
    return text, parsed.astimezone(timezone.utc)


def authority_target(
    *,
    project_id: str | None,
    resource_type: str,
    resource_id: str,
    operation: str,
    request_binding: Any,
    expected_state_digest: str | None = None,
    subject_id: str | None = None,
    target_role: str | None = None,
    registry_agent_id: str | None = None,
    external_node_id: str | None = None,
    external_origin_digest: str | None = None,
) -> dict[str, Any]:
    """Build the only target shape accepted by the authority boundary.

    ``request_binding`` is digested and never persisted, which lets callers bind
    exact IDs and state without placing manuscript, prompt, rationale, or remote
    request bodies in the audit ledger.
    """

    target = {
        "schemaVersion": TARGET_VERSION,
        "projectId": project_id,
        "resourceType": resource_type,
        "resourceId": resource_id,
        "subjectId": subject_id,
        "operation": operation,
        "expectedStateDigest": expected_state_digest,
        "requestBindingDigest": _canonical_digest(request_binding),
        "targetRole": target_role,
        "registryAgentId": registry_agent_id,
        "externalNodeId": external_node_id,
        "externalOriginDigest": external_origin_digest,
    }
    return validate_authority_target(target)


def validate_authority_target(value: Any) -> dict[str, Any]:
    fields = {
        "schemaVersion",
        "projectId",
        "resourceType",
        "resourceId",
        "subjectId",
        "operation",
        "expectedStateDigest",
        "requestBindingDigest",
        "targetRole",
        "registryAgentId",
        "externalNodeId",
        "externalOriginDigest",
    }
    item = _exact(value, "target", fields)
    if item["schemaVersion"] != TARGET_VERSION:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"target.schemaVersion must be {TARGET_VERSION}",
            status=400,
        )
    normalized = {
        "schemaVersion": TARGET_VERSION,
        "projectId": _optional_identifier(item["projectId"], "target.projectId"),
        "resourceType": _text(item["resourceType"], "target.resourceType", maximum=80),
        "resourceId": _identifier(item["resourceId"], "target.resourceId"),
        "subjectId": _optional_identifier(item["subjectId"], "target.subjectId"),
        "operation": _text(item["operation"], "target.operation", maximum=80),
        "expectedStateDigest": _digest(
            item["expectedStateDigest"], "target.expectedStateDigest", nullable=True
        ),
        "requestBindingDigest": _digest(
            item["requestBindingDigest"], "target.requestBindingDigest"
        ),
        "targetRole": (
            None if item["targetRole"] is None else _text(item["targetRole"], "target.targetRole", maximum=80)
        ),
        "registryAgentId": _optional_identifier(
            item["registryAgentId"], "target.registryAgentId"
        ),
        "externalNodeId": _optional_identifier(item["externalNodeId"], "target.externalNodeId"),
        "externalOriginDigest": _digest(
            item["externalOriginDigest"], "target.externalOriginDigest", nullable=True
        ),
    }
    return normalized


def resolve_authority_identity(
    actor_id: str,
    *,
    role: str | None = None,
    resolved_identity: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    actor = _identifier(actor_id, "actorId")
    if resolved_identity is not None:
        fields = {
            "schemaVersion",
            "actorId",
            "actorType",
            "registryAgentId",
            "registryRecordDigest",
            "role",
            "resolutionState",
        }
        item = _exact(resolved_identity, "resolvedIdentity", fields)
        if item["schemaVersion"] != IDENTITY_VERSION:
            raise ToolAuthorityError(
                "tool_authority_contract_invalid",
                f"resolvedIdentity.schemaVersion must be {IDENTITY_VERSION}",
                status=400,
            )
        identity = {
            "schemaVersion": IDENTITY_VERSION,
            "actorId": _identifier(item["actorId"], "resolvedIdentity.actorId"),
            "actorType": _text(item["actorType"], "resolvedIdentity.actorType", maximum=40),
            "registryAgentId": _optional_identifier(
                item["registryAgentId"], "resolvedIdentity.registryAgentId"
            ),
            "registryRecordDigest": _digest(
                item["registryRecordDigest"], "resolvedIdentity.registryRecordDigest", nullable=True
            ),
            "role": _text(item["role"], "resolvedIdentity.role", maximum=80),
            "resolutionState": _text(
                item["resolutionState"], "resolvedIdentity.resolutionState", maximum=40
            ),
        }
        if identity["actorType"] not in {
            "human",
            "registry-agent",
            "local-system",
            "role-template",
            "unresolved",
        } or identity["resolutionState"] not in {"authenticated", "resolved", "local", "unresolved"}:
            raise ToolAuthorityError(
                "tool_authority_contract_invalid",
                "resolvedIdentity has an unsupported closed identity classification",
                status=400,
            )
        if identity["actorId"] != actor:
            raise ToolAuthorityError(
                "tool_authority_identity_mismatch",
                "resolved identity does not belong to the requesting actor",
                status=403,
            )
        if role is not None and identity["role"] != role:
            raise ToolAuthorityError(
                "tool_authority_identity_mismatch",
                "requested role does not match the resolved identity",
                status=403,
            )
        return identity["role"], identity

    requested_role = role
    if actor == "human" or actor.startswith("human:") or actor.startswith("requester:"):
        derived_role = (
            requested_role
            if requested_role in _HUMAN_ROLES
            else "human-operator" if requested_role is None else "unresolved"
        )
        identity_type = "human"
        state = "authenticated"
    elif actor.startswith("system:"):
        derived_role = (
            "system-service"
            if requested_role in {None, "system-service"}
            else "unresolved"
        )
        identity_type = "local-system"
        state = "local"
    elif actor.startswith("avatar:") or actor.startswith("provider:"):
        derived_role = requested_role or "writer-implementer"
        if derived_role in _HUMAN_ROLES or derived_role == "system-service":
            derived_role = "unresolved"
        identity_type = "role-template"
        state = "local"
    elif actor.startswith("agent:"):
        derived_role = requested_role or "unresolved"
        if derived_role in _HUMAN_ROLES or derived_role == "system-service":
            derived_role = "unresolved"
        identity_type = "unresolved" if derived_role == "unresolved" else "role-template"
        state = "unresolved" if derived_role == "unresolved" else "local"
    else:
        derived_role = "unresolved"
        identity_type = "unresolved"
        state = "unresolved"
    identity = {
        "schemaVersion": IDENTITY_VERSION,
        "actorId": actor,
        "actorType": identity_type,
        "registryAgentId": None,
        "registryRecordDigest": None,
        "role": derived_role,
        "resolutionState": state,
    }
    return derived_role, identity


def make_human_authorization(
    *,
    authorization_id: str,
    actor_id: str,
    role: str,
    action: str,
    scope: str,
    target: Mapping[str, Any],
    issued_at: str | None = None,
    valid_for_seconds: int = 300,
) -> dict[str, Any]:
    actor = _identifier(actor_id, "authorizedByActorId")
    if role not in _HUMAN_ROLES or not (
        actor == "human" or actor.startswith("human:") or actor.startswith("requester:")
    ):
        raise ToolAuthorityError(
            "tool_authority_human_authorization_required",
            "only the authenticated human requester may issue a narrow authorization",
            status=403,
        )
    if isinstance(valid_for_seconds, bool) or not 1 <= int(valid_for_seconds) <= 300:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            "human authorization lifetime must be between 1 and 300 seconds",
            status=400,
        )
    normalized_target = validate_authority_target(target)
    issued_text, issued = _parse_time(issued_at or utc_now(), "issuedAt")
    expires = issued + timedelta(seconds=int(valid_for_seconds))
    document = {
        "schemaVersion": HUMAN_AUTHORIZATION_VERSION,
        "authorizationId": _identifier(authorization_id, "authorizationId"),
        "authorizedByActorId": actor,
        "authorizedRole": role,
        "action": action,
        "scope": scope,
        "targetDigest": _canonical_digest(normalized_target),
        "approved": True,
        "oneTime": True,
        "issuedAt": issued_text,
        "expiresAt": expires.isoformat().replace("+00:00", "Z"),
        "authorizationDigest": "",
    }
    document["authorizationDigest"] = _sealed(document, "authorizationDigest")
    return document


def _normalize_human_authorization(value: Any) -> tuple[dict[str, Any], datetime, datetime]:
    fields = {
        "schemaVersion",
        "authorizationId",
        "authorizedByActorId",
        "authorizedRole",
        "action",
        "scope",
        "targetDigest",
        "approved",
        "oneTime",
        "issuedAt",
        "expiresAt",
        "authorizationDigest",
    }
    item = _exact(value, "humanAuthorization", fields)
    if item["schemaVersion"] != HUMAN_AUTHORIZATION_VERSION:
        raise ToolAuthorityError(
            "tool_authority_contract_invalid",
            f"humanAuthorization.schemaVersion must be {HUMAN_AUTHORIZATION_VERSION}",
            status=400,
        )
    issued_text, issued = _parse_time(item["issuedAt"], "humanAuthorization.issuedAt")
    expires_text, expires = _parse_time(item["expiresAt"], "humanAuthorization.expiresAt")
    document = {
        "schemaVersion": HUMAN_AUTHORIZATION_VERSION,
        "authorizationId": _identifier(item["authorizationId"], "humanAuthorization.authorizationId"),
        "authorizedByActorId": _identifier(
            item["authorizedByActorId"], "humanAuthorization.authorizedByActorId"
        ),
        "authorizedRole": _text(item["authorizedRole"], "humanAuthorization.authorizedRole", maximum=80),
        "action": _text(item["action"], "humanAuthorization.action", maximum=80),
        "scope": _text(item["scope"], "humanAuthorization.scope", maximum=80),
        "targetDigest": _digest(item["targetDigest"], "humanAuthorization.targetDigest"),
        "approved": item["approved"],
        "oneTime": item["oneTime"],
        "issuedAt": issued_text,
        "expiresAt": expires_text,
        "authorizationDigest": _digest(
            item["authorizationDigest"], "humanAuthorization.authorizationDigest"
        ),
    }
    if document["authorizationDigest"] != _sealed(document, "authorizationDigest"):
        raise ToolAuthorityError(
            "tool_authority_human_authorization_invalid",
            "human authorization digest is invalid",
            status=403,
        )
    return document, issued, expires


def _policy_document_material() -> dict[str, Any]:
    return {
        "schemaVersion": POLICY_VERSION,
        "policyVersion": POLICY_VERSION,
        "storeVersion": STORE_VERSION,
        "defaultDecision": "deny",
        "closedActions": list(ACTIONS),
        "closedScopes": list(SCOPES),
        "closedResourceTypes": list(RESOURCE_TYPES),
        "closedOperations": list(OPERATIONS),
        "humanAuthorizationRequiredFor": sorted(_HUMAN_AUTH_ACTIONS),
        "rules": [
            {
                "role": role,
                "actions": [
                    {"action": action, "scopes": list(scopes)}
                    for action, scopes in sorted(POLICY_RULES[role].items())
                ],
            }
            for role in ROLES
        ],
        "authorityBoundary": {
            "grantsAreNecessaryNotSufficient": True,
            "downstreamValidationStillRequired": True,
            "acceptedHeadRequiresHumanMergeRole": True,
            "externalMutationRequiresExactTargetAndOneTimeHumanAuthorization": True,
            "authorizationMayNotBroadenPolicy": True,
            "auditStoresRequestBodies": False,
        },
    }


_POLICY_MATERIAL = _policy_document_material()
POLICY_DIGEST = _canonical_digest(_POLICY_MATERIAL)


def tool_authority_policy() -> dict[str, Any]:
    document = _copy(_POLICY_MATERIAL)
    document["policyDigest"] = POLICY_DIGEST
    return document


class ToolAuthorityStore:
    """Fail-closed role authority with a body-free, hash-linked audit ledger."""

    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tool_authority_audit (
              sequence INTEGER PRIMARY KEY CHECK(sequence > 0),
              record_id TEXT NOT NULL UNIQUE,
              idempotency_key TEXT NOT NULL,
              request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
              actor_id TEXT NOT NULL,
              resolved_identity_json TEXT NOT NULL,
              role TEXT NOT NULL,
              scope TEXT NOT NULL,
              action TEXT NOT NULL,
              decision TEXT NOT NULL CHECK(decision IN ('allow','deny')),
              reason_code TEXT NOT NULL,
              policy_version TEXT NOT NULL,
              policy_digest TEXT NOT NULL CHECK(length(policy_digest)=64),
              target_project_id TEXT,
              target_json TEXT NOT NULL,
              target_digest TEXT NOT NULL CHECK(length(target_digest)=64),
              human_authorization_id TEXT,
              human_authorization_digest TEXT,
              previous_record_digest TEXT,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              created_at TEXT NOT NULL,
              UNIQUE(idempotency_key, request_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_tool_authority_project
              ON tool_authority_audit(target_project_id,sequence DESC);
            CREATE INDEX IF NOT EXISTS idx_tool_authority_actor
              ON tool_authority_audit(actor_id,sequence DESC);
            CREATE INDEX IF NOT EXISTS idx_tool_authority_decision
              ON tool_authority_audit(decision,action,sequence DESC);
            CREATE INDEX IF NOT EXISTS idx_tool_authority_human_authorization
              ON tool_authority_audit(human_authorization_id);

            CREATE TRIGGER IF NOT EXISTS tool_authority_audit_no_update
            BEFORE UPDATE ON tool_authority_audit
            BEGIN SELECT RAISE(ABORT, 'tool authority audit is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS tool_authority_audit_no_delete
            BEFORE DELETE ON tool_authority_audit
            BEGIN SELECT RAISE(ABORT, 'tool authority audit is durable'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _document(row: Mapping[str, Any]) -> dict[str, Any]:
        value = json_load(str(row["record_json"]), {})
        if not isinstance(value, dict):
            raise ToolAuthorityError(
                "tool_authority_store_tampered",
                "authority audit record is not a JSON object",
                status=409,
            )
        return _copy(value)

    @staticmethod
    def _request_material(
        *,
        actor_id: str,
        identity: Mapping[str, Any],
        role: str,
        scope: str,
        action: str,
        target: Mapping[str, Any],
        human_authorization: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "actorId": actor_id,
            "resolvedIdentity": _copy(identity),
            "role": role,
            "scope": scope,
            "action": action,
            "target": _copy(target),
            "humanAuthorization": _copy(human_authorization),
            "policyVersion": POLICY_VERSION,
            "policyDigest": POLICY_DIGEST,
        }

    def _existing(self, idempotency_key: str, request_digest: str) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT * FROM tool_authority_audit WHERE idempotency_key=? AND request_digest=?",
            (idempotency_key, request_digest),
        )
        return self._document(row) if row is not None else None

    def _evaluate(
        self,
        *,
        actor_id: str,
        identity: Mapping[str, Any],
        role: str,
        scope: str,
        action: str,
        target: Mapping[str, Any],
        human_authorization: Mapping[str, Any] | None,
        authorization_times: tuple[datetime, datetime] | None,
    ) -> tuple[str, str]:
        if action not in ACTIONS:
            return "deny", "unsupported-action"
        if scope not in SCOPES:
            return "deny", "unsupported-scope"
        if role not in ROLES or scope not in POLICY_RULES.get(role, {}).get(action, ()):
            return "deny", "role-action-scope-not-granted"
        if role in _HUMAN_ROLES and (
            identity["actorType"] != "human"
            or not (
                actor_id == "human"
                or actor_id.startswith("human:")
                or actor_id.startswith("requester:")
            )
            or identity["resolutionState"] != "authenticated"
        ):
            return "deny", "role-identity-class-mismatch"
        if role == "system-service" and (
            identity["actorType"] != "local-system"
            or not actor_id.startswith("system:")
            or identity["resolutionState"] != "local"
        ):
            return "deny", "role-identity-class-mismatch"
        if identity["actorType"] == "registry-agent" and (
            identity["registryAgentId"] is None
            or identity["registryAgentId"] != actor_id
            or identity["registryRecordDigest"] is None
            or identity["resolutionState"] != "resolved"
            or role in _HUMAN_ROLES
            or role == "system-service"
        ):
            return "deny", "resolved-registry-identity-incomplete"
        if action == "merge" and identity["actorType"] != "human":
            return "deny", "merge-requires-human-identity"
        if target["resourceType"] not in RESOURCE_TYPES or target["operation"] not in OPERATIONS:
            return "deny", "unsupported-target-classification"
        compatible = _COMPATIBILITY.get((action, scope))
        if compatible is None:
            return "deny", "action-scope-incompatible"
        resource_types, operations = compatible
        if target["resourceType"] not in resource_types or target["operation"] not in operations:
            return "deny", "exact-target-incompatible"
        if action == "external-mutation" and (
            target["externalNodeId"] is None or target["externalOriginDigest"] is None
        ):
            return "deny", "external-target-not-narrow"
        if action not in _HUMAN_AUTH_ACTIONS:
            return "allow", "policy-rule-allowed"
        if human_authorization is None or authorization_times is None:
            return "deny", "human-authorization-required"
        issued, expires = authorization_times
        now = datetime.now(timezone.utc)
        if human_authorization["approved"] is not True or human_authorization["oneTime"] is not True:
            return "deny", "human-authorization-not-one-time-approved"
        if role not in _HUMAN_ROLES or identity["actorType"] != "human":
            return "deny", "human-authorization-actor-invalid"
        if (
            human_authorization["authorizedByActorId"] != actor_id
            or human_authorization["authorizedRole"] != role
            or human_authorization["action"] != action
            or human_authorization["scope"] != scope
            or human_authorization["targetDigest"] != _canonical_digest(target)
        ):
            return "deny", "human-authorization-scope-mismatch"
        if expires <= issued or expires - issued > timedelta(seconds=300):
            return "deny", "human-authorization-lifetime-invalid"
        if now < issued - timedelta(seconds=30) or now > expires:
            return "deny", "human-authorization-expired"
        reused = self.db.one(
            "SELECT record_id,request_digest FROM tool_authority_audit WHERE human_authorization_id=? LIMIT 1",
            (human_authorization["authorizationId"],),
        )
        if reused is not None:
            return "deny", "human-authorization-reused"
        return "allow", "policy-rule-and-human-authorization-allowed"

    def decide(
        self,
        *,
        actor_id: str,
        scope: str,
        action: str,
        target: Mapping[str, Any],
        idempotency_key: str,
        role: str | None = None,
        resolved_identity: Mapping[str, Any] | None = None,
        human_authorization: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        actor = _identifier(actor_id, "actorId")
        idempotency = _identifier(idempotency_key, "idempotencyKey")
        requested_scope = _text(scope, "scope", maximum=80)
        requested_action = _text(action, "action", maximum=80)
        normalized_target = validate_authority_target(target)
        resolved_role, identity = resolve_authority_identity(
            actor, role=role, resolved_identity=resolved_identity
        )
        normalized_authorization: dict[str, Any] | None = None
        authorization_times: tuple[datetime, datetime] | None = None
        if human_authorization is not None:
            normalized_authorization, issued, expires = _normalize_human_authorization(
                human_authorization
            )
            authorization_times = (issued, expires)
        request_material = self._request_material(
            actor_id=actor,
            identity=identity,
            role=resolved_role,
            scope=requested_scope,
            action=requested_action,
            target=normalized_target,
            human_authorization=normalized_authorization,
        )
        request_digest = _canonical_digest(request_material)
        existing = self._existing(idempotency, request_digest)
        if existing is not None:
            result = _copy(existing)
            result["idempotentReplay"] = True
            return result

        conflicting = self.db.one(
            "SELECT record_id FROM tool_authority_audit WHERE idempotency_key=? LIMIT 1",
            (idempotency,),
        )
        if conflicting is not None:
            decision, reason = "deny", "authority-idempotency-conflict"
        else:
            decision, reason = self._evaluate(
                actor_id=actor,
                identity=identity,
                role=resolved_role,
                scope=requested_scope,
                action=requested_action,
                target=normalized_target,
                human_authorization=normalized_authorization,
                authorization_times=authorization_times,
            )

        with self.db.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM tool_authority_audit WHERE idempotency_key=? AND request_digest=?",
                (idempotency, request_digest),
            ).fetchone()
            if row is not None:
                result = self._document(dict(row))
                result["idempotentReplay"] = True
                return result
            if decision != "deny" and connection.execute(
                "SELECT 1 FROM tool_authority_audit WHERE idempotency_key=? LIMIT 1",
                (idempotency,),
            ).fetchone() is not None:
                decision, reason = "deny", "authority-idempotency-conflict"
            previous = connection.execute(
                "SELECT sequence,record_digest FROM tool_authority_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            sequence = int(previous["sequence"]) + 1 if previous else 1
            previous_digest = previous["record_digest"] if previous else None
            created_at = utc_now()
            target_digest = _canonical_digest(normalized_target)
            record_id = "authaudit-" + hashlib.sha256(
                f"{idempotency}\0{request_digest}".encode("utf-8")
            ).hexdigest()[:24]
            record = {
                "schemaVersion": AUDIT_RECORD_VERSION,
                "storeVersion": STORE_VERSION,
                "recordId": record_id,
                "sequence": sequence,
                "idempotencyKey": idempotency,
                "requestDigest": request_digest,
                "actorId": actor,
                "resolvedIdentity": _copy(identity),
                "role": resolved_role,
                "scope": requested_scope,
                "action": requested_action,
                "decision": decision,
                "reasonCode": reason,
                "policyVersion": POLICY_VERSION,
                "policyDigest": POLICY_DIGEST,
                "exactTarget": _copy(normalized_target),
                "targetDigest": target_digest,
                "humanAuthorization": _copy(normalized_authorization),
                "previousRecordDigest": previous_digest,
                "bodyPersisted": False,
                "externalMutationPerformed": False,
                "createdAt": created_at,
                "recordDigest": "",
            }
            record["recordDigest"] = _sealed(record, "recordDigest")
            connection.execute(
                """INSERT INTO tool_authority_audit(
                   sequence,record_id,idempotency_key,request_digest,actor_id,
                   resolved_identity_json,role,scope,action,decision,reason_code,
                   policy_version,policy_digest,target_project_id,target_json,target_digest,
                   human_authorization_id,human_authorization_digest,previous_record_digest,
                   record_json,record_digest,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sequence,
                    record_id,
                    idempotency,
                    request_digest,
                    actor,
                    json_dump(identity),
                    resolved_role,
                    requested_scope,
                    requested_action,
                    decision,
                    reason,
                    POLICY_VERSION,
                    POLICY_DIGEST,
                    normalized_target["projectId"],
                    json_dump(normalized_target),
                    target_digest,
                    normalized_authorization["authorizationId"] if normalized_authorization else None,
                    normalized_authorization["authorizationDigest"] if normalized_authorization else None,
                    previous_digest,
                    json_dump(record),
                    record["recordDigest"],
                    created_at,
                ),
            )
        result = _copy(record)
        result["idempotentReplay"] = False
        return result

    def authorize(self, **kwargs: Any) -> dict[str, Any]:
        record = self.decide(**kwargs)
        if record["decision"] != "allow":
            code = (
                "tool_authority_idempotency_conflict"
                if record["reasonCode"] == "authority-idempotency-conflict"
                else "tool_authority_denied"
            )
            raise ToolAuthorityError(
                code,
                "tool authority denied the exact role, action, scope, and target request",
                status=409 if code.endswith("idempotency_conflict") else 403,
                audit_record=record,
                details={"reasonCode": record["reasonCode"]},
            )
        return record

    def get(self, record_id: str, *, project_id: str | None = None) -> dict[str, Any] | None:
        record_id = _identifier(record_id, "recordId")
        if project_id is None:
            row = self.db.one("SELECT * FROM tool_authority_audit WHERE record_id=?", (record_id,))
        else:
            project_id = _identifier(project_id, "projectId")
            row = self.db.one(
                "SELECT * FROM tool_authority_audit WHERE record_id=? AND target_project_id=?",
                (record_id, project_id),
            )
        return self._document(row) if row is not None else None

    def list(
        self,
        *,
        project_id: str | None = None,
        actor_id: str | None = None,
        role: str | None = None,
        action: str | None = None,
        decision: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ToolAuthorityError(
                "tool_authority_contract_invalid", "limit must be between 1 and 500", status=400
            )
        clauses: list[str] = []
        params: list[Any] = []
        filters: dict[str, Any] = {
            "projectId": None,
            "actorId": None,
            "role": None,
            "action": None,
            "decision": None,
        }
        if project_id is not None:
            filters["projectId"] = _identifier(project_id, "projectId")
            clauses.append("target_project_id=?")
            params.append(filters["projectId"])
        if actor_id is not None:
            filters["actorId"] = _identifier(actor_id, "actorId")
            clauses.append("actor_id=?")
            params.append(filters["actorId"])
        if role is not None:
            filters["role"] = _text(role, "role", maximum=80)
            clauses.append("role=?")
            params.append(filters["role"])
        if action is not None:
            filters["action"] = _text(action, "action", maximum=80)
            clauses.append("action=?")
            params.append(filters["action"])
        if decision is not None:
            if decision not in {"allow", "deny"}:
                raise ToolAuthorityError(
                    "tool_authority_contract_invalid", "decision must be allow or deny", status=400
                )
            filters["decision"] = decision
            clauses.append("decision=?")
            params.append(decision)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.db.all(
            "SELECT * FROM tool_authority_audit" + where + " ORDER BY sequence DESC LIMIT ?",
            tuple(params + [limit]),
        )
        items = [self._document(row) for row in rows]
        return {
            "schemaVersion": AUDIT_LIST_VERSION,
            "policyVersion": POLICY_VERSION,
            "policyDigest": POLICY_DIGEST,
            "filters": filters,
            "limit": limit,
            "count": len(items),
            "items": items,
            "bodyPersisted": False,
        }

    def _replay_row(self, row: Mapping[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        try:
            record = self._document(row)
        except ToolAuthorityError:
            record = {}
            errors.append("record-json-invalid")
        if record:
            expected_fields = {
                "schemaVersion",
                "storeVersion",
                "recordId",
                "sequence",
                "idempotencyKey",
                "requestDigest",
                "actorId",
                "resolvedIdentity",
                "role",
                "scope",
                "action",
                "decision",
                "reasonCode",
                "policyVersion",
                "policyDigest",
                "exactTarget",
                "targetDigest",
                "humanAuthorization",
                "previousRecordDigest",
                "bodyPersisted",
                "externalMutationPerformed",
                "createdAt",
                "recordDigest",
            }
            if set(record) != expected_fields:
                errors.append("record-shape-invalid")
            if record.get("schemaVersion") != AUDIT_RECORD_VERSION:
                errors.append("schema-version-invalid")
            if record.get("storeVersion") != STORE_VERSION:
                errors.append("store-version-invalid")
            if record.get("policyVersion") != POLICY_VERSION or record.get("policyDigest") != POLICY_DIGEST:
                errors.append("policy-binding-invalid")
            if record.get("recordDigest") != _sealed(record, "recordDigest"):
                errors.append("record-digest-invalid")
            if record.get("recordDigest") != row["record_digest"]:
                errors.append("stored-record-digest-mismatch")
            mirrored = {
                "recordId": row["record_id"],
                "sequence": row["sequence"],
                "idempotencyKey": row["idempotency_key"],
                "requestDigest": row["request_digest"],
                "actorId": row["actor_id"],
                "role": row["role"],
                "scope": row["scope"],
                "action": row["action"],
                "decision": row["decision"],
                "reasonCode": row["reason_code"],
                "policyVersion": row["policy_version"],
                "policyDigest": row["policy_digest"],
                "targetDigest": row["target_digest"],
                "previousRecordDigest": row["previous_record_digest"],
                "createdAt": row["created_at"],
            }
            if any(record.get(key) != value for key, value in mirrored.items()):
                errors.append("stored-record-columns-mismatch")
            if record.get("resolvedIdentity") != json_load(
                str(row["resolved_identity_json"]), {}
            ):
                errors.append("stored-identity-mismatch")
            target = record.get("exactTarget")
            try:
                normalized_target = validate_authority_target(target)
            except ToolAuthorityError:
                errors.append("exact-target-invalid")
                normalized_target = None
            if normalized_target is not None and record.get("targetDigest") != _canonical_digest(normalized_target):
                errors.append("target-digest-invalid")
            if normalized_target is not None:
                if normalized_target != json_load(str(row["target_json"]), {}):
                    errors.append("stored-target-mismatch")
                if normalized_target.get("projectId") != row["target_project_id"]:
                    errors.append("stored-target-project-mismatch")
            if record.get("bodyPersisted") is not False:
                errors.append("body-free-claim-invalid")
            if record.get("externalMutationPerformed") is not False:
                errors.append("external-mutation-claim-invalid")
            human_auth = record.get("humanAuthorization")
            if human_auth is not None:
                try:
                    normalized_auth, _, _ = _normalize_human_authorization(human_auth)
                except ToolAuthorityError:
                    errors.append("human-authorization-invalid")
                    normalized_auth = None
                if normalized_auth is not None and (
                    normalized_auth.get("authorizationId") != row["human_authorization_id"]
                    or normalized_auth.get("authorizationDigest")
                    != row["human_authorization_digest"]
                ):
                    errors.append("stored-human-authorization-mismatch")
            elif row["human_authorization_id"] is not None or row["human_authorization_digest"] is not None:
                errors.append("stored-human-authorization-mismatch")
            identity = record.get("resolvedIdentity")
            try:
                resolved_role, normalized_identity = resolve_authority_identity(
                    record.get("actorId"),
                    role=record.get("role"),
                    resolved_identity=identity,
                )
                request_material = self._request_material(
                    actor_id=record["actorId"],
                    identity=normalized_identity,
                    role=resolved_role,
                    scope=record["scope"],
                    action=record["action"],
                    target=normalized_target or {},
                    human_authorization=human_auth,
                )
                if normalized_target is not None and record.get("requestDigest") != _canonical_digest(request_material):
                    errors.append("request-digest-invalid")
            except (KeyError, ToolAuthorityError):
                errors.append("resolved-identity-invalid")
        previous = self.db.one(
            "SELECT record_digest FROM tool_authority_audit WHERE sequence=?",
            (int(row["sequence"]) - 1,),
        )
        expected_previous = previous["record_digest"] if previous is not None else None
        if record.get("previousRecordDigest") != expected_previous:
            errors.append("previous-record-digest-invalid")
        return {
            "schemaVersion": AUDIT_REPLAY_VERSION,
            "recordId": row["record_id"],
            "sequence": row["sequence"],
            "valid": not errors,
            "errors": sorted(set(errors)),
            "record": record,
            "mutationPerformed": False,
        }

    def replay(self, record_id: str, *, project_id: str | None = None) -> dict[str, Any]:
        record_id = _identifier(record_id, "recordId")
        params: list[Any] = [record_id]
        query = "SELECT * FROM tool_authority_audit WHERE record_id=?"
        if project_id is not None:
            project = _identifier(project_id, "projectId")
            query += " AND target_project_id=?"
            params.append(project)
        row = self.db.one(query, tuple(params))
        if row is None:
            raise ToolAuthorityError(
                "tool_authority_record_unknown", "authority audit record was not found", status=404
            )
        return self._replay_row(row)

    def recover(self, *, project_id: str | None = None) -> dict[str, Any]:
        project = _identifier(project_id, "projectId") if project_id is not None else None
        rows = self.db.all("SELECT * FROM tool_authority_audit ORDER BY sequence")
        selected: list[dict[str, Any]] = []
        for row in rows:
            if project is not None and row["target_project_id"] != project:
                continue
            selected.append(self._replay_row(row))
        invalid = [item for item in selected if not item["valid"]]
        return {
            "schemaVersion": AUDIT_RECOVERY_VERSION,
            "policyVersion": POLICY_VERSION,
            "policyDigest": POLICY_DIGEST,
            "scope": {"projectId": project},
            "checkedCount": len(selected),
            "validCount": len(selected) - len(invalid),
            "invalidCount": len(invalid),
            "valid": not invalid,
            "invalidRecordIds": [item["recordId"] for item in invalid],
            "latestRecordDigest": (
                selected[-1]["record"].get("recordDigest") if selected else None
            ),
            "repairPerformed": False,
            "mutationPerformed": False,
        }
