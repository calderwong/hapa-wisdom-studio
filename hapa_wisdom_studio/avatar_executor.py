from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .agent_registry import validate_resolved_actor_document
from .db import Database, json_dump, json_load, new_id, utc_now
from .provider_contract import (
    RESPONSE_SCHEMA_VERSION,
    ProviderContractError,
    validate_provider_request,
    validate_provider_response,
)
from .tool_authority import (
    ToolAuthorityError,
    ToolAuthorityStore,
    authority_target,
    make_human_authorization,
    resolve_authority_identity,
)


BINDING_SCHEMA_VERSION = "hapa.avatar-executor-binding.v1"
JOB_SCHEMA_VERSION = "hapa.avatar-executor-job.v1"
STATUS_SCHEMA_VERSION = "hapa.avatar-executor-status.v1"
EXECUTOR_CONTRACT_VERSION = "hapa.hermes-avatar-executor.v1"
ADAPTER_ID = "hapa-wisdom-hermes-runs"
ADAPTER_VERSION = "1.0.0"
DEFAULT_ENDPOINT = "http://127.0.0.1:8642"
DEFAULT_TIMEOUT_SECONDS = 180
DEFAULT_HTTP_TIMEOUT_SECONDS = 5.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_SSE_EVENT_BYTES = 64 * 1024
MAX_SSE_EVENTS = 256

TERMINAL_STATES = {"completed", "failed", "cancelled", "timed-out"}
RUNNING_STATES = {
    "queued",
    "running",
    "waiting-for-approval",
    "cancel-requested",
}
FORBIDDEN_TOOLSETS = {
    "browser",
    "code_execution",
    "delegation",
    "file",
    "filesystem",
    "image_gen",
    "mcp",
    "terminal",
    "tts",
    "web",
}
READ_ONLY_TOOLSETS = {"clarify", "session_search"}
DEFAULT_ROLE_TOOLSETS: dict[str, tuple[str, ...]] = {
    "card-advocate": (),
    "critic": (),
    "developmental-editor": (),
    "storyboard-artist": (),
    "writer-implementer": (),
    "blind-evaluator": (),
}

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HEX_64 = re.compile(r"^[a-f0-9]{64}$")
_PLACEHOLDER_VERSIONS = {"unknown", "latest", "unversioned", "n/a", "none"}
_PRIVATE_KEY = re.compile(
    r"(?:credential|secret|password|access[_-]?token|refresh[_-]?token|bearer|private[_-]?memory|api[_-]?key)",
    re.IGNORECASE,
)
_REMOTE_EVENT_FIELDS: dict[str, frozenset[str]] = {
    "reasoning.available": frozenset({"event", "run_id", "timestamp", "text", "content"}),
    "tool.started": frozenset({"event", "run_id", "timestamp", "tool"}),
    "approval.request": frozenset({"event", "run_id", "timestamp"}),
    "approval.responded": frozenset({"event", "run_id", "timestamp"}),
    "run.completed": frozenset({"event", "run_id", "timestamp"}),
    "run.cancelled": frozenset({"event", "run_id", "timestamp"}),
    "run.failed": frozenset({"event", "run_id", "timestamp"}),
}


class AvatarExecutorConfigError(ValueError):
    """The executor configuration crossed a local trust boundary."""


