from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


CLIENT_SCHEMA_VERSION = "hapa.agent-registry-client.v1"
LIST_SCHEMA_VERSION = "hapa.agent-registry-list.v1"
RESOLVED_ACTOR_SCHEMA_VERSION = "hapa.resolved-actor.v1"
BUSINESS_CAPABILITY_CONTRACT = "hapa.registry-business-capability.v1"
REGISTRY_SERVICE = "hapa-agent-registry-node"
DEFAULT_ENDPOINT = "http://127.0.0.1:8737"
DEFAULT_TIMEOUT_SECONDS = 2.0
MAX_RESPONSE_BYTES = 1024 * 1024
DISCOVERY_AUTHORITY = "discovery"
AUTHORITY_BOUNDARY = "capability-advertisement-only"

_AGENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{2,127}$")
_HEX_64 = re.compile(r"^[a-f0-9]{64}$")
_PRIVATE_KEY = re.compile(
    r"(?:credential|secret|password|token|private[_-]?memory|memory[_-]?content|api[_-]?key)",
    re.IGNORECASE,
)


class AgentRegistryConfigError(ValueError):
    """Raised when a Registry client configuration crosses the local trust boundary."""


class AgentRegistryRuntimeError(RuntimeError):
    """A stable, credential-free Registry failure."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        self.code = code
        self.retryable = retryable
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "retryable": self.retryable}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _origin(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError) as error:
        raise AgentRegistryConfigError("Agent Registry endpoint is invalid.") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise AgentRegistryConfigError(
            "Agent Registry endpoint must be a credential-free HTTP(S) loopback origin."
        )
    hostname = parsed.hostname.lower().strip("[]")
    loopback = hostname == "localhost"
    if not loopback:
        try:
            loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            loopback = False
    if not loopback:
        raise AgentRegistryConfigError("Agent Registry endpoint must be loopback-only.")
    resolved_port = port or (443 if parsed.scheme == "https" else 80)
    display_host = f"[{hostname}]" if ":" in hostname else hostname
    return f"{parsed.scheme}://{display_host}:{resolved_port}"


def _enabled_from_env(value: str | None) -> bool:
    if value is None or not value.strip():
        return True
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise AgentRegistryConfigError("Agent Registry enabled setting must be true or false.")


def _assert_no_private_keys(value: Any, path: str = "registry response") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if _PRIVATE_KEY.search(str(key)):
                raise AgentRegistryRuntimeError(
                    "registry_response_rejected",
                    "Agent Registry returned a non-public field.",
                )
            _assert_no_private_keys(child, f"{path}.{key}")
    elif isinstance(value, list):
        for child in value:
            _assert_no_private_keys(child, path)


def _exact(value: Any, path: str, required: set[str], allowed: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    missing = sorted(required - set(value))
    if missing:
        raise ValueError(f"{path} is missing required fields: {', '.join(missing)}")
    unknown = sorted(set(value) - (allowed or required))
    if unknown:
        raise ValueError(f"{path} contains unsupported fields: {', '.join(unknown)}")
    return value


def _text(value: Any, path: str, *, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{path} must be a non-empty bounded string")
    return value.strip()


def _optional_text(value: Any, path: str, *, maximum: int = 500) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum=maximum)


def _string_list(value: Any, path: str, *, maximum: int = 100) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"{path} must be a bounded string array")
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(_text(item, f"{path}[{index}]", maximum=160))
    if result != sorted(set(result)):
        raise ValueError(f"{path} must be unique and stable-sorted")
    return result


def _iso_datetime(value: Any, path: str) -> str:
    text = _text(value, path, maximum=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{path} must be an ISO date-time") from error
    if parsed.tzinfo is None:
        raise ValueError(f"{path} must include a timezone")
    return text


def _record_digest(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    text = _text(value, path, maximum=64)
    if not _HEX_64.fullmatch(text):
        raise ValueError(f"{path} must be a lowercase SHA-256 digest")
    return text


def _validate_error(value: Any, path: str) -> None:
    if value is None:
        return
    item = _exact(value, path, {"code", "message", "retryable"})
    _text(item["code"], f"{path}.code", maximum=80)
    _text(item["message"], f"{path}.message", maximum=240)
    if not isinstance(item["retryable"], bool):
        raise ValueError(f"{path}.retryable must be a boolean")


def _validate_capability(value: Any, path: str) -> None:
    item = _exact(value, path, {"id", "version", "description", "requiredPermissions"})
    _text(item["id"], f"{path}.id", maximum=160)
    _text(item["version"], f"{path}.version", maximum=40)
    if not isinstance(item["description"], str) or len(item["description"]) > 500:
        raise ValueError(f"{path}.description must be a bounded string")
    _string_list(item["requiredPermissions"], f"{path}.requiredPermissions", maximum=50)


def _validate_registry_provenance(value: Any, path: str, *, record_digest: bool) -> None:
    required = {"endpoint", "service", "version", "contract", "checkedAt"}
    if record_digest:
        required.add("recordDigest")
    item = _exact(value, path, required)
    _text(item["endpoint"], f"{path}.endpoint")
    for key in ("service", "version", "contract"):
        if item[key] is not None:
            _text(item[key], f"{path}.{key}", maximum=160)
    _iso_datetime(item["checkedAt"], f"{path}.checkedAt")
    if record_digest:
        _record_digest(item["recordDigest"], f"{path}.recordDigest", nullable=True)


def validate_agent_registry_document(value: Mapping[str, Any]) -> dict[str, Any]:
    document = _copy(value)
    item = _exact(
        document,
        "registryClient",
        {"schemaVersion", "enabled", "status", "endpoint", "checkedAt", "registry", "auth", "error"},
    )
    if item["schemaVersion"] != CLIENT_SCHEMA_VERSION:
        raise ValueError(f"registryClient.schemaVersion must be {CLIENT_SCHEMA_VERSION}")
    if not isinstance(item["enabled"], bool):
        raise ValueError("registryClient.enabled must be a boolean")
    if item["status"] not in {"online", "offline", "disabled"}:
        raise ValueError("registryClient.status is unsupported")
    _text(item["endpoint"], "registryClient.endpoint")
    _iso_datetime(item["checkedAt"], "registryClient.checkedAt")
    registry = _exact(item["registry"], "registryClient.registry", {"service", "version", "contract"})
    for key in ("service", "version", "contract"):
        if registry[key] is not None:
            _text(registry[key], f"registryClient.registry.{key}", maximum=160)
    auth = _exact(item["auth"], "registryClient.auth", {"configured", "source"})
    if not isinstance(auth["configured"], bool):
        raise ValueError("registryClient.auth.configured must be a boolean")
    if auth["source"] not in {"environment", "file", "none"}:
        raise ValueError("registryClient.auth.source is unsupported")
    _validate_error(item["error"], "registryClient.error")
    if item["status"] == "online" and (item["error"] is not None or not auth["configured"]):
        raise ValueError("online Registry documents require configured auth and no error")
    return document


def validate_resolved_actor_document(value: Mapping[str, Any]) -> dict[str, Any]:
    document = _copy(value)
    required = {
        "schemaVersion",
        "requestedAgentId",
        "resolved",
        "actorId",
        "role",
        "displayName",
        "registry",
        "avatar",
        "publicCapabilities",
        "actionTypes",
        "artifactTypes",
        "requiredCapabilities",
        "missingCapabilities",
        "allowedAuthorities",
        "authorityBoundary",
        "participationStatus",
        "reason",
    }
    item = _exact(document, "resolvedActor", required)
    if item["schemaVersion"] != RESOLVED_ACTOR_SCHEMA_VERSION:
        raise ValueError(f"resolvedActor.schemaVersion must be {RESOLVED_ACTOR_SCHEMA_VERSION}")
    if item["requestedAgentId"] is not None:
        _text(item["requestedAgentId"], "resolvedActor.requestedAgentId", maximum=128)
    if not isinstance(item["resolved"], bool):
        raise ValueError("resolvedActor.resolved must be a boolean")
    if item["actorId"] is not None:
        _text(item["actorId"], "resolvedActor.actorId", maximum=128)
    _text(item["role"], "resolvedActor.role", maximum=80)
    _optional_text(item["displayName"], "resolvedActor.displayName", maximum=160)
    _validate_registry_provenance(item["registry"], "resolvedActor.registry", record_digest=True)
    avatar = _exact(item["avatar"], "resolvedActor.avatar", {"status", "name"})
    _text(avatar["status"], "resolvedActor.avatar.status", maximum=80)
    _optional_text(avatar["name"], "resolvedActor.avatar.name", maximum=160)
    if not isinstance(item["publicCapabilities"], list) or len(item["publicCapabilities"]) > 100:
        raise ValueError("resolvedActor.publicCapabilities must be a bounded array")
    for index, capability in enumerate(item["publicCapabilities"]):
        _validate_capability(capability, f"resolvedActor.publicCapabilities[{index}]")
    for key in ("actionTypes", "artifactTypes", "requiredCapabilities", "missingCapabilities", "allowedAuthorities"):
        _string_list(item[key], f"resolvedActor.{key}")
    if item["authorityBoundary"] != AUTHORITY_BOUNDARY:
        raise ValueError(f"resolvedActor.authorityBoundary must be {AUTHORITY_BOUNDARY}")
    if item["participationStatus"] not in {"eligible-not-invoked", "not-participating"}:
        raise ValueError("resolvedActor.participationStatus is unsupported")
    if item["reason"] is not None:
        reason = _exact(item["reason"], "resolvedActor.reason", {"code", "message"})
        _text(reason["code"], "resolvedActor.reason.code", maximum=80)
        _text(reason["message"], "resolvedActor.reason.message", maximum=240)
    if item["resolved"]:
        if not item["actorId"] or item["actorId"] != item["requestedAgentId"]:
            raise ValueError("resolved actors require an exact actorId match")
        if item["registry"]["recordDigest"] is None or item["reason"] is not None:
            raise ValueError("resolved actors require Registry evidence and no failure reason")
        if item["allowedAuthorities"] != [DISCOVERY_AUTHORITY]:
            raise ValueError("resolved Registry actors receive discovery authority only")
        if item["participationStatus"] != "eligible-not-invoked":
            raise ValueError("resolved Registry actors are eligible but not invoked")
    else:
        if item["actorId"] is not None or item["reason"] is None:
            raise ValueError("unresolved actors must not expose an actorId and require a reason")
        if item["participationStatus"] != "not-participating":
            raise ValueError("unresolved actors cannot claim participation")
    return document


def validate_agent_registry_list_document(value: Mapping[str, Any]) -> dict[str, Any]:
    document = _copy(value)
    item = _exact(document, "registryList", {"schemaVersion", "status", "registry", "agents", "count", "error"})
    if item["schemaVersion"] != LIST_SCHEMA_VERSION:
        raise ValueError(f"registryList.schemaVersion must be {LIST_SCHEMA_VERSION}")
    if item["status"] not in {"online", "offline", "disabled"}:
        raise ValueError("registryList.status is unsupported")
    _validate_registry_provenance(item["registry"], "registryList.registry", record_digest=False)
    if not isinstance(item["agents"], list) or len(item["agents"]) > 1000:
        raise ValueError("registryList.agents must be a bounded array")
    for index, row in enumerate(item["agents"]):
        agent = _exact(
            row,
            f"registryList.agents[{index}]",
            {
                "actorId",
                "displayName",
                "avatarStatus",
                "publicCapabilities",
                "actionTypes",
                "artifactTypes",
                "allowedAuthorities",
                "authorityBoundary",
                "recordDigest",
            },
        )
        _text(agent["actorId"], f"registryList.agents[{index}].actorId", maximum=128)
        _text(agent["displayName"], f"registryList.agents[{index}].displayName", maximum=160)
        _text(agent["avatarStatus"], f"registryList.agents[{index}].avatarStatus", maximum=80)
        if not isinstance(agent["publicCapabilities"], list):
            raise ValueError(f"registryList.agents[{index}].publicCapabilities must be an array")
        for cap_index, capability in enumerate(agent["publicCapabilities"]):
            _validate_capability(capability, f"registryList.agents[{index}].publicCapabilities[{cap_index}]")
        for key in ("actionTypes", "artifactTypes", "allowedAuthorities"):
            _string_list(agent[key], f"registryList.agents[{index}].{key}")
        if agent["allowedAuthorities"] != [DISCOVERY_AUTHORITY] or agent["authorityBoundary"] != AUTHORITY_BOUNDARY:
            raise ValueError("Registry list entries are discovery-only")
        _record_digest(agent["recordDigest"], f"registryList.agents[{index}].recordDigest")
    if isinstance(item["count"], bool) or not isinstance(item["count"], int) or item["count"] != len(item["agents"]):
        raise ValueError("registryList.count must equal the agent count")
    _validate_error(item["error"], "registryList.error")
    if item["status"] == "online" and item["error"] is not None:
        raise ValueError("online Registry lists cannot contain an error")
    if item["status"] != "online" and item["agents"]:
        raise ValueError("unavailable Registry lists cannot contain agents")
    return document


class AgentRegistryClient:
    """Read-only, loopback-only client for stable Hapa Agent Registry identity.

    Registry capability advertisements are treated as discovery evidence. They
    never grant manuscript, Card, canon, filesystem, terminal, network, or
    external-mutation authority.
    """

    def __init__(
        self,
        endpoint: str | None = None,
        *,
        enabled: bool | None = None,
        token_env: str = "HAPA_AGENT_REGISTRY_TOKEN",
        token_file: str | Path | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ):
        configured_endpoint = endpoint or os.environ.get("HAPA_WISDOM_STUDIO_AGENT_REGISTRY_URL") or DEFAULT_ENDPOINT
        self.endpoint = _origin(configured_endpoint)
        self.enabled = _enabled_from_env(os.environ.get("HAPA_WISDOM_STUDIO_AGENT_REGISTRY_ENABLED")) if enabled is None else bool(enabled)
        self.token_env = _text(token_env, "token_env", maximum=120)
        configured_file = token_file or os.environ.get("HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE")
        self.token_file = Path(configured_file).expanduser() if configured_file else None
        try:
            bounded_timeout = float(timeout)
        except (TypeError, ValueError) as error:
            raise AgentRegistryConfigError("Agent Registry timeout is invalid.") from error
        if not 0.05 <= bounded_timeout <= 30.0:
            raise AgentRegistryConfigError("Agent Registry timeout must be between 0.05 and 30 seconds.")
        self.timeout = bounded_timeout

    def _credential(self) -> tuple[str | None, str]:
        raw = os.environ.get(self.token_env)
        if raw is None and self.token_env != "HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN":
            raw = os.environ.get("HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN")
        if raw is not None and raw.strip():
            token = raw.strip()
            source = "environment"
        elif self.token_file is not None:
            try:
                if not self.token_file.is_file() or self.token_file.stat().st_size > 8192:
                    return None, "none"
                token = self.token_file.read_text(encoding="utf-8").strip()
                source = "file"
            except (OSError, UnicodeError):
                return None, "none"
        else:
            return None, "none"
        token = re.sub(r"^Bearer\s+", "", token, flags=re.IGNORECASE).strip()
        if not token or "\r" in token or "\n" in token or len(token) > 4096:
            return None, "none"
        return token, source

    def _request(self, path: str, *, token: str | None = None) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(self.endpoint + path, method="GET", headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(request, timeout=self.timeout) as response:
                content_type = response.headers.get_content_type()
                if content_type != "application/json":
                    raise AgentRegistryRuntimeError(
                        "registry_response_rejected",
                        "Agent Registry returned an incompatible content type.",
                    )
                length = response.headers.get("Content-Length")
                if length and int(length) > MAX_RESPONSE_BYTES:
                    raise AgentRegistryRuntimeError(
                        "registry_response_rejected",
                        "Agent Registry response exceeded the safe size limit.",
                    )
                body = response.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise AgentRegistryRuntimeError(
                        "registry_response_rejected",
                        "Agent Registry response exceeded the safe size limit.",
                    )
        except AgentRegistryRuntimeError:
            raise
        except urllib.error.HTTPError as error:
            if error.code in {401, 403}:
                raise AgentRegistryRuntimeError(
                    "registry_auth_failed",
                    "Agent Registry authentication failed.",
                ) from error
            if error.code == 404:
                raise AgentRegistryRuntimeError(
                    "registry_agent_not_found",
                    "The requested Agent Registry identity was not found.",
                ) from error
            if 300 <= error.code < 400:
                raise AgentRegistryRuntimeError(
                    "registry_response_rejected",
                    "Agent Registry redirects are not accepted.",
                ) from error
            raise AgentRegistryRuntimeError(
                "registry_http_error",
                "Agent Registry returned an incompatible HTTP response.",
                retryable=error.code >= 500,
            ) from error
        except (TimeoutError, socket.timeout) as error:
            raise AgentRegistryRuntimeError(
                "registry_offline",
                "Agent Registry did not respond within the bounded timeout.",
                retryable=True,
            ) from error
        except (urllib.error.URLError, ConnectionError, OSError) as error:
            raise AgentRegistryRuntimeError(
                "registry_offline",
                "Agent Registry could not be reached.",
                retryable=True,
            ) from error
        try:
            def unique_object(pairs):  # type: ignore[no-untyped-def]
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate JSON key")
                    result[key] = value
                return result

            value = json.loads(
                body.decode("utf-8"),
                object_pairs_hook=unique_object,
                parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            raise AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned malformed JSON.",
            ) from error
        if not isinstance(value, dict):
            raise AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned an unsupported response shape.",
            )
        _assert_no_private_keys(value)
        return value

    def _base_document(self, checked_at: str, *, token: str | None, source: str) -> dict[str, Any]:
        return {
            "schemaVersion": CLIENT_SCHEMA_VERSION,
            "enabled": self.enabled,
            "status": "disabled",
            "endpoint": self.endpoint,
            "checkedAt": checked_at,
            "registry": {"service": None, "version": None, "contract": None},
            "auth": {"configured": token is not None, "source": source},
            "error": None,
        }

    def _probe(self) -> tuple[dict[str, Any], str | None]:
        checked_at = _utc_now()
        token, source = self._credential()
        document = self._base_document(checked_at, token=token, source=source)
        if not self.enabled:
            document["error"] = AgentRegistryRuntimeError(
                "registry_disabled",
                "Agent Registry integration is disabled.",
            ).document()
            return validate_agent_registry_document(document), None
        if token is None:
            document["error"] = AgentRegistryRuntimeError(
                "registry_credentials_missing",
                "Agent Registry credentials are not configured.",
            ).document()
            return validate_agent_registry_document(document), None
        try:
            health = self._request("/health")
            if health.get("ok") is not True or health.get("service") not in {None, REGISTRY_SERVICE}:
                raise AgentRegistryRuntimeError(
                    "registry_incompatible",
                    "Loopback service is not a compatible Hapa Agent Registry.",
                )
            capabilities = self._request("/v1/capabilities", token=token)
            if capabilities.get("ok") is not True or capabilities.get("service") != REGISTRY_SERVICE:
                raise AgentRegistryRuntimeError(
                    "registry_incompatible",
                    "Loopback service is not a compatible Hapa Agent Registry.",
                )
            version = capabilities.get("api_version")
            if not isinstance(version, str) or not version.strip():
                raise AgentRegistryRuntimeError(
                    "registry_incompatible",
                    "Agent Registry did not advertise a concrete API version.",
                )
        except AgentRegistryRuntimeError as error:
            document["status"] = "offline"
            document["error"] = error.document()
            return validate_agent_registry_document(document), None
        document["status"] = "online"
        document["registry"] = {
            "service": REGISTRY_SERVICE,
            "version": version.strip(),
            "contract": BUSINESS_CAPABILITY_CONTRACT,
        }
        return validate_agent_registry_document(document), token

    def document(self) -> dict[str, Any]:
        document, _ = self._probe()
        return document

    @staticmethod
    def _normalize_contract(value: Any, expected_agent_id: str) -> dict[str, Any]:
        try:
            contract = _exact(
                value,
                "business capability contract",
                {
                    "contract",
                    "agent_id",
                    "name",
                    "owner",
                    "lifecycle",
                    "capabilities",
                    "endpoints",
                    "supported_action_types",
                    "supported_artifact_types",
                    "shell_refs",
                },
            )
            if contract["contract"] != BUSINESS_CAPABILITY_CONTRACT:
                raise ValueError("unsupported contract")
            if _text(contract["agent_id"], "business capability contract.agent_id", maximum=128) != expected_agent_id:
                raise ValueError("agent identity mismatch")
            _text(contract["name"], "business capability contract.name", maximum=160)
            if not isinstance(contract["owner"], str) or len(contract["owner"]) > 160:
                raise ValueError("owner must be a bounded string")
            lifecycle = _text(contract["lifecycle"], "business capability contract.lifecycle", maximum=40).lower()
            if lifecycle not in {"draft", "active", "paused", "retired"}:
                raise ValueError("unsupported lifecycle")
            if not isinstance(contract["capabilities"], list) or len(contract["capabilities"]) > 100:
                raise ValueError("capabilities must be a bounded array")
            capabilities: list[dict[str, Any]] = []
            seen: set[tuple[str, str]] = set()
            for index, raw in enumerate(contract["capabilities"]):
                item = _exact(
                    raw,
                    f"capabilities[{index}]",
                    {"id", "version", "description", "required_permissions"},
                )
                capability_id = _text(item["id"], f"capabilities[{index}].id", maximum=160)
                version = _text(item["version"], f"capabilities[{index}].version", maximum=40)
                description = item["description"]
                if not isinstance(description, str) or len(description) > 500:
                    raise ValueError("capability description must be bounded")
                permissions = sorted(set(_raw_string_array(item["required_permissions"], maximum=50)))
                key = (capability_id, version)
                if key in seen:
                    raise ValueError("duplicate capability")
                seen.add(key)
                capabilities.append(
                    {
                        "id": capability_id,
                        "version": version,
                        "description": description,
                        "requiredPermissions": permissions,
                    }
                )
            capabilities.sort(key=lambda row: (row["id"], row["version"]))
            if not isinstance(contract["endpoints"], list) or len(contract["endpoints"]) > 100:
                raise ValueError("endpoints must be a bounded array")
            for index, endpoint in enumerate(contract["endpoints"]):
                _exact(
                    endpoint,
                    f"endpoints[{index}]",
                    {"id", "url", "method", "protocol", "required_permissions"},
                )
            if not isinstance(contract["shell_refs"], list) or len(contract["shell_refs"]) > 100:
                raise ValueError("shell_refs must be a bounded array")
            for index, shell_ref in enumerate(contract["shell_refs"]):
                _exact(
                    shell_ref,
                    f"shell_refs[{index}]",
                    {"shell_id", "node_id", "scope_key", "required_permissions"},
                )
            action_types = sorted(set(_raw_string_array(contract["supported_action_types"])))
            artifact_types = sorted(set(_raw_string_array(contract["supported_artifact_types"])))
        except ValueError as error:
            raise AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned a malformed business capability record.",
            ) from error
        return {
            "lifecycle": lifecycle,
            "publicCapabilities": capabilities,
            "actionTypes": action_types,
            "artifactTypes": artifact_types,
        }

    @staticmethod
    def _normalize_agent(value: Any, expected_agent_id: str, contract: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {
            "agent_id",
            "name",
            "created_at",
            "updated_at",
            "created_by",
            "updated_by",
            "avatar_name",
            "avatar_status",
            "avatar_job_id",
            "avatar_base_url",
            "avatar_error",
            "avatar_result_json",
            "business_capability_contract",
        }
        try:
            agent = _exact(value, "agent", {"agent_id", "name"}, allowed)
            agent_id = _text(agent["agent_id"], "agent.agent_id", maximum=128)
            if agent_id != expected_agent_id or not _AGENT_ID.fullmatch(agent_id):
                raise ValueError("agent identity mismatch")
            display_name = _text(agent["name"], "agent.name", maximum=160)
            avatar_status = agent.get("avatar_status")
            if avatar_status is None:
                avatar_status = "none"
            avatar_status = _text(avatar_status, "agent.avatar_status", maximum=80)
            avatar_name = _optional_text(agent.get("avatar_name"), "agent.avatar_name", maximum=160)
        except ValueError as error:
            raise AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned a malformed agent record.",
            ) from error
        normalized = {
            "actorId": agent_id,
            "displayName": display_name,
            "avatar": {"status": avatar_status, "name": avatar_name},
            "publicCapabilities": _copy(contract["publicCapabilities"]),
            "actionTypes": list(contract["actionTypes"]),
            "artifactTypes": list(contract["artifactTypes"]),
            "lifecycle": contract["lifecycle"],
            "updatedAt": agent.get("updated_at"),
        }
        normalized["recordDigest"] = _digest(normalized)
        return normalized

    @staticmethod
    def _registry_provenance(client_document: Mapping[str, Any], record_digest: str | None) -> dict[str, Any]:
        registry = client_document["registry"]
        return {
            "endpoint": client_document["endpoint"],
            "service": registry["service"],
            "version": registry["version"],
            "contract": registry["contract"],
            "checkedAt": client_document["checkedAt"],
            "recordDigest": record_digest,
        }

    @staticmethod
    def _reason(code: str, message: str) -> dict[str, str]:
        return {"code": code, "message": message}

    def _unresolved(
        self,
        *,
        agent_id: str | None,
        role: str,
        client_document: Mapping[str, Any],
        required_capabilities: list[str],
        code: str,
        message: str,
        record: Mapping[str, Any] | None = None,
        missing_capabilities: list[str] | None = None,
    ) -> dict[str, Any]:
        return validate_resolved_actor_document(
            {
                "schemaVersion": RESOLVED_ACTOR_SCHEMA_VERSION,
                "requestedAgentId": agent_id,
                "resolved": False,
                "actorId": None,
                "role": role,
                "displayName": record.get("displayName") if record else None,
                "registry": self._registry_provenance(
                    client_document,
                    str(record["recordDigest"]) if record else None,
                ),
                "avatar": _copy(record["avatar"]) if record else {"status": "unknown", "name": None},
                "publicCapabilities": _copy(record["publicCapabilities"]) if record else [],
                "actionTypes": list(record["actionTypes"]) if record else [],
                "artifactTypes": list(record["artifactTypes"]) if record else [],
                "requiredCapabilities": required_capabilities,
                "missingCapabilities": missing_capabilities or [],
                "allowedAuthorities": [DISCOVERY_AUTHORITY] if record else [],
                "authorityBoundary": AUTHORITY_BOUNDARY,
                "participationStatus": "not-participating",
                "reason": self._reason(code, message),
            }
        )

    def _load_exact_record(
        self,
        agent_id: str,
        token: str,
    ) -> dict[str, Any]:
        encoded = urllib.parse.quote(agent_id, safe="")
        agent_response = self._request(f"/v1/agents/{encoded}", token=token)
        capability_response = self._request(f"/v1/agents/{encoded}/business-capabilities", token=token)
        try:
            agent_wrapper = _exact(agent_response, "agent response", {"ok", "agent"})
            capability_wrapper = _exact(capability_response, "capability response", {"ok", "agent"})
            if agent_wrapper["ok"] is not True or capability_wrapper["ok"] is not True:
                raise ValueError("registry response was not successful")
        except ValueError as error:
            raise AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned an unsupported identity response.",
            ) from error
        contract = self._normalize_contract(capability_wrapper["agent"], agent_id)
        return self._normalize_agent(agent_wrapper["agent"], agent_id, contract)

    def list(self) -> dict[str, Any]:
        client_document, token = self._probe()
        registry = {
            "endpoint": client_document["endpoint"],
            "service": client_document["registry"]["service"],
            "version": client_document["registry"]["version"],
            "contract": client_document["registry"]["contract"],
            "checkedAt": client_document["checkedAt"],
        }
        if client_document["status"] != "online" or token is None:
            return validate_agent_registry_list_document(
                {
                    "schemaVersion": LIST_SCHEMA_VERSION,
                    "status": client_document["status"],
                    "registry": registry,
                    "agents": [],
                    "count": 0,
                    "error": _copy(client_document["error"]),
                }
            )
        try:
            response = self._request("/v1/agents", token=token)
            wrapper = _exact(response, "agent list response", {"ok", "agents"})
            if wrapper["ok"] is not True or not isinstance(wrapper["agents"], list) or len(wrapper["agents"]) > 1000:
                raise ValueError("invalid agent list")
            rows = []
            for index, agent in enumerate(wrapper["agents"]):
                if not isinstance(agent, dict):
                    raise ValueError(f"agent {index} is invalid")
                agent_id = _text(agent.get("agent_id"), f"agents[{index}].agent_id", maximum=128)
                embedded = agent.get("business_capability_contract")
                contract = self._normalize_contract(embedded, agent_id)
                normalized = self._normalize_agent(agent, agent_id, contract)
                rows.append(
                    {
                        "actorId": normalized["actorId"],
                        "displayName": normalized["displayName"],
                        "avatarStatus": normalized["avatar"]["status"],
                        "publicCapabilities": normalized["publicCapabilities"],
                        "actionTypes": normalized["actionTypes"],
                        "artifactTypes": normalized["artifactTypes"],
                        "allowedAuthorities": [DISCOVERY_AUTHORITY],
                        "authorityBoundary": AUTHORITY_BOUNDARY,
                        "recordDigest": normalized["recordDigest"],
                    }
                )
            rows.sort(key=lambda row: row["actorId"])
        except (AgentRegistryRuntimeError, ValueError) as raw_error:
            error = raw_error if isinstance(raw_error, AgentRegistryRuntimeError) else AgentRegistryRuntimeError(
                "registry_response_rejected",
                "Agent Registry returned a malformed agent list.",
            )
            return validate_agent_registry_list_document(
                {
                    "schemaVersion": LIST_SCHEMA_VERSION,
                    "status": "offline",
                    "registry": registry,
                    "agents": [],
                    "count": 0,
                    "error": error.document(),
                }
            )
        return validate_agent_registry_list_document(
            {
                "schemaVersion": LIST_SCHEMA_VERSION,
                "status": "online",
                "registry": registry,
                "agents": rows,
                "count": len(rows),
                "error": None,
            }
        )

    def resolve(
        self,
        agent_id: str | None,
        role: str,
        required_capabilities: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        try:
            logical_role = _text(role, "role", maximum=80)
        except ValueError as error:
            raise AgentRegistryConfigError("A bounded logical role is required.") from error
        if required_capabilities is not None and (
            isinstance(required_capabilities, (str, bytes)) or not isinstance(required_capabilities, Sequence)
        ):
            raise AgentRegistryConfigError("Required capabilities must be an array of stable capability IDs.")
        try:
            required = sorted(set(_raw_string_array(list(required_capabilities or []))))
        except ValueError as error:
            raise AgentRegistryConfigError("Required capabilities must be bounded non-empty strings.") from error
        if agent_id is not None and not isinstance(agent_id, str):
            raise AgentRegistryConfigError("Agent Registry identity must be a string.")
        normalized_agent_id = str(agent_id or "").strip() or None
        if normalized_agent_id is not None and not _AGENT_ID.fullmatch(normalized_agent_id):
            raise AgentRegistryConfigError("Agent Registry identity is invalid.")
        client_document, token = self._probe()
        if normalized_agent_id is None:
            return self._unresolved(
                agent_id=None,
                role=logical_role,
                client_document=client_document,
                required_capabilities=required,
                code="agent_id_required",
                message="A role template is not a resolved Agent Registry identity.",
            )
        if client_document["status"] != "online" or token is None:
            error = client_document["error"] or {
                "code": "registry_offline",
                "message": "Agent Registry is unavailable.",
            }
            return self._unresolved(
                agent_id=normalized_agent_id,
                role=logical_role,
                client_document=client_document,
                required_capabilities=required,
                code=str(error["code"]),
                message=str(error["message"]),
            )
        try:
            record = self._load_exact_record(normalized_agent_id, token)
        except AgentRegistryRuntimeError as error:
            return self._unresolved(
                agent_id=normalized_agent_id,
                role=logical_role,
                client_document=client_document,
                required_capabilities=required,
                code=error.code,
                message=str(error),
            )
        if record["lifecycle"] != "active":
            return self._unresolved(
                agent_id=normalized_agent_id,
                role=logical_role,
                client_document=client_document,
                required_capabilities=required,
                code="registry_agent_inactive",
                message="The requested Agent Registry identity is not active.",
                record=record,
            )
        advertised = {capability["id"] for capability in record["publicCapabilities"]}
        missing = sorted(set(required) - advertised)
        if missing:
            return self._unresolved(
                agent_id=normalized_agent_id,
                role=logical_role,
                client_document=client_document,
                required_capabilities=required,
                code="registry_capability_mismatch",
                message="The requested actor does not advertise every required public capability.",
                record=record,
                missing_capabilities=missing,
            )
        return validate_resolved_actor_document(
            {
                "schemaVersion": RESOLVED_ACTOR_SCHEMA_VERSION,
                "requestedAgentId": normalized_agent_id,
                "resolved": True,
                "actorId": record["actorId"],
                "role": logical_role,
                "displayName": record["displayName"],
                "registry": self._registry_provenance(client_document, record["recordDigest"]),
                "avatar": _copy(record["avatar"]),
                "publicCapabilities": _copy(record["publicCapabilities"]),
                "actionTypes": list(record["actionTypes"]),
                "artifactTypes": list(record["artifactTypes"]),
                "requiredCapabilities": required,
                "missingCapabilities": [],
                "allowedAuthorities": [DISCOVERY_AUTHORITY],
                "authorityBoundary": AUTHORITY_BOUNDARY,
                "participationStatus": "eligible-not-invoked",
                "reason": None,
            }
        )


def _raw_string_array(value: Any, *, maximum: int = 100) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError("value must be a bounded string array")
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item) > 160:
            raise ValueError("array entries must be bounded non-empty strings")
        result.append(item.strip())
    return result