class AvatarExecutorError(RuntimeError):
    """A stable, credential-free executor failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        retryable: bool = False,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.retryable = retryable
        self.details = _copy(details or {})
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "retryable": self.retryable,
            "details": _copy(self.details),
        }


class _RemoteEventViolation(Exception):
    """Internal digest-only rejection; the remote body must never escape it."""

    def __init__(self, reason_code: str, event_digest: str):
        self.reason_code = reason_code
        self.event_digest = event_digest
        super().__init__("Hermes returned an event outside the closed public event contract.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _text(value: Any, path: str, *, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{path} must be a non-empty bounded string")
    return value.strip()


def _identifier(value: Any, path: str) -> str:
    result = _text(value, path, maximum=128)
    if not _IDENTIFIER.fullmatch(result):
        raise ValueError(f"{path} must be a stable identifier")
    return result


def _version(value: Any, path: str) -> str:
    result = _text(value, path, maximum=160)
    if result.lower() in _PLACEHOLDER_VERSIONS:
        raise ValueError(f"{path} must be a concrete version")
    return result


def _origin(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError) as error:
        raise AvatarExecutorConfigError("Hermes endpoint is invalid.") from error
    if (
        parsed.scheme != "http"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise AvatarExecutorConfigError(
            "Hermes endpoint must be a credential-free HTTP loopback origin."
        )
    hostname = parsed.hostname.lower().strip("[]")
    loopback = hostname == "localhost"
    if not loopback:
        try:
            loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            loopback = False
    if not loopback:
        raise AvatarExecutorConfigError("Hermes endpoint must be loopback-only.")
    resolved_port = port or 80
    display_host = f"[{hostname}]" if ":" in hostname else hostname
    return f"http://{display_host}:{resolved_port}"


def _safe_error(error: BaseException) -> str:
    if isinstance(error, AvatarExecutorError):
        return str(error)
    if isinstance(error, urllib.error.HTTPError):
        if error.code in {401, 403}:
            return "Hermes rejected local authentication."
        return f"Hermes returned HTTP {error.code}."
    if isinstance(error, (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError)):
        return "Hermes did not respond on its configured loopback endpoint."
    return "Hermes execution failed at the local adapter boundary."


def _assert_public(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if _PRIVATE_KEY.search(str(key)):
                raise AvatarExecutorError(
                    "hermes_response_rejected",
                    "Hermes returned a private field through a public executor response.",
                )
            _assert_public(child)
    elif isinstance(value, list):
        for child in value:
            _assert_public(child)


def _remote_event_violation(reason_code: str, value: Any) -> _RemoteEventViolation:
    return _RemoteEventViolation(reason_code, _digest(value))


def _remote_timestamp(value: Any, event: Mapping[str, Any]) -> str | int | float:
    if isinstance(value, bool):
        raise _remote_event_violation("timestamp-invalid", event)
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise _remote_event_violation("timestamp-invalid", event)
        return value
    if isinstance(value, str) and value.strip() == value and 0 < len(value) <= 64:
        if not any(ord(character) < 32 or ord(character) == 127 for character in value):
            return value
    raise _remote_event_violation("timestamp-invalid", event)


def _sanitize_remote_event(
    value: Mapping[str, Any],
    *,
    expected_run_id: str,
) -> tuple[str, dict[str, Any]]:
    event = dict(value)
    try:
        _assert_public(event)
    except AvatarExecutorError as error:
        raise _remote_event_violation("private-field", event) from error
    event_name = event.get("event")
    if not isinstance(event_name, str) or event_name not in _REMOTE_EVENT_FIELDS:
        raise _remote_event_violation("event-type-unknown", event)
    allowed = _REMOTE_EVENT_FIELDS[event_name]
    required = {"event", "run_id", "timestamp"}
    if event_name == "tool.started":
        required.add("tool")
    if not required.issubset(event) or not set(event).issubset(allowed):
        raise _remote_event_violation("event-shape-invalid", event)
    try:
        run_id = _identifier(event["run_id"], "remoteEvent.run_id")
    except ValueError as error:
        raise _remote_event_violation("run-id-invalid", event) from error
    if run_id != expected_run_id:
        raise _remote_event_violation("run-id-mismatch", event)
    timestamp = _remote_timestamp(event["timestamp"], event)
    if event_name == "reasoning.available":
        sanitized = {
            "event": event_name,
            "run_id": run_id,
            "timestamp": timestamp,
            "available": True,
            "contentPersisted": False,
        }
    elif event_name == "tool.started":
        try:
            tool = _identifier(event["tool"], "remoteEvent.tool")
        except ValueError as error:
            raise _remote_event_violation("tool-id-invalid", event) from error
        sanitized = {
            "event": event_name,
            "run_id": run_id,
            "timestamp": timestamp,
            "tool": tool,
        }
    else:
        sanitized = {
            "event": event_name,
            "run_id": run_id,
            "timestamp": timestamp,
        }
    _assert_public(sanitized)
    return event_name, sanitized


def _iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("date-time must include a timezone")
    return parsed


def _format_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_model_json(content: Any) -> dict[str, Any]:
    if not isinstance(content, str) or not content.strip():
        raise AvatarExecutorError(
            "hermes_output_invalid",
            "Hermes completed without a structured Card result.",
            status=502,
        )
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            text = "\n".join(lines[1:-1]).strip()
            if text.lower().startswith("json\n"):
                text = text[5:].strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise AvatarExecutorError(
            "hermes_output_invalid",
            "Hermes output did not match the required JSON result contract.",
            status=502,
        ) from error
    if not isinstance(value, dict):
        raise AvatarExecutorError(
            "hermes_output_invalid",
            "Hermes output must be exactly one JSON object.",
            status=502,
        )
    return value


def _parse_sse(payload: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    normalized = payload.replace("\r\n", "\n")
    for block in normalized.split("\n\n"):
        data_lines: list[str] = []
        event_name: str | None = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        data = "\n".join(data_lines)
        if len(data.encode("utf-8")) > MAX_SSE_EVENT_BYTES:
            raise _remote_event_violation("event-too-large", data)
        try:
            def unique_object(pairs):  # type: ignore[no-untyped-def]
                result = {}
                for key, child in pairs:
                    if key in result:
                        raise ValueError("duplicate JSON key")
                    result[key] = child
                return result

            item = json.loads(
                data,
                object_pairs_hook=unique_object,
                parse_constant=lambda constant: (_ for _ in ()).throw(
                    ValueError(f"invalid JSON constant: {constant}")
                ),
            )
        except (json.JSONDecodeError, ValueError) as error:
            raise _remote_event_violation("event-json-invalid", data) from error
        if not isinstance(item, dict):
            raise _remote_event_violation("event-shape-invalid", item)
        if event_name:
            if "event" in item and item["event"] != event_name:
                raise _remote_event_violation("event-name-mismatch", item)
            item["event"] = event_name
        events.append(item)
        if len(events) > MAX_SSE_EVENTS:
            raise _remote_event_violation("event-count-exceeded", payload)
    return events


class HermesHTTPClient:
    def __init__(
        self,
        endpoint: str,
        *,
        token_env: str = "HAPA_WISDOM_STUDIO_HERMES_TOKEN",
        token_file: str | Path | None = None,
        timeout: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
    ):
        self.endpoint = _origin(endpoint)
        self.token_env = token_env
        configured_file = token_file or os.environ.get("HAPA_WISDOM_STUDIO_HERMES_TOKEN_FILE")
        self.token_file = Path(configured_file).expanduser() if configured_file else None
        self.timeout = max(0.2, min(float(timeout), 30.0))
        self._opener = urllib.request.build_opener(_NoRedirect())

    def _token(self) -> tuple[str | None, str]:
        value = os.environ.get(self.token_env, "").strip()
        if value:
            return value, "environment"
        if self.token_file and self.token_file.is_file():
            value = self.token_file.read_text(encoding="utf-8").strip()
            if value:
                return value, "file"
        return None, "none"

    def auth_document(self) -> dict[str, Any]:
        token, source = self._token()
        return {"configured": bool(token), "source": source}

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Mapping[str, Any] | None = None,
        accept: str = "application/json",
        timeout: float | None = None,
        raw: bool = False,
    ) -> Any:
        if not path.startswith("/") or ".." in path:
            raise AvatarExecutorConfigError("Hermes request path is invalid.")
        token, _source = self._token()
        if not token:
            raise AvatarExecutorError(
                "hermes_credentials_missing",
                "Hermes execution is disabled until a loopback API token is configured.",
            )
        headers = {"Accept": accept, "Authorization": f"Bearer {token}"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.endpoint}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with self._opener.open(request, timeout=timeout or self.timeout) as response:
                length = response.headers.get("Content-Length")
                if length and int(length) > MAX_RESPONSE_BYTES:
                    raise AvatarExecutorError(
                        "hermes_response_too_large",
                        "Hermes returned a response larger than the executor limit.",
                        status=502,
                    )
                payload = response.read(MAX_RESPONSE_BYTES + 1)
                if len(payload) > MAX_RESPONSE_BYTES:
                    raise AvatarExecutorError(
                        "hermes_response_too_large",
                        "Hermes returned a response larger than the executor limit.",
                        status=502,
                    )
                text = payload.decode("utf-8", errors="strict")
                if raw:
                    return {
                        "status": int(response.status),
                        "headers": {str(key).lower(): str(value) for key, value in response.headers.items()},
                        "body": text,
                    }
                value = json.loads(text or "{}")
                _assert_public(value)
                return value
        except AvatarExecutorError:
            raise
        except urllib.error.HTTPError as error:
            code = "hermes_auth_failed" if error.code in {401, 403} else "hermes_http_error"
            raise AvatarExecutorError(
                code,
                _safe_error(error),
                status=502,
                retryable=error.code >= 500 or error.code == 429,
            ) from error
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as error:
            raise AvatarExecutorError(
                "hermes_offline",
                _safe_error(error),
                status=503,
                retryable=True,
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            raise AvatarExecutorError(
                "hermes_response_rejected",
                "Hermes returned malformed public executor data.",
                status=502,
            ) from error


class HermesAvatarExecutor:
    def __init__(
        self,
        db: Database,
        *,
        token_env: str = "HAPA_WISDOM_STUDIO_HERMES_TOKEN",
        token_file: str | Path | None = None,
        http_timeout: float = DEFAULT_HTTP_TIMEOUT_SECONDS,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.token_env = token_env
        self.token_file = token_file
        self.http_timeout = http_timeout
        self.tool_authority = authority_store or ToolAuthorityStore(db)
        self._init_schema()

    def _authorize_binding_mutation(
        self,
        *,
        binding_id: str,
        parent_binding_id: str | None,
        operation: str,
        registry_agent_id: str,
        target_role: str,
        expected_state_digest: str,
        request_binding: Mapping[str, Any],
        idempotency_material: str,
        actor_id: str,
    ) -> dict[str, Any]:
        actor_id = _identifier(actor_id, "actorId")
        target = authority_target(
            project_id=None,
            resource_type="avatar-binding",
            resource_id=binding_id,
            subject_id=parent_binding_id,
            operation=operation,
            expected_state_digest=expected_state_digest,
            request_binding=request_binding,
            target_role=target_role,
            registry_agent_id=registry_agent_id,
        )
        authority_key = "avatar-binding-authority-" + hashlib.sha256(
            f"{actor_id}\0{idempotency_material}".encode("utf-8")
        ).hexdigest()[:32]
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                action="propose",
                scope="avatar-binding",
                target=target,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            raise AvatarExecutorError(
                "avatar_tool_authority_denied",
                "Tool Authority denied this exact Avatar binding mutation.",
                status=error.status,
                retryable=False,
                details={
                    "auditRecordId": (
                        error.audit_record.get("recordId")
                        if error.audit_record
                        else None
                    ),
                    "reasonCode": (
                        error.audit_record.get("reasonCode")
                        if error.audit_record
                        else None
                    ),
                },
            ) from error

    def _authorize_external_mutation(
        self,
        *,
        binding: Mapping[str, Any],
        project_id: str | None,
        resource_id: str,
        subject_id: str | None,
        operation: str,
        expected_state_digest: str | None,
        request_binding: Mapping[str, Any],
        idempotency_material: str,
        actor_id: str,
    ) -> dict[str, Any]:
        actor_id = _identifier(actor_id, "actorId")
        role, identity = resolve_authority_identity(actor_id)
        executor = binding["executor"]
        node_material = {
            "endpoint": executor["endpoint"],
            "profileId": executor["profileId"],
            "adapterId": ADAPTER_ID,
        }
        target = authority_target(
            project_id=project_id,
            resource_type="avatar-execution",
            resource_id=resource_id,
            subject_id=subject_id,
            operation=operation,
            expected_state_digest=expected_state_digest,
            request_binding=request_binding,
            target_role=binding["role"],
            registry_agent_id=binding["registryAgentId"],
            external_node_id="hermes-" + _digest(node_material)[:24],
            external_origin_digest=_digest(executor["endpoint"]),
        )
        authority_key = "avatar-authority-" + hashlib.sha256(
            idempotency_material.encode("utf-8")
        ).hexdigest()[:32]
        human_authorization = None
        if role in {"human-operator", "creative-director"} and identity["actorType"] == "human":
            human_authorization = make_human_authorization(
                authorization_id="human-auth-" + hashlib.sha256(
                    f"{actor_id}\0{idempotency_material}".encode("utf-8")
                ).hexdigest()[:32],
                actor_id=actor_id,
                role=role,
                action="external-mutation",
                scope="avatar-execution",
                target=target,
            )
        try:
            return self.tool_authority.authorize(
                actor_id=actor_id,
                role=role,
                resolved_identity=identity,
                action="external-mutation",
                scope="avatar-execution",
                target=target,
                human_authorization=human_authorization,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            raise AvatarExecutorError(
                "avatar_tool_authority_denied",
                "Tool Authority denied this exact external Avatar mutation.",
                status=error.status,
                retryable=False,
                details={
                    "auditRecordId": (
                        error.audit_record.get("recordId") if error.audit_record else None
                    ),
                    "reasonCode": (
                        error.audit_record.get("reasonCode") if error.audit_record else None
                    ),
                },
            ) from error

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS avatar_executor_bindings (
              id TEXT PRIMARY KEY,
              binding_key TEXT NOT NULL,
              revision_number INTEGER NOT NULL,
              parent_revision_id TEXT REFERENCES avatar_executor_bindings(id),
              registry_agent_id TEXT NOT NULL,
              role TEXT NOT NULL,
              profile_id TEXT NOT NULL,
              endpoint TEXT NOT NULL,
              expected_model_id TEXT NOT NULL,
              provider_version TEXT NOT NULL,
              model_version TEXT NOT NULL,
              registry_binding_json TEXT NOT NULL,
              allowed_toolsets_json TEXT NOT NULL,
              profile_attestation_json TEXT NOT NULL,
              status TEXT NOT NULL CHECK(status IN ('active','disabled')),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(binding_key, revision_number),
              UNIQUE(parent_revision_id)
            );
            CREATE INDEX IF NOT EXISTS idx_avatar_bindings_identity
              ON avatar_executor_bindings(registry_agent_id, role, revision_number);

            CREATE TABLE IF NOT EXISTS avatar_execution_jobs (
              id TEXT PRIMARY KEY,
              binding_revision_id TEXT NOT NULL REFERENCES avatar_executor_bindings(id),
              invocation_id TEXT NOT NULL UNIQUE,
              provider_request_json TEXT NOT NULL,
              provider_request_digest TEXT NOT NULL,
              fallback_policy TEXT NOT NULL CHECK(fallback_policy IN ('none','explicit-only')),
              timeout_at TEXT NOT NULL,
              created_by TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS avatar_execution_events (
              id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL REFERENCES avatar_execution_jobs(id),
              sequence INTEGER NOT NULL,
              event_key TEXT,
              event_type TEXT NOT NULL,
              payload_json TEXT NOT NULL,
              parent_digest TEXT,
              event_digest TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(job_id, sequence),
              UNIQUE(job_id, event_key)
            );
            CREATE INDEX IF NOT EXISTS idx_avatar_events_job
              ON avatar_execution_events(job_id, sequence);

            CREATE TABLE IF NOT EXISTS avatar_execution_outputs (
              id TEXT PRIMARY KEY,
              job_id TEXT NOT NULL UNIQUE REFERENCES avatar_execution_jobs(id),
              response_json TEXT NOT NULL,
              response_digest TEXT NOT NULL,
              sealed_by TEXT NOT NULL,
              sealed_at TEXT NOT NULL
            );

            CREATE TRIGGER IF NOT EXISTS avatar_bindings_no_update
            BEFORE UPDATE ON avatar_executor_bindings
            BEGIN SELECT RAISE(ABORT, 'Avatar executor bindings are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_bindings_no_delete
            BEFORE DELETE ON avatar_executor_bindings
            BEGIN SELECT RAISE(ABORT, 'Avatar executor bindings are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_jobs_no_update
            BEFORE UPDATE ON avatar_execution_jobs
            BEGIN SELECT RAISE(ABORT, 'Avatar execution jobs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_jobs_no_delete
            BEFORE DELETE ON avatar_execution_jobs
            BEGIN SELECT RAISE(ABORT, 'Avatar execution jobs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_events_no_update
            BEFORE UPDATE ON avatar_execution_events
            BEGIN SELECT RAISE(ABORT, 'Avatar execution events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_events_no_delete
            BEFORE DELETE ON avatar_execution_events
            BEGIN SELECT RAISE(ABORT, 'Avatar execution events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_outputs_no_update
            BEFORE UPDATE ON avatar_execution_outputs
            BEGIN SELECT RAISE(ABORT, 'Avatar execution outputs are sealed'); END;
            CREATE TRIGGER IF NOT EXISTS avatar_outputs_no_delete
            BEFORE DELETE ON avatar_execution_outputs
            BEGIN SELECT RAISE(ABORT, 'Avatar execution outputs are sealed'); END;
            """
        )
        self.db.connection.commit()

    @staticmethod
    def _binding_key(registry_agent_id: str, role: str) -> str:
        return hashlib.sha256(f"{registry_agent_id}\0{role}".encode("utf-8")).hexdigest()

    @staticmethod
    def _binding_document(row: Mapping[str, Any]) -> dict[str, Any]:
        registry_binding = json_load(str(row["registry_binding_json"]), {})
        return {
            "schemaVersion": BINDING_SCHEMA_VERSION,
            "bindingId": row["id"],
            "bindingKey": row["binding_key"],
            "revisionNumber": row["revision_number"],
            "parentRevisionId": row["parent_revision_id"],
            "registryAgentId": row["registry_agent_id"],
            "role": row["role"],
            "executor": {
                "kind": "hermes-api-server-profile",
                "profileId": row["profile_id"],
                "endpoint": row["endpoint"],
                "expectedModelId": row["expected_model_id"],
                "providerVersion": row["provider_version"],
                "modelVersion": row["model_version"],
            },
            "registryBinding": registry_binding,
            "toolPolicy": {
                "default": "deny",
                "allowedToolsets": json_load(str(row["allowed_toolsets_json"]), []),
                "forbiddenToolsets": sorted(FORBIDDEN_TOOLSETS),
                "externalMutation": False,
            },
            "profileAttestation": json_load(str(row["profile_attestation_json"]), {}),
            "status": row["status"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def create_binding(
        self,
        resolved_actor: Mapping[str, Any],
        *,
        profile_id: str,
        endpoint: str = DEFAULT_ENDPOINT,
        expected_model_id: str | None = None,
        capability_id: str,
        provider_version: str,
        model_version: str,
        registry_event_sequence: int = 0,
        allowed_toolsets: Sequence[str] | None = None,
        profile_attestation: Mapping[str, Any] | None = None,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        resolution = validate_resolved_actor_document(resolved_actor)
        if not resolution["resolved"]:
            raise AvatarExecutorError(
                "registry_identity_unresolved",
                "An Avatar executor binding requires an exact eligible Registry identity.",
            )
        registry_agent_id = _identifier(resolution["actorId"], "resolvedActor.actorId")
        role = _text(resolution["role"], "resolvedActor.role", maximum=80)
        profile = _identifier(profile_id, "profileId")
        model_id = _identifier(expected_model_id or profile, "expectedModelId")
        provider_version = _version(provider_version, "providerVersion")
        model_version = _version(model_version, "modelVersion")
        endpoint = _origin(endpoint)
        actor_id = _identifier(actor_id, "actorId")
        if isinstance(registry_event_sequence, bool) or not isinstance(registry_event_sequence, int) or registry_event_sequence < 0:
            raise ValueError("registryEventSequence must be a non-negative integer")

        capabilities = {
            item["id"]: item for item in resolution["publicCapabilities"]
        }
        capability = capabilities.get(capability_id)
        if capability is None:
            raise AvatarExecutorError(
                "registry_capability_mismatch",
                "The resolved Registry identity does not advertise the requested executor capability.",
            )

        defaults = DEFAULT_ROLE_TOOLSETS.get(role, ())
        requested_toolsets = sorted(set(allowed_toolsets if allowed_toolsets is not None else defaults))
        if any(not isinstance(item, str) or not item.strip() for item in requested_toolsets):
            raise ValueError("allowedToolsets must contain stable non-empty names")
        disallowed = sorted(set(requested_toolsets) - READ_ONLY_TOOLSETS)
        if disallowed:
            raise AvatarExecutorError(
                "unsafe_tool_policy",
                "Avatar bindings may enable only explicitly supported read-only toolsets.",
            )

        attestation = _copy(profile_attestation or {})
        required_attestation = {
            "dedicatedProfile",
            "noMcp",
            "pluginSuppression",
            "configurationDigest",
        }
        if set(attestation) != required_attestation:
            raise AvatarExecutorError(
                "profile_attestation_required",
                "A Hermes binding requires an exact dedicated-profile, no-MCP configuration attestation.",
            )
        if attestation["dedicatedProfile"] is not True or attestation["noMcp"] is not True:
            raise AvatarExecutorError(
                "unsafe_profile_attestation",
                "The bound Hermes endpoint must be dedicated to one hardened profile with MCP disabled.",
            )
        if attestation["pluginSuppression"] != "verified":
            raise AvatarExecutorError(
                "unsafe_profile_attestation",
                "Hermes plugin suppression must be explicitly verified for this profile binding.",
            )
        if not _HEX_64.fullmatch(str(attestation["configurationDigest"])):
            raise AvatarExecutorError(
                "unsafe_profile_attestation",
                "The hardened Hermes profile attestation requires a configuration digest.",
            )

        registry_binding = {
            "nodeId": resolution["registry"]["service"] or "hapa-agent-registry-node",
            "eventSequence": registry_event_sequence,
            "recordDigest": resolution["registry"]["recordDigest"],
            "capability": {"id": capability["id"], "version": capability["version"]},
        }
        if not _HEX_64.fullmatch(str(registry_binding["recordDigest"] or "")):
            raise AvatarExecutorError(
                "registry_identity_unsealed",
                "The resolved Registry identity lacks a sealed record digest.",
            )

        binding_key = self._binding_key(registry_agent_id, role)
        previous = self.db.one(
            "SELECT * FROM avatar_executor_bindings WHERE binding_key=? ORDER BY revision_number DESC LIMIT 1",
            (binding_key,),
        )
        revision_number = int(previous["revision_number"]) + 1 if previous else 1
        binding_id = new_id("avatarbinding")
        tool_authority = self._authorize_binding_mutation(
            binding_id=binding_id,
            parent_binding_id=previous["id"] if previous else None,
            operation="bind",
            registry_agent_id=registry_agent_id,
            target_role=role,
            expected_state_digest=(
                _digest(self._binding_document(previous))
                if previous
                else registry_binding["recordDigest"]
            ),
            request_binding={
                "bindingKey": binding_key,
                "revisionNumber": revision_number,
                "profileId": profile,
                "endpointDigest": _digest(endpoint),
                "expectedModelId": model_id,
                "providerVersion": provider_version,
                "modelVersion": model_version,
                "registryBinding": registry_binding,
                "allowedToolsets": requested_toolsets,
                "profileAttestation": attestation,
            },
            idempotency_material=f"bind:{binding_key}:{revision_number}:{binding_id}",
            actor_id=actor_id,
        )
        created_at = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """
                INSERT INTO avatar_executor_bindings(
                  id,binding_key,revision_number,parent_revision_id,registry_agent_id,role,
                  profile_id,endpoint,expected_model_id,provider_version,model_version,
                  registry_binding_json,allowed_toolsets_json,profile_attestation_json,
                  status,actor_id,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    binding_id,
                    binding_key,
                    revision_number,
                    previous["id"] if previous else None,
                    registry_agent_id,
                    role,
                    profile,
                    endpoint,
                    model_id,
                    provider_version,
                    model_version,
                    json_dump(registry_binding),
                    json_dump(requested_toolsets),
                    json_dump(attestation),
                    "active",
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "avatar-executor.binding-appended",
                "avatar-executor-binding",
                binding_id,
                {
                    "bindingKey": binding_key,
                    "revisionNumber": revision_number,
                    "registryAgentId": registry_agent_id,
                    "role": role,
                    "profileId": profile,
                    "status": "active",
                    "toolAuthorityRecordId": tool_authority["recordId"],
                    "toolAuthorityTargetDigest": tool_authority["targetDigest"],
                },
                actor_id,
                connection=cx,
            )
        return self.get_binding(registry_agent_id, role) or {}

    def disable_binding(
        self,
        registry_agent_id: str,
        role: str,
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        current = self._binding_row(registry_agent_id, role)
        if current is None:
            raise KeyError("Avatar executor binding not found")
        if current["status"] == "disabled":
            return self._binding_document(current)
        binding_id = new_id("avatarbinding")
        actor_id = _identifier(actor_id, "actorId")
        tool_authority = self._authorize_binding_mutation(
            binding_id=binding_id,
            parent_binding_id=current["id"],
            operation="disable",
            registry_agent_id=current["registry_agent_id"],
            target_role=current["role"],
            expected_state_digest=_digest(self._binding_document(current)),
            request_binding={
                "bindingKey": current["binding_key"],
                "revisionNumber": int(current["revision_number"]) + 1,
                "parentBindingId": current["id"],
                "status": "disabled",
            },
            idempotency_material=f"disable:{current['id']}:{binding_id}",
            actor_id=actor_id,
        )
        created_at = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """
                INSERT INTO avatar_executor_bindings(
                  id,binding_key,revision_number,parent_revision_id,registry_agent_id,role,
                  profile_id,endpoint,expected_model_id,provider_version,model_version,
                  registry_binding_json,allowed_toolsets_json,profile_attestation_json,
                  status,actor_id,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    binding_id,
                    current["binding_key"],
                    int(current["revision_number"]) + 1,
                    current["id"],
                    current["registry_agent_id"],
                    current["role"],
                    current["profile_id"],
                    current["endpoint"],
                    current["expected_model_id"],
                    current["provider_version"],
                    current["model_version"],
                    current["registry_binding_json"],
                    current["allowed_toolsets_json"],
                    current["profile_attestation_json"],
                    "disabled",
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "avatar-executor.binding-disabled",
                "avatar-executor-binding",
                binding_id,
                {
                    "parentRevisionId": current["id"],
                    "status": "disabled",
                    "toolAuthorityRecordId": tool_authority["recordId"],
                    "toolAuthorityTargetDigest": tool_authority["targetDigest"],
                },
                actor_id,
                connection=cx,
            )
        return self.get_binding(registry_agent_id, role) or {}

    def _binding_row(self, registry_agent_id: str, role: str) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM avatar_executor_bindings WHERE binding_key=? ORDER BY revision_number DESC LIMIT 1",
            (self._binding_key(registry_agent_id, role),),
        )

    def get_binding(self, registry_agent_id: str, role: str) -> dict[str, Any] | None:
        row = self._binding_row(registry_agent_id, role)
        return self._binding_document(row) if row else None

    def list_bindings(self) -> list[dict[str, Any]]:
        rows = self.db.all(
            """
            SELECT b.* FROM avatar_executor_bindings b
            JOIN (
              SELECT binding_key, MAX(revision_number) AS revision_number
              FROM avatar_executor_bindings GROUP BY binding_key
            ) current
            ON current.binding_key=b.binding_key AND current.revision_number=b.revision_number
            ORDER BY b.registry_agent_id,b.role
            """
        )
        return [self._binding_document(row) for row in rows]

    def _client(self, binding: Mapping[str, Any]) -> HermesHTTPClient:
        return HermesHTTPClient(
            str(binding["endpoint"]),
            token_env=self.token_env,
            token_file=self.token_file,
            timeout=self.http_timeout,
        )

    def probe_binding(self, registry_agent_id: str, role: str) -> dict[str, Any]:
        row = self._binding_row(registry_agent_id, role)
        if row is None:
            raise AvatarExecutorError(
                "executor_binding_missing",
                "No explicit Hermes profile binding exists for this Registry identity and role.",
            )
        binding = self._binding_document(row)
        return self._probe(binding)

    def _probe(self, binding: Mapping[str, Any]) -> dict[str, Any]:
        if binding["status"] != "active":
            raise AvatarExecutorError(
                "executor_binding_disabled",
                "The explicit Hermes profile binding is disabled.",
            )
        executor = binding["executor"]
        client = self._client(executor)
        auth = client.auth_document()
        if not auth["configured"]:
            raise AvatarExecutorError(
                "hermes_credentials_missing",
                "Hermes execution is disabled until a loopback API token is configured.",
            )
        health = client.request("GET", "/health")
        capabilities = client.request("GET", "/v1/capabilities")
        models = client.request("GET", "/v1/models")
        toolsets = client.request("GET", "/v1/toolsets")

        features = capabilities.get("features") if isinstance(capabilities, dict) else None
        required_features = {
            "run_submission",
            "run_status",
            "run_events_sse",
            "run_stop",
            "run_approval_response",
            "approval_events",
        }
        if not isinstance(features, dict) or any(features.get(item) is not True for item in required_features):
            raise AvatarExecutorError(
                "hermes_capability_mismatch",
                "Hermes does not advertise the complete bounded run lifecycle.",
                status=503,
            )
        model_rows = models.get("data") if isinstance(models, dict) else None
        model_ids = sorted(
            item.get("id") for item in model_rows or []
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        )
        if executor["expectedModelId"] not in model_ids:
            raise AvatarExecutorError(
                "hermes_profile_mismatch",
                "The responding Hermes profile does not advertise the explicitly bound model identity.",
                status=503,
            )
        if capabilities.get("model") != executor["expectedModelId"]:
            raise AvatarExecutorError(
                "hermes_profile_mismatch",
                "Hermes capabilities do not identify the explicitly bound profile/model.",
                status=503,
            )
        attestation = binding.get("profileAttestation") or {}
        if (
            attestation.get("dedicatedProfile") is not True
            or attestation.get("noMcp") is not True
            or attestation.get("pluginSuppression") != "verified"
            or not _HEX_64.fullmatch(str(attestation.get("configurationDigest") or ""))
        ):
            raise AvatarExecutorError(
                "hermes_profile_unattested",
                "The bound Hermes profile no longer has a complete hardened configuration attestation.",
                status=503,
            )
        tool_rows = toolsets.get("data") if isinstance(toolsets, dict) else None
        if not isinstance(tool_rows, list):
            raise AvatarExecutorError(
                "hermes_tool_policy_unverifiable",
                "Hermes did not expose its effective API-server toolsets.",
                status=503,
            )
        enabled = sorted(
            item.get("name") for item in tool_rows
            if isinstance(item, dict) and item.get("enabled") is True and isinstance(item.get("name"), str)
        )
        allowed = binding["toolPolicy"]["allowedToolsets"]
        violations = sorted(set(enabled) - set(allowed))
        if violations:
            raise AvatarExecutorError(
                "hermes_tool_policy_violation",
                "Hermes exposes toolsets outside this role's explicit allowlist.",
                status=503,
            )
        return {
            "schemaVersion": STATUS_SCHEMA_VERSION,
            "state": "ready",
            "available": True,
            "bindingId": binding["bindingId"],
            "registryAgentId": binding["registryAgentId"],
            "role": binding["role"],
            "profileId": executor["profileId"],
            "endpoint": executor["endpoint"],
            "modelId": executor["expectedModelId"],
            "auth": auth,
            "capabilities": sorted(required_features),
            "enabledToolsets": enabled,
            "allowedToolsets": allowed,
            "health": "online" if isinstance(health, dict) else "malformed",
            "fallbackPolicy": "explicit-only",
            "checkedAt": utc_now(),
        }

    def status(self, *, probe: bool = False) -> dict[str, Any]:
        bindings = self.list_bindings()
        rows: list[dict[str, Any]] = []
        ready = 0
        for binding in bindings:
            entry = {
                "bindingId": binding["bindingId"],
                "registryAgentId": binding["registryAgentId"],
                "role": binding["role"],
                "profileId": binding["executor"]["profileId"],
                "bindingStatus": binding["status"],
                "state": "not-probed",
                "available": False,
            }
            if probe and binding["status"] == "active":
                try:
                    checked = self._probe(binding)
                    entry.update({"state": checked["state"], "available": True, "checkedAt": checked["checkedAt"]})
                    ready += 1
                except AvatarExecutorError as error:
                    entry.update({"state": "unavailable", "error": error.document(), "checkedAt": utc_now()})
            rows.append(entry)
        return {
            "schemaVersion": STATUS_SCHEMA_VERSION,
            "executor": "hermes-api-server-profile",
            "contractVersion": EXECUTOR_CONTRACT_VERSION,
            "state": "ready" if probe and ready else "unavailable" if probe else "not-probed",
            "available": bool(probe and ready),
            "bindingCount": len(bindings),
            "readyBindingCount": ready,
            "bindings": rows,
            "fallbackPolicy": "explicit-only",
            "truthBoundary": (
                "A Registry resolution and a profile binding establish eligibility only. "
                "Avatar participation is recorded only after a remote Hermes run completes "
                "and its result is sealed through the provider contract."
            ),
        }

    def _append_job_event(
        self,
        job_id: str,
        event_type: str,
        payload: Mapping[str, Any],
        actor_id: str,
        *,
        event_key: str | None = None,
    ) -> dict[str, Any]:
        safe_payload = _copy(payload)
        _assert_public(safe_payload)
        with self.db.transaction() as cx:
            if event_key:
                existing = cx.execute(
                    "SELECT * FROM avatar_execution_events WHERE job_id=? AND event_key=?",
                    (job_id, event_key),
                ).fetchone()
                if existing:
                    return dict(existing)
            previous = cx.execute(
                "SELECT sequence,event_digest FROM avatar_execution_events WHERE job_id=? ORDER BY sequence DESC LIMIT 1",
                (job_id,),
            ).fetchone()
            sequence = int(previous["sequence"]) + 1 if previous else 1
            parent_digest = previous["event_digest"] if previous else None
            created_at = utc_now()
            material = {
                "jobId": job_id,
                "sequence": sequence,
                "eventType": event_type,
                "payload": safe_payload,
                "parentDigest": parent_digest,
                "actorId": actor_id,
                "createdAt": created_at,
            }
            event_digest = _digest(material)
            event_id = new_id("avatarevent")
            cx.execute(
                """
                INSERT INTO avatar_execution_events(
                  id,job_id,sequence,event_key,event_type,payload_json,parent_digest,
                  event_digest,actor_id,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    event_id,
                    job_id,
                    sequence,
                    event_key,
                    event_type,
                    json_dump(safe_payload),
                    parent_digest,
                    event_digest,
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                event_type,
                "avatar-execution-job",
                job_id,
                {"sequence": sequence, "eventDigest": event_digest, **safe_payload},
                actor_id,
                connection=cx,
            )
        return self.db.one("SELECT * FROM avatar_execution_events WHERE id=?", (event_id,)) or {}

    @staticmethod
    def _event_document(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "eventId": row["id"],
            "jobId": row["job_id"],
            "sequence": row["sequence"],
            "eventType": row["event_type"],
            "payload": json_load(str(row["payload_json"]), {}),
            "parentDigest": row["parent_digest"],
            "eventDigest": row["event_digest"],
            "actorId": row["actor_id"],
            "createdAt": row["created_at"],
        }

    def events(self, job_id: str, *, after: int = 0) -> list[dict[str, Any]]:
        rows = self.db.all(
            "SELECT * FROM avatar_execution_events WHERE job_id=? AND sequence>? ORDER BY sequence",
            (job_id, after),
        )
        return [self._event_document(row) for row in rows]

    def _job_row(self, job_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM avatar_execution_jobs WHERE id=?", (job_id,))
        if not row:
            raise KeyError(job_id)
        return row

    def get_job(self, job_id: str, *, include_events: bool = False) -> dict[str, Any]:
        row = self._job_row(job_id)
        binding_row = self.db.one("SELECT * FROM avatar_executor_bindings WHERE id=?", (row["binding_revision_id"],))
        if not binding_row:
            raise AvatarExecutorError("executor_binding_missing", "The job's immutable executor binding is missing.")
        event_rows = self.db.all(
            "SELECT * FROM avatar_execution_events WHERE job_id=? ORDER BY sequence",
            (job_id,),
        )
        event_docs = [self._event_document(item) for item in event_rows]
        state = "queued"
        remote_run_id = None
        session_id = None
        error = None
        for event in event_docs:
            payload = event["payload"]
            if payload.get("state"):
                state = payload["state"]
            remote_run_id = payload.get("remoteRunId") or remote_run_id
            session_id = payload.get("sessionId") or session_id
            error = payload.get("error") or error
        output_row = self.db.one("SELECT * FROM avatar_execution_outputs WHERE job_id=?", (job_id,))
        result = {
            "schemaVersion": JOB_SCHEMA_VERSION,
            "jobId": row["id"],
            "invocationId": row["invocation_id"],
            "state": state,
            "terminal": state in TERMINAL_STATES,
            "binding": self._binding_document(binding_row),
            "remoteRunId": remote_run_id,
            "executorSessionId": session_id,
            "timeoutAt": row["timeout_at"],
            "fallbackPolicy": row["fallback_policy"],
            "createdBy": row["created_by"],
            "createdAt": row["created_at"],
            "lastEventSequence": event_docs[-1]["sequence"] if event_docs else 0,
            "lastEventDigest": event_docs[-1]["eventDigest"] if event_docs else None,
            "error": error,
            "sealedOutput": None,
        }
        if output_row:
            result["sealedOutput"] = {
                "outputId": output_row["id"],
                "response": json_load(output_row["response_json"], {}),
                "responseDigest": output_row["response_digest"],
                "sealedBy": output_row["sealed_by"],
                "sealedAt": output_row["sealed_at"],
            }
        if include_events:
            result["events"] = event_docs
        return result

    def start(
        self,
        provider_request: Mapping[str, Any],
        *,
        actor_id: str = "human:operator",
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        fallback_policy: str = "none",
    ) -> dict[str, Any]:
        request = validate_provider_request(provider_request)
        if fallback_policy not in {"none", "explicit-only"}:
            raise ValueError("fallbackPolicy must be none or explicit-only")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 1800:
            raise ValueError("timeoutSeconds must be between 1 and 1800")
        actor_id = _identifier(actor_id, "actorId")
        identity = request["identity"]
        binding_row = self._binding_row(identity["registryAgentId"], identity["role"])
        if binding_row is None:
            raise AvatarExecutorError(
                "executor_binding_missing",
                "No explicit Hermes profile binding exists for this Registry identity and role.",
            )
        binding = self._binding_document(binding_row)
        if binding["status"] != "active":
            raise AvatarExecutorError("executor_binding_disabled", "The explicit Hermes profile binding is disabled.")
        if identity["executorProfileId"] != binding["executor"]["profileId"]:
            raise AvatarExecutorError(
                "executor_profile_mismatch",
                "The provider request does not target the explicitly bound Hermes profile.",
            )
        if identity["registryBinding"] != binding["registryBinding"]:
            raise AvatarExecutorError(
                "registry_binding_drift",
                "The provider request Registry binding no longer matches the explicit executor binding.",
            )

        job_id = new_id("avatarjob")
        created_at = utc_now()
        timeout_at = _format_iso(_iso(created_at) + timedelta(seconds=timeout_seconds))
        with self.db.transaction() as cx:
            cx.execute(
                """
                INSERT INTO avatar_execution_jobs(
                  id,binding_revision_id,invocation_id,provider_request_json,
                  provider_request_digest,fallback_policy,timeout_at,created_by,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    job_id,
                    binding["bindingId"],
                    request["invocationId"],
                    json_dump(request),
                    _digest(request),
                    fallback_policy,
                    timeout_at,
                    actor_id,
                    created_at,
                ),
            )
        self._append_job_event(
            job_id,
            "avatar-execution.queued",
            {
                "state": "queued",
                "bindingId": binding["bindingId"],
                "registryAgentId": identity["registryAgentId"],
                "role": identity["role"],
                "profileId": identity["executorProfileId"],
                "fallbackPolicy": fallback_policy,
            },
            actor_id,
            event_key="job-created",
        )
        session_material = {
            "registryAgentId": identity["registryAgentId"],
            "projectId": request["baseState"].get("projectId"),
            "baseVersionId": request["baseState"].get("baseVersionId"),
            "mode": request["mode"],
            "role": identity["role"],
        }
        session_id = f"hws_{_digest(session_material)[:40]}"
        try:
            # Resolve the exact external-mutation authority before making even a
            # preparatory Hermes request. A denied actor therefore cannot use a
            # mutation attempt to probe or otherwise contact the external node.
            tool_authority = self._authorize_external_mutation(
                binding=binding,
                project_id=request["baseState"].get("projectId"),
                resource_id=request["invocationId"],
                subject_id=job_id,
                operation="start",
                expected_state_digest=request["baseState"]["acceptedHeadDigest"],
                request_binding={
                    "providerRequestDigest": _digest(request),
                    "bindingId": binding["bindingId"],
                    "profileId": binding["executor"]["profileId"],
                    "sessionId": session_id,
                    "remoteMethod": "POST",
                    "remotePathDigest": _digest("/v1/runs"),
                },
                idempotency_material=f"start:{request['invocationId']}",
                actor_id=actor_id,
            )
            self._append_job_event(
                job_id,
                "avatar-execution.tool-authority-allowed",
                {
                    "state": "queued",
                    "action": "external-mutation",
                    "operation": "start",
                    "toolAuthorityRecordId": tool_authority["recordId"],
                    "toolAuthorityTargetDigest": tool_authority["targetDigest"],
                    "externalMutationPerformed": False,
                },
                actor_id,
                event_key="tool-authority:start",
            )
            probe = self._probe(binding)
            self._append_job_event(
                job_id,
                "avatar-execution.executor-verified",
                {
                    "state": "queued",
                    "bindingId": binding["bindingId"],
                    "profileId": probe["profileId"],
                    "modelId": probe["modelId"],
                    "enabledToolsets": probe["enabledToolsets"],
                    "checkedAt": probe["checkedAt"],
                },
                ADAPTER_ID,
                event_key="executor-verified",
            )
            allowed_tools = {item["id"] for item in request["authority"]["allowedTools"]}
            if not set(probe["enabledToolsets"]).issubset(allowed_tools):
                raise AvatarExecutorError(
                    "provider_tool_allowlist_mismatch",
                    "The provider request does not allow every toolset exposed by the bound Hermes profile.",
                )

            from .providers import _model_prompt
            response = self._client(binding["executor"]).request(
                "POST",
                "/v1/runs",
                body={
                    "model": binding["executor"]["expectedModelId"],
                    "input": _model_prompt(request),
                    "instructions": (
                        "Return only the requested JSON Card result. Do not use tools unless the "
                        "request explicitly permits them. Never mutate files, terminals, browsers, "
                        "external systems, accepted manuscript state, or canon."
                    ),
                    "session_id": session_id,
                },
            )
            remote_run_id = _identifier(response.get("run_id"), "Hermes run_id")
            if response.get("status") not in {"started", "queued", "running"}:
                raise AvatarExecutorError(
                    "hermes_run_rejected",
                    "Hermes did not acknowledge the bounded Avatar run.",
                    status=502,
                )
            self._append_job_event(
                job_id,
                "avatar-execution.started",
                {
                    "state": "running",
                    "remoteRunId": remote_run_id,
                    "sessionId": session_id,
                    "toolAuthorityRecordId": tool_authority["recordId"],
                },
                ADAPTER_ID,
                event_key="remote-started",
            )
        except Exception as error:
            safe = _safe_error(error)
            self._append_job_event(
                job_id,
                "avatar-execution.unavailable",
                {
                    "state": "failed",
                    "error": {
                        "code": error.code if isinstance(error, AvatarExecutorError) else "hermes_start_failed",
                        "message": safe,
                        "retryable": bool(getattr(error, "retryable", False)),
                    },
                    "fallbackPolicy": fallback_policy,
                    "fallbackExecuted": False,
                },
                ADAPTER_ID,
                event_key="start-failed",
            )
            if isinstance(error, AvatarExecutorError):
                raise
            raise AvatarExecutorError("hermes_start_failed", safe, status=502) from error
        return self.get_job(job_id, include_events=True)

    def _record_remote_event_violation(
        self,
        job_id: str,
        violation: _RemoteEventViolation,
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        job = self.get_job(job_id)
        stop_disposition = "not-attempted"
        stop_confirmed = False
        tool_authority_record_id: str | None = None
        if job["remoteRunId"]:
            stored_request = json_load(self._job_row(job_id)["provider_request_json"], {})
            remote_path = (
                f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}/stop"
            )
            try:
                authority = self._authorize_external_mutation(
                    binding=job["binding"],
                    project_id=(stored_request.get("baseState") or {}).get("projectId"),
                    resource_id=job_id,
                    subject_id=job["remoteRunId"],
                    operation="cancel",
                    expected_state_digest=job["lastEventDigest"],
                    request_binding={
                        "remoteEventDigest": violation.event_digest,
                        "remoteMethod": "POST",
                        "remotePathDigest": _digest(remote_path),
                        "reason": "remote-event-policy-violation",
                    },
                    idempotency_material=(
                        f"remote-event-cancel:{job_id}:{violation.event_digest}"
                    ),
                    actor_id=actor_id,
                )
                tool_authority_record_id = authority["recordId"]
                stop_disposition = "authorized-stop-unconfirmed"
                response = self._client(job["binding"]["executor"]).request(
                    "POST",
                    remote_path,
                    body={},
                )
                if response.get("status") in {"stopping", "cancelled"}:
                    stop_disposition = "authorized-stop-confirmed"
                    stop_confirmed = True
            except AvatarExecutorError as error:
                if error.code == "avatar_tool_authority_denied":
                    stop_disposition = "not-authorized"
                    tool_authority_record_id = error.details.get("auditRecordId")
                else:
                    stop_disposition = "authorized-stop-unconfirmed"
        receipt = {
            "state": "failed",
            "error": {
                "code": "hermes_remote_event_rejected",
                "message": "Hermes returned an event outside the closed public event contract.",
                "retryable": False,
            },
            "violation": {
                "reasonCode": violation.reason_code,
                "remoteEventDigest": violation.event_digest,
                "bodyPersisted": False,
                "remoteRunAlreadyStarted": bool(job["remoteRunId"]),
                "priorRemoteSideEffectsStatus": "unknown",
                "stopDisposition": stop_disposition,
                "stopConfirmed": stop_confirmed,
                "toolAuthorityRecordId": tool_authority_record_id,
            },
            "avatarParticipation": "invoked-output-rejected",
        }
        self._append_job_event(
            job_id,
            "avatar-execution.remote-event-rejected",
            receipt,
            ADAPTER_ID,
            event_key=f"remote-event-rejected:{violation.event_digest}",
        )
        return receipt

    def ingest_events(
        self,
        job_id: str,
        *,
        timeout: float | None = None,
        actor_id: str = "human:operator",
    ) -> list[dict[str, Any]]:
        job = self.get_job(job_id)
        if not job["remoteRunId"]:
            return []
        if job["state"] in TERMINAL_STATES and job["lastEventSequence"]:
            return self.events(job_id)
        client = self._client(job["binding"]["executor"])
        try:
            response = client.request(
                "GET",
                f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}/events",
                accept="text/event-stream",
                timeout=timeout or min(self.http_timeout, 5.0),
                raw=True,
            )
        except AvatarExecutorError as error:
            if error.code == "hermes_offline" and error.retryable:
                return self.events(job_id)
            raise
        try:
            remote_events = _parse_sse(response["body"])
            request = validate_provider_request(
                json_load(self._job_row(job_id)["provider_request_json"], {})
            )
            allowed_tools = {
                item["id"] for item in request["authority"]["allowedTools"]
            }
            sanitized_events: list[tuple[str, dict[str, Any]]] = []
            for remote_event in remote_events:
                event_name, item = _sanitize_remote_event(
                    remote_event,
                    expected_run_id=job["remoteRunId"],
                )
                if event_name == "tool.started" and item["tool"] not in allowed_tools:
                    raise _remote_event_violation(
                        "unauthorized-tool-event",
                        remote_event,
                    )
                sanitized_events.append((event_name, item))
        except _RemoteEventViolation as violation:
            receipt = self._record_remote_event_violation(
                job_id,
                violation,
                actor_id=actor_id,
            )
            raise AvatarExecutorError(
                "hermes_remote_event_rejected",
                receipt["error"]["message"],
                status=502,
                details=receipt["violation"],
            ) from violation
        for event_name, item in sanitized_events:
            state = None
            if event_name == "approval.request":
                state = "waiting-for-approval"
            elif event_name == "approval.responded":
                state = "running"
            elif event_name == "run.cancelled":
                state = "cancelled"
            elif event_name == "run.failed":
                state = "failed"
            payload = {"remoteEvent": item}
            if state:
                payload["state"] = state
            self._append_job_event(
                job_id,
                f"avatar-execution.remote.{event_name}",
                payload,
                ADAPTER_ID,
                event_key=f"remote:{_digest(item)}",
            )
        return self.events(job_id)

    def _assert_head_unchanged(self, request: Mapping[str, Any]) -> None:
        project_id = request["baseState"].get("projectId")
        if not project_id:
            return
        project = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,))
        if not project:
            raise AvatarExecutorError("accepted_head_missing", "The requested project no longer exists.")
        version_id = project.get("current_manuscript_version_id")
        version = self.db.one("SELECT content_digest FROM manuscript_versions WHERE id=?", (version_id,)) if version_id else None
        current_digest = version.get("content_digest") if version else None
        if current_digest != request["baseState"]["acceptedHeadDigest"]:
            raise AvatarExecutorError(
                "accepted_head_drift",
                "The accepted manuscript head changed before the Avatar output could be sealed.",
            )

    def _seal_output(self, job_id: str, remote: Mapping[str, Any]) -> dict[str, Any]:
        existing = self.db.one("SELECT * FROM avatar_execution_outputs WHERE job_id=?", (job_id,))
        if existing:
            return self.get_job(job_id)
        row = self._job_row(job_id)
        request = validate_provider_request(json_load(row["provider_request_json"], {}))
        binding_row = self.db.one("SELECT * FROM avatar_executor_bindings WHERE id=?", (row["binding_revision_id"],))
        if not binding_row:
            raise AvatarExecutorError("executor_binding_missing", "The job's immutable executor binding is missing.")
        binding = self._binding_document(binding_row)
        self._assert_head_unchanged(request)

        from .providers import _normalize_model_result

        raw_result = _parse_model_json(remote.get("output"))
        try:
            result = _normalize_model_result(raw_result, request)
        except Exception as error:
            raise AvatarExecutorError(
                "hermes_output_invalid",
                "Hermes output failed trusted source-anchor normalization.",
                status=502,
            ) from error
        event_rows = self.events(job_id)
        tool_names = [
            event["payload"]["remoteEvent"].get("tool")
            for event in event_rows
            if event["eventType"] == "avatar-execution.remote.tool.started"
            and isinstance(event["payload"].get("remoteEvent"), dict)
        ]
        tool_counts = Counter(item for item in tool_names if isinstance(item, str) and item)
        allowed_versions = {
            item["id"]: item["version"] for item in request["authority"]["allowedTools"]
        }
        unallowed = sorted(set(tool_counts) - set(allowed_versions))
        if unallowed:
            raise AvatarExecutorError(
                "hermes_tool_policy_violation",
                "Hermes reported tool use outside the provider request allowlist.",
                status=502,
            )
        tools = [
            {
                "id": tool,
                "version": allowed_versions[tool],
                "invocations": count,
                "sideEffects": "none",
            }
            for tool, count in sorted(tool_counts.items())
        ]
        session_id = _identifier(
            remote.get("session_id") or self.get_job(job_id)["executorSessionId"] or f"hapa-wisdom-{job_id}",
            "Hermes session_id",
        )
        response = {
            "schemaVersion": RESPONSE_SCHEMA_VERSION,
            "invocationId": request["invocationId"],
            "status": "completed",
            "identity": {
                **request["identity"],
                "executorSessionId": session_id,
            },
            "baseState": request["baseState"],
            "executionProvenance": {
                "providerId": "hermes-agent",
                "providerVersion": binding["executor"]["providerVersion"],
                "adapterId": ADAPTER_ID,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": binding["executor"]["expectedModelId"],
                "modelVersion": binding["executor"]["modelVersion"],
                "promptTemplate": request["provenance"]["promptTemplate"],
                "toolPolicy": request["provenance"]["toolPolicy"],
                "tools": tools,
                "startedAt": row["created_at"],
                "completedAt": utc_now(),
            },
            "result": result,
            "authority": {
                "outputDisposition": "proposal-only",
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
            },
        }
        try:
            checked = validate_provider_response(response, request)
        except ProviderContractError as error:
            raise AvatarExecutorError(
                "hermes_output_invalid",
                "Hermes output failed the sealed Avatar provider contract.",
                status=502,
            ) from error
        output_id = new_id("avataroutput")
        sealed_at = utc_now()
        with self.db.transaction() as cx:
            cx.execute(
                """
                INSERT INTO avatar_execution_outputs(
                  id,job_id,response_json,response_digest,sealed_by,sealed_at
                ) VALUES(?,?,?,?,?,?)
                """,
                (
                    output_id,
                    job_id,
                    json_dump(checked),
                    _digest(checked),
                    ADAPTER_ID,
                    sealed_at,
                ),
            )
        self._append_job_event(
            job_id,
            "avatar-execution.completed",
            {
                "state": "completed",
                "outputId": output_id,
                "responseDigest": _digest(checked),
                "sessionId": session_id,
                "avatarParticipation": "verified-executed",
            },
            ADAPTER_ID,
            event_key="job-completed",
        )
        return self.get_job(job_id, include_events=True)

    def refresh(
        self,
        job_id: str,
        *,
        actor_id: str = "human:operator",
    ) -> dict[str, Any]:
        job = self.get_job(job_id)
        if job["state"] in TERMINAL_STATES:
            return self.get_job(job_id, include_events=True)
        if _iso(utc_now()) >= _iso(job["timeoutAt"]):
            timeout_authority: dict[str, Any] | None = None
            try:
                if job["remoteRunId"]:
                    stored_request = json_load(
                        self._job_row(job_id)["provider_request_json"], {}
                    )
                    remote_path = (
                        f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}/stop"
                    )
                    timeout_authority = self._authorize_external_mutation(
                        binding=job["binding"],
                        project_id=(stored_request.get("baseState") or {}).get("projectId"),
                        resource_id=job_id,
                        subject_id=job["remoteRunId"],
                        operation="cancel",
                        expected_state_digest=job["lastEventDigest"],
                        request_binding={
                            "timeoutAt": job["timeoutAt"],
                            "remoteMethod": "POST",
                            "remotePathDigest": _digest(remote_path),
                            "reason": "bounded-timeout",
                        },
                        idempotency_material=f"timeout-cancel:{job_id}:{job['timeoutAt']}",
                        # A timeout stop is authorized by the authenticated
                        # requester performing this refresh, not impersonated
                        # as the actor who originally created the job.
                        actor_id=actor_id,
                    )
                    self._client(job["binding"]["executor"]).request(
                        "POST",
                        remote_path,
                        body={},
                    )
            except AvatarExecutorError:
                pass
            self._append_job_event(
                job_id,
                "avatar-execution.timed-out",
                {
                    "state": "timed-out",
                    "error": {
                        "code": "avatar_execution_timeout",
                        "message": "The bounded Avatar execution exceeded its declared timeout.",
                        "retryable": False,
                    },
                    "toolAuthorityRecordId": (
                        timeout_authority["recordId"] if timeout_authority else None
                    ),
                },
                ADAPTER_ID,
                event_key="job-timeout",
            )
            return self.get_job(job_id, include_events=True)
        if not job["remoteRunId"]:
            return self.get_job(job_id, include_events=True)

        remote = self._client(job["binding"]["executor"]).request(
            "GET",
            f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}",
        )
        remote_status = str(remote.get("status") or "").replace("_", "-")
        state_map = {
            "queued": "queued",
            "running": "running",
            "waiting-for-approval": "waiting-for-approval",
            "stopping": "cancel-requested",
            "cancelled": "cancelled",
            "failed": "failed",
            "completed": "running",
        }
        if remote_status not in state_map:
            raise AvatarExecutorError(
                "hermes_status_invalid",
                "Hermes returned an unsupported run status.",
                status=502,
            )
        session_id = remote.get("session_id") or job["executorSessionId"]
        self._append_job_event(
            job_id,
            "avatar-execution.status-observed",
            {
                "state": state_map[remote_status],
                "remoteRunId": job["remoteRunId"],
                "sessionId": session_id,
                "remoteStatus": remote_status,
            },
            ADAPTER_ID,
            event_key=f"status:{_digest(remote)}",
        )
        if remote_status == "completed":
            self.ingest_events(
                job_id,
                timeout=min(self.http_timeout, 5.0),
                actor_id=actor_id,
            )
            try:
                return self._seal_output(job_id, remote)
            except AvatarExecutorError as error:
                self._append_job_event(
                    job_id,
                    "avatar-execution.failed",
                    {
                        "state": "failed",
                        "error": {
                            "code": error.code,
                            "message": str(error),
                            "retryable": error.retryable,
                        },
                        "avatarParticipation": "invoked-output-rejected",
                    },
                    ADAPTER_ID,
                    event_key="job-output-rejected",
                )
                raise
        if remote_status == "failed":
            self._append_job_event(
                job_id,
                "avatar-execution.failed",
                {
                    "state": "failed",
                    "error": {
                        "code": "hermes_run_failed",
                        "message": "Hermes reported that the Avatar run failed.",
                        "retryable": False,
                    },
                },
                ADAPTER_ID,
                event_key="job-failed",
            )
        elif remote_status == "cancelled":
            self._append_job_event(
                job_id,
                "avatar-execution.cancelled",
                {"state": "cancelled"},
                ADAPTER_ID,
                event_key="job-cancelled",
            )
        return self.get_job(job_id, include_events=True)

    def approve(self, job_id: str, choice: str, *, actor_id: str = "human:operator") -> dict[str, Any]:
        normalized = choice.strip().lower()
        if normalized not in {"once", "deny"}:
            raise AvatarExecutorError(
                "approval_scope_forbidden",
                "Wisdom Studio permits one-run approval or denial only; persistent Hermes approval is forbidden.",
            )
        job = self.get_job(job_id)
        if job["state"] != "waiting-for-approval" or not job["remoteRunId"]:
            raise AvatarExecutorError(
                "approval_not_pending",
                "This Avatar execution is not waiting for an operator approval.",
            )
        actor_id = _identifier(actor_id, "actorId")
        stored_request = json_load(self._job_row(job_id)["provider_request_json"], {})
        remote_path = (
            f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}/approval"
        )
        tool_authority = self._authorize_external_mutation(
            binding=job["binding"],
            project_id=(stored_request.get("baseState") or {}).get("projectId"),
            resource_id=job_id,
            subject_id=job["remoteRunId"],
            operation="approve",
            expected_state_digest=job["lastEventDigest"],
            request_binding={
                "choice": normalized,
                "all": False,
                "lastEventSequence": job["lastEventSequence"],
                "remoteMethod": "POST",
                "remotePathDigest": _digest(remote_path),
            },
            idempotency_material=(
                f"approve:{job_id}:{job['lastEventSequence']}:{normalized}"
            ),
            actor_id=actor_id,
        )
        response = self._client(job["binding"]["executor"]).request(
            "POST",
            remote_path,
            body={"choice": normalized, "all": False},
        )
        if response.get("choice") != normalized or int(response.get("resolved", 0)) <= 0:
            raise AvatarExecutorError(
                "approval_delivery_unconfirmed",
                "Hermes did not confirm the bounded approval decision.",
                status=502,
            )
        self._append_job_event(
            job_id,
            "avatar-execution.approval-responded",
            {
                "state": "running",
                "choice": normalized,
                "resolved": int(response["resolved"]),
                "persistent": False,
                "toolAuthorityRecordId": tool_authority["recordId"],
            },
            actor_id,
            event_key=f"approval:{normalized}:{job['lastEventSequence']}",
        )
        return self.get_job(job_id, include_events=True)

    def cancel(self, job_id: str, *, actor_id: str = "human:operator") -> dict[str, Any]:
        job = self.get_job(job_id)
        if job["state"] in TERMINAL_STATES:
            return self.get_job(job_id, include_events=True)
        if not job["remoteRunId"]:
            raise AvatarExecutorError(
                "cancel_unavailable",
                "This Avatar execution has no confirmed Hermes run to stop.",
            )
        actor_id = _identifier(actor_id, "actorId")
        stored_request = json_load(self._job_row(job_id)["provider_request_json"], {})
        remote_path = f"/v1/runs/{urllib.parse.quote(job['remoteRunId'], safe='')}/stop"
        tool_authority = self._authorize_external_mutation(
            binding=job["binding"],
            project_id=(stored_request.get("baseState") or {}).get("projectId"),
            resource_id=job_id,
            subject_id=job["remoteRunId"],
            operation="cancel",
            expected_state_digest=job["lastEventDigest"],
            request_binding={
                "lastEventSequence": job["lastEventSequence"],
                "remoteMethod": "POST",
                "remotePathDigest": _digest(remote_path),
                "reason": "human-cancel",
            },
            idempotency_material=f"cancel:{job_id}:{job['lastEventSequence']}",
            actor_id=actor_id,
        )
        response = self._client(job["binding"]["executor"]).request(
            "POST",
            remote_path,
            body={},
        )
        if response.get("status") not in {"stopping", "cancelled"}:
            raise AvatarExecutorError(
                "cancel_delivery_unconfirmed",
                "Hermes did not confirm the stop request.",
                status=502,
            )
        self._append_job_event(
            job_id,
            "avatar-execution.cancel-requested",
            {
                "state": "cancel-requested",
                "remoteStatus": response.get("status"),
                "toolAuthorityRecordId": tool_authority["recordId"],
            },
            actor_id,
            event_key="cancel-requested",
        )
        return self.get_job(job_id, include_events=True)

    def replay(self, job_id: str) -> dict[str, Any]:
        job = self.get_job(job_id, include_events=True)
        parent = None
        valid = True
        errors: list[str] = []
        for event in job["events"]:
            material = {
                "jobId": job_id,
                "sequence": event["sequence"],
                "eventType": event["eventType"],
                "payload": event["payload"],
                "parentDigest": event["parentDigest"],
                "actorId": event["actorId"],
                "createdAt": event["createdAt"],
            }
            if event["parentDigest"] != parent or _digest(material) != event["eventDigest"]:
                valid = False
                errors.append(f"event sequence {event['sequence']} failed digest continuity")
            parent = event["eventDigest"]
        if job["sealedOutput"]:
            response = job["sealedOutput"]["response"]
            if _digest(response) != job["sealedOutput"]["responseDigest"]:
                valid = False
                errors.append("sealed provider response digest mismatch")
        return {
            "schemaVersion": "hapa.avatar-executor-replay.v1",
            "jobId": job_id,
            "valid": valid,
            "eventCount": len(job["events"]),
            "lastEventDigest": parent,
            "sealedOutput": bool(job["sealedOutput"]),
            "errors": errors,
            "writePerformed": False,
        }
